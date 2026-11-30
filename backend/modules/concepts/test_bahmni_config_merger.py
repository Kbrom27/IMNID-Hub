# -*- coding: utf-8 -*-
"""Unit tests for bahmni_config_merger.py (CM-16 and CM-13 auto-merge)."""
import csv
import json
import os
import subprocess
import tempfile
import unittest

try:
    import backend.modules.concepts.bahmni_concept_importer as B
    import backend.modules.concepts.bahmni_config_merger as M
except ImportError:
    import bahmni_concept_importer as B
    import bahmni_config_merger as M

from backend.modules.concepts.test_bahmni_concept_importer import C, S, uid, write_file


EXISTING_APP_JSON = json.dumps(
    {
        "id": "bahmni.clinical",
        "config": {
            "defaultVisitType": "OPD",
            "conceptSetUI": {
                "Chief Complaint Data": {
                    "autocomplete": True,
                    "allowAddMore": True,
                },
                "CBC?": {
                    "allowAddMore": True,
                },
                "defaults": {
                    "Number of living children": 1,
                },
            },
        },
    },
    indent=4,
)

NEW_CONCEPT_SET_UI = json.dumps(
    {
        "CBC?": {
            "multiSelect": True,
        },
        "Amniotic fluid abnormalities?": {
            "multiSelect": True,
        },
    },
    indent=2,
)

EXISTING_FORM_CONDITIONS = """Bahmni.ConceptSet.FormConditions.rules = {
    'Diastolic Data': function (formName, formFieldValues) {
        if (formFieldValues['Systolic']) {
            return { enable: ["Posture"] };
        }
        return { disable: ["Posture"] };
    },
    "Mode of delivery": function (formName, formFieldValues) {
        if (formFieldValues["Mode of delivery"] === "Other") {
            return { show: ["Hospital Custom Specify"], hide: [] };
        }
        return { show: [], hide: ["Hospital Custom Specify"] };
    }
};
"""

NEW_IMNID_FORM_CONDITIONS = """// Adapted for target Bahmni server
Bahmni.ConceptSet.FormConditions.rules = (function () {
  var C = {
   "History of Abortion": {
    "codes": { "no": "0", "yes": "1", "yes.": "1" },
    "names": { "0": "No", "1": "Yes." },
    "t": "c"
   },
   "Mode of delivery": {
    "codes": { "cesarean": "3", "svd": "1" },
    "names": { "1": "SVD", "3": "Cesarean" },
    "t": "c"
   }
  };
  function nm(x) { return x ? [String(x).trim().toLowerCase()] : []; }
  function gv(f, k) { var m = C[k] || { t: 't' }, x = f[k]; var out = nm(x).map(function (n) { return m.codes[n] || n; }); return out[0] || ''; }
  function ap(c, fn, f, name, pred) { if (pred(f, fn)) { c.hide.push(name); } else { c.show.push(name); } }
  var P = {};
  P["Induced?"] = function (f, fn) { return (gv(f,"History of Abortion")!="1"); };
  P["Indication?"] = function (f, fn) { return (gv(f,"Mode of delivery")!="3"); };
  return {
    "History of Abortion": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Induced?", P["Induced?"]); return c; },
    "Mode of delivery": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Indication?", P["Indication?"]); return c; }
  };
})();
"""


