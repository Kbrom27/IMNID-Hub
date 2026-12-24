"""Unit & API tests for the unified Form Designer & Rule Studio backend."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from backend.modules.concepts.form_designer import (
    DESIGNER_RULES_END,
    DESIGNER_RULES_START,
    apply_designer_to_emr,
    compile_bahmni_concept_set_ui_patch,
    compile_bahmni_designer_fc_block,
    compile_designer_to_bahmni_form2,
    compile_designer_to_o3_schema,
    compile_rule_conditions_o3,
    delete_draft,
    extract_designer_rules_from_fc,
    list_backups,
    list_designer_forms,
    list_drafts,
    merge_concept_set_ui_into_app_json,
    merge_designer_rules_into_fc,
    o3_schema_to_designer_model,
    save_draft,
)


def _sample_o3_schema() -> dict:
    return {
        "name": "Delivery Test Form",
        "uuid": "form-uuid-1",
        "version": "1.0",
        "published": True,
        "encounterType": "enc-uuid-1",
        "pages": [
            {
                "label": "Main",
                "sections": [
                    {
                        "label": "Delivery Details",
                        "isExpanded": "true",
                        "questions": [
                            {
                                "id": "modeOfDelivery",
                                "label": "Mode of delivery",
                                "type": "obs",
                                "required": "true",
                                "questionOptions": {
                                    "concept": "1001AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                                    "rendering": "select",
                                    "answers": [
                                        {"concept": "ans-svd", "label": "SVD"},
                                        {"concept": "ans-cs", "label": "CS"},
                                    ],
                                },
                            },
                            {
                                "id": "csIndication",
                                "label": "CS Indication",
                                "type": "obs",
                                "required": "false",
                                "hide": {"hideWhenExpression": 'modeOfDelivery !== "ans-cs"'},
                                "questionOptions": {
                                    "concept": "1002AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                                    "rendering": "multiCheckbox",
                                    "answers": [{"concept": "ans-fd", "label": "Fetal distress"}],
                                },
                            },
                        ],
                    }
                ],
            }
        ],
    }


def test_o3_schema_roundtrip_preserves_behaviors_and_rules():
    model = o3_schema_to_designer_model(_sample_o3_schema())
    assert model["platform"] == "o3"
    f1 = model["pages"][0]["sections"][0]["fields"][0]
    f2 = model["pages"][0]["sections"][0]["fields"][1]
    assert f1["behaviors"]["rendering"] == "select"
    assert f1["behaviors"]["required"] is True
    assert f2["behaviors"]["multiSelect"] is True
    assert "ans-cs" in f2["rules"]["hideWhenExpression"]

    # Flip behavior & add validator + calculate
    f1["behaviors"]["rendering"] = "radio"
    f2["behaviors"]["required"] = True
    f2["rules"]["disableWhenExpression"] = 'modeOfDelivery === "ans-svd"'
    f2["rules"]["validators"] = [{"type": "js_expression", "failsWhenExpression": "isEmpty(csIndication)", "message": "Required"}]
    compiled = compile_designer_to_o3_schema(model)
    cq1 = compiled["pages"][0]["sections"][0]["questions"][0]
    cq2 = compiled["pages"][0]["sections"][0]["questions"][1]
    assert cq1["questionOptions"]["rendering"] == "radio"
    assert cq2["required"] == "true"
    assert cq2["disabled"]["disableWhenExpression"] == 'modeOfDelivery === "ans-svd"'
    assert cq2["validators"][0]["message"] == "Required"


def test_compile_rule_conditions_o3_resolves_answer_uuid_and_combinator():
    field_map = {
        "mode": {"answers": [{"uuid": "u-cs", "label": "CS"}]},
        "age": {"answers": []},
    }
    expr = compile_rule_conditions_o3(
        [
            {"sourceFieldId": "mode", "operator": "not_equals", "value": "CS"},
            {"sourceFieldId": "age", "operator": "lt", "value": "18"},
        ],
        "OR",
        field_map,
    )
    assert 'mode !== "u-cs"' in expr
    assert "Number(age) < 18" in expr
    assert " || " in expr


def test_bahmni_concept_set_ui_merge_preserves_existing_keys_and_clears_removed():
    existing_app = json.dumps(
        {
            "id": "bahmni.clinical",
            "config": {
                "program": {"show": True},
                "conceptSetUI": {
                    "Hospital Custom Field": {"dropdown": True},
                    "Mode of delivery": {"multiSelect": True, "customProp": "keep"},
                },
            },
        }
    )
    model = {
        "platform": "bahmni",
        "formName": "Delivery",
        "pages": [
            {
                "label": "Delivery",
                "sections": [
                    {
                        "label": "Delivery",
                        "fields": [
                            {
                                "id": "mode",
                                "label": "Mode of delivery",
                                "conceptName": "Mode of delivery",
                                "behaviors": {"dropdown": True, "required": True, "multiSelect": False},
                            },
                            {
                                "id": "oldFlagged",
                                "label": "Old Field",
                                "conceptName": "Old Field",
                                "behaviors": {"dropdown": False},
                            },
                        ],
                    }
                ],
            }
        ],
    }
    patch = compile_bahmni_concept_set_ui_patch(model)
    merged_text, diffs = merge_concept_set_ui_into_app_json(
        existing_app,
        patch,
        remove_keys_for_fields={"Mode of delivery", "Old Field"},
    )
    merged = json.loads(merged_text)
    assert merged["config"]["program"] == {"show": True}
    assert merged["config"]["conceptSetUI"]["Hospital Custom Field"] == {"dropdown": True}
    mode_cfg = merged["config"]["conceptSetUI"]["Mode of delivery"]
    assert mode_cfg["dropdown"] is True
    assert mode_cfg["required"] is True
    assert "multiSelect" not in mode_cfg
    assert mode_cfg["customProp"] == "keep"
    assert len(diffs) == 1


def test_bahmni_form_conditions_block_idempotent_roundtrip_and_preserves_other_blocks():
    existing_fc = (
        "// === IMNID_FORM_CONDITIONS_START ===\n"
        "// keep cm16\n"
        "// === IMNID_FORM_CONDITIONS_END ===\n"
        "// === IMNID_READONLY_FORMS_START ===\n"
        "// keep cm13\n"
        "// === IMNID_READONLY_FORMS_END ===\n"
    )
    rules_v1 = [
        {
            "id": "r1",
            "name": "Show CS indication",
            "combinator": "AND",
            "conditions": [{"sourceConceptName": "Mode of delivery", "operator": "equals", "value": "CS"}],
            "action": "show",
            "targetConceptNames": ["CS Indication"],
        }
    ]
    merged_1 = merge_designer_rules_into_fc(existing_fc, rules_v1)
    assert "keep cm16" in merged_1
    assert "keep cm13" in merged_1
    assert merged_1.count(DESIGNER_RULES_START) == 1
    assert merged_1.count(DESIGNER_RULES_END) == 1
    assert "__imnidChain" in merged_1
    parsed = extract_designer_rules_from_fc(merged_1)
    assert len(parsed) == 1 and parsed[0]["targetConceptNames"] == ["CS Indication"]

    # Re-applying replaces only the designer block (no duplication)
    rules_v2 = rules_v1 + [
        {
            "id": "r2",
            "name": "Disable weight",
            "combinator": "AND",
            "conditions": [{"sourceConceptName": "Weighed?", "operator": "equals", "value": "No"}],
            "action": "disable",
            "targetConceptNames": ["Weight"],
        }
    ]
    merged_2 = merge_designer_rules_into_fc(merged_1, rules_v2)
    assert merged_2.count(DESIGNER_RULES_START) == 1
    assert len(extract_designer_rules_from_fc(merged_2)) == 2


def test_bahmni_form2_compiler_emits_controls_and_events():
    model = {
        "platform": "bahmni",
        "formName": "Triage Form 2",
        "version": "2",
        "pages": [
            {
                "label": "P1",
                "sections": [
                    {
                        "label": "Vitals",
                        "fields": [
                            {
                                "id": "temp",
                                "label": "Temperature",
                                "conceptName": "Temperature",
                                "conceptUuid": "c-temp",
                                "datatype": "Numeric",
                                "behaviors": {"required": True, "stepper": True},
                                "rules": {},
                            }
                        ],
                    }
                ],
            }
        ],
        "bahmniRules": [
            {
                "id": "r1",
                "combinator": "AND",
                "conditions": [{"sourceConceptName": "Temperature", "operator": "gt", "value": "38"}],
                "action": "show",
                "targetConceptNames": ["Fever Notes"],
            }
        ],
    }
    f2 = compile_designer_to_bahmni_form2(model)
    assert f2["name"] == "Triage Form 2"
    props = f2["controls"][0]["controls"][0]["properties"]
    assert props["mandatory"] is True and props["stepper"] is True and props["allowDecimal"] is True
    assert DESIGNER_RULES_START in f2["events"]["onValueChanged"]


def test_drafts_and_bahmni_package_export_with_0644_perms(tmp_path: Path, monkeypatch):
    from backend.core import config as cfg_mod

    monkeypatch.setattr(cfg_mod.settings, "DATA_DIR", str(tmp_path))
    model = o3_schema_to_designer_model(_sample_o3_schema())
    saved = save_draft("My Draft", model)
    listed = list_drafts()
    assert len(listed) == 1 and listed[0]["draftId"] == saved["draftId"]
    assert delete_draft(saved["draftId"]) is True
    assert list_drafts() == []

    # Bahmni package ZIP without SSH
    model["platform"] = "bahmni"
    res = apply_designer_to_emr(
        model=model,
        base_url="",
        username="",
        password="",
        apply=True,
        deploy_via_ssh=False,
    )
    assert res["status"] == "package_ready"
    zip_path = tmp_path / "exports" / res["downloadFilename"]
    assert zip_path.is_file()
    if os.name == "posix":
        assert stat.S_IMODE(zip_path.stat().st_mode) == 0o644


def test_o3_apply_validates_concepts_and_saves_backup(tmp_path: Path, monkeypatch):
    from backend.core import config as cfg_mod

    monkeypatch.setattr(cfg_mod.settings, "DATA_DIR", tmp_path)
    model = o3_schema_to_designer_model(_sample_o3_schema())
    fake_client = MagicMock()
    fake_client._url.side_effect = lambda p: f"http://local{p}"
    form_resp = MagicMock(status_code=200)
    form_resp.json.return_value = {"uuid": "form-uuid-1", "name": "Delivery Test Form", "published": True}
    fake_client.session.get.return_value = form_resp

    with patch("backend.modules.concepts.form_designer._make_o3_client", return_value=fake_client), \
         patch("backend.modules.concepts.form_designer._concept_exists_readonly", return_value=False):
        with pytest.raises(ValueError, match="referenced concept UUID"):
            apply_designer_to_emr(
                model=model,
                base_url="http://local",
                username="admin",
                password="pw",
                apply=True,
            )

    with patch("backend.modules.concepts.form_designer._make_o3_client", return_value=fake_client), \
         patch("backend.modules.concepts.form_designer._concept_exists_readonly", return_value=True), \
         patch("backend.modules.concepts.form_designer._fetch_live_form_schema", return_value=(_sample_o3_schema(), "clob:1")), \
         patch("backend.modules.concepts.form_designer._replace_form_schema_resource", return_value=True) as mock_rep:
        out = apply_designer_to_emr(
            model=model,
            base_url="http://local",
            username="admin",
            password="pw",
            apply=True,
        )
        assert out["status"] == "updated"
        assert out["backupId"]
        assert mock_rep.called
        assert len(list_backups()) == 1


def test_bahmni_list_search_and_load_use_apiclient_single_arg_get():
    from backend.modules.concepts.bahmni_concept_importer import Resp
    from backend.modules.concepts.form_designer import load_designer_form, search_designer_concepts

    called_paths = []

    class FakeBahmniApi:
        def __init__(self, *a, **kw):
            pass

        def resolve_https_redirect(self):
            pass

        def get(self, path: str):
            called_paths.append(path)
            if path.startswith("/concept?q=All+Observation+Templates"):
                return Resp(
                    status=200,
                    data={
                        "results": [
                            {
                                "uuid": "aot-1",
                                "display": "All Observation Templates",
                                "setMembers": [{"uuid": "tpl-1", "display": "Delivery summary"}],
                            }
                        ]
                    },
                    text="",
                )
            if path.startswith("/form?"):
                return Resp(
                    status=200,
                    data={"results": [{"uuid": "fb-1", "name": "Partograph", "version": "1", "published": True, "retired": False}]},
                    text="",
                )
            if path.startswith("/concept/tpl-1"):
                return Resp(
                    status=200,
                    data={
                        "uuid": "tpl-1",
                        "display": "Delivery summary",
                        "set": True,
                        "setMembers": [{"uuid": "q-1", "display": "Mode of delivery", "datatype": {"name": "Coded"}}],
                    },
                    text="",
                )
            if path.startswith("/concept/q-1"):
                return Resp(
                    status=200,
                    data={
                        "uuid": "q-1",
                        "display": "Mode of delivery",
                        "datatype": {"name": "Coded"},
                        "answers": [{"uuid": "a-1", "display": "SVD"}],
                    },
                    text="",
                )
            if path.startswith("/concept?q=Temp"):
                return Resp(
                    status=200,
                    data={"results": [{"uuid": "c-t", "display": "Temperature", "datatype": {"name": "Numeric"}}]},
                    text="",
                )
            return Resp(status=404, data={}, text="")

        def close(self):
            pass

    with patch("backend.modules.concepts.form_designer.BahmniApiClient", FakeBahmniApi):
        listed = list_designer_forms(platform="bahmni", base_url="http://bahmni", username="u", password="p")
        assert {f["name"] for f in listed["forms"]} == {"Delivery summary", "Partograph"}
        hits = search_designer_concepts(platform="bahmni", base_url="http://bahmni", username="u", password="p", query="Temp")
        assert hits[0]["name"] == "Temperature"
        loaded = load_designer_form(platform="bahmni", base_url="http://bahmni", username="u", password="p", form_uuid="tpl-1")
        assert loaded["model"]["pages"][0]["sections"][0]["fields"][0]["conceptName"] == "Mode of delivery"
    assert all(not p.startswith("/openmrs/ws/rest/v1/") for p in called_paths)


def test_bahmni_promotes_child_sets_to_sections_and_dedupes_form_names():
    from backend.modules.concepts.bahmni_concept_importer import Resp
    from backend.modules.concepts.form_designer import load_designer_form

    class FakeNestedApi:
        def __init__(self, *a, **kw):
            pass

        def resolve_https_redirect(self):
            pass

        def get(self, path: str):
            if path.startswith("/concept?q=All+Observation+Templates"):
                return Resp(
                    status=200,
                    data={
                        "results": [
                            {
                                "uuid": "aot-1",
                                "display": "All Observation Templates",
                                "setMembers": [
                                    {"uuid": "tpl-a", "display": "Maternal Care"},
                                    {"uuid": "tpl-dup", "display": "Maternal Care"},
                                ],
                            }
                        ]
                    },
                    text="",
                )
            if path.startswith("/form?"):
                return Resp(status=200, data={"results": []}, text="")
            if path.startswith("/concept/tpl-a"):
                return Resp(
                    status=200,
                    data={"uuid": "tpl-a", "display": "Maternal Care", "set": True, "setMembers": [{"uuid": "sec-1", "display": "Vitals Section"}, {"uuid": "leaf-top", "display": "Notes"}]},
                    text="",
                )
            if path.startswith("/concept/sec-1"):
                return Resp(
                    status=200,
                    data={"uuid": "sec-1", "display": "Vitals Section", "set": True, "setMembers": [{"uuid": "q-temp", "display": "Temp"}]},
                    text="",
                )
            if path.startswith("/concept/q-temp"):
                return Resp(status=200, data={"uuid": "q-temp", "display": "Temp", "datatype": {"name": "Numeric"}}, text="")
            if path.startswith("/concept/leaf-top"):
                return Resp(status=200, data={"uuid": "leaf-top", "display": "Notes", "datatype": {"name": "Text"}}, text="")
            return Resp(status=404, data={}, text="")

        def close(self):
            pass

    with patch("backend.modules.concepts.form_designer.BahmniApiClient", FakeNestedApi):
        listed = list_designer_forms(platform="bahmni", base_url="http://bahmni", username="u", password="p")
        assert len(listed["forms"]) == 1
        loaded = load_designer_form(platform="bahmni", base_url="http://bahmni", username="u", password="p", form_uuid="tpl-a")
        secs = loaded["model"]["pages"][0]["sections"]
        assert [s["label"] for s in secs] == ["General", "Vitals Section"]
        assert secs[1]["conceptName"] == "Vitals Section"
        secs[1]["behaviors"]["allowAddMore"] = True
        patch_ui = compile_bahmni_concept_set_ui_patch(loaded["model"])
        assert patch_ui["Vitals Section"]["allowAddMore"] is True


def test_o3_schema_infers_datatypes_for_smart_behavior_filtering():
    schema = _sample_o3_schema()
    schema["pages"][0]["sections"][0]["questions"].append(
        {
            "id": "temp",
            "label": "Temperature",
            "type": "obs",
            "questionOptions": {"concept": "c-temp", "rendering": "number"},
        }
    )
    model = o3_schema_to_designer_model(schema)
    fields = model["pages"][0]["sections"][0]["fields"]
    assert fields[0]["datatype"] == "Coded"
    assert fields[1]["datatype"] == "Coded"
    assert fields[2]["datatype"] == "Numeric"


def test_bahmni_concept_rep_fallback_and_form_builder_load():
    from backend.modules.concepts.bahmni_concept_importer import Resp
    from backend.modules.concepts.form_designer import load_designer_form

    class FakeFallbackAndForm2Api:
        def __init__(self, *a, **kw):
            pass

        def resolve_https_redirect(self):
            pass

        def get(self, path: str):
            # Reject custom rep on concept to exercise v=full fallback
            if path.startswith("/concept/tpl-fb"):
                if "v=custom" in path:
                    return Resp(status=400, data={"error": "unknown property"}, text="")
                return Resp(status=200, data={"uuid": "tpl-fb", "display": "Fallback Template", "datatype": {"name": "N/A"}, "set": True, "setMembers": []}, text="")
            # Form Builder form
            if path.startswith("/form/4282edbd-273c-40fc-ad8a-fcfec3cfdcc9"):
                return Resp(
                    status=200,
                    data={
                        "uuid": "4282edbd-273c-40fc-ad8a-fcfec3cfdcc9",
                        "name": "APH CHART",
                        "version": "2",
                        "published": True,
                        "resources": [{"uuid": "res-1", "name": "json", "valueReference": json.dumps({
                            "name": "APH CHART",
                            "controls": [
                                {
                                    "type": "section",
                                    "id": "1",
                                    "label": {"value": "Bleeding Assessment"},
                                    "properties": {"addMore": True},
                                    "controls": [
                                        {
                                            "type": "obsControl",
                                            "id": "2",
                                            "label": {"value": "Estimated Blood Loss"},
                                            "units": "ml",
                                            "properties": {"mandatory": True, "stepper": True},
                                            "concept": {"uuid": "c-ebl", "name": "Estimated Blood Loss", "datatype": "Numeric", "answers": []},
                                        }
                                    ],
                                }
                            ],
                        })}],
                    },
                    text="",
                )
            return Resp(status=404, data={}, text="")

        def close(self):
            pass

    with patch("backend.modules.concepts.form_designer.BahmniApiClient", FakeFallbackAndForm2Api):
        obs_loaded = load_designer_form(platform="bahmni", base_url="http://bahmni", username="u", password="p", form_uuid="tpl-fb", form_type="obs_template")
        assert obs_loaded["model"]["formName"] == "Fallback Template"

        fb_loaded = load_designer_form(platform="bahmni", base_url="http://bahmni", username="u", password="p", form_uuid="4282edbd-273c-40fc-ad8a-fcfec3cfdcc9", form_type="form_builder")
        assert fb_loaded["model"]["formName"] == "APH CHART"
        assert fb_loaded["model"]["formType"] == "form_builder"
        sec = fb_loaded["model"]["pages"][0]["sections"][0]
        assert sec["label"] == "Bleeding Assessment"
        assert sec["behaviors"]["allowAddMore"] is True
        assert sec["fields"][0]["datatype"] == "Numeric"
        assert sec["fields"][0]["behaviors"]["required"] is True
        assert sec["fields"][0]["behaviors"]["stepper"] is True


def test_bahmni_form_builder_reads_resource_value_field_and_resource_endpoint():
    from backend.modules.concepts.bahmni_concept_importer import Resp
    from backend.modules.concepts.form_designer import load_designer_form

    form2_str = json.dumps({
        "name": "Maternal Discharge Summary",
        "controls": [
            {
                "type": "obsControl",
                "id": "1",
                "label": {"value": "Discharge Status"},
                "properties": {"mandatory": True, "dropDown": True},
                "concept": {"uuid": "c-ds", "name": "Discharge Status", "datatype": "Coded", "answers": [{"uuid": "a1", "name": {"display": "Alive"}}]},
            }
        ],
    })

    class FakeResValueApi:
        def __init__(self, *a, **kw):
            pass

        def resolve_https_redirect(self):
            pass

        def get(self, path: str):
            if path.startswith("/form/mds-1?v=full"):
                return Resp(status=200, data={"uuid": "mds-1", "name": "Maternal Discharge Summary", "resources": []}, text="")
            if path.startswith("/form/mds-1/resource?v=full"):
                return Resp(status=200, data={"results": [{"uuid": "r1", "name": "json", "value": form2_str}]}, text="")
            return Resp(status=404, data={}, text="")

        def close(self):
            pass

    with patch("backend.modules.concepts.form_designer.BahmniApiClient", FakeResValueApi):
        loaded = load_designer_form(platform="bahmni", base_url="http://bahmni", username="u", password="p", form_uuid="mds-1", form_type="form_builder")
        assert loaded["model"]["formName"] == "Maternal Discharge Summary"
        f0 = loaded["model"]["pages"][0]["sections"][0]["fields"][0]
        assert f0["datatype"] == "Coded"
        assert f0["behaviors"]["dropdown"] is True
        assert f0["behaviors"]["required"] is True


def test_bahmni_form_builder_streams_resource_value_endpoint():
    from backend.modules.concepts.bahmni_concept_importer import Resp
    from backend.modules.concepts.form_designer import load_designer_form

    raw_form2 = json.dumps({
        "name": "Neonatal Referral Form",
        "controls": [
            {
                "type": "obsControl",
                "id": "1",
                "label": {"value": "Reason for referral"},
                "properties": {"mandatory": True},
                "concept": {"uuid": "c-rr", "name": "Reason for referral", "datatype": "Text"},
            }
        ],
    })

    class FakeSession:
        def get(self, url: str, **kw):
            m = MagicMock()
            if url.endswith("/form/nrf-1/resource/r-99/value"):
                m.status_code = 200
                m.text = raw_form2
            else:
                m.status_code = 404
                m.text = ""
            return m

    class FakeStreamApi:
        base = "http://bahmni/openmrs/ws/rest/v1"
        insecure = False
        s = FakeSession()

        def __init__(self, *a, **kw):
            pass

        def resolve_https_redirect(self):
            pass

        def get(self, path: str):
            if path.startswith("/form/nrf-1?v=full"):
                return Resp(
                    status=200,
                    data={"uuid": "nrf-1", "name": "Neonatal Referral Form", "resources": [{"uuid": "r-99", "name": "Neonatal Referral Form", "valueReference": "nrf-1.json"}]},
                    text="",
                )
            return Resp(status=404, data={}, text="")

        def close(self):
            pass

    with patch("backend.modules.concepts.form_designer.BahmniApiClient", FakeStreamApi):
        loaded = load_designer_form(platform="bahmni", base_url="http://bahmni", username="u", password="p", form_uuid="nrf-1", form_type="form_builder")
        assert loaded["source"] == "form2:resource_value:r-99"
        assert loaded["model"]["pages"][0]["sections"][0]["fields"][0]["label"] == "Reason for referral"


def test_bahmni_readonly_and_time_lock_apply_update_undo_and_node_runtime():
    import shutil
    import subprocess
    import tempfile
    from backend.modules.concepts.bahmni_existing_forms import (
        IMNID_READONLY_START,
        IMNID_TIME_LOCK_START,
        detect_lock_after_hours_forms,
        inspect_bahmni_form_locks,
        merge_readonly_forms_into_custom_control_js,
        merge_readonly_forms_into_fc,
        merge_time_lock_forms_into_custom_control_js,
        parse_hospital_lock_after_hours,
        update_hospital_lock_after_hours_in_custom_control_js,
    )
    from backend.modules.concepts.form_designer import _apply_bahmni_form_locks_to_texts

    base_fc = "Bahmni.ConceptSet.FormConditions.rules = {\n  'KeepTrigger': function () { return { show: ['KeepField'] }; }\n};\n"
    base_cc = (
        "var LOCK_AFTER_HOURS = {\n"
        "  'ANC Form': 1/60,\n"
        "  'Delivery summary form': 24\n"
        "};\n"
        "angular.module('customHospital', []);\n"
    )

    # Parse hospital LOCK_AFTER_HOURS safely without eval
    parsed = parse_hospital_lock_after_hours(base_cc)
    assert len(parsed) == 2
    assert parsed[0]["name"] == "ANC Form" and abs(parsed[0]["hours"] - (1 / 60)) < 1e-5
    assert parsed[1]["name"] == "Delivery summary form" and parsed[1]["hours"] == 24.0

    # Pre-lock 'Other Form' via CM-13 to prove unrelated forms survive undo
    fc_with_other, _ = merge_readonly_forms_into_fc(
        base_fc, [{"name": "Other Form", "uuid": "other-1", "source": "obs_templates", "replacement": ""}]
    )
    cc_with_other, _ = merge_readonly_forms_into_custom_control_js(
        base_cc, [{"name": "Other Form", "uuid": "other-1", "source": "obs_templates", "replacement": ""}]
    )

    # Inspect detects hospital LOCK_AFTER_HOURS on ANC Form
    info = inspect_bahmni_form_locks("ANC Form", "anc-uuid", fc_with_other, cc_with_other)
    assert info["readonly"] is False
    assert info["lockAfterHoursEnabled"] is True
    assert info["lockAfterHoursSource"] == "hospital"
    assert info["lockAfterHoursRaw"] == "1/60"

    # Enable whole-form read-only AND update hospital LOCK_AFTER_HOURS to 48h
    model_apply = {
        "platform": "bahmni",
        "formName": "ANC Form",
        "formUuid": "anc-uuid",
        "formType": "obs_templates",
        "formLock": {**info, "readonly": True, "lockAfterHoursEnabled": True, "lockAfterHours": 48},
    }
    fc_after, cc_after, fc_chg, cc_chg, notes = _apply_bahmni_form_locks_to_texts(
        model_apply, fc_with_other, cc_with_other
    )
    assert fc_chg and cc_chg and cc_after is not None
    assert "ANC Form" in fc_after and "Other Form" in fc_after
    assert "'ANC Form': 48" in cc_after and "'Delivery summary form': 24" in cc_after
    assert any("Read-Only" in n for n in notes) and any("48" in n for n in notes)

    # Now undo BOTH read-only and hospital LOCK_AFTER_HOURS for ANC Form only
    info_now = inspect_bahmni_form_locks("ANC Form", "anc-uuid", fc_after, cc_after)
    assert info_now["readonly"] is True and info_now["lockAfterHoursSource"] == "hospital"
    model_undo = {
        "platform": "bahmni",
        "formName": "ANC Form",
        "formUuid": "anc-uuid",
        "formType": "obs_templates",
        "formLock": {**info_now, "readonly": False, "lockAfterHoursEnabled": False},
    }
    fc_undone, cc_undone, fc_chg2, cc_chg2, undo_notes = _apply_bahmni_form_locks_to_texts(
        model_undo, fc_after, cc_after
    )
    assert fc_chg2 and cc_chg2 and cc_undone is not None
    assert "anc-uuid" not in fc_undone and "Other Form" in fc_undone and "KeepTrigger" in fc_undone
    assert "anc-uuid" not in cc_undone and "Other Form" in cc_undone
    assert "'ANC Form'" not in cc_undone and "'Delivery summary form': 24" in cc_undone
    assert detect_lock_after_hours_forms(cc_undone) == ["Delivery summary form"]
    assert any("Undo" in n for n in undo_notes)

    # Remove final entry from hospital LOCK_AFTER_HOURS -> empty object {}
    cc_empty_hosp, emptied = update_hospital_lock_after_hours_in_custom_control_js(
        cc_undone, "Delivery summary form", None
    )
    assert emptied is True and "var LOCK_AFTER_HOURS = {};" in cc_empty_hosp

    # Add & undo IMNID_TIME_LOCK_FORMS on a form NOT in hospital LOCK_AFTER_HOURS (starting from base_cc with no readonly block)
    model_tl = {
        "platform": "bahmni",
        "formName": "PROM chart",
        "formUuid": "prom-1",
        "formType": "obs_templates",
        "formLock": {"readonly": False, "lockAfterHoursEnabled": True, "lockAfterHours": 12},
    }
    fc_tl, cc_tl, fc_tl_chg, cc_tl_chg, _ = _apply_bahmni_form_locks_to_texts(model_tl, base_fc, base_cc)
    assert not fc_tl_chg and cc_tl_chg and cc_tl is not None
    assert IMNID_TIME_LOCK_START in cc_tl
    assert IMNID_READONLY_START not in cc_tl

    # Validate ES5 syntax & runtime edit-lock behavior with node (if installed)
    if shutil.which("node"):
        combined_cc, _ = merge_readonly_forms_into_custom_control_js(
            cc_tl, [{"name": "Locked Form", "uuid": "ro-1", "source": "obs_templates", "replacement": ""}]
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
            fh.write(combined_cc)
            js_file = fh.name
        try:
            chk = subprocess.run(["node", "--check", js_file], capture_output=True, text=True)
            assert chk.returncode == 0, chk.stderr
            harness = f"""
