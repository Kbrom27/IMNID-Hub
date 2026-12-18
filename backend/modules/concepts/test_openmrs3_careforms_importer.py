# -*- coding: utf-8 -*-
"""Comprehensive tests for CM-19 OpenMRS 3 Careforms Bundle Importer."""
from __future__ import annotations

import csv
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app import app
from backend.core.database import init_db
from backend.core.security import create_access_token
from backend.modules.concepts.openmrs3_careforms_importer import (
    ServerSnapshot,
    plan_careforms_import,
    preview_careforms_bundle,
    rewrite_form_schema,
    run_o3_careforms_import,
    scan_careforms_bundle,
)


def _write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _make_synthetic_bundle(root: Path):
    # Maternal form with:
    # - exact match concept (uuid differs on server -> REUSE & remap)
    # - coded concept with DIFFERENT answer count (server has Yes/No, bundle has Yes/No/Unknown -> CREATE_RENAMED)
    # - datatype clash concept (server Text, bundle Numeric -> CREATE_RENAMED)
    # - N/A answer concept clashing with non-answer concept -> CREATE_RENAMED with '.'
    # - brand new concept whose UUID collides with another server concept -> CREATE with new deterministic UUID
    # - placeholder ConvSet -> SKIP_PLACEHOLDER
    # - external CIEL concept 1065AAAA... present in snapshot -> EXTERNAL_OK
    # - missing external concept 9999AAAA... absent from snapshot -> missing_external_concepts.csv
    maternal_concepts = [
        {
            "uuid": "11111111-1111-4111-8111-000000000001",
            "fully_specified_name": "Patient Pulse",
            "short_name": "Pulse",
            "description": "",
            "concept_class": "Finding",
            "datatype": "Numeric",
            "synonyms": [],
            "answers": [],
        },
        {
            "uuid": "11111111-1111-4111-8111-000000000002",
            "fully_specified_name": "Bleeding Present",
            "short_name": "Bleeding",
            "description": "",
            "concept_class": "Question",
            "datatype": "Coded",
            "synonyms": [],
            "answers": ["Yes", "No", "Unknown"],
        },
        {
            "uuid": "11111111-1111-4111-8111-000000000003",
            "fully_specified_name": "Gestational Age",
            "short_name": "GA",
            "description": "",
            "concept_class": "Finding",
            "datatype": "Numeric",
            "units": "weeks",
            "allowDecimal": True,
            "synonyms": [],
            "answers": [],
        },
        {
            "uuid": "11111111-1111-4111-8111-000000000004",
            "fully_specified_name": "Induced",
            "short_name": "",
            "description": "",
            "concept_class": "Misc",
            "datatype": "N/A",
            "synonyms": [],
            "answers": [],
        },
        {
            "uuid": "11111111-1111-4111-8111-000000000005",
            "fully_specified_name": "Labour Method",
            "short_name": "",
            "description": "",
            "concept_class": "Question",
            "datatype": "Coded",
            "synonyms": [],
            "answers": ["Induced"],
        },
        {
            "uuid": "11111111-1111-4111-8111-000000000006",
            "fully_specified_name": "Unique New Finding",
            "short_name": "",
            "description": "",
            "concept_class": "Finding",
            "datatype": "Text",
            "synonyms": [],
            "answers": [],
        },
    ]
    maternal_sets = [
        {
            "uuid": "d445c333-7b9f-4cef-a783-232e146823bd",
            "fully_specified_name": "Concept d445c333-7b9f-4cef-a783-232e146823bd",
            "short_name": "",
            "description": "Placeholder — concept could not be fetched from source server",
            "concept_class": "ConvSet",
            "members": [],
        },
        {
            "uuid": "22222222-2222-4222-8222-000000000001",
            "fully_specified_name": "Delivery Details",
            "short_name": "",
            "description": "",
            "concept_class": "ConvSet",
            "members": ["Patient Pulse"],
        },
    ]
    maternal_form = {
        "name": "APH CHART",
        "uuid": "aaaaaaaa-aaaa-4aaa-8aaa-000000000001",
        "encounterType": "559b717e-9c5c-46c7-92ac-129a6da96afa",
        "processor": "EncounterFormProcessor",
        "version": "1.0",
        "pages": [
            {
                "label": "Main",
                "sections": [
                    {
                        "label": "Vitals",
                        "questions": [
                            {
                                "id": "pulse",
                                "label": "Pulse Rate",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "number",
                                    "concept": "11111111-1111-4111-8111-000000000001",
                                },
                            },
                            {
                                "id": "bleeding",
                                "label": "Bleeding Present",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "select",
                                    "concept": "11111111-1111-4111-8111-000000000002",
                                    "answers": [
                                        {"concept": "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "label": "Yes"},
                                        {"concept": "1066AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "label": "No"},
                                    ],
                                },
                            },
                            {
                                "id": "ga",
                                "label": "Gestational Age",
                                "type": "obs",
                                "hide": {
                                    "hideWhenExpression": "bleeding !== '11111111-1111-4111-8111-000000000004' && pulse !== '11111111-1111-4111-8111-000000000006'"
                                },
                                "questionOptions": {
                                    "rendering": "number",
                                    "concept": "11111111-1111-4111-8111-000000000003",
                                },
                            },
                            {
                                "id": "extMissing",
                                "label": "External Missing",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "text",
                                    "concept": "99999999-9999-4999-8999-000000000099",
                                },
                            },
                        ],
                    }
                ],
            }
        ],
        "referencedForms": [],
    }
    neonatal_form = {
        "name": "NICU Admission Careform",
        "uuid": "bbbbbbbb-bbbb-4bbb-8bbb-000000000001",
        "encounterType": "001c6162-8d54-49b9-85cc-68bb5c3d5ca5",
        "processor": "EncounterFormProcessor",
        "version": "1.0",
        "pages": [
            {
                "label": "NICU",
                "sections": [
                    {
                        "label": "Basics",
                        "questions": [
                            {
                                "id": "n_pulse",
                                "label": "Heart Rate",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "number",
                                    "concept": "11111111-1111-4111-8111-000000000001",
                                },
                            }
                        ],
                    }
                ],
            }
        ],
        "referencedForms": [],
    }

    _write_json(root / "Concepts" / "Maternal Inpatient Data" / "APH CHART" / "concepts_import.json", maternal_concepts)
    _write_json(root / "Concepts" / "Maternal Inpatient Data" / "APH CHART" / "concept_sets_import.json", maternal_sets)
    _write_json(root / "Concepts" / "Neonatal Care Form" / "NICU Admission Careform" / "concepts_import.json", [])
    _write_json(root / "Concepts" / "Neonatal Care Form" / "NICU Admission Careform" / "concept_sets_import.json", [])
    _write_json(root / "Form Schemas" / "Maternal Inpatient Data" / "APH CHART.json", maternal_form)
    _write_json(root / "Form Schemas" / "Neonatal Care Form" / "NICU Admission Careform.json", neonatal_form)