class BahmniConfigMergerTests(unittest.TestCase):
    def test_derive_bahmni_config_urls(self):
        self.assertEqual(
            M.derive_bahmni_config_urls("https://172.16.75.128/openmrs"),
            ["https://172.16.75.128/bahmni_config/openmrs/apps/clinical"],
        )
        self.assertEqual(
            M.derive_bahmni_config_urls("http://172.16.75.128/openmrs/ws/rest/v1"),
            [
                "https://172.16.75.128/bahmni_config/openmrs/apps/clinical",
                "http://172.16.75.128/bahmni_config/openmrs/apps/clinical",
            ],
        )
        self.assertEqual(
            M.derive_bahmni_config_urls("https://hospital.local:8443/bahmni_config/openmrs/apps/clinical/"),
            ["https://hospital.local:8443/bahmni_config/openmrs/apps/clinical"],
        )

    def test_merge_app_json_preserves_existing_merges_overlaps_and_is_idempotent(self):
        merged_text, entries, stats = M.merge_app_json(EXISTING_APP_JSON, NEW_CONCEPT_SET_UI)
        data = json.loads(merged_text)
        ui = data["config"]["conceptSetUI"]

        self.assertEqual(data["config"]["defaultVisitType"], "OPD")
        self.assertEqual(ui["defaults"], {"Number of living children": 1})
        self.assertEqual(ui["Chief Complaint Data"], {"autocomplete": True, "allowAddMore": True})
        # Overlapping key preserves existing allowAddMore AND adds multiSelect
        self.assertEqual(ui["CBC?"], {"allowAddMore": True, "multiSelect": True})
        self.assertEqual(ui["Amniotic fluid abnormalities?"], {"multiSelect": True})
        self.assertEqual((stats["added"], stats["merged"], stats["unchanged"]), (1, 1, 0))

        # Re-merging the same IMNID config is idempotent
        merged_text2, _, stats2 = M.merge_app_json(merged_text, NEW_CONCEPT_SET_UI)
        self.assertEqual((stats2["added"], stats2["merged"], stats2["unchanged"]), (0, 0, 2))
        self.assertEqual(json.loads(merged_text2), data)

    def test_merge_form_conditions_chains_collisions_and_is_idempotent(self):
        merged_fc, entries, stats = M.merge_form_conditions_js(
            EXISTING_FORM_CONDITIONS, NEW_IMNID_FORM_CONDITIONS
        )
        self.assertEqual(stats["existing_count"], 2)
        self.assertEqual(stats["imnid_count"], 2)
        self.assertEqual(stats["chained_count"], 1)
        self.assertFalse(stats["replaced_previous"])
        actions = {e.key: e.action for e in entries}
        self.assertEqual(actions["History of Abortion"], "ADDED")
        self.assertEqual(actions["Mode of delivery"], "CHAINED_EXISTING_RULE")

        # Re-running merge replaces previous IMNID block cleanly (no duplication!)
        merged_fc2, _, stats2 = M.merge_form_conditions_js(merged_fc, NEW_IMNID_FORM_CONDITIONS)
        self.assertTrue(stats2["replaced_previous"])
        self.assertEqual(merged_fc2.count(M.IMNID_START_MARKER), 1)
        self.assertEqual(merged_fc2.count(M.IMNID_END_MARKER), 1)
        self.assertEqual(merged_fc2, merged_fc)

        # Verify runtime execution in Node (if node is available)
        try:
            node_ok = subprocess.run(["node", "--version"], capture_output=True).returncode == 0
        except FileNotFoundError:
            node_ok = False

        if node_ok:
            with tempfile.TemporaryDirectory() as td:
                fc_path = os.path.join(td, "formConditions.js")
                with open(fc_path, "w", encoding="utf-8") as fh:
                    fh.write(merged_fc2)
                self.assertIsNone(M.validate_js_syntax(fc_path))

                node_script = f"""
                global.Bahmni = {{ ConceptSet: {{ FormConditions: {{}} }} }};
                require({json.dumps(fc_path)});
                const r = Bahmni.ConceptSet.FormConditions.rules;
                const assert = require('assert');
                // Existing hospital rule preserved
                assert.deepStrictEqual(r["Diastolic Data"]("", {{ Systolic: 120 }}), {{ enable: ["Posture"] }});
                // New IMNID rule works
                assert.deepStrictEqual(r["History of Abortion"]("", {{ "History of Abortion": "Yes." }}), {{ show: ["Induced?"], hide: [] }});
                // Chained rule executes BOTH hospital logic and IMNID logic!
                const both1 = r["Mode of delivery"]("", {{ "Mode of delivery": "Other" }});
                assert.deepStrictEqual(both1.show, ["Hospital Custom Specify"]);
                assert.deepStrictEqual(both1.hide, ["Indication?"]);
                const both2 = r["Mode of delivery"]("", {{ "Mode of delivery": "Cesarean" }});
                assert.deepStrictEqual(both2.show, ["Indication?"]);
                assert.deepStrictEqual(both2.hide, ["Hospital Custom Specify"]);
                """
                run = subprocess.run(["node", "-e", node_script], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, msg=run.stderr)

    def test_write_merged_configs_and_cm13_cli_integration(self):
        with tempfile.TemporaryDirectory() as td:
            ex_app = os.path.join(td, "existing_app.json")
            ex_fc = os.path.join(td, "existing_formConditions.js")
            with open(ex_app, "w", encoding="utf-8") as fh:
                fh.write(EXISTING_APP_JSON)
            with open(ex_fc, "w", encoding="utf-8") as fh:
                fh.write(EXISTING_FORM_CONDITIONS)

            out_dir = os.path.join(td, "merge_out")
            res = M.write_merged_configs(
                out_dir=out_dir,
                new_ui_text=NEW_CONCEPT_SET_UI,
                new_fc_text=NEW_IMNID_FORM_CONDITIONS,
                existing_app_text=EXISTING_APP_JSON,
                existing_fc_text=EXISTING_FORM_CONDITIONS,
            )
            self.assertTrue(os.path.isfile(res.merged_app_path))
            self.assertTrue(os.path.isfile(res.merged_fc_path))
            self.assertTrue(os.path.isfile(res.backup_app_path))
            self.assertTrue(os.path.isfile(res.backup_fc_path))
            self.assertTrue(os.path.isfile(res.report_path))
            self.assertTrue(os.path.isfile(res.summary_path))

            with open(res.report_path, encoding="utf-8-sig", newline="") as fh:
                rep_rows = list(csv.DictReader(fh))
            # Collision/merge rows sorted first
            self.assertEqual(rep_rows[0]["action"], "CHAINED_EXISTING_RULE")

            # Also verify CM-13 CLI auto-merge via --existing-app-json & --existing-form-conditions
            pkg = os.path.join(td, "pkg")
            write_file(pkg, "f/concepts.csv", "concept", [C(1, "Yes", "N/A"), C(2, "Induced", "Numeric")])
            write_file(pkg, "f/concept_sets.csv", "set", [S(3, "Maternal History", ["Induced"])])
            exp_csv = os.path.join(td, "export.csv")
            with open(exp_csv, "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["EMR Concept Fully Specified Name", "EMR concept Data Type",
                            "EMR Options (Answers)", "EMR Concept UUID"])
                w.writerow(["Induced", "N/A", "", uid(900)])
            cm13_out = os.path.join(td, "cm13_out")
            rc = B.main([
                "--export", exp_csv,
                "--folder", pkg,
                "--out-dir", cm13_out,
                "--existing-app-json", ex_app,
                "--existing-form-conditions", ex_fc,
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(os.path.join(cm13_out, "config", "merged", "app.json")))
            self.assertTrue(os.path.isfile(os.path.join(cm13_out, "config", "merged", "formConditions.js")))
            self.assertTrue(os.path.isfile(os.path.join(cm13_out, "config", "backup", "app.json")))
            self.assertTrue(os.path.isfile(os.path.join(cm13_out, "config", "merge_report.csv")))

    def test_ssh_host_parsing_and_output_dir_resolution(self):
        from backend.modules.concepts import bahmni_ssh_deployer as Ssh

        self.assertEqual(Ssh.parse_ssh_host("172.16.75.128"), "172.16.75.128")
        self.assertEqual(Ssh.parse_ssh_host("root@172.16.75.128:22"), "172.16.75.128")
        self.assertEqual(Ssh.parse_ssh_host("", "https://172.16.75.128/openmrs"), "172.16.75.128")
        self.assertEqual(Ssh.parse_ssh_host("https://hospital.local:8443/openmrs"), "hospital.local")

        self.assertEqual(
            Ssh.parse_ssh_target("ssh://172.16.75.128:22/var/www/bahmni_config/openmrs/apps/clinical"),
            ("172.16.75.128", 22, "/var/www/bahmni_config/openmrs/apps/clinical"),
        )
        self.assertEqual(
            Ssh.parse_ssh_target("172.16.75.128:2222"),
            ("172.16.75.128", 2222, Ssh.DEFAULT_CLINICAL_DIR),
        )
        self.assertEqual(
            Ssh.parse_ssh_target("", fallback_url="https://172.16.75.128/openmrs"),
            ("172.16.75.128", 22, Ssh.DEFAULT_CLINICAL_DIR),
        )
        self.assertEqual(
            Ssh.format_ssh_url("172.16.75.128"),
            "ssh://172.16.75.128:22/var/www/bahmni_config/openmrs/apps/clinical",
        )

        # Verify relative paths & [Local Folder] never resolve into app working directory
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            exp_root = Path(td) / "exports"
            exp_root.mkdir()
            p_local, err_local = M.resolve_user_output_dir("[Local Folder] Nov 30", exp_root)
            self.assertIsNone(p_local)
            self.assertIsNone(err_local)

            # Relative path resolves inside exports_dir (not cwd / install dir)
            p_rel, err_rel = M.resolve_user_output_dir("my_hospital", exp_root)
            self.assertIsNone(err_rel)
            self.assertEqual(p_rel, exp_root / "my_hospital")
            self.assertTrue(p_rel.is_dir())

            # Absolute user path resolves directly to chosen path
            abs_target = os.path.join(td, "chosen_out")
            p_abs, err_abs = M.resolve_user_output_dir(abs_target, exp_root)
            self.assertIsNone(err_abs)
            self.assertEqual(p_abs, Path(abs_target))
            self.assertTrue(p_abs.is_dir())


if __name__ == "__main__":
    unittest.main()
