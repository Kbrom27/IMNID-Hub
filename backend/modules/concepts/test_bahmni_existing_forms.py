import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from backend.modules.concepts import bahmni_concept_importer as bci
from backend.modules.concepts import bahmni_existing_forms as bef
from backend.modules.concepts.bahmni_config_merger import merge_form_conditions_js
from backend.modules.concepts.bahmni_tabular_importer import merge_dashboard_json


def _make_plan_with_forms(items):
    """items: list of (rid, orig_name, final_name, final_uuid, action, exec_status, is_form)"""
    recs = []
    for rid, name, fname, fuuid, action, est, is_form in items:
        r = MagicMock()
        r.rid = rid
        r.name = name
        r.final_name = fname
        r.final_uuid = fuuid
        r.created_uuid = fuuid
        r.action = action
        r.exec_status = est
        r.is_form = is_form
        r.kind = "set"
        recs.append(r)
    plan = MagicMock()
    plan.recs = recs
    plan.canon = lambda rec: rec
    return plan


class TestBahmniExistingForms(unittest.TestCase):
    def test_collect_replaced_form_targets_skips_reuse_and_non_forms(self):
        plan = _make_plan_with_forms([
            (1, "Maternal History", "Maternal History form", "new-mh-uuid", "CREATE_RENAMED", "CREATED", True),
            (2, "Identical Form", "Identical Form", "same-uuid", "REUSE", "", True),
            (3, "Inner Section", "Inner Section set", "sec-uuid", "CREATE_RENAMED", "CREATED", False),
            (4, "Delivery Summary", "Delivery Summary", "ds-uuid", "CREATE", "CREATED", True),
        ])
        targets = bef.collect_replaced_form_targets(plan, require_executed=True)
        self.assertEqual(set(targets.keys()), {"maternal history", "delivery summary"})
        self.assertEqual(targets["maternal history"][1], "Maternal History form")

    def test_find_existing_form_matches_checks_obs_templates_and_form_builder_excluding_new_uuid(self):
        targets = {
            "maternal history": ("Maternal History", "Maternal History form", "new-mh-uuid"),
            "delivery summary": ("Delivery Summary", "Delivery Summary", "new-ds-uuid"),
        }
        obs_templates = {
            "uuid": "aot-uuid",
            "setMembers": [
                {"uuid": "old-mh-uuid", "display": "Maternal History"},
                {"uuid": "new-mh-uuid", "display": "Maternal History form"},
                {"uuid": "new-ds-uuid", "display": "Delivery Summary"},
            ],
        }
        fb_forms = [
            {"uuid": "fb-mh-old", "name": "Maternal History", "version": "1", "published": True, "retired": False},
            {"uuid": "fb-ds-old", "name": "Delivery Summary", "version": "2", "published": True, "retired": False},
            {"uuid": "fb-ret", "name": "Maternal History", "version": "0.1", "published": False, "retired": True},
        ]
        matches = bef.find_existing_form_matches(targets, obs_templates, fb_forms)
        self.assertEqual(
            [(m.source, m.name, m.uuid) for m in matches],
            [
                ("form_builder", "Delivery Summary", "fb-ds-old"),
                ("form_builder", "Maternal History", "fb-mh-old"),
                ("obs_templates", "Maternal History", "old-mh-uuid"),
            ],
        )

    def test_option_a_readonly_guard_is_idempotent_survives_fc_remerge_and_passes_node_check(self):
        base_fc = (
            "Bahmni.ConceptSet.FormConditions.rules = {\n"
            "  'Existing Trigger': function () { return { show: ['Foo'] }; }\n"
            "};\n"
        )
        entries_1 = [{"name": "Maternal History", "uuid": "old-mh", "source": "obs_templates", "replacement": "Maternal History form"}]
        merged_1, list_1 = bef.merge_readonly_forms_into_fc(base_fc, entries_1)
        self.assertEqual(len(list_1), 1)
        self.assertIn(bef.IMNID_READONLY_START, merged_1)

        # Second import adds another form cumulatively without duplicating Maternal History
        entries_2 = [
            {"name": "Maternal History", "uuid": "old-mh", "source": "obs_templates", "replacement": "Maternal History form"},
            {"name": "APH CHART", "uuid": "old-aph", "source": "form_builder", "replacement": "APH CHART form"},
        ]
        merged_2, list_2 = bef.merge_readonly_forms_into_fc(merged_1, entries_2)
        self.assertEqual(len(list_2), 2)
        self.assertEqual(merged_2.count(bef.IMNID_READONLY_START), 1)

        # Re-merging standard IMNID formConditions.js preserves the readonly UI guard intact
        new_imnid_fc = (
            "// IMNID_FORM_NAMES: [\"Maternal History form\"]\n"
            "Bahmni.ConceptSet.FormConditions.rules = (function () { return {}; })();\n"
        )
        remerged, _, _ = merge_form_conditions_js(merged_2, new_imnid_fc)
        self.assertIn(bef.IMNID_READONLY_START, remerged)
        self.assertIn("APH CHART", remerged)
        self.assertIn("Existing Trigger", remerged)

        # JS syntax check if node is installed
        if shutil.which("node"):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
                tf.write(remerged)
                tf_path = tf.name
            try:
                proc = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)
            finally:
                Path(tf_path).unlink(missing_ok=True)

    def test_option_b_archive_removes_from_obs_templates_retires_form_builder_and_builds_dashboard(self):
        aot = {
            "uuid": "aot-uuid",
            "setMembers": [
                {"uuid": "keep-1", "display": "Vitals"},
                {"uuid": "old-mh-uuid", "display": "Maternal History"},
                {"uuid": "new-mh-uuid", "display": "Maternal History form"},
            ],
        }
        matches = [
            bef.ExistingFormMatch("obs_templates", "Maternal History", "old-mh-uuid", "Maternal History form", "new-mh-uuid"),
            bef.ExistingFormMatch("form_builder", "Delivery Summary", "fb-ds-old", "Delivery Summary form", "new-ds-uuid", version="1", published=True),
        ]
        posts = []

        class _FakeApi:
            def post(self, path, data):
                posts.append((path, data))
                r = MagicMock()
                r.status = 200
                return r

        rows, backup = bef.apply_archive_existing_forms(_FakeApi(), aot, matches, say=lambda *_: None)
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["action"] for r in rows], ["REMOVED_FROM_OBS_TEMPLATES", "RETIRED_FORM_BUILDER"])
        # All Observation Templates kept Vitals and new-mh-uuid in exact order, removing only old-mh-uuid
        self.assertEqual(posts[0][0], "/concept/aot-uuid")
        self.assertEqual(posts[0][1]["setMembers"], ["keep-1", "new-mh-uuid"])
        # Old Form Builder form retired cleanly
        self.assertEqual(posts[1][0], "/form/fb-ds-old")
        self.assertTrue(posts[1][1]["retired"])
        # Backup preserves previous setMembers & Form Builder published state
        self.assertEqual(backup["obs_templates"]["previous_set_members"], ["keep-1", "old-mh-uuid", "new-mh-uuid"])
        self.assertEqual(backup["form_builder_forms"][0]["previous_published"], True)

        # Dashboard merge produces hideEmptyDisplayControl read-only sections
        sections = bef.build_archived_dashboard_sections(matches)
        existing_dash = json.dumps({"general": {"sections": {"existing": {"type": "obs"}}}})
        merged_dash, _, stats = merge_dashboard_json(existing_dash, sections, tab_placement="general")
        parsed_dash = json.loads(merged_dash)
        self.assertEqual(stats["added"], 2)
        sec_vals = list(parsed_dash["general"]["sections"].values())
        obs_sec = next(s for s in sec_vals if s.get("type") == "observation")
        fm_sec = next(s for s in sec_vals if s.get("type") == "forms")
        self.assertEqual(obs_sec["config"]["conceptNames"], ["Maternal History"])
        self.assertTrue(obs_sec["config"]["hideEmptyDisplayControl"])
        self.assertEqual(fm_sec["formGroup"], ["Delivery Summary"])
        self.assertTrue(fm_sec["hideEmptyDisplayControl"])

    def test_bci_cli_parser_accepts_existing_form_policy_and_defaults_to_keep(self):
        parser = bci.build_parser()
        args_def = parser.parse_args(["--export", "e.csv", "--folder", "f"])
        self.assertEqual(args_def.existing_form_policy, "keep")
        args_a = parser.parse_args(["--export", "e.csv", "--folder", "f", "--existing-form-policy", "readonly_ui"])
        self.assertEqual(args_a.existing_form_policy, "readonly_ui")
        args_b = parser.parse_args(["--export", "e.csv", "--folder", "f", "--existing-form-policy", "archive_dashboard"])
        self.assertEqual(args_b.existing_form_policy, "archive_dashboard")

    def test_fetch_active_form_builder_forms_follows_pagination_and_filters_retired(self):
        calls = []

        class _FakeApi:
            def get(self, path):
                calls.append(path)
                r = MagicMock()
                r.status = 200
                if "startIndex=1" in path:
                    r.data = {
                        "results": [
                            {"uuid": "f2", "name": "Form 2", "published": True, "retired": False},
                            {"uuid": "f3", "name": "Old Form", "published": False, "retired": True},
                        ],
                        "links": [],
                    }
                else:
                    r.data = {
                        "results": [{"uuid": "f1", "name": "Form 1", "published": True, "retired": False}],
                        "links": [{"rel": "next", "uri": "https://srv/openmrs/ws/rest/v1/form?startIndex=1&limit=100"}],
                    }
                return r

        forms, err = bef.fetch_active_form_builder_forms(_FakeApi())
        self.assertIsNone(err)
        self.assertEqual([f["uuid"] for f in forms], ["f1", "f2"])
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
