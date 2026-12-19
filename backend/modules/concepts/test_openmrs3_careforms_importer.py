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

    def test_connection(self):
        return {"authenticated": True}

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

    def test_auto_synthesizes_placeholder_and_missing_obsgroup_convsets_and_keeps_same_label_distinct(self):
        """Repeating obsGroup placeholder or missing ConvSet UUIDs must auto-create real ConvSets
        with resolved child members instead of being skipped, and same-label groups with different
        members must remain separate."""
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            root = tpath / "bundle"
            concepts = [
                {
                    "uuid": "aaaaaaaa-0000-4000-8000-000000000001",
                    "fully_specified_name": "Metric Alpha",
                    "short_name": "",
                    "description": "",
                    "concept_class": "Finding",
                    "datatype": "Numeric",
                    "synonyms": [],
                    "answers": [],
                },
                {
                    "uuid": "aaaaaaaa-0000-4000-8000-000000000002",
                    "fully_specified_name": "Metric Beta",
                    "short_name": "",
                    "description": "",
                    "concept_class": "Finding",
                    "datatype": "Text",
                    "synonyms": [],
                    "answers": [],
                },
            ]
            # Form 1 references a placeholder ConvSet; Form 2 references a missing obsGroup UUID with the SAME label!
            sets = [
                {
                    "uuid": "bbbbbbbb-0000-4000-8000-000000000001",
                    "fully_specified_name": "Concept bbbbbbbb-0000-4000-8000-000000000001",
                    "short_name": "",
                    "description": "Placeholder — concept could not be fetched from source server",
                    "concept_class": "ConvSet",
                    "members": [],
                }
            ]
            form1 = {
                "name": "Form One",
                "uuid": "ffffffff-0000-4000-8000-000000000001",
                "pages": [
                    {
                        "label": "P1",
                        "sections": [
                            {
                                "label": "S1",
                                "questions": [
                                    {
                                        "id": "grp1",
                                        "label": "Shared Entry",
                                        "type": "obsGroup",
                                        "questionOptions": {
                                            "concept": "bbbbbbbb-0000-4000-8000-000000000001",
                                            "rendering": "repeating",
                                        },
                                        "questions": [
                                            {
                                                "id": "q1",
                                                "label": "Alpha",
                                                "type": "obs",
                                                "questionOptions": {"concept": "aaaaaaaa-0000-4000-8000-000000000001"},
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
            form2 = {
                "name": "Form Two",
                "uuid": "ffffffff-0000-4000-8000-000000000002",
                "pages": [
                    {
                        "label": "P1",
                        "sections": [
                            {
                                "label": "S1",
                                "questions": [
                                    {
                                        "id": "grp2",
                                        "label": "Shared Entry",
                                        "type": "obsGroup",
                                        "questionOptions": {
                                            "concept": "bbbbbbbb-0000-4000-8000-000000000002",
                                            "rendering": "repeating",
                                        },
                                        "questions": [
                                            {
                                                "id": "q2",
                                                "label": "Beta",
                                                "type": "obs",
                                                "questionOptions": {"concept": "aaaaaaaa-0000-4000-8000-000000000002"},
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
            _write_json(root / "03 concepts" / "Form One" / "concepts_import.json", concepts)
            _write_json(root / "03 concepts" / "Form One" / "concept_sets_import.json", sets)
            _write_json(root / "IMNID Schemas" / "Form One.json", form1)
            _write_json(root / "IMNID Schemas" / "Form Two.json", form2)

            snap_file = tpath / "snap.json"
            _write_json(snap_file, [])
            fake_client = _FakeO3Client()
            res = run_o3_careforms_import(
                bundle_dir=root,
                snapshot_path=snap_file,
                out_dir=tpath / "out",
                client=fake_client,
                apply=True,
                publish_forms=[],
            )
            self.assertEqual(res.failed, 0)
            self.assertEqual(res.counts["skip_placeholder"], 0)
            self.assertEqual(len(fake_client.updated_members), 2)
            # Each distinct obsGroup got its own ConvSet and its own child member concept!
            self.assertEqual(
                fake_client.updated_members["bbbbbbbb-0000-4000-8000-000000000001"],
                ["aaaaaaaa-0000-4000-8000-000000000001"],
            )
            second_uid = next(u for u in fake_client.updated_members if u != "bbbbbbbb-0000-4000-8000-000000000001")
            self.assertEqual(
                fake_client.updated_members[second_uid],
                ["aaaaaaaa-0000-4000-8000-000000000002"],
            )
            # No missing placeholder_ref entries remain!
            missing_csv = (tpath / "out" / "missing_external_concepts.csv").read_text(encoding="utf-8")
            self.assertNotIn("placeholder_ref", missing_csv)

    def test_export_form_concepts_fetches_obsgroup_convsets_ciel_and_expression_uuids(self):
        """export_form_concepts must fetch obsGroup ConvSets, CIEL IDs, and expression-embedded UUIDs."""
        from backend.modules.concepts.export_form_concepts import export_form_concepts

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            forms_dir = tpath / "forms"
            out_dir = tpath / "out"
            form_schema = {
                "name": "Sample Form",
                "uuid": "ffffffff-1111-4111-8111-000000000001",
                "pages": [
                    {
                        "label": "Main",
                        "sections": [
                            {
                                "label": "S1",
                                "questions": [
                                    {
                                        "id": "grp",
                                        "label": "Sample Entry",
                                        "type": "obsGroup",
                                        "questionOptions": {
                                            "concept": "cccccccc-1111-4111-8111-000000000001",
                                            "rendering": "repeating",
                                        },
                                        "questions": [
                                            {
                                                "id": "ind",
                                                "label": "Indication",
                                                "type": "obs",
                                                "hide": {
                                                    "hideWhenExpression": "ind !== 'dddddddd-1111-4111-8111-000000000001'"
                                                },
                                                "questionOptions": {
                                                    "concept": "118256AAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                                                },
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
            _write_json(forms_dir / "Sample Form.json", form_schema)

            fetched_ids = []
            catalog = {
                "cccccccc-1111-4111-8111-000000000001": {
                    "uuid": "cccccccc-1111-4111-8111-000000000001",
                    "names": [{"conceptNameType": "FULLY_SPECIFIED", "display": "Sample Entry"}],
                    "conceptClass": {"display": "ConvSet"},
                    "datatype": {"display": "N/A"},
                    "descriptions": [],
                    "setMembers": [{"display": "Fetal Distress"}],
                },
                "118256AAAAAAAAAAAAAAAAAAAAAAAAAAAAAA": {
                    "uuid": "118256AAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                    "names": [{"conceptNameType": "FULLY_SPECIFIED", "display": "Fetal Distress"}],
                    "conceptClass": {"display": "Diagnosis"},
                    "datatype": {"display": "N/A"},
                    "descriptions": [],
                    "answers": [],
                },
                "dddddddd-1111-4111-8111-000000000001": {
                    "uuid": "dddddddd-1111-4111-8111-000000000001",
                    "names": [{"conceptNameType": "FULLY_SPECIFIED", "display": "Other Inv"}],
                    "conceptClass": {"display": "Misc"},
                    "datatype": {"display": "Text"},
                    "descriptions": [],
                    "answers": [],
                },
            }

            class _FakeClient:
                def get_concept(self, uid):
                    fetched_ids.append(uid)
                    return catalog[uid]

            res = export_form_concepts(client=_FakeClient(), forms_dir=forms_dir, out_dir=out_dir)
            self.assertEqual(res["status"], "completed")
            self.assertEqual(set(fetched_ids), set(catalog.keys()))
            saved_sets = json.loads((out_dir / "Sample Form" / "concept_sets_import.json").read_text(encoding="utf-8"))
            self.assertEqual(len(saved_sets), 1)
            self.assertEqual(saved_sets[0]["fully_specified_name"], "Sample Entry")
            self.assertEqual(saved_sets[0]["members"], ["Fetal Distress"])
            saved_concepts = json.loads((out_dir / "Sample Form" / "concepts_import.json").read_text(encoding="utf-8"))
            self.assertEqual(
                {c["uuid"] for c in saved_concepts},
                {"118256AAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "dddddddd-1111-4111-8111-000000000001"},
            )

    def test_upload_folder_preserves_nested_paths_isolates_reuploads_and_blocks_traversal(self):
        """POST /api/concepts/upload-folder must keep nested subdirs via rel_paths and block '..'."""
        init_db()
        headers = {"Authorization": f"Bearer {create_access_token({'sub': 'admin', 'role': 'admin'})}"}
        c1 = json.dumps([
            {
                "uuid": "aaaaaaaa-3333-4333-8333-000000000001",
                "fully_specified_name": "Alpha Field",
                "datatype": "Text",
                "conceptClass": "Misc",
            }
        ]).encode("utf-8")
        c2 = json.dumps([
            {
                "uuid": "aaaaaaaa-3333-4333-8333-000000000002",
                "fully_specified_name": "Beta Field",
                "datatype": "Numeric",
                "conceptClass": "Misc",
            }
        ]).encode("utf-8")
        form_bytes = json.dumps({
            "name": "Nested Form",
            "uuid": "ffffffff-3333-4333-8333-000000000001",
            "pages": [{"label": "P1", "sections": [{"label": "S1", "questions": []}]}],
        }).encode("utf-8")

        with TestClient(app) as client:
            # Simulate browsers/proxies stripping directories from filename while rel_paths keeps them intact.
            r1 = client.post(
                "/api/concepts/upload-folder",
                headers=headers,
                data={
                    "folder_name": "Updated_Concepts_and_Schemas",
                    "rel_paths": [
                        "Updated_Concepts_and_Schemas/03 concepts/Form A/concepts_import.json",
                        "Updated_Concepts_and_Schemas/03 concepts/Form B/concepts_import.json",
                        "Updated_Concepts_and_Schemas/IMNID Schemas/Nested Form.json",
                    ],
                },
                files=[
                    ("files", ("concepts_import.json", c1, "application/json")),
                    ("files", ("concepts_import.json", c2, "application/json")),
                    ("files", ("Nested Form.json", form_bytes, "application/json")),
                ],
            )
            self.assertEqual(r1.status_code, 200, r1.text)
            d1 = r1.json()
            self.assertEqual(d1["total_files"], 3)
            p1 = Path(d1["folder_path"])
            self.assertTrue((p1 / "03 concepts" / "Form A" / "concepts_import.json").is_file())
            self.assertTrue((p1 / "03 concepts" / "Form B" / "concepts_import.json").is_file())
            self.assertTrue((p1 / "IMNID Schemas" / "Nested Form.json").is_file())

            # Feeding the uploaded folder directly into /careforms-scan sees BOTH concepts and the form.
            r_scan = client.post(
                "/api/concepts/careforms-scan",
                headers=headers,
                json={"bundle_path": d1["folder_path"]},
            )
            self.assertEqual(r_scan.status_code, 200, r_scan.text)
            self.assertEqual(r_scan.json()["concepts_count"], 2)
            self.assertEqual(r_scan.json()["forms_count"], 1)

            # Re-uploading creates a fresh isolated directory so stale files cannot bleed across uploads.
            r2 = client.post(
                "/api/concepts/upload-folder",
                headers=headers,
                data={
                    "folder_name": "Updated_Concepts_and_Schemas",
                    "rel_paths": ["Updated_Concepts_and_Schemas/IMNID Schemas/Nested Form.json"],
                },
                files=[("files", ("Nested Form.json", form_bytes, "application/json"))],
            )
            self.assertEqual(r2.status_code, 200, r2.text)
            self.assertNotEqual(r2.json()["folder_path"], d1["folder_path"])

            # Traversal attempts are rejected with HTTP 400.
            r_bad = client.post(
                "/api/concepts/upload-folder",
                headers=headers,
                data={
                    "folder_name": "Updated_Concepts_and_Schemas",
                    "rel_paths": ["../escape.json"],
                },
                files=[("files", ("escape.json", b"{}", "application/json"))],
            )
            self.assertEqual(r_bad.status_code, 400, r_bad.text)

    def test_export_form_concepts_backfills_empty_obsgroup_members_from_schema(self):
        """When a fetched ConvSet has setMembers=[] on the source server, backfill members from obsGroup."""
        from backend.modules.concepts.export_form_concepts import export_form_concepts

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            forms_dir = tpath / "forms"
            out_dir = tpath / "out"
            _write_json(
                forms_dir / "Chart.json",
                {
                    "name": "Chart",
                    "uuid": "ffffffff-4444-4444-8444-000000000001",
                    "pages": [
                        {
                            "label": "P",
                            "sections": [
                                {
                                    "label": "S",
                                    "questions": [
                                        {
                                            "id": "g",
                                            "label": "Chart Entry",
                                            "type": "obsGroup",
                                            "questionOptions": {"concept": "cccccccc-4444-4444-8444-000000000001"},
                                            "questions": [
                                                {
                                                    "id": "q1",
                                                    "label": "Temp",
                                                    "type": "obs",
                                                    "questionOptions": {"concept": "aaaaaaaa-4444-4444-8444-000000000001"},
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                },
            )
            catalog = {
                "cccccccc-4444-4444-8444-000000000001": {
                    "uuid": "cccccccc-4444-4444-8444-000000000001",
                    "names": [{"conceptNameType": "FULLY_SPECIFIED", "display": "Chart Entry"}],
                    "conceptClass": {"display": "ConvSet"},
                    "datatype": {"display": "N/A"},
                    "descriptions": [],
                    "setMembers": [],
                },
                "aaaaaaaa-4444-4444-8444-000000000001": {
                    "uuid": "aaaaaaaa-4444-4444-8444-000000000001",
                    "names": [{"conceptNameType": "FULLY_SPECIFIED", "display": "Temperature"}],
                    "conceptClass": {"display": "Misc"},
                    "datatype": {"display": "Numeric"},
                    "descriptions": [],
                    "answers": [],
                },
            }

            class _FakeClient:
                def get_concept(self, uid):
                    return catalog[uid]

            export_form_concepts(client=_FakeClient(), forms_dir=forms_dir, out_dir=out_dir)
            saved_sets = json.loads((out_dir / "Chart" / "concept_sets_import.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_sets[0]["members"], ["Temperature"])

    def test_cm19_and_cm20_workers_use_openmrs_client_test_connection(self):
        """Regression: CM-19 and CM-20 workers must authenticate via OpenMRSClient.test_connection()."""
        from unittest.mock import MagicMock, patch
        from backend.modules.concepts.openmrs_importer import OpenMRSClient
        from backend.modules.concepts.service import (
            run_openmrs3_careforms_import_worker,
            run_openmrs3_form_update_worker,
        )

        self.assertFalse(hasattr(OpenMRSClient, "authenticate"))
        self.assertTrue(callable(getattr(OpenMRSClient, "test_connection", None)))

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bundle_dir = tpath / "bundle"
            _make_synthetic_bundle(bundle_dir)
            snap_file = tpath / "snap.json"
            _write_json(snap_file, _make_snapshot_json())
            form_file = tpath / "sample.json"
            _write_json(
                form_file,
                {
                    "name": "Sample Form",
                    "uuid": "ffffffff-5555-4555-8555-000000000001",
                    "pages": [{"label": "P", "sections": [{"label": "S", "questions": []}]}],
                },
            )

            ctx = MagicMock()
            ctx.job_id = "authreg1"
            ctx.is_canceled.return_value = False
            ctx.artifacts = {}
            logs = []
            ctx.log.side_effect = logs.append

            with patch.object(OpenMRSClient, "test_connection", return_value={"authenticated": True}) as mock_tc, \
                 patch("backend.modules.concepts.openmrs3_careforms_importer.run_o3_careforms_import") as mock_cm19:
                fake_res = MagicMock(
                    exit_code=0, created=0, reused=0, renamed=0, failed=0,
                    forms_created=0, forms_updated=0, forms_skipped=0,
                    forms_published=0, forms_draft=0, missing_external=[],
                    skipped_placeholders=0, stop_msg="", summary_text="ok",
                )
                mock_cm19.return_value = fake_res
                run_openmrs3_careforms_import_worker(
                    ctx,
                    bundle_path=str(bundle_dir),
                    snapshot_path=str(snap_file),
                    apply=True,
                    base_url="https://example.org/openmrs",
                    username="admin",
                    password="secret",
                    output_dir=str(tpath / "out19"),
                )
                self.assertEqual(mock_tc.call_count, 1)
                self.assertIsInstance(mock_cm19.call_args.kwargs["client"], OpenMRSClient)

            with patch.object(OpenMRSClient, "test_connection", return_value={"authenticated": True}) as mock_tc2, \
                 patch("backend.modules.concepts.openmrs3_form_updater.run_o3_form_update") as mock_cm20:
                fake_res2 = MagicMock(
                    exit_code=0, updated=0, unchanged=0, not_found=0, failed=0,
                    rules_changed=0, stop_msg="", summary_text="ok",
                )
                mock_cm20.return_value = fake_res2
                run_openmrs3_form_update_worker(
                    ctx,
                    forms_path=str(form_file),
                    apply=True,
                    base_url="http://localhost/openmrs",
                    username="admin",
                    password="secret",
                    output_dir=str(tpath / "out20"),
                )
                self.assertEqual(mock_tc2.call_count, 1)
                self.assertIsInstance(mock_cm20.call_args.kwargs["client"], OpenMRSClient)

    def test_multilingual_snapshot_indexes_english_fsn_and_synonyms_without_duplicate_errors(self):
        """ServerSnapshot must reuse matching en FULLY_SPECIFIED names even when another locale is primary,
        and rename when an en synonym or differing-datatype en FSN occupies the target name."""
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            bundle_dir = tpath / "bundle"
            concepts = [
                {
                    "uuid": "bbbbbbbb-6666-4666-8666-000000000001",
                    "fully_specified_name": "Fetal heart rate",
                    "datatype": "Numeric",
                    "conceptClass": "Misc",
                },
                {
                    "uuid": "bbbbbbbb-6666-4666-8666-000000000002",
                    "fully_specified_name": "Alive",
                    "datatype": "N/A",
                    "conceptClass": "Misc",
                },
                {
                    "uuid": "bbbbbbbb-6666-4666-8666-000000000003",
                    "fully_specified_name": "Nose",
                    "datatype": "Text",
                    "conceptClass": "Misc",
                },
            ]
            snapshot = [
                {
                    "uuid": "1440AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                    "fullySpecifiedName": "mapigo ya moyo ya motto aliyeko tumboni",
                    "datatype": "Numeric",
                    "conceptClass": "Finding",
                    "set": False,
                    "names": [
                        {"name": "mapigo ya moyo ya motto aliyeko tumboni", "type": "FULLY_SPECIFIED", "locale": "sw"},
                        {"name": "Fetal heart rate", "type": "FULLY_SPECIFIED", "locale": "en"},
                    ],
                    "answers": [],
                },
                {
                    "uuid": "160429AAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                    "fullySpecifiedName": "Vivan",
                    "datatype": "Boolean",
                    "conceptClass": "Misc",
                    "set": False,
                    "names": [
                        {"name": "Vivan", "type": "FULLY_SPECIFIED", "locale": "ht"},
                        {"name": "Alive", "type": "FULLY_SPECIFIED", "locale": "en"},
                    ],
                    "answers": [],
                },
                {
                    "uuid": "160494AAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                    "fullySpecifiedName": "Nasal cavity",
                    "datatype": "N/A",
                    "conceptClass": "Anatomy",
                    "set": False,
                    "names": [
                        {"name": "Nasal cavity", "type": "FULLY_SPECIFIED", "locale": "en"},
                        {"name": "Nose", "type": "", "locale": "en"},
                    ],
                    "answers": [],
                },
            ]
            _write_json(bundle_dir / "03 concepts" / "M" / "concepts_import.json", concepts)
            _write_json(
                bundle_dir / "IMNID Schemas" / "M.json",
                {
                    "name": "M Form",
                    "uuid": "ffffffff-6666-4666-8666-000000000001",
                    "pages": [{"label": "P", "sections": [{"label": "S", "questions": [
                        {"id": "q1", "label": "FHR", "type": "obs", "questionOptions": {"concept": "bbbbbbbb-6666-4666-8666-000000000001"}},
                        {"id": "q2", "label": "Alive", "type": "obs", "questionOptions": {"concept": "bbbbbbbb-6666-4666-8666-000000000002"}},
                        {"id": "q3", "label": "Nose", "type": "obs", "questionOptions": {"concept": "bbbbbbbb-6666-4666-8666-000000000003"}},
                    ]}]}],
                },
            )
            snap_file = tpath / "snap.json"
            _write_json(snap_file, snapshot)

            plan = plan_careforms_import(scan_careforms_bundle(bundle_dir), ServerSnapshot.from_file(snap_file))
            by_orig = {pi.original_name: pi for pi in plan.items}
            # Matching en FSN + same datatype -> REUSE existing CIEL UUID
            self.assertEqual(by_orig["Fetal heart rate"].action, "REUSE")
            self.assertEqual(by_orig["Fetal heart rate"].final_uuid, "1440AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
            self.assertEqual(by_orig["Fetal heart rate"].final_name, "Fetal heart rate")
            # Matching en FSN + differing datatype -> CREATE_RENAMED (no duplicate name in locale 'en')
            self.assertEqual(by_orig["Alive"].action, "CREATE_RENAMED")
            self.assertNotEqual(by_orig["Alive"].final_name.lower(), "alive")
            # Matching en synonym -> CREATE_RENAMED (no duplicate name in locale 'en')
            self.assertEqual(by_orig["Nose"].action, "CREATE_RENAMED")
            self.assertNotEqual(by_orig["Nose"].final_name.lower(), "nose")


if __name__ == "__main__":
    unittest.main()