var fs = require('fs');
var runFn = null;
var directive = {{ controller: function($scope) {{ $scope.doesUserHaveAccessToTheForm = function() {{ return true; }}; }} }};
global.window = {{
  setTimeout: function() {{ return 0; }},
  angular: {{
    module: function() {{ return {{ run: function(arr) {{ var fn = arr[arr.length - 1]; fn({{ has: function() {{ return true; }}, get: function() {{ return [directive]; }}, invoke: function(c, ctx, locals) {{ var target = Array.isArray(c) ? c[c.length - 1] : c; target.call(ctx, locals.$scope, locals.$element, locals.$attrs); }} }}); }} }}; }},
    element: function() {{ return {{ scope: function() {{ return null; }} }}; }}
  }}
}};
global.angular = global.window.angular;
eval(fs.readFileSync({json.dumps(js_file)}, 'utf8'));
var sc = {{}};
directive.controller[3](sc, {{}}, {{}});
var oldIso = new Date(Date.now() - 15 * 3600000).toISOString();
var newIso = new Date(Date.now() - 2 * 3600000).toISOString();
var oldTz = new Date(Date.now() - 15 * 3600000).toISOString().replace('Z', '+0000');
console.log(JSON.stringify({{
  expiredEdit: sc.doesUserHaveAccessToTheForm({{ formName: 'PROM chart', encounterDatetime: oldIso }}, 'edit'),
  expiredTzEdit: sc.doesUserHaveAccessToTheForm({{ formName: 'PROM chart', obsDatetime: oldTz }}, 'edit'),
  expiredView: sc.doesUserHaveAccessToTheForm({{ formName: 'PROM chart', encounterDatetime: oldIso }}, 'view'),
  freshEdit: sc.doesUserHaveAccessToTheForm({{ formName: 'PROM chart', encounterDatetime: newIso }}, 'edit'),
  noTsEdit: sc.doesUserHaveAccessToTheForm({{ formName: 'PROM chart' }}, 'edit'),
  roEdit: sc.doesUserHaveAccessToTheForm({{ formName: 'Locked Form', encounterDatetime: newIso }}, 'edit'),
  otherEdit: sc.doesUserHaveAccessToTheForm({{ formName: 'Unrelated Form', encounterDatetime: oldIso }}, 'edit')
}}));
"""
            run = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
            assert run.returncode == 0, run.stderr
            res = json.loads(run.stdout.strip())
            assert res == {
                "expiredEdit": False,
                "expiredTzEdit": False,
                "expiredView": True,
                "freshEdit": True,
                "noTsEdit": True,
                "roEdit": False,
                "otherEdit": True,
            }
        finally:
            os.unlink(js_file)

    # Undo IMNID_TIME_LOCK_FORMS cleanly strips block while keeping hospital JS
    info_tl = inspect_bahmni_form_locks("PROM chart", "prom-1", fc_tl, cc_tl)
    assert info_tl["lockAfterHoursSource"] == "imnid" and info_tl["lockAfterHours"] == 12.0
    model_tl_undo = {
        "platform": "bahmni",
        "formName": "PROM chart",
        "formUuid": "prom-1",
        "formType": "obs_templates",
        "formLock": {**info_tl, "lockAfterHoursEnabled": False},
    }
    _, cc_tl_undone, _, cc_tl_undo_chg, _ = _apply_bahmni_form_locks_to_texts(model_tl_undo, fc_tl, cc_tl)
    assert cc_tl_undo_chg and cc_tl_undone is not None
    assert IMNID_TIME_LOCK_START not in cc_tl_undone
    assert "customHospital" in cc_tl_undone


def test_o3_readonly_and_time_lock_round_trip_and_undo():
    schema = _sample_o3_schema()
    # Mark one field as individually read-only and one with a custom disable expression
    schema["pages"][0]["sections"][0]["questions"][0]["readonly"] = "true"
    schema["pages"][0]["sections"][0]["questions"][1]["disabled"] = {
        "disableWhenExpression": "modeOfDelivery === 'a-svd'"
    }
    model = o3_schema_to_designer_model(schema)
    assert model["formLock"]["readonly"] is False
    assert model["formLock"]["lockAfterHoursEnabled"] is False

    # Enable both whole-form read-only AND 24-hour edit lock
    model["formLock"]["readonly"] = True
    model["formLock"]["lockAfterHoursEnabled"] = True
    model["formLock"]["lockAfterHours"] = 24
    locked_schema = compile_designer_to_o3_schema(model)
    assert locked_schema["readonly"] == "true"
    qs = locked_schema["pages"][0]["sections"][0]["questions"]
    assert all(q.get("readonly") == "true" for q in qs)
    assert "modeOfDelivery === 'a-svd'" in qs[1]["disabled"]["disableWhenExpression"]
    assert "86400000" in qs[1]["disabled"]["disableWhenExpression"]
    assert locked_schema["imnidFormLock"]["previouslyReadonlyIds"] == [qs[0]["id"]]

    # Round-trip back into Form Designer: detects both locks & keeps individual field editor clean
    reloaded = o3_schema_to_designer_model(locked_schema)
    assert reloaded["formLock"]["readonlyInitial"] is True and reloaded["formLock"]["readonly"] is True
    assert reloaded["formLock"]["lockAfterHoursInitial"] is True and reloaded["formLock"]["lockAfterHours"] == 24
    rqs = reloaded["pages"][0]["sections"][0]["fields"]
    assert rqs[0]["behaviors"]["readonly"] is True
    assert rqs[1]["behaviors"]["readonly"] is False
    assert rqs[1]["rules"]["disableWhenExpression"] == "modeOfDelivery === 'a-svd'"

    # Undo both locks: originally read-only field stays read-only, other unlocks, custom disable expr preserved!
    reloaded["formLock"]["readonly"] = False
    reloaded["formLock"]["lockAfterHoursEnabled"] = False
    unlocked_schema = compile_designer_to_o3_schema(reloaded)
    assert "readonly" not in unlocked_schema
    assert "imnidFormLock" not in unlocked_schema
    uqs = unlocked_schema["pages"][0]["sections"][0]["questions"]
    assert uqs[0].get("readonly") == "true"
    assert "readonly" not in uqs[1]
    assert uqs[1]["disabled"]["disableWhenExpression"] == "modeOfDelivery === 'a-svd'"
    assert "disabled" not in uqs[0]


def test_bahmni_undo_readonly_and_timelock_cross_uuid_same_name():
    from backend.modules.concepts.bahmni_existing_forms import (
        inspect_bahmni_form_locks,
        merge_readonly_forms_into_custom_control_js,
        merge_readonly_forms_into_fc,
        merge_time_lock_forms_into_custom_control_js,
    )
    from backend.modules.concepts.form_designer import _apply_bahmni_form_locks_to_texts

    base_fc = "Bahmni.ConceptSet.FormConditions.rules = {};\n"
    # Existing CM-13 lock holds Form Builder UUID while user loads Obs Template with same name
    cm13_entries = [
        {"name": "APH Follow up Form", "uuid": "3107ae71-9ae6-4d75-b9f3-ba96f8edbee5", "source": "form_builder", "replacement": "APH CHART"},
        {"name": "Kick Chart", "uuid": "be758eac-d077-4704-9ae2-d5347497d7d8", "source": "form_builder", "replacement": "kick chart form"},
    ]
    fc_locked, _ = merge_readonly_forms_into_fc(base_fc, cm13_entries)
    cc_locked, _ = merge_readonly_forms_into_custom_control_js("", cm13_entries)

    # Re-applying readonly under Obs Template UUID should NOT duplicate APH Follow up Form
    info = inspect_bahmni_form_locks("APH Follow up Form", "6d3baf72-3598-47a6-a7a0-afe6c4c2b86b", fc_locked, cc_locked)
    assert info["readonly"] is True
    fc_dup_check, cc_dup_check, fc_c, cc_c, _ = _apply_bahmni_form_locks_to_texts(
        {
            "platform": "bahmni",
            "formName": "APH Follow up Form",
            "formUuid": "6d3baf72-3598-47a6-a7a0-afe6c4c2b86b",
            "formType": "obs_templates",
            "formLock": {**info, "readonly": True},
        },
        fc_locked,
        cc_locked,
    )
    assert not fc_c and not cc_c
    assert fc_dup_check.count("APH Follow up Form") == 1

    # Also test undoing when BOTH UUIDs are already present (plus a time-lock under the Form Builder UUID)
    dup_entry = [{"name": "APH Follow up Form", "uuid": "6d3baf72-3598-47a6-a7a0-afe6c4c2b86b", "source": "obs_templates", "replacement": ""}]
    fc_both, _ = merge_readonly_forms_into_fc(fc_locked, dup_entry)
    cc_both, _ = merge_readonly_forms_into_custom_control_js(cc_locked, dup_entry)
    cc_both, _ = merge_time_lock_forms_into_custom_control_js(
        cc_both, [{"name": "APH Follow up Form", "uuid": "3107ae71-9ae6-4d75-b9f3-ba96f8edbee5", "source": "form_builder", "hours": 1}]
    )
    fc_undone, cc_undone, fc_chg, cc_chg, notes = _apply_bahmni_form_locks_to_texts(
        {
            "platform": "bahmni",
            "formName": "APH Follow up Form",
            "formUuid": "6d3baf72-3598-47a6-a7a0-afe6c4c2b86b",
            "formType": "obs_templates",
            "formLock": {**info, "readonly": False, "lockAfterHoursEnabled": False, "lockAfterHoursInitial": True},
        },
        fc_both,
        cc_both,
    )
    assert fc_chg and cc_chg and cc_undone is not None
    assert "APH Follow up Form" not in fc_undone
    assert "APH Follow up Form" not in cc_undone
    assert "3107ae71" not in fc_undone and "6d3baf72" not in fc_undone
    assert "3107ae71" not in cc_undone and "6d3baf72" not in cc_undone
    assert "Kick Chart" in fc_undone and "Kick Chart" in cc_undone
    assert any("Read-Only" in n for n in notes)





