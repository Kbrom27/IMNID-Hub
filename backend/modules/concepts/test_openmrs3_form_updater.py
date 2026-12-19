# -*- coding: utf-8 -*-
"""Comprehensive tests for CM-20 OpenMRS 3 Existing Form Schema & Rules Updater."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app import app
from backend.core.database import init_db
from backend.core.security import create_access_token
from backend.modules.concepts.openmrs3_form_updater import (
    merge_rules_into_live_schema,
    preview_form_update_inputs,
    run_o3_form_update,
)


def _live_maternal_schema():
    return {
        "name": "MCH Maternal History",
        "uuid": "live-fm-uuid-1111",
        "version": "1.2",
        "description": "Hospital Live Form",
        "encounterType": "enc-hospital-deliv",
        "published": True,
        "processor": "EncounterFormProcessor",
        "pages": [
            {
                "label": "History",
                "sections": [
                    {
                        "label": "Obstetric",
                        "questions": [
                            {
                                "id": "lnmpDate",
                                "label": "LNMP Date",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "date",
                                    "concept": "srv-concept-lnmp-uuid",
                                },
                            },
                            {
                                "id": "gaWeeks",
                                "label": "Gestational Age (weeks)",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "number",
                                    "concept": "srv-concept-ga-uuid",
                                },
                                "validators": [],
                            },
                            {
                                "id": "existingOnlyRule",
                                "label": "Hospital Custom Field",
                                "type": "obs",
                                "hide": {"hideWhenExpression": "lnmpDate === ''"},
                                "questionOptions": {
                                    "rendering": "text",
                                    "concept": "srv-concept-hosp-custom",
                                },
                            },
                        ],
                    }
                ],
            }
        ],
    }


def _uploaded_updated_schema():
    # Intentionally uses DIFFERENT source concept UUIDs & form name to verify rules_only preserves live bindings!
    return {
        "name": "Maternal History",
        "uuid": "src-fm-uuid-9999",
        "version": "2.0",
        "encounterType": "src-enc-9999",
        "processor": "EncounterFormProcessor",
        "pages": [
            {
                "label": "History",
                "sections": [
                    {
                        "label": "Obstetric",
                        "questions": [
                            {
                                "id": "lnmpDate",
                                "label": "LNMP",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "date",
                                    "concept": "other-server-lnmp-uuid",
                                },
                            },
                            {
                                "id": "gaWeeks",
                                "label": "GA (Weeks)",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "number",
                                    "concept": "other-server-ga-uuid",
                                    "calculate": {
                                        "calculateExpression": "lnmpDate ? Math.floor((new Date() - new Date(lnmpDate)) / (7 * 86400000)) : null"
                                    },
                                },
                                "validators": [
                                    {
                                        "failsWhenExpression": "gaWeeks > 45 || gaWeeks < 4",
                                        "message": "GA must be between 4 and 45 weeks",
                                    }
                                ],
                            },
                            {
                                "id": "existingOnlyRule",
                                "label": "Hospital Custom Field",
                                "type": "obs",
                                "questionOptions": {
                                    "rendering": "text",
                                    "concept": "other-server-hosp-custom",
                                },
                            },
                            {
                                "id": "unmatchedBrandNewQ",
                                "label": "Brand New Rule Question",
                                "type": "obs",
                                "hide": {"hideWhenExpression": "true"},
                                "questionOptions": {
                                    "rendering": "text",
                                    "concept": "other-server-new-q",
                                },
                            },
                        ],
                    }
                ],
            }
        ],
    }


class _FakeUpdateClient:
    def __init__(self, forms, clobs, existing_concept_uuids=None):
        self.forms = list(forms)
        self.clobs = dict(clobs)
        self.existing_concept_uuids = {u.lower() for u in (existing_concept_uuids or [])}
        self.concept_writes = 0
        self.form_creates = 0
        self.form_metadata_saves = []
        self.deleted_resources = []
        self.created_resources = []
        self.uploaded_clobs = {}
        self.session = self

    def _url(self, path):
        return f"http://fake.o3{path}"

    def test_connection(self):
        return {"authenticated": True}

    def get(self, url, params=None, timeout=30):
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status = MagicMock()
        if "/ws/rest/v1/form/" in url and url.endswith("/resource"):
            fuid = url.split("/form/")[1].split("/")[0]
            fm = next((f for f in self.forms if f["uuid"] == fuid), None)
            resp.json.return_value = {"results": fm.get("resources", []) if fm else []}
        elif "/ws/rest/v1/form" in url:
            resp.json.return_value = {"results": self.forms, "links": []}
        elif "/ws/rest/v1/clobdata/" in url:
            cid = url.rsplit("/", 1)[-1]
            if cid in self.clobs:
                resp.text = json.dumps(self.clobs[cid])
            else:
                resp.status_code = 404
                resp.text = ""
        elif "/ws/rest/v1/concept/" in url:
            cuid = url.rsplit("/", 1)[-1].lower()
            resp.status_code = 200 if cuid in self.existing_concept_uuids else 404
            resp.json.return_value = {"uuid": cuid}
        else:
            resp.json.return_value = {"results": []}
        return resp

    def post(self, url, json=None, data=None, files=None, timeout=30, headers=None):
        resp = MagicMock()
        resp.status_code = 201
        resp.raise_for_status = MagicMock()
        if "/ws/rest/v1/concept" in url:
            self.concept_writes += 1
            raise AssertionError("CM-20 MUST NEVER write to /ws/rest/v1/concept!")
        if "/ws/rest/v1/clobdata" in url:
            cid = f"new-clob-{len(self.uploaded_clobs) + 1}"
            # files={"file": ("form.json", ..., ...)}
            raw = files["file"][1] if files and "file" in files else (data or "")
            text = raw.read().decode("utf-8") if hasattr(raw, "read") else (raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
            self.uploaded_clobs[cid] = text
            resp.json.return_value = {"uuid": cid}
        elif url.endswith("/resource"):
            fuid = url.split("/form/")[1].split("/")[0]
            self.created_resources.append((fuid, json))
            resp.json.return_value = {"uuid": f"res-{len(self.created_resources)}"}
        elif "/ws/rest/v1/form/" in url:
            fuid = url.rsplit("/", 1)[-1]
            self.form_metadata_saves.append((fuid, json if json is not None else data))
            resp.json.return_value = {"uuid": fuid}
        elif url.endswith("/ws/rest/v1/form"):
            self.form_creates += 1
            raise AssertionError("CM-20 MUST NEVER create a new form!")
        return resp

    def delete(self, url, timeout=30):
        self.deleted_resources.append(url)
        resp = MagicMock()
        resp.status_code = 204
        resp.raise_for_status = MagicMock()
        return resp


class TestOpenmrs3FormUpdater(unittest.TestCase):
    def test_rules_only_patches_lnmp_ga_calculation_without_touching_concepts_or_labels(self):
        live = _live_maternal_schema()
        src = _uploaded_updated_schema()

        # Default clear_removed_rules=False keeps hospital custom hide rule intact
        patched, diffs, unmatched = merge_rules_into_live_schema(live, src, clear_removed_rules=False)
        qs = {q["id"]: q for q in patched["pages"][0]["sections"][0]["questions"]}
        self.assertEqual(qs["gaWeeks"]["questionOptions"]["concept"], "srv-concept-ga-uuid")
        self.assertEqual(qs["gaWeeks"]["label"], "Gestational Age (weeks)")
        self.assertIn("calculateExpression", qs["gaWeeks"]["questionOptions"]["calculate"])
        self.assertEqual(len(qs["gaWeeks"]["validators"]), 1)
        # Did NOT add unmatchedBrandNewQ to the live form!
        self.assertNotIn("unmatchedBrandNewQ", qs)
        self.assertEqual(unmatched, ["unmatchedBrandNewQ"])
        # Kept hospital's existingOnlyRule hide rule untouched
        self.assertEqual(qs["existingOnlyRule"]["hide"]["hideWhenExpression"], "lnmpDate === ''")
        self.assertEqual(len(diffs), 2)

        # clear_removed_rules=True clears rules omitted from uploaded JSON
        patched_clr, diffs_clr, _ = merge_rules_into_live_schema(live, src, clear_removed_rules=True)
        qs_clr = {q["id"]: q for q in patched_clr["pages"][0]["sections"][0]["questions"]}
        self.assertNotIn("hide", qs_clr["existingOnlyRule"])
        self.assertTrue(any(d["action"] == "cleared" and d["question_id"] == "existingOnlyRule" for d in diffs_clr))

    def test_apply_rules_only_saves_backup_preserves_metadata_and_skips_missing_and_retired(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            src_file = tpath / "Maternal History.json"
            src_file.write_text(json.dumps(_uploaded_updated_schema()), encoding="utf-8")
            missing_file = tpath / "Unknown New Form.json"
            missing_file.write_text(
                json.dumps({"name": "Unknown New Form", "uuid": "missing-u1", "pages": []}),
                encoding="utf-8",
            )

            live_obj = {
                "uuid": "live-fm-uuid-1111",
                "name": "MCH Maternal History",
                "published": True,
                "retired": False,
                "resources": [{"uuid": "old-res-1", "name": "JSON schema", "dataType": "AmpathJsonSchema", "valueReference": "clob-live-1"}],
            }
            retired_obj = {
                "uuid": "retired-u1",
                "name": "Unknown New Form",
                "published": False,
                "retired": True,
                "resources": [],
            }
            client = _FakeUpdateClient(
                forms=[live_obj, retired_obj],
                clobs={"clob-live-1": _live_maternal_schema()},
            )

            res = run_o3_form_update(
                forms_path=src_file,
                out_dir=tpath / "out",
                client=client,
                update_mode="rules_only",
                publish_mode="preserve",
                target_form_override="MCH Maternal History",
                apply=True,
            )
            self.assertEqual(res.updated, 1)
            self.assertEqual(res.failed, 0)
            self.assertEqual(res.total_rule_changes, 2)
            self.assertEqual(client.concept_writes, 0)
            self.assertEqual(client.form_creates, 0)
            # Metadata save was NOT even needed because published stayed True!
            self.assertEqual(client.form_metadata_saves, [])
            # Old schema resource deleted & replaced cleanly
            self.assertEqual(len(client.deleted_resources), 1)
            self.assertEqual(len(client.created_resources), 1)
            # Backup file written faithfully with original schema
            backup_files = list((tpath / "out" / "backups").glob("*.backup.json"))
            self.assertEqual(len(backup_files), 1)
            backup_data = json.loads(backup_files[0].read_text(encoding="utf-8"))
            self.assertNotIn("calculate", backup_data["pages"][0]["sections"][0]["questions"][1]["questionOptions"])

            # Unmatched / retired-only form must be skipped (never reactivated or created!)
            r_miss = run_o3_form_update(
                forms_path=missing_file,
                out_dir=tpath / "out2",
                client=client,
                update_mode="rules_only",
                apply=True,
            )
            self.assertEqual(r_miss.not_found, 1)
            self.assertEqual(r_miss.updated, 0)

    def test_replace_schema_preserves_metadata_and_warns_missing_concepts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            src_file = tpath / "Maternal History.json"
            src_schema = _uploaded_updated_schema()
            src_qs = src_schema["pages"][0]["sections"][0]["questions"]
            src_qs[0]["questionOptions"]["concept"] = "11111111-1111-4111-8111-000000000011"
            src_qs[1]["questionOptions"]["concept"] = "22222222-2222-4222-8222-000000000022"
            src_file.write_text(json.dumps(src_schema), encoding="utf-8")

            live_obj = {
                "uuid": "live-fm-uuid-1111",
                "name": "Maternal History",
                "published": False,
                "retired": False,
                "resources": [{"uuid": "old-res-1", "name": "JSON schema", "dataType": "AmpathJsonSchema", "valueReference": "clob-live-1"}],
            }
            client = _FakeUpdateClient(
                forms=[live_obj],
                clobs={"clob-live-1": _live_maternal_schema()},
                existing_concept_uuids=["11111111-1111-4111-8111-000000000011"],
            )
            res = run_o3_form_update(
                forms_path=src_file,
                out_dir=tpath / "rep_out",
                client=client,
                update_mode="replace_schema",
                publish_mode="preserve",
                apply=True,
            )
            self.assertEqual(res.updated, 1)
            self.assertTrue(any("not found on server" in w for w in res.warnings))
            saved_schema = json.loads(
                (tpath / "rep_out" / "updated_schemas" / "Maternal History.json").read_text(encoding="utf-8")
            )
            # Preserved target server identity & encounterType!
            self.assertEqual(saved_schema["uuid"], "live-fm-uuid-1111")
            self.assertEqual(saved_schema["encounterType"], "enc-hospital-deliv")
            self.assertEqual(saved_schema["version"], "1.2")

    def test_api_scan_and_dry_run_worker(self):
        init_db()
        headers = {"Authorization": f"Bearer {create_access_token({'sub': 'admin', 'role': 'admin'})}"}
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            src_file = tpath / "Maternal History.json"
            src_file.write_text(json.dumps(_uploaded_updated_schema()), encoding="utf-8")

            pv = preview_form_update_inputs(src_file)
            self.assertEqual(pv["forms_count"], 1)
            self.assertEqual(pv["forms"][0]["calculate"], 1)
            self.assertEqual(pv["forms"][0]["validators"], 1)

            live_obj = {
                "uuid": "live-fm-uuid-1111",
                "name": "Maternal History",
                "published": True,
                "retired": False,
                "resources": [{"uuid": "old-res-1", "name": "JSON schema", "dataType": "AmpathJsonSchema", "valueReference": "clob-live-1"}],
            }
            fake_cli = _FakeUpdateClient(forms=[live_obj], clobs={"clob-live-1": _live_maternal_schema()})

            with (
                patch("backend.modules.concepts.openmrs_importer.OpenMRSClient", return_value=fake_cli),
                TestClient(app) as client,
            ):
                r_scan = client.post(
                    "/api/concepts/form-update-scan",
                    headers=headers,
                    json={"forms_path": str(src_file)},
                )
                self.assertEqual(r_scan.status_code, 200, r_scan.text)
                self.assertEqual(r_scan.json()["forms"][0]["calculate"], 1)

                r_upd = client.post(
                    "/api/concepts/form-update",
                    headers=headers,
                    json={
                        "forms_path": str(src_file),
                        "update_mode": "rules_only",
                        "publish_mode": "preserve",
                        "apply": False,
                        "base_url": "http://fake.o3",
                        "username": "admin",
                        "password": "secret",
                        "output_dir": str(tpath / "api_out"),
                    },
                )
                self.assertEqual(r_upd.status_code, 200, r_upd.text)
                jid = r_upd.json()["job_id"]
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
                self.assertEqual(fake_cli.concept_writes, 0)
                with zipfile.ZipFile(final["result_file"], "r") as zf:
                    names = zf.namelist()
                self.assertTrue(any(n.startswith("backups/") for n in names))
                self.assertIn("rules_diff.csv", names)


if __name__ == "__main__":
    unittest.main()