def _make_snapshot_json():
    return [
        # Same name & datatype as Patient Pulse, DIFFERENT UUID -> must REUSE & remap form!
        {
            "uuid": "eeeeeeee-eeee-4eee-8eee-000000000001",
            "fullySpecifiedName": "Patient Pulse",
            "datatype": "Numeric",
            "conceptClass": "Finding",
            "names": [{"name": "Patient Pulse", "type": "FULLY_SPECIFIED"}],
            "answers": [],
            "set": False,
        },
        # Same name, fewer answers (2 vs 3) -> must CREATE_RENAMED ('Bleeding Present?')
        {
            "uuid": "eeeeeeee-eeee-4eee-8eee-000000000002",
            "fullySpecifiedName": "Bleeding Present",
            "datatype": "Coded",
            "conceptClass": "Question",
            "names": [{"name": "Bleeding Present", "type": "FULLY_SPECIFIED"}],
            "answers": [
                {"uuid": "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "display": "Yes"},
                {"uuid": "1066AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "display": "No"},
            ],
            "set": False,
        },
        # Same name, different datatype (Text vs Numeric) -> must CREATE_RENAMED ('Gestational Age?')
        {
            "uuid": "eeeeeeee-eeee-4eee-8eee-000000000003",
            "fullySpecifiedName": "Gestational Age",
            "datatype": "Text",
            "conceptClass": "Finding",
            "names": [{"name": "Gestational Age", "type": "FULLY_SPECIFIED"}],
            "answers": [],
            "set": False,
        },
        # Same name as N/A answer 'Induced', but server concept is Text -> must CREATE_RENAMED ('Induced.')
        {
            "uuid": "eeeeeeee-eeee-4eee-8eee-000000000004",
            "fullySpecifiedName": "Induced",
            "datatype": "Text",
            "conceptClass": "Finding",
            "names": [{"name": "Induced", "type": "FULLY_SPECIFIED"}],
            "answers": [],
            "set": False,
        },
        # UUID collision with Unique New Finding (different name!)
        {
            "uuid": "11111111-1111-4111-8111-000000000006",
            "fullySpecifiedName": "Some Other Hospital Concept",
            "datatype": "Text",
            "conceptClass": "Finding",
            "names": [{"name": "Some Other Hospital Concept", "type": "FULLY_SPECIFIED"}],
            "answers": [],
            "set": False,
        },
        # Same name as ConvSet 'Delivery Details', but server concept is NOT a set -> CREATE_RENAMED ('Delivery Details set')
        {
            "uuid": "eeeeeeee-eeee-4eee-8eee-000000000007",
            "fullySpecifiedName": "Delivery Details",
            "datatype": "N/A",
            "conceptClass": "Finding",
            "names": [{"name": "Delivery Details", "type": "FULLY_SPECIFIED"}],
            "answers": [],
            "set": False,
        },
        # CIEL standard answers already on server
        {
            "uuid": "1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "fullySpecifiedName": "Yes",
            "datatype": "N/A",
            "conceptClass": "Misc",
            "names": [{"name": "Yes", "type": "FULLY_SPECIFIED"}],
            "answers": [],
            "set": False,
        },
        {
            "uuid": "1066AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "fullySpecifiedName": "No",
            "datatype": "N/A",
            "conceptClass": "Misc",
            "names": [{"name": "No", "type": "FULLY_SPECIFIED"}],
            "answers": [],
            "set": False,
        },
    ]


class _FakeO3Client:
    """In-memory mock of OpenMRSClient verifying zero mutations to existing concepts."""

    def __init__(self, existing_forms=None, clob_schemas=None, encounter_types=None):
        self.created_concepts = []
        self.updated_answers = {}
        self.updated_members = {}
        self.created_forms = []
        self.updated_forms = []
        self.created_resources = []
        self.existing_forms = list(existing_forms or [])
        self.clob_schemas = dict(clob_schemas or {})
        self.encounter_types = list(
            encounter_types
            or [
                {"uuid": "enc-deliv-1", "display": "Delivery Encounter", "retired": False},
                {"uuid": "enc-nicu-1", "display": "NICU Encounter", "retired": False},
            ]
        )
        self.session = self

    def _url(self, p):
        return f"http://fake.o3{p}"

    def authenticate(self):
        return True

    def get_concept_classes(self):
        return {"finding": {"name": "Finding"}, "question": {"name": "Question"}, "misc": {"name": "Misc"}, "convset": {"name": "ConvSet"}}

    def create_concept_class(self, name):
        return {"name": name}

    def create_concept(self, entry, resolved_class):
        # Fail if numeric attributes are passed directly on POST (simulates OpenMRS 3.7 bug!)
        if entry.get("units") or entry.get("allowDecimal"):
            raise RuntimeError("HTTP 400: units on class org.openmrs.Concept")
        self.created_concepts.append((dict(entry), resolved_class))
        return {"uuid": entry.get("uuid") or f"srv-new-{len(self.created_concepts)}"}

    def set_answers(self, cuid, ans_uuids):
        self.updated_answers[cuid] = list(ans_uuids)
        return {"uuid": cuid}

    def set_members(self, cuid, mem_uuids):
        self.updated_members[cuid] = list(mem_uuids)
        return {"uuid": cuid}

    def get(self, url, params=None, timeout=30):
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status = MagicMock()
        if "/ws/rest/v1/encountertype" in url:
            resp.json.return_value = {"results": self.encounter_types, "links": []}
        elif "/ws/rest/v1/conceptdatatype" in url:
            resp.json.return_value = {"results": [], "links": []}
        elif "/ws/rest/v1/form/" in url and url.endswith("/resource"):
            resp.json.return_value = {"results": [], "links": []}
        elif "/ws/rest/v1/form" in url:
            resp.json.return_value = {"results": self.existing_forms, "links": []}
        elif "/ws/rest/v1/clobdata/" in url:
            cid = url.rsplit("/", 1)[-1]
            if cid in self.clob_schemas:
                resp.text = json.dumps(self.clob_schemas[cid])
            else:
                resp.status_code = 404
                resp.text = ""
        else:
            resp.json.return_value = {"results": [], "links": []}
        return resp

    def post(self, url, json=None, data=None, files=None, timeout=30, headers=None):
        import json as _json

        resp = MagicMock()
        resp.status_code = 201
        resp.raise_for_status = MagicMock()
        payload = json if json is not None else (_json.loads(data) if data else {})
        if "/ws/rest/v1/concept/" in url:
            # Step 2 numeric attribute update
            resp.json.return_value = {"uuid": url.rsplit("/", 1)[-1]}
        elif "/ws/rest/v1/clobdata" in url:
            cid = f"clob-{len(self.created_resources) + 1}"
            resp.json.return_value = {"uuid": cid}
        elif url.endswith("/resource"):
            fuid = url.split("/form/")[1].split("/")[0]
            self.created_resources.append((fuid, payload))
            resp.json.return_value = {"uuid": f"res-{len(self.created_resources)}"}
        elif "/ws/rest/v1/form/" in url:
            fuid = url.rsplit("/", 1)[-1]
            self.updated_forms.append((fuid, payload))
            resp.json.return_value = {"uuid": fuid, **payload}
        elif url.endswith("/ws/rest/v1/form"):
            self.created_forms.append(payload)
            resp.json.return_value = {"uuid": payload.get("uuid") or f"fm-{len(self.created_forms)}", **payload}
        else:
            resp.json.return_value = {}
        return resp

    def delete(self, url, timeout=30):
        resp = MagicMock()
        resp.status_code = 204
        resp.raise_for_status = MagicMock()
        return resp


class TestOpenmrs3CareformsImporter(unittest.TestCase):
    def test_planner_handles_reuse_renames_collisions_placeholders_and_expression_rewrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bundle_dir = tpath / "IMNID Careforms"
            _make_synthetic_bundle(bundle_dir)
            snap_file = tpath / "openmrs_all_concepts.json"
            _write_json(snap_file, _make_snapshot_json())

            snap = ServerSnapshot.from_file(snap_file)
            bundle = scan_careforms_bundle(bundle_dir)
            plan = plan_careforms_import(bundle, snap)

            by_orig = {(pi.item_type, pi.original_name): pi for pi in plan.items}

            # 1. Exact match -> REUSE & remap to server UUID
            pulse = by_orig[("concept", "Patient Pulse")]
            self.assertEqual(pulse.action, "REUSE")
            self.assertEqual(pulse.final_uuid, "eeeeeeee-eeee-4eee-8eee-000000000001")

            # 2. Different answer count (2 vs 3) -> CREATE_RENAMED with '?'
            bleed = by_orig[("concept", "Bleeding Present")]
            self.assertEqual(bleed.action, "CREATE_RENAMED")
            self.assertEqual(bleed.final_name, "Bleeding Present?")

            # 3. Different datatype (Text vs Numeric) -> CREATE_RENAMED with '?'
            ga = by_orig[("concept", "Gestational Age")]
            self.assertEqual(ga.action, "CREATE_RENAMED")
            self.assertEqual(ga.final_name, "Gestational Age?")

            # 4. N/A answer clash with Text concept -> CREATE_RENAMED with '.'
            ind = by_orig[("concept", "Induced")]
            self.assertEqual(ind.action, "CREATE_RENAMED")
            self.assertEqual(ind.final_name, "Induced.")

            # 5. UUID collision with different name -> CREATE with new deterministic UUID
            uniq = by_orig[("concept", "Unique New Finding")]
            self.assertEqual(uniq.action, "CREATE")
            self.assertNotEqual(uniq.final_uuid, "11111111-1111-4111-8111-000000000006")

            # 6. ConvSet clash with non-set -> CREATE_RENAMED with ' set'
            dd = by_orig[("set", "Delivery Details")]
            self.assertEqual(dd.action, "CREATE_RENAMED")
            self.assertEqual(dd.final_name, "Delivery Details set")

            # 7. Placeholder skipped
            ph = by_orig[("set", "Concept d445c333-7b9f-4cef-a783-232e146823bd")]
            self.assertEqual(ph.action, "SKIP_PLACEHOLDER")

            # 8. External CIEL answers OK; truly missing UUID flagged
            self.assertEqual(plan.external_ok_count, 2)
            missing_ids = [m["uuid"] for m in plan.missing_external_uuids]
            self.assertEqual(missing_ids, ["99999999-9999-4999-8999-000000000099"])

            # 9. Schema rewrite updates questionOptions.concept, expressions, AND encounterType while preserving labels!
            aph_form = next(f for f in bundle.forms if f.name == "APH CHART")
            rw, changes = rewrite_form_schema(aph_form.schema, plan, encounter_type_uuid="enc-deliv-1")
            self.assertEqual(rw["encounterType"], "enc-deliv-1")
            qs = rw["pages"][0]["sections"][0]["questions"]
            self.assertEqual(qs[0]["label"], "Pulse Rate")
            self.assertEqual(qs[0]["questionOptions"]["concept"], "eeeeeeee-eeee-4eee-8eee-000000000001")
            self.assertEqual(qs[1]["label"], "Bleeding Present")
            self.assertEqual(qs[1]["questionOptions"]["concept"], bleed.final_uuid)
            # Expression UUIDs rewritten!
            expr = qs[2]["hide"]["hideWhenExpression"]
            self.assertNotIn("11111111-1111-4111-8111-000000000006", expr)
            self.assertIn(uniq.final_uuid, expr)
            self.assertTrue(any(c["kind"] == "expression_uuid" for c in changes))

    def test_apply_side_by_side_publish_checklist_only_and_never_mutates_existing_concepts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bundle_dir = tpath / "IMNID Careforms"
            out_dir = tpath / "out"
            _make_synthetic_bundle(bundle_dir)
            snap_file = tpath / "snap.json"
            _write_json(snap_file, _make_snapshot_json())

            # Existing active APH CHART with different schema -> must stay untouched under side_by_side!
            existing_aph = {
                "uuid": "aaaaaaaa-aaaa-4aaa-8aaa-000000000001",
                "name": "APH CHART",
                "retired": False,
                "resources": [{"name": "JSON schema", "dataType": "AmpathJsonSchema", "valueReference": "clob-orig-aph"}],
            }
            fake_client = _FakeO3Client(
                existing_forms=[existing_aph],
                clob_schemas={"clob-orig-aph": {"name": "APH CHART", "pages": [{"label": "Hospital Original", "sections": []}]}},
            )

            # Check ONLY Neonatal form in Publish Checklist -> Maternal side-by-side copy MUST remain draft!
            res = run_o3_careforms_import(
                bundle_dir=bundle_dir,
                snapshot_path=snap_file,
                out_dir=out_dir,
                client=fake_client,
                apply=True,
                existing_form_policy="side_by_side",
                publish_forms=["Form Schemas/Neonatal Care Form/NICU Admission Careform.json"],
            )
            self.assertEqual(res.failed, 0)
            self.assertEqual(res.reused, 1)
            self.assertEqual(res.renamed, 4)
            self.assertEqual(res.forms_created, 2)
            self.assertEqual(res.forms_updated, 0)
            self.assertEqual(res.forms_published, 1)
            self.assertEqual(res.forms_draft, 1)

            # Hospital's original APH CHART was NOT updated; a new "(IMNID)" draft copy was created instead
            self.assertEqual(len(fake_client.updated_forms), 0)
            created_by_name = {f["name"]: f for f in fake_client.created_forms}
            self.assertIn("APH CHART (IMNID)", created_by_name)
            self.assertFalse(created_by_name["APH CHART (IMNID)"]["published"])
            self.assertEqual(created_by_name["APH CHART (IMNID)"]["encounterType"], "enc-deliv-1")
            self.assertIn("NICU Admission Careform", created_by_name)
            self.assertTrue(created_by_name["NICU Admission Careform"]["published"])
            self.assertEqual(created_by_name["NICU Admission Careform"]["encounterType"], "enc-nicu-1")

            # Existing REUSED concept UUID was NEVER mutated in updated_answers or updated_members
            self.assertNotIn("eeeeeeee-eeee-4eee-8eee-000000000001", fake_client.updated_answers)
            self.assertNotIn("eeeeeeee-eeee-4eee-8eee-000000000001", fake_client.updated_members)

            # Verify all audit CSVs & rewritten_forms were produced
            for fn in (
                "import_plan.csv",
                "uuid_map.csv",
                "concept_rename_report.csv",
                "missing_external_concepts.csv",
                "form_import_report.csv",
                "rewrite_report.csv",
                "summary.txt",
            ):
                self.assertTrue((out_dir / fn).is_file(), f"Missing {fn}")

            # Re-running side_by_side MUST reuse/skip the existing '(IMNID)' copy instead of creating '(IMNID 2)'
            aph_copy_payload = created_by_name["APH CHART (IMNID)"]
            aph_copy_schema = json.loads(
                (Path(res.rewritten_forms_dir) / "Form Schemas/Maternal Inpatient Data/APH CHART.json").read_text(encoding="utf-8")
            )
            rerun_client = _FakeO3Client(
                existing_forms=[
                    existing_aph,
                    {
                        "uuid": aph_copy_payload["uuid"],
                        "name": "APH CHART (IMNID)",
                        "retired": False,
                        "resources": [{"name": "JSON schema", "dataType": "AmpathJsonSchema", "valueReference": "clob-copy-aph"}],
                    },
                ],
                clob_schemas={
                    "clob-orig-aph": {"name": "APH CHART", "pages": [{"label": "Hospital Original", "sections": []}]},
                    "clob-copy-aph": aph_copy_schema,
                },
            )
            res_rerun = run_o3_careforms_import(
                bundle_dir=bundle_dir,
                snapshot_path=snap_file,
                out_dir=tpath / "out_rerun",
                client=rerun_client,
                apply=True,
                existing_form_policy="side_by_side",
                publish_forms=[],
            )
            self.assertEqual(res_rerun.failed, 0)
            self.assertEqual(res_rerun.forms_skipped, 1)
            self.assertEqual(res_rerun.forms_created, 1)  # only NICU; NO 'APH CHART (IMNID 2)'
            rerun_names = [f["name"] for f in rerun_client.created_forms]
            self.assertNotIn("APH CHART (IMNID 2)", rerun_names)

    def test_skip_identical_and_update_draft_and_skip_policies(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bundle_dir = tpath / "IMNID Careforms"
            _make_synthetic_bundle(bundle_dir)
            snap_file = tpath / "snap.json"
            _write_json(snap_file, _make_snapshot_json())

            # First run offline to produce exact rewritten NICU schema
            res_dry = run_o3_careforms_import(
                bundle_dir=bundle_dir,
                snapshot_path=snap_file,
                out_dir=tpath / "dry",
                client=_FakeO3Client(),
                apply=False,
            )
            rw_nicu = json.loads((Path(res_dry.rewritten_forms_dir) / "Form Schemas/Neonatal Care Form/NICU Admission Careform.json").read_text(encoding="utf-8"))

            existing_forms = [
                {
                    "uuid": "bbbbbbbb-bbbb-4bbb-8bbb-000000000001",
                    "name": "NICU Admission Careform",
                    "retired": False,
                    "resources": [{"name": "JSON schema", "dataType": "AmpathJsonSchema", "valueReference": "clob-nicu"}],
                },
                {
                    "uuid": "aaaaaaaa-aaaa-4aaa-8aaa-000000000001",
                    "name": "APH CHART",
                    "retired": False,
                    "resources": [{"name": "JSON schema", "dataType": "AmpathJsonSchema", "valueReference": "clob-aph"}],
                },
            ]
            clobs = {
                "clob-nicu": rw_nicu,
                "clob-aph": {"name": "APH CHART", "pages": [{"label": "Different", "sections": []}]},
            }

            # Policy = skip -> identical NICU skipped, differing APH skipped
            c_skip = _FakeO3Client(existing_forms=existing_forms, clob_schemas=clobs)
            r_skip = run_o3_careforms_import(
                bundle_dir=bundle_dir,
                snapshot_path=snap_file,
                out_dir=tpath / "skip",
                client=c_skip,
                apply=True,
                existing_form_policy="skip",
            )
            self.assertEqual(r_skip.forms_skipped, 2)
            self.assertEqual(r_skip.forms_created, 0)
            self.assertEqual(r_skip.forms_updated, 0)

            # Policy = update_draft with empty publish checklist -> NICU skipped (identical), APH updated as draft
            c_upd = _FakeO3Client(existing_forms=existing_forms, clob_schemas=clobs)
            r_upd = run_o3_careforms_import(
                bundle_dir=bundle_dir,
                snapshot_path=snap_file,
                out_dir=tpath / "upd",
                client=c_upd,
                apply=True,
                existing_form_policy="update_draft",
                publish_forms=[],
            )
            self.assertEqual(r_upd.forms_skipped, 1)
            self.assertEqual(r_upd.forms_updated, 1)
            self.assertEqual(r_upd.forms_published, 0)
            self.assertEqual(r_upd.forms_draft, 1)
            self.assertFalse(c_upd.updated_forms[0][1]["published"])

    def test_api_scan_and_dry_run_real_careforms_if_present(self):
        init_db()
        headers = {"Authorization": f"Bearer {create_access_token({'sub': 'admin', 'role': 'admin'})}"}
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bundle_dir = tpath / "IMNID Careforms"
            _make_synthetic_bundle(bundle_dir)
            snap_file = tpath / "snap.json"
            _write_json(snap_file, _make_snapshot_json())

            with TestClient(app) as client:
                r_scan = client.post(
                    "/api/concepts/careforms-scan",
                    headers=headers,
                    json={"bundle_path": str(bundle_dir)},
                )
                self.assertEqual(r_scan.status_code, 200, r_scan.text)
                sc = r_scan.json()
                self.assertEqual(sc["forms_count"], 2)
                self.assertEqual(sc["placeholders_count"], 1)

                r_imp = client.post(
                    "/api/concepts/careforms-import",
                    headers=headers,
                    json={
                        "bundle_path": str(bundle_dir),
                        "snapshot_path": str(snap_file),
                        "apply": False,
                        "existing_form_policy": "side_by_side",
                        "publish_forms": [],
                        "output_dir": str(tpath / "api_out"),
                    },
                )
                self.assertEqual(r_imp.status_code, 200, r_imp.text)
                jid = r_imp.json()["job_id"]
                import time

                deadline = time.time() + 5.0
                final = None
                while time.time() < deadline:
                    j = client.get(f"/api/jobs/{jid}", headers=headers).json()
                    if j["status"] in ("completed", "failed"):
                        final = j
                        break
                    time.sleep(0.05)
                self.assertIsNotNone(final)
                self.assertEqual(final["status"], "completed", final.get("message"))
                self.assertTrue(Path(final["result_file"]).is_file())

        # Read-only verification against real IMNID Careforms bundle if present on disk
        real_bundle = Path("/home/kbrom/Work/IMNID/Openmrs 03/IMNID Careforms")
        if real_bundle.is_dir():
            pv = preview_careforms_bundle(real_bundle)
            self.assertEqual(pv["forms_count"], 30)
            self.assertGreater(pv["concepts_count"], 1200)
            self.assertGreater(pv["placeholders_count"], 0)
            with tempfile.TemporaryDirectory() as tmp:
                snap = Path(tmp) / "empty_snap.json"
                _write_json(snap, [])
                dry = run_o3_careforms_import(
                    bundle_dir=real_bundle,
                    snapshot_path=snap,
                    out_dir=Path(tmp) / "real_out",
                    client=None,
                    apply=False,
                    publish_forms=[],
                )
                self.assertEqual(dry.forms_created, 30)
                self.assertEqual(dry.forms_published, 0)
                self.assertEqual(dry.forms_draft, 30)


if __name__ == "__main__":
    unittest.main()
