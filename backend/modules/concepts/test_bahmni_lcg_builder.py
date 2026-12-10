# -*- coding: utf-8 -*-
"""Comprehensive tests for Interactive WHO LCG HTML/JS Custom Display Control,
Bahmni Forms 2.0 JSON generator, and CM-17 customDisplayControl SSH deployment."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from backend.modules.concepts import bahmni_lcg_builder as LCG
from backend.modules.concepts import bahmni_ssh_deployer as Ssh
from backend.modules.concepts import bahmni_tabular_importer as TI


class TestBahmniLcgBuilder(unittest.TestCase):
    def test_custom_control_js_idempotent_merge_and_node_who_alert_engine(self):
        cmap = LCG.resolve_lcg_concept_map()
        existing_hosp = (
            "'use strict';\n"
            "angular.module('bahmni.common.displaycontrol.custom', [])\n"
            "  .directive('hospitalBirthCert', function () { return { restrict: 'E', template: '<div>Hosp</div>' }; });\n"
        )

        # 1. Fresh creation
        created_js, act_new = LCG.merge_custom_control_js(None, cmap, template_version="20261207")
        self.assertEqual(act_new, "CREATED")
        self.assertIn(LCG.LCG_CONTROL_START_MARKER, created_js)
        self.assertIn("whoLabourCareGuide", created_js)

        # 2. Merge into existing hospital customControl.js preserves existing directives
        merged1, act_add = LCG.merge_custom_control_js(existing_hosp, cmap, template_version="20261207_1")
        self.assertEqual(act_add, "ADDED")
        self.assertIn("hospitalBirthCert", merged1)
        self.assertEqual(merged1.count(LCG.LCG_CONTROL_START_MARKER), 1)

        # 3. Second merge updates in place cleanly (idempotent)
        merged2, act_upd = LCG.merge_custom_control_js(merged1, cmap, template_version="20261207_2")
        self.assertEqual(act_upd, "UPDATED")
        self.assertIn("hospitalBirthCert", merged2)
        self.assertEqual(merged2.count(LCG.LCG_CONTROL_START_MARKER), 1)
        self.assertIn("?v=20261207_2", merged2)

        # 4. Real Node.js syntax check AND execution of WHO LCG observation parser & alert engine!
        with tempfile.TemporaryDirectory() as td:
            js_file = Path(td) / "customControl.js"
            js_file.write_text(created_js, encoding="utf-8")
            chk = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True, timeout=15)
            self.assertEqual(chk.returncode, 0, msg=f"Node --check failed: {chk.stderr}")

            # Simulate real OpenMRS nested observations (Hour 1 normal, Hour 2 critical alerts, Hour 7 cervix lag alert)
            node_driver = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const ctx = { globalThis: {} };
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(code, ctx);
const eng = ctx.__IMNID_LCG_ENGINE__;
const C = eng.concepts;

const leaf = (key, val) => ({ concept: { uuid: C[key].uuid, name: { name: C[key].name } }, value: val });
const coded = (key, ansKey) => ({ concept: { uuid: C[key].uuid, name: { name: C[key].name } }, value: { uuid: C[ansKey].uuid, display: C[ansKey].name } });
const grp = (key, members, uuid) => ({ uuid: uuid || ('g-' + key), concept: { uuid: C[key].uuid, name: { name: C[key].name } }, groupMembers: members });

const obsTree = [
  grp('root_form', [
    leaf('parity', 2),
    leaf('risk_factors', 'Previous CS'),
    // Hour 1: Normal active labour at 5 cm (08:00)
    grp('obs_group', [
      leaf('obs_time', '2026-12-07T08:00:00.000Z'),
      leaf('hours_active', 1),
      coded('stage_of_labour', 'ans_stage_1'),
      grp('sec_supportive', [coded('companion', 'ans_yes'), coded('pain_relief', 'ans_yes'), coded('oral_fluid', 'ans_yes'), coded('posture', 'ans_mobile')]),
      grp('sec_baby', [leaf('fhr_baseline', 140), coded('fhr_decel', 'ans_decel_none'), coded('amniotic_fluid', 'ans_af_clear'), coded('fetal_position', 'ans_pos_anterior'), coded('caput', 'ans_grade_1'), coded('moulding', 'ans_grade_0')]),
      grp('sec_woman', [leaf('pulse', 84), leaf('systolic_bp', 118), leaf('diastolic_bp', 76), leaf('temperature', 36.7), coded('urine_protein', 'ans_negative'), coded('urine_acetone', 'ans_negative')]),
      grp('sec_progress', [leaf('contractions_per_10', 4), leaf('contraction_duration', 40), leaf('cervix', 5), leaf('descent', 3)])
    ], 'obs-h1'),
    // Hour 7 (14:30 = 6.5h later, STILL at 5 cm + multiple WHO alerts!)
    grp('obs_group', [
      leaf('obs_time', '2026-12-07T14:30:00.000Z'),
      leaf('hours_active', 7),
      coded('stage_of_labour', 'ans_stage_1'),
      grp('sec_supportive', [coded('companion', 'ans_no'), coded('posture', 'ans_supine')]),
      grp('sec_baby', [leaf('fhr_baseline', 172), coded('fhr_decel', 'ans_decel_late'), coded('amniotic_fluid', 'ans_af_meconium'), coded('fetal_position', 'ans_pos_posterior'), coded('caput', 'ans_grade_3'), coded('moulding', 'ans_grade_3')]),
      grp('sec_woman', [leaf('pulse', 124), leaf('systolic_bp', 148), leaf('diastolic_bp', 94), leaf('temperature', 38.1), coded('urine_protein', 'ans_grade_2')]),
      grp('sec_progress', [leaf('contractions_per_10', 2), leaf('contraction_duration', 15), leaf('cervix', 5), leaf('descent', 3)])
    ], 'obs-h7')
  ], 'root-1')
];

const parsed = eng.parseObsTreeToLcgData(obsTree, C);
console.log(JSON.stringify({
  parity: parsed.header.parity,
  risk: parsed.header.risk_factors,
  entryCount: parsed.entries.length,
  h1Alerts: Object.keys(parsed.entries[0].alerts),
  h7Alerts: Object.keys(parsed.entries[1].alerts).sort(),
  h7Display: parsed.entries[1].display
}));
"""
            run = subprocess.run(["node", "-e", node_driver, str(js_file)], capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, msg=f"Node execution failed: {run.stderr}")
            out = json.loads(run.stdout.strip())
            self.assertEqual(out["parity"], 2)
            self.assertEqual(out["risk"], "Previous CS")
            self.assertEqual(out["entryCount"], 2)
            self.assertEqual(out["h1Alerts"], [])
            self.assertEqual(
                out["h7Alerts"],
                [
                    "amniotic_fluid",
                    "caput",
                    "cervix",
                    "companion",
                    "contraction_duration",
                    "contractions_per_10",
                    "diastolic_bp",
                    "fetal_position",
                    "fhr_baseline",
                    "fhr_decel",
                    "moulding",
                    "posture",
                    "pulse",
                    "systolic_bp",
                    "temperature",
                    "urine",
                ],
            )
            self.assertEqual(out["h7Display"]["companion"], "N")
            self.assertEqual(out["h7Display"]["posture"], "SP")
            self.assertEqual(out["h7Display"]["fhr_decel"], "L")
            self.assertEqual(out["h7Display"]["urine"], "P++")

    def test_forms2_json_structure_and_translations(self):
        cmap = LCG.resolve_lcg_concept_map()
        f2, trans = LCG.build_lcg_forms2_json(cmap)
        self.assertEqual(f2["defaultLocale"], "en")
        self.assertEqual(len(f2["controls"]), 1)
        root = f2["controls"][0]
        self.assertEqual(root["type"], "obsGroupControl")
        self.assertEqual(root["concept"]["uuid"], cmap["root_form"]["uuid"])
        # Section 1 + Repeatable Hourly ObsGroupControl
        self.assertEqual(len(root["controls"]), 2)
        self.assertEqual(root["controls"][0]["type"], "section")
        hourly = root["controls"][1]
        self.assertEqual(hourly["type"], "obsGroupControl")
        self.assertTrue(hourly["properties"]["addMore"])
        self.assertEqual(hourly["concept"]["uuid"], cmap["obs_group"]["uuid"])
        # Verify translations populated for every label
        self.assertGreater(len(f2["translations"]["en"]), 30)
        self.assertEqual(trans["en"]["labels"], f2["translations"]["en"])

    def test_cm17_interactive_html_and_forms2_on_real_lcg_zip_and_config_only(self):
        lcg_zip = Path("/var/lib/imnid-hub/data/uploads/LCG_bahmni_import.zip")
        if not lcg_zip.is_file():
            self.skipTest("Real LCG_bahmni_import.zip not present on this host")

        existing_app = json.dumps({"id": "bahmni.clinical", "config": {"conceptSetUI": {"Vitals": {"required": True}}}})
        existing_dash = json.dumps({"general": {"title": "General", "displayOrder": 1, "sections": {"vitals": {"type": "vitals", "title": "Vitals"}}}})
        existing_cdc = "'use strict';\n// Hospital custom control\n"

        with tempfile.TemporaryDirectory() as td:
            pkg_dir = Path(td) / "pkg"
            with zipfile.ZipFile(lcg_zip) as zf:
                zf.extractall(pkg_dir)

            # 1. Full dry-run in interactive_html mode on dedicated tab
            out1 = Path(td) / "out_full"
            res1 = TI.run_tabular_import(
                folder=str(pkg_dir),
                out_dir=str(out1),
                apply=False,
                config_only=False,
                table_widget_mode="interactive_html",
                dashboard_tab_placement="dedicated",
                existing_app_text=existing_app,
                existing_dashboard_text=existing_dash,
                existing_custom_control_js=existing_cdc,
            )
            self.assertEqual(res1.exit_code, 0)
            self.assertEqual(res1.counts.get("CREATE"), 67)
            self.assertTrue(res1.lcg_html_path and os.path.isfile(res1.lcg_html_path))
            self.assertTrue(res1.lcg_custom_js_path and os.path.isfile(res1.lcg_custom_js_path))
            self.assertTrue(res1.forms2_json_path and os.path.isfile(res1.forms2_json_path))
            self.assertTrue(res1.merged_dashboard_path and os.path.isfile(res1.merged_dashboard_path))

            merged_dash = json.loads(Path(res1.merged_dashboard_path).read_text(encoding="utf-8"))
            self.assertIn("whoLabourCareGuide", merged_dash)
            lcg_sec = merged_dash["whoLabourCareGuide"]["sections"]["labourCareGuideInteractive"]
            self.assertEqual(lcg_sec["type"], "custom")
            self.assertEqual(lcg_sec["config"]["template"], "<who-labour-care-guide></who-labour-care-guide>")
            self.assertEqual(lcg_sec["config"]["conceptMap"]["urine_acetone"]["uuid"], "89abf10f-7ef9-5bbb-bd84-72d385c6c9a4")

            # 2. Config-Only mode (for servers where LCG concepts were already imported!)
            out2 = Path(td) / "out_cfg_only"
            res2 = TI.run_tabular_import(
                folder=str(pkg_dir),
                out_dir=str(out2),
                apply=False,
                config_only=True,
                table_widget_mode="interactive_both",
                dashboard_tab_placement="dedicated",
                existing_app_text=existing_app,
                existing_dashboard_text=existing_dash,
                existing_custom_control_js=existing_cdc,
            )
            self.assertEqual(res2.exit_code, 0)
            self.assertTrue(res2.lcg_html_path and os.path.isfile(res2.lcg_html_path))
            self.assertTrue(res2.lcg_custom_js_path and os.path.isfile(res2.lcg_custom_js_path))
            self.assertTrue(res2.forms2_json_path and os.path.isfile(res2.forms2_json_path))
            merged_dash2 = json.loads(Path(res2.merged_dashboard_path).read_text(encoding="utf-8"))
            secs2 = merged_dash2["whoLabourCareGuide"]["sections"]
            self.assertIn("labourCareGuideInteractive", secs2)
            self.assertIn("labourCareGuideTable", secs2)

    def test_custom_display_control_ssh_deploy_centos_and_ubuntu_docker(self):
        for mode in ("centos", "docker"):
            execs = []
            privs = []
            uploads = {}
            mounts = [{"Type": "bind", "Source": "/opt/emr/config", "Destination": "/etc/bahmni_config", "RW": True}]
            target_clin = Ssh.DEFAULT_CLINICAL_DIR if mode == "centos" else "/opt/emr/config/openmrs/apps/clinical"

            class FakeSSH:
                def __init__(self, *a, **kw): pass
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read_file(self, p): return "'use strict';\n// existing\n" if p.endswith("customControl.js") else None
                def upload_file(self, lp, rp): uploads[rp] = Path(lp).read_text(encoding="utf-8")
                def exec(self, cmd, **kw):
                    execs.append(cmd)
                    if "HAS_DOCKER=" in cmd:
                        return 0, "HOST=ubuntu-emr\nUID_NUM=1000\nHAS_DOCKER=1\nDOCKER_OK=1\n", ""
                    if "UID_NUM=" in cmd:
                        return 0, "UID_NUM=0\nCAN_WRITE=1\nBACKUP_DIR=/root/bahmni_config_backup_ts/customDisplayControl\n", ""
                    if "BACKUP_DIR=" in cmd:
                        return 0, "BACKUP_DIR=/home/bmh/bahmni_config_backup_ts/customDisplayControl\n", ""
                    return 0, "", ""
                def exec_privileged(self, script, use_sudo=False):
                    privs.append((script, use_sudo))
                    if script == "true" or "docker ps -q >/dev/null" in script:
                        return 0, "", ""
                    if "docker inspect --format" in script:
                        return 0, f"/bahmni-proxy\tbahmni/proxy:latest\t[]\n/openmrs\tbahmni/openmrs:latest\t{json.dumps(mounts)}\n", ""
                    if "HIT\\t" in script:
                        return (0, f"HIT\t0\t{target_clin}\t1024\t512\t1\n", "") if target_clin in script else (0, "", "")
                    if "__IMNID_CACHE_OK__" in script:
                        return 0, "CACHE_FLUSHED=bahmni-proxy\n", ""
                    return 0, "", ""

            with tempfile.TemporaryDirectory() as td, patch.object(Ssh, "_SSHClient", FakeSSH):
                cmap = LCG.resolve_lcg_concept_map()
                js_p = Path(td) / "customControl.js"
                html_p = Path(td) / "whoLabourCareGuide.html"
                js_txt, _ = LCG.merge_custom_control_js(None, cmap)
                js_p.write_text(js_txt, encoding="utf-8")
                html_p.write_text(LCG.render_lcg_html_template(), encoding="utf-8")

                fetched, _ = Ssh.fetch_custom_display_control_via_ssh(
                    "172.16.75.128", "root" if mode == "centos" else "bmh", "pw",
                    remote_clinical_dir=Ssh.DEFAULT_CLINICAL_DIR if mode == "centos" else "/auto",
                    deployment_type=mode,
                )
                self.assertIn("existing", fetched["js/customControl.js"] or "")

                dep = Ssh.deploy_custom_display_control_via_ssh(
                    "172.16.75.128", "root" if mode == "centos" else "bmh", "pw",
                    files={"js/customControl.js": str(js_p), "views/whoLabourCareGuide.html": str(html_p)},
                    remote_clinical_dir=Ssh.DEFAULT_CLINICAL_DIR if mode == "centos" else "/auto",
                    deployment_type=mode,
                )
                self.assertTrue(dep["ok"])
                self.assertEqual(dep["deployment_type"], mode)
                self.assertIn("js/customControl.js", dep["deployed_files"])
                self.assertIn("views/whoLabourCareGuide.html", dep["deployed_files"])
                if mode == "centos":
                    self.assertEqual(dep["remote_custom_dir"], "/var/www/bahmni_config/openmrs/apps/customDisplayControl")
                    self.assertFalse(any("docker " in c for c in execs))
                    self.assertFalse(any(u for _, u in privs))
                    self.assertTrue(any("restorecon" in s for s, _ in privs))
                else:
                    self.assertEqual(dep["remote_custom_dir"], "/opt/emr/config/openmrs/apps/customDisplayControl")
                    self.assertEqual(dep["proxy_cache_flushed"], ["bahmni-proxy"])


if __name__ == "__main__":
    unittest.main()
