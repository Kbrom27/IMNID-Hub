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
            self.assertTrue(merged_dash["whoLabourCareGuide"].get("displayByDefault"))
            lcg_sec = merged_dash["whoLabourCareGuide"]["sections"]["labourCareGuideInteractive"]
            self.assertEqual(lcg_sec["type"], "custom")
            self.assertIn("<who-labour-care-guide", lcg_sec["config"]["template"])
            self.assertIn("patient='patient'", lcg_sec["config"]["template"])
            self.assertEqual(lcg_sec["config"]["conceptMap"]["urine_acetone"]["uuid"], "89abf10f-7ef9-5bbb-bd84-72d385c6c9a4")
            # Native Observations table: LCG Observation is a nested container -> keep allowAddMore=True, isTabular=False;
            # enable isTabular=True on its 6 flat leaf sub-sections + disableAddNotes=True on leaf cells!
            merged_app1 = json.loads(Path(res1.merged_app_path).read_text(encoding="utf-8"))
            ui1 = merged_app1["config"]["conceptSetUI"]
            self.assertFalse(ui1["LCG Observation"].get("isTabular"))
            self.assertTrue(ui1["LCG Observation"].get("allowAddMore"))
            for sub in ("LCG Supportive Care", "LCG Baby", "LCG Woman", "LCG Labour Progress", "LCG Medication", "LCG Shared Decision-Making"):
                self.assertEqual(ui1[sub], {"isTabular": True})
            self.assertTrue(ui1["LCG Companion"].get("dropdown"))
            self.assertTrue(ui1["LCG Companion"].get("disableAddNotes"))
            # Verify embedded LCG HTML template fixes (<colgroup>, stage header !important, modal h4 white !important)
            lcg_html_txt = Path(res1.lcg_html_path).read_text(encoding="utf-8")
            self.assertIn("<colgroup>", lcg_html_txt)
            self.assertIn("th.imnid-lcg-stage-hdr-1", lcg_html_txt)
            self.assertIn(".imnid-lcg-modal-hdr h4", lcg_html_txt)
            self.assertIn("color: #ffffff !important;", lcg_html_txt)
            # Verify AngularJS 1.4.9 datefmt fix: toLocalInputValue returns a Date object (not a string!)
            lcg_js_txt = Path(res1.lcg_custom_js_path).read_text(encoding="utf-8")
            self.assertIn("dt.setSeconds(0, 0);", lcg_js_txt)
            self.assertIn("return dt;", lcg_js_txt)
            self.assertTrue(res1.forms2_import_paths and os.path.isfile(res1.forms2_import_paths[0]))
            f2_env = json.loads(Path(res1.forms2_import_paths[0]).read_text(encoding="utf-8"))
            self.assertIn("formJson", f2_env)
            self.assertIn("translations", f2_env)
            inner_val = json.loads(f2_env["formJson"]["resources"][0]["value"])
            self.assertEqual(inner_val["formDefVersion"], 2.0)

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
                self.assertTrue(any("chmod 0755" in s for s, _ in privs))

    def test_generic_tabular_form_interactive_html_native_isTabular_forms2_and_node_engine(self):
        from backend.modules.concepts import bahmni_tabular_builder as TB

        existing_app = json.dumps({"id": "bahmni.clinical", "config": {"conceptSetUI": {"Vitals": {"required": True}}}})
        existing_dash = json.dumps({"general": {"title": "General", "displayByDefault": True, "displayOrder": 0, "sections": {}}})
        # Pre-existing customControl.js that ALREADY has both a hospital control AND WHO LCG!
        existing_cdc, _ = LCG.merge_custom_control_js(
            "'use strict';\n// Hospital custom directive\n",
            LCG.resolve_lcg_concept_map(),
            template_version="v_lcg",
        )

        with tempfile.TemporaryDirectory() as td:
            pkg = Path(td) / "FluidChart"
            pkg.mkdir(parents=True)
            # 1-level flat custom tabular form (NO config/ folder and NOT in CM-13's 23 IMNID names!)
            (pkg / "concepts.csv").write_text(
                "uuid,name,description,class,shortname,reference-term-source,reference-term-code,"
                "reference-term-relationship,datatype,units,High Normal,Low Normal,answer.1,answer.2\n"
                "33333333-3333-5333-8333-333333333301,Route Oral,FB,Misc,Oral,,,,N/A,,,,,\n"
                "33333333-3333-5333-8333-333333333302,Route IV,FB,Misc,IV,,,,N/A,,,,,\n"
                "33333333-3333-5333-8333-333333333303,FB Observation Time,FB,Misc,Time,,,,Datetime,,,,,\n"
                "33333333-3333-5333-8333-333333333304,FB Intake ml,FB,Misc,Intake,,,,Numeric,mL,2500,500,,\n"
                "33333333-3333-5333-8333-333333333305,FB Output ml,FB,Misc,Output,,,,Numeric,mL,2000,300,,\n"
                "33333333-3333-5333-8333-333333333306,FB Route,FB,Misc,Route,,,,Coded,,,,Route Oral,Route IV\n",
                encoding="utf-8",
            )
            (pkg / "concept_sets.csv").write_text(
                "uuid,name,description,class,shortname,reference-term-source,reference-term-code,"
                "reference-term-relationship,child.1,child.2,child.3,child.4\n"
                "44444444-4444-5444-8444-444444444401,Fluid Balance Chart,FB,ConvSet,Fluid Balance Chart,,,,"
                "FB Observation Time,FB Intake ml,FB Output ml,FB Route\n",
                encoding="utf-8",
            )

            out_dir = Path(td) / "out_generic"
            res = TI.run_tabular_import(
                folder=str(pkg),
                out_dir=str(out_dir),
                apply=False,
                config_only=False,
                table_widget_mode="interactive_html",
                dashboard_tab_placement="dedicated",
                existing_app_text=existing_app,
                existing_dashboard_text=existing_dash,
                existing_custom_control_js=existing_cdc,
            )
            self.assertEqual(res.exit_code, 0)
            # 1. Auto-wrapped flat form into inner repeating Section set
            self.assertEqual(res.wrapped_row_sets, ["Fluid Balance Chart Section"])

            # 2. app.json enables native Bahmni isTabular + allowAddMore on flat row set + compact dropdown & disableAddNotes
            merged_app = json.loads(Path(res.merged_app_path).read_text(encoding="utf-8"))
            ui = merged_app["config"]["conceptSetUI"]
            self.assertEqual(ui["Fluid Balance Chart Section"], {"isTabular": True, "allowAddMore": True})
            self.assertEqual(ui["FB Route"], {"disableAddNotes": True, "dropdown": True})
            self.assertTrue(ui["FB Intake ml"].get("disableAddNotes"))

            # 3. dashboard.json creates VISIBLE dedicated tab (displayByDefault: true) with <imnid-tabular-form>
            merged_dash = json.loads(Path(res.merged_dashboard_path).read_text(encoding="utf-8"))
            self.assertIn("fluidBalanceChart", merged_dash)
            self.assertTrue(merged_dash["fluidBalanceChart"]["displayByDefault"])
            sec = merged_dash["fluidBalanceChart"]["sections"]["fluidBalanceChartInteractive"]
            self.assertEqual(sec["type"], "custom")
            self.assertIn("<imnid-tabular-form", sec["config"]["template"])
            schema = sec["config"]["tableSchema"]
            self.assertEqual(schema["formName"], "Fluid Balance Chart")
            self.assertEqual(schema["rowSetName"], "Fluid Balance Chart Section")
            self.assertEqual(len(schema["columns"]), 4)

            # 4. customControl.js preserves Hospital + WHO LCG + adds <imnid-tabular-form> cleanly & passes Node.js VM test
            self.assertTrue(res.tabular_html_path and os.path.isfile(res.tabular_html_path))
            self.assertTrue(res.custom_control_js_path and os.path.isfile(res.custom_control_js_path))
            cdc_txt = Path(res.custom_control_js_path).read_text(encoding="utf-8")
            self.assertIn("Hospital custom directive", cdc_txt)
            self.assertIn(LCG.LCG_CONTROL_START_MARKER, cdc_txt)
            self.assertIn(TB.TABULAR_CONTROL_START_MARKER, cdc_txt)

            chk = subprocess.run(["node", "--check", res.custom_control_js_path], capture_output=True, text=True, timeout=15)
            self.assertEqual(chk.returncode, 0, msg=f"Node --check failed: {chk.stderr}")

            schema_file = Path(td) / "schema.json"
            schema_file.write_text(json.dumps(schema), encoding="utf-8")
            node_driver = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const schema = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ctx = { globalThis: {} };
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(code, ctx);
const eng = ctx.__IMNID_TABULAR_ENGINE__;
const byName = Object.fromEntries(schema.columns.map(c => [c.name, c]));
const obsTree = [
  {
    uuid: 'root-obs-1',
    concept: { uuid: schema.formUuid, name: { name: schema.formName } },
    groupMembers: [
      {
        uuid: 'row-obs-1',
        obsDatetime: '2026-12-13T08:00:00.000+0000',
        concept: { uuid: schema.rowSetUuid, name: { name: schema.rowSetName } },
        groupMembers: [
          { concept: { uuid: byName['FB Observation Time'].uuid, name: { name: 'FB Observation Time' } }, value: '2026-12-13T08:00:00.000+0000' },
          { concept: { uuid: byName['FB Intake ml'].uuid, name: { name: 'FB Intake ml' } }, value: 3200 },
          { concept: { uuid: byName['FB Output ml'].uuid, name: { name: 'FB Output ml' } }, value: 200 },
          { concept: { uuid: byName['FB Route'].uuid, name: { name: 'FB Route' } }, value: { uuid: '33333333-3333-5333-8333-333333333302', display: 'Route IV' } }
        ]
      }
    ]
  }
];
const parsed = eng.parseObsTreeToTabularData(obsTree, schema);
console.log(JSON.stringify({
  count: parsed.entries.length,
  intakeDisp: parsed.entries[0].display[byName['FB Intake ml'].key],
  routeDisp: parsed.entries[0].display[byName['FB Route'].key],
  alertKeys: Object.keys(parsed.entries[0].alerts).sort()
}));
"""
            run = subprocess.run(["node", "-e", node_driver, res.custom_control_js_path, str(schema_file)], capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, msg=f"Node execution failed: {run.stderr}")
            out = json.loads(run.stdout.strip())
            self.assertEqual(out["count"], 1)
            self.assertEqual(out["intakeDisp"], "3200")
            self.assertEqual(out["routeDisp"], "IV")
            self.assertEqual(len(out["alertKeys"]), 2)  # Intake > 2500 and Output < 300

            # 5. Valid Forms 2.0 import envelope generated for non-LCG form too!
            self.assertTrue(res.forms2_import_paths and os.path.isfile(res.forms2_import_paths[0]))
            f2_env = json.loads(Path(res.forms2_import_paths[0]).read_text(encoding="utf-8"))
            self.assertIn("formJson", f2_env)
            inner = json.loads(f2_env["formJson"]["resources"][0]["value"])
            self.assertEqual(inner["formDefVersion"], 2.0)

            # 6. Config-Only mode ALSO works for non-LCG package with NO config/ folder!
            out_co = Path(td) / "out_generic_config_only"
            res_co = TI.run_tabular_import(
                folder=str(pkg),
                out_dir=str(out_co),
                apply=False,
                config_only=True,
                table_widget_mode="interactive_html",
                dashboard_tab_placement="dedicated",
                existing_app_text=existing_app,
                existing_dashboard_text=existing_dash,
                existing_custom_control_js=existing_cdc,
            )
            self.assertEqual(res_co.exit_code, 0)
            self.assertTrue(res_co.merged_app_path and os.path.isfile(res_co.merged_app_path))
            self.assertTrue(res_co.merged_dashboard_path and os.path.isfile(res_co.merged_dashboard_path))
            self.assertTrue(res_co.custom_control_js_path and os.path.isfile(res_co.custom_control_js_path))

    def test_forms2_auto_publish_success_and_graceful_404(self):
        from backend.modules.concepts import bahmni_tabular_builder as TB

        cmap = LCG.resolve_lcg_concept_map()
        env, _, _ = LCG.build_lcg_forms2_import_bundle(cmap)

        # Case 1: Bahmni server WITH Form Builder (/bahmniie) -> publishes cleanly
        calls = []
        def fake_req(url, user, pw, *, method="GET", payload=None, timeout=20, insecure=True):
            calls.append((method, url))
            if method == "GET" and "/form?" in url:
                return 200, {"results": []}, ""
            if method == "POST" and url.endswith("/form"):
                return 201, {"uuid": "form-uuid-123", "version": "1"}, ""
            if method == "POST" and url.endswith("/bahmniie/form/save"):
                return 200, {"form": {"uuid": "form-uuid-123", "version": "1"}}, ""
            if method == "POST" and url.endswith("/bahmniie/form/saveTranslation"):
                return 200, {}, ""
            if method == "POST" and "/bahmniie/form/publish?" in url:
                return 200, {}, ""
            return 404, None, "HTTP 404"

        with patch.object(TB, "_rest_request_json", side_effect=fake_req):
            pub = TB.publish_forms2_to_bahmni("https://172.16.75.128/openmrs", "superman", "Admin123", env)
        self.assertTrue(pub["published"])
        self.assertEqual(pub["form_uuid"], "form-uuid-123")
        self.assertTrue(any("/bahmniie/form/publish?formUuid=form-uuid-123" in u for _, u in calls))

        # Case 2: Bahmni server WITHOUT /bahmniie -> graceful non-fatal return
        def fake_req_404(url, user, pw, *, method="GET", payload=None, timeout=20, insecure=True):
            if method == "GET" and "/form?" in url:
                return 200, {"results": []}, ""
            if method == "POST" and url.endswith("/form"):
                return 201, {"uuid": "form-uuid-404", "version": "1"}, ""
            return 404, None, "HTTP 404: Not Found"

        with patch.object(TB, "_rest_request_json", side_effect=fake_req_404):
            pub2 = TB.publish_forms2_to_bahmni("https://172.16.75.128/openmrs", "superman", "Admin123", env)
        self.assertFalse(pub2["published"])
        self.assertIn("not installed", pub2["reason"])

    def test_live_consultation_obs_conversion_and_decorator_node_vm(self):
        """Verify live Bahmni 0.93 Consultation -> Observations conversion (ObservationNode,
        TabularObservations + hidden duplicate siblings, coded shortName answers, partial
        unsaved rows without time, empty/voided rows) AND single conceptSetDirective decorator."""
        from backend.modules.concepts import bahmni_tabular_builder as TB

        cmap = LCG.resolve_lcg_concept_map()
        js_lcg, _ = LCG.merge_custom_control_js(None, cmap, template_version="20261214_obs")
        schema_a = {
            "title": "APH Chart",
            "formName": "APH CHART",
            "formUuid": "aaaa-1111",
            "rowSetName": "APH CHART Section",
            "rowSetUuid": "aaaa-2222",
            "timeColumnKey": "obs_time",
            "defaultOrientation": "rows",
            "headerFields": [],
            "columns": [
                {"key": "obs_time", "name": "Obs Time", "shortName": "Time", "uuid": "aaaa-3333", "datatype": "Datetime"},
                {"key": "bp_sys", "name": "Systolic BP", "shortName": "SBP", "uuid": "aaaa-4444", "datatype": "Numeric", "hiNormal": 139, "lowNormal": 80},
            ],
        }
        schema_b = {
            "title": "Preeclampsia Chart",
            "formName": "PREECLAMPSIA CHART",
            "formUuid": "bbbb-1111",
            "rowSetName": "PREECLAMPSIA CHART Section",
            "rowSetUuid": "bbbb-2222",
            "timeColumnKey": "obs_time",
            "defaultOrientation": "rows",
            "headerFields": [],
            "columns": [
                {"key": "obs_time", "name": "Obs Time", "shortName": "Time", "uuid": "bbbb-3333", "datatype": "Datetime"},
            ],
        }
        # Merge schema A, then merge schema B -> BOTH must persist in customControl.js!
        js_both, _ = TB.merge_tabular_custom_control_js(js_lcg, template_version="20261214_obs", schemas=[schema_a])
        js_both, _ = TB.merge_tabular_custom_control_js(js_both, template_version="20261214_obs", schemas=[schema_b])

        with tempfile.TemporaryDirectory() as td:
            js_path = Path(td) / "customControl.js"
            js_path.write_text(js_both, encoding="utf-8")
            chk = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True, timeout=15)
            self.assertEqual(chk.returncode, 0, msg=f"Node --check failed: {chk.stderr}")

            node_script = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');

// Mock AngularJS modules to confirm conceptSetDirective decorator installs ONCE
const decorated = [];
const directives = [];
const modules = {};
const angularMock = {
  copy: (x) => JSON.parse(JSON.stringify(x)),
  extend: Object.assign,
  module: (name) => {
    if (!modules[name]) {
      modules[name] = {
        directive: (dname, fn) => { directives.push(name + ':' + dname); return modules[name]; },
        config: (arr) => {
          const fn = arr[arr.length - 1];
          fn({ decorator: (t, darr) => { decorated.push(name + ':' + t); } });
          return modules[name];
        }
      };
    }
    return modules[name];
  }
};

const ctx = { globalThis: {}, window: {}, angular: angularMock };
ctx.globalThis = ctx;
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(code, ctx);

const lcgEng = ctx.__IMNID_LCG_ENGINE__;
const conv = ctx.__IMNID_CONVERT_LIVE_OBS__;
const c = lcgEng.concepts;

// Simulate a live Bahmni 0.93 rootObservation with:
// - ObservationNode (FHR baseline)
// - TabularObservations + hidden raw duplicate sibling (Supportive Care)
// - Coded shortName values (Supine, Posterior, Active first stage)
// - Hour 2 partial live row WITHOUT Time filled yet (FHR=175 -> alert, must stay AFTER Hour 1)
// - Empty untouched Hour 3 (must be ignored)
// - Voided Hour 4 (must be ignored)
const suppRaw = {
  hidden: true,
  concept: { uuid: c.sec_supportive.uuid, name: c.sec_supportive.name },
  groupMembers: [
    { concept: { uuid: c.companion.uuid, name: c.companion.name }, value: { shortName: 'Yes', displayString: 'Yes' } },
    { concept: { uuid: c.posture.uuid, name: c.posture.name }, value: { shortName: 'Supine', displayString: 'Supine' } }
  ]
};
const liveRoot = {
  uuid: 'live-root-1',
  concept: { uuid: c.root_form.uuid, name: c.root_form.name },
  groupMembers: [
    { concept: { uuid: c.parity.uuid, name: c.parity.name }, value: 3 },
    { concept: { uuid: c.labour_onset.uuid, name: c.labour_onset.name }, value: '2026-12-14 00:53:00' },
    {
      concept: { uuid: c.obs_group.uuid, name: c.obs_group.name },
      groupMembers: [
        { concept: { uuid: c.obs_time.uuid, name: c.obs_time.name }, value: '2026-12-14 00:53:00' },
        { concept: { uuid: c.stage_of_labour.uuid, name: c.stage_of_labour.name }, value: { shortName: 'Active first stage' } },
        suppRaw,
        { isTabularObs: true, rows: [{ obsGroup: suppRaw }] },
        {
          concept: { uuid: c.sec_baby.uuid, name: c.sec_baby.name },
          groupMembers: [
            { isObservationNode: true, concept: { uuid: c.fhr_baseline.uuid, name: c.fhr_baseline.name }, primaryObs: { concept: { uuid: c.fhr_baseline.uuid, name: c.fhr_baseline.name }, value: 120 } },
            { concept: { uuid: c.fetal_position.uuid, name: c.fetal_position.name }, value: { shortName: 'Posterior' } }
          ]
        },
        {
          concept: { uuid: c.sec_progress.uuid, name: c.sec_progress.name },
          groupMembers: [
            { concept: { uuid: c.cervix.uuid, name: c.cervix.name }, value: 6 },
            { concept: { uuid: c.descent.uuid, name: c.descent.name }, value: 4 }
          ]
        }
      ]
    },
    {
      concept: { uuid: c.obs_group.uuid, name: c.obs_group.name },
      groupMembers: [
        { concept: { uuid: c.obs_time.uuid, name: c.obs_time.name }, value: null },
        {
          concept: { uuid: c.sec_baby.uuid, name: c.sec_baby.name },
          groupMembers: [
            { isObservationNode: true, concept: { uuid: c.fhr_baseline.uuid, name: c.fhr_baseline.name }, primaryObs: { concept: { uuid: c.fhr_baseline.uuid, name: c.fhr_baseline.name }, value: 175 } }
          ]
        }
      ]
    },
    {
      concept: { uuid: c.obs_group.uuid, name: c.obs_group.name },
      groupMembers: [
        { concept: { uuid: c.obs_time.uuid, name: c.obs_time.name }, value: '' }
      ]
    },
    {
      voided: true,
      concept: { uuid: c.obs_group.uuid, name: c.obs_group.name },
      groupMembers: [
        { concept: { uuid: c.fhr_baseline.uuid, name: c.fhr_baseline.name }, value: 99 }
      ]
    }
  ]
};

const converted = conv(liveRoot);
const parsed = lcgEng.parseObsTreeToLcgData([converted], c);
console.log(JSON.stringify({
  registryKinds: (ctx.__IMNID_OBS_TABLE_REGISTRY__ || []).map(x => x.kind + ':' + x.title),
  decorated: decorated,
  parity: parsed.header.parity,
  entryCount: parsed.entries.length,
  hr1Posture: parsed.entries[0].display.posture,
  hr1Fhr: parsed.entries[0].display.fhr_baseline,
  hr1Pos: parsed.entries[0].display.fetal_position,
  hr1Cervix: parsed.entries[0].values.cervix,
  hr1Alerts: Object.keys(parsed.entries[0].alerts).sort(),
  hr2Fhr: parsed.entries[1].display.fhr_baseline,
  hr2Alerts: Object.keys(parsed.entries[1].alerts).sort()
}));
"""
            run = subprocess.run(["node", "-e", node_script, str(js_path)], capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, msg=f"Node live obs test failed: {run.stderr}")
            out = json.loads(run.stdout.strip())
            self.assertEqual(out["decorated"], ["bahmni.common.conceptSet:conceptSetDirective"])
            self.assertIn("lcg:WHO Labour Care Guide", out["registryKinds"])
            self.assertIn("tabular:APH Chart", out["registryKinds"])
            self.assertIn("tabular:Preeclampsia Chart", out["registryKinds"])
            self.assertEqual(out["parity"], 3)
            self.assertEqual(out["entryCount"], 2)  # Hour 1 + partial Hour 2; empty Hour 3 & voided Hour 4 excluded!
            self.assertEqual(out["hr1Posture"], "SP")
            self.assertEqual(out["hr1Fhr"], "120")
            self.assertEqual(out["hr1Pos"], "P")
            self.assertEqual(out["hr1Cervix"], 6)
            self.assertEqual(out["hr1Alerts"], ["fetal_position", "posture"])
            self.assertEqual(out["hr2Fhr"], "175")
            self.assertEqual(out["hr2Alerts"], ["fhr_baseline"])

    def test_observations_only_placement_keeps_dashboard_clean_and_cleans_stale_tabs(self):
        from backend.modules.concepts import bahmni_tabular_importer as TI

        lcg_dir = Path("/home/kbrom/Documents/WHO_LCG_Bahmni/LCG")
        if not lcg_dir.is_dir():
            self.skipTest("LCG sample directory not present")

        existing_app = json.dumps({"id": "bahmni.clinical", "config": {"conceptSetUI": {}}})
        fresh_dash = json.dumps({"general": {"translationKey": "DASHBOARD_TAB_GENERAL_KEY", "sections": {}}})

        with tempfile.TemporaryDirectory() as td:
            # 1. Fresh VM with dashboard_tab_placement="observations": NO external tab added to dashboard.json
            res1 = TI.run_tabular_import(
                folder=str(lcg_dir),
                out_dir=str(Path(td) / "fresh"),
                apply=False,
                config_only=False,
                table_widget_mode="interactive_html",
                dashboard_tab_placement="observations",
                existing_app_text=existing_app,
                existing_dashboard_text=fresh_dash,
            )
            self.assertEqual(res1.exit_code, 0)
            self.assertIsNone(res1.merged_dashboard_path)
            self.assertTrue(res1.merged_app_path and os.path.isfile(res1.merged_app_path))
            self.assertTrue(res1.lcg_custom_js_path and os.path.isfile(res1.lcg_custom_js_path))

            # 2. Existing VM that previously had external whoLabourCareGuide tab: switching to "observations" cleans it!
            stale_dash = json.dumps({
                "general": {"translationKey": "DASHBOARD_TAB_GENERAL_KEY", "sections": {}},
                "whoLabourCareGuide": {
                    "dashboardName": "WHO Labour Care Guide",
                    "displayByDefault": True,
                    "sections": {
                        "labourCareGuideInteractive": {"type": "custom", "title": "WHO Labour Care Guide"}
                    },
                },
            })
            res2 = TI.run_tabular_import(
                folder=str(lcg_dir),
                out_dir=str(Path(td) / "clean_stale"),
                apply=False,
                config_only=True,
                table_widget_mode="interactive_html",
                dashboard_tab_placement="observations",
                existing_app_text=existing_app,
                existing_dashboard_text=stale_dash,
            )
            self.assertEqual(res2.exit_code, 0)
            self.assertTrue(res2.merged_dashboard_path and os.path.isfile(res2.merged_dashboard_path))
            cleaned = json.loads(Path(res2.merged_dashboard_path).read_text(encoding="utf-8"))
            self.assertNotIn("whoLabourCareGuide", cleaned)
            self.assertIn("general", cleaned)

    def test_rest_request_attaches_ssl_context_for_http_redirects_when_insecure(self):
        """Ensure http:// URLs that redirect to https:// self-signed servers still receive an unverified SSLContext."""
        from backend.modules.concepts import bahmni_tabular_builder as TB

        captured = {}

        class _FakeResp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return b'{"results": []}'

        def fake_urlopen(req, timeout=20, context=None):
            captured["context"] = context
            return _FakeResp()

        with patch.object(TB.urllib.request, "urlopen", side_effect=fake_urlopen):
            st, data, err = TB._rest_request_json("http://172.16.75.128/openmrs/ws/rest/v1/form", "u", "p", insecure=True)
        self.assertEqual(st, 200)
        self.assertEqual(err, "")
        self.assertIsNotNone(captured["context"])


if __name__ == "__main__":
    unittest.main()
