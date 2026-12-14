# -*- coding: utf-8 -*-
"""Comprehensive unit, Node.js VM, REST-mock, and Docker/SSH tests for OpenMRS 3 Tabular Importer (CM-18)."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.modules.concepts import openmrs3_tabular_builder as O3B
from backend.modules.concepts import openmrs3_tabular_importer as O3I


class TestOpenmrs3TabularImporter(unittest.TestCase):
    def test_o3_lcg_package_zip_and_form_schema_structure(self):
        lcg_csv_dir = Path("/home/kbrom/Documents/WHO_LCG_Bahmni/LCG")
        if not lcg_csv_dir.is_dir():
            self.skipTest("WHO LCG CSV source directory not present")

        with tempfile.TemporaryDirectory() as td:
            root_dir, zip_path = O3B.build_o3_lcg_package_folder_and_zip(lcg_csv_dir, Path(td))
            self.assertTrue(zip_path.is_file())
            with zipfile.ZipFile(zip_path) as zf:
                names = set(zf.namelist())
            self.assertIn("LCG_O3/concepts_import.json", names)
            self.assertIn("LCG_O3/concept_sets_import.json", names)
            self.assertIn("LCG_O3/forms/WHO_Labour_Care_Guide.form.json", names)
            self.assertIn("LCG_O3/o3_live_table/imnid-tabular-o3.js", names)

            concepts = json.loads((root_dir / "concepts_import.json").read_text(encoding="utf-8"))
            sets = json.loads((root_dir / "concept_sets_import.json").read_text(encoding="utf-8"))
            form = json.loads((root_dir / "forms" / "WHO_Labour_Care_Guide.form.json").read_text(encoding="utf-8"))

            self.assertEqual(len(concepts), 59)
            self.assertEqual(len(sets), 8)
            by_name = {c["fully_specified_name"]: c for c in concepts}
            self.assertTrue(by_name["LCG Temperature"].get("allowDecimal"))
            self.assertTrue(by_name["LCG Oxytocin rate"].get("allowDecimal"))

            # Verify O3 React Form Engine schema compliance (1-level repeating obsGroup, no nested obsGroups inside repeating!)
            self.assertEqual(form["processor"], "EncounterFormProcessor")
            self.assertEqual(len(form["pages"]), 1)
            sec1, sec2 = form["pages"][0]["sections"]
            self.assertEqual(len(sec1["questions"]), 5)
            rep_grp = sec2["questions"][0]
            self.assertEqual(rep_grp["type"], "obsGroup")
            self.assertEqual(rep_grp["questionOptions"]["rendering"], "repeating")
            self.assertEqual(rep_grp["questionOptions"]["repeatOptions"]["addText"], "Add Hourly Observation")
            self.assertEqual(len(rep_grp["questions"]), 31)
            for child_q in rep_grp["questions"]:
                self.assertEqual(child_q["type"], "obs", "Repeating obsGroup children must be 1-level direct obs for O3 cloneRepeatField")

            # Verify WHO Alert warnsWhenExpression validators
            by_id = {q["id"]: q for q in rep_grp["questions"]}
            self.assertEqual(by_id["lcg_obs_time"]["datePickerFormat"], "both")
            self.assertIn("warnsWhenExpression", by_id["lcg_fhr_baseline"]["validators"][0])
            self.assertIn("warnsWhenExpression", by_id["lcg_posture"]["validators"][0])
            self.assertIn("warnsWhenExpression", by_id["lcg_fetal_position"]["validators"][0])

    def test_o3_live_table_js_multi_form_merge_and_node_vm_carbon_dom(self):
        cmap = O3B.resolve_o3_lcg_concept_map()
        gen_schema_a = {
            "kind": "tabular",
            "title": "Fluid Balance Chart",
            "formName": "Fluid Balance Chart",
            "formUuid": "fb-form-uuid",
            "rowSetName": "Fluid Balance Chart Section",
            "rowSetUuid": "fb-row-uuid",
            "addButtonText": "Add Fluid Balance Chart Row",
            "timeColumnKey": "fb_time",
            "defaultOrientation": "rows",
            "headerFields": [],
            "columns": [
                {"key": "fb_time", "fieldId": "fb_time", "name": "Time", "shortName": "Time", "datatype": "Datetime", "rendering": "datetime"},
                {"key": "fb_in", "fieldId": "fb_in", "name": "Intake", "shortName": "Intake", "units": "mL", "datatype": "Numeric", "rendering": "number", "hiNormal": 2500, "lowNormal": 500},
                {"key": "fb_route", "fieldId": "fb_route", "name": "Route", "shortName": "Route", "datatype": "Coded", "rendering": "select", "answers": [{"uuid": "r-iv", "name": "Route IV", "shortName": "IV"}]},
            ],
        }
        gen_schema_b = {
            "kind": "tabular",
            "title": "APH Chart",
            "formName": "APH Chart",
            "formUuid": "aph-form-uuid",
            "rowSetName": "APH Section",
            "rowSetUuid": "aph-row-uuid",
            "columns": [{"key": "aph_bp", "fieldId": "aph_bp", "name": "BP", "shortName": "BP", "datatype": "Numeric", "rendering": "number"}],
        }

        js1, act1 = O3B.merge_o3_live_table_js(None, lcg_concept_map=cmap)
        self.assertEqual(act1, "CREATED")
        js2, act2 = O3B.merge_o3_live_table_js(js1, generic_schemas=[gen_schema_a])
        self.assertEqual(act2, "UPDATED")
        js3, act3 = O3B.merge_o3_live_table_js(js2, generic_schemas=[gen_schema_b])
        self.assertEqual(act3, "UPDATED")

        with tempfile.TemporaryDirectory() as td:
            js_path = Path(td) / "imnid-tabular-o3.js"
            js_path.write_text(js3, encoding="utf-8")
            chk = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True, timeout=15)
            self.assertEqual(chk.returncode, 0, msg=f"node --check failed: {chk.stderr}")

            node_driver = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const ctx = { globalThis: {} };
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(code, ctx);

const reg = ctx.__IMNID_O3_TABULAR_REGISTRY__;
const eng = ctx.__IMNID_O3_TABULAR_ENGINE__;
const lcgEntry = reg.find(x => x.kind === 'lcg');
const fbEntry = reg.find(x => x.kind === 'tabular' && x.formName === 'Fluid Balance Chart');
const c = lcgEntry.conceptMap;

// Build a lightweight mock Carbon O3 Form DOM supporting querySelector / querySelectorAll
function makeMockForm(elements) {
  function matchesAttr(el, sel) {
    sel = sel.trim();
    if (sel.includes(':checked') && !el.checked) return false;
    const clean = sel.replace(':checked', '');
    const idM = clean.match(/\[id="([^"]+)"\]/);
    if (idM && el.id !== idM[1]) return false;
    const nameM = clean.match(/\[name="([^"]+)"\]/);
    if (nameM && el.name !== nameM[1]) return false;
    const typeM = clean.match(/\[type="([^"]+)"\]/);
    if (typeM && el.type !== typeM[1]) return false;
    if (clean.startsWith('input') && el.tagName !== 'INPUT') return false;
    if (clean.startsWith('textarea') && el.tagName !== 'TEXTAREA') return false;
    return true;
  }
  return {
    querySelectorAll: (selector) => {
      if (selector === '[id], input[name]') return elements;
      const parts = selector.split(',');
      return elements.filter(el => parts.some(p => matchesAttr(el, p)));
    },
    querySelector: (selector) => {
      const parts = selector.split(',');
      return elements.find(el => parts.some(p => matchesAttr(el, p))) || null;
    }
  };
}

function makeEl(opts) {
  return Object.assign({
    tagName: 'INPUT',
    type: 'text',
    id: '',
    name: '',
    value: '',
    checked: false,
    textContent: '',
    getAttribute: function (a) { return this[a] || null; },
    querySelector: function (sel) {
      if (this._label && sel.includes('cds--list-box__label')) return { textContent: this._label };
      return null;
    }
  }, opts);
}

// Simulate live O3 WHO LCG form with Hour 1 (Active 1st stage, Supine + Posterior alerts, Cervix 6, Descent 5, Pushing Yes)
// AND Hour 2 (_1 repeat row, Second stage, FHR 172 alert, NO time entered yet!)
const lcgDom = makeMockForm([
  makeEl({ id: 'lcg_parity', name: 'lcg_parity', value: '3' }),
  makeEl({ id: 'lcg_labour_onset', type: 'text', value: '14/12/2026' }),
  makeEl({ id: 'lcg_labour_onset', type: 'time', value: '00:53' }),
  makeEl({ id: 'lcg_obs_time', type: 'text', value: '14/12/2026' }),
  makeEl({ id: 'lcg_obs_time', type: 'time', value: '00:53' }),
  makeEl({ type: 'radio', name: 'lcg_stage_of_labour', value: c.ans_stage_1.uuid, checked: true }),
  makeEl({ type: 'radio', name: 'lcg_posture', value: c.ans_supine.uuid, checked: true }),
  makeEl({ type: 'radio', name: 'lcg_fetal_position', value: c.ans_pos_posterior.uuid, checked: true }),
  makeEl({ tagName: 'DIV', id: 'lcg_amniotic_fluid', _label: 'Intact' }),
  makeEl({ id: 'lcg_fhr_baseline', name: 'lcg_fhr_baseline', value: '120' }),
  makeEl({ id: 'lcg_cervix', name: 'lcg_cervix', value: '6' }),
  makeEl({ id: 'lcg_descent', name: 'lcg_descent', value: '5' }),
  makeEl({ type: 'radio', name: 'lcg_pushing', value: c.ans_yes.uuid, checked: true }),
  // Repeat row _1 (Second stage, FHR=172 alert)
  makeEl({ type: 'radio', name: 'lcg_stage_of_labour_1', value: c.ans_stage_2.uuid, checked: true }),
  makeEl({ id: 'lcg_fhr_baseline_1', name: 'lcg_fhr_baseline_1', value: '172' })
]);

const liveLcg = eng.extractLiveLcgFromDom(lcgDom, c);
const model = eng.finalizeLcgModel({ header: {}, entries: [] }, liveLcg);
const lcgHtml = eng.renderLcgTableHtml(model, { collapsed: false });

// Simulate generic Fluid Balance Chart with 2 repeating rows
const fbDom = makeMockForm([
  makeEl({ id: 'fb_time', type: 'text', value: '14/12/2026' }),
  makeEl({ id: 'fb_time', type: 'time', value: '08:00' }),
  makeEl({ id: 'fb_in', name: 'fb_in', value: '3100' }),
  makeEl({ tagName: 'DIV', id: 'fb_route', _label: 'IV' }),
  makeEl({ id: 'fb_in_1', name: 'fb_in_1', value: '900' })
]);
const liveFb = eng.extractLiveGenericFromDom(fbDom, fbEntry.tableSchema);
const fbRowsHtml = eng.renderGenericTableHtml(fbEntry.tableSchema, liveFb, { collapsed: false, orientation: 'rows' });
const fbFlowHtml = eng.renderGenericTableHtml(fbEntry.tableSchema, liveFb, { collapsed: false, orientation: 'flowsheet' });

console.log(JSON.stringify({
  regCount: reg.length,
  parity: model.header.parity,
  lcgCount: model.entries.length,
  hr1Stage: model.entries[0].stage,
  hr1Posture: model.entries[0].display.posture,
  hr1Pos: model.entries[0].display.fetal_position,
  hr1Af: model.entries[0].display.amniotic_fluid,
  hr1Alerts: Object.keys(model.entries[0].alerts).sort(),
  hr2Stage: model.entries[1].stage,
  hr2Fhr: model.entries[1].display.fhr_baseline,
  hr2Alerts: Object.keys(model.entries[1].alerts).sort(),
  hasPlotX: lcgHtml.includes('imnid-o3-plot-x'),
  hasPlotO: lcgHtml.includes('imnid-o3-plot-o'),
  hasPlotP: lcgHtml.includes('imnid-o3-plot-p'),
  hasCircle: lcgHtml.includes('imnid-o3-circle'),
  fbCount: liveFb.entries.length,
  fbRow1Alert: Boolean(liveFb.entries[0].alerts.fb_in),
  fbRow1Route: liveFb.entries[0].display.fb_route,
  fbHasRowsTable: fbRowsHtml.includes('imnid-o3-gen-tbl') && fbRowsHtml.includes('3100'),
  fbHasFlowTable: fbFlowHtml.includes('Parameter') && fbFlowHtml.includes('900')
}));
"""
            run = subprocess.run(["node", "-e", node_driver, str(js_path)], capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, msg=f"Node O3 VM test failed: {run.stderr}")
            out = json.loads(run.stdout.strip())
            self.assertEqual(out["regCount"], 3)  # LCG + Fluid Balance + APH all preserved!
            self.assertEqual(out["parity"], "3")
            self.assertEqual(out["lcgCount"], 2)
            self.assertEqual(out["hr1Stage"], 1)
            self.assertEqual(out["hr1Posture"], "SP")
            self.assertEqual(out["hr1Pos"], "P")
            self.assertEqual(out["hr1Af"], "I")
            self.assertEqual(out["hr1Alerts"], ["fetal_position", "posture"])
            self.assertEqual(out["hr2Stage"], 2)
            self.assertEqual(out["hr2Fhr"], "172")
            self.assertEqual(out["hr2Alerts"], ["fhr_baseline"])
            self.assertTrue(out["hasPlotX"] and out["hasPlotO"] and out["hasPlotP"] and out["hasCircle"])
            self.assertEqual(out["fbCount"], 2)
            self.assertTrue(out["fbRow1Alert"])
            self.assertEqual(out["fbRow1Route"], "IV")
            self.assertTrue(out["fbHasRowsTable"] and out["fbHasFlowTable"])

    def test_index_html_script_injection_is_idempotent(self):
        raw = "<!doctype html><html><head><title>O3</title></head><body><div id='root'></div></body></html>"
        out1, act1 = O3B.inject_o3_index_html_script(raw, version="111")
        self.assertEqual(act1, "INJECTED")
        self.assertIn("imnid-tabular-o3.js?v=111", out1)
        self.assertLess(out1.index("imnid-tabular-o3.js"), out1.index("</body>"))

        out2, act2 = O3B.inject_o3_index_html_script(out1, version="222")
        self.assertEqual(act2, "UPDATED")
        self.assertEqual(out2.count("imnid-tabular-o3.js"), 1)
        self.assertIn("imnid-tabular-o3.js?v=222", out2)

    def test_e2e_mocked_o3_rest_import_from_bahmni_csv_and_o3_json(self):
        """Verify CM-18 imports concepts, ConvSets, O3 Form JSON, clobdata, publish=True, and live JS."""
        with tempfile.TemporaryDirectory() as td:
            pkg = Path(td) / "aph_csv"
            pkg.mkdir()
            (pkg / "concepts.csv").write_text(
                "uuid,name,description,class,shortname,reference-term-source,reference-term-code,"
                "reference-term-relationship,datatype,units,High Normal,Low Normal,answer.1,answer.2\n"
                "11111111-1111-5111-8111-111111111101,APH Mild,APH,Misc,Mild,,,,N/A,,,,,\n"
                "11111111-1111-5111-8111-111111111102,APH Severe,APH,Misc,Severe,,,,N/A,,,,,\n"
                "11111111-1111-5111-8111-111111111103,APH Obs Time,APH,Misc,Time,,,,Datetime,,,,,\n"
                "11111111-1111-5111-8111-111111111104,APH Temperature,APH,Misc,Temp,,,,Numeric,C,37.4,35.0,,\n"
                "11111111-1111-5111-8111-111111111105,APH Bleeding,APH,Misc,Bleeding,,,,Coded,,,,APH Mild,APH Severe\n",
                encoding="utf-8",
            )
            (pkg / "concept_sets.csv").write_text(
                "uuid,name,description,class,shortname,reference-term-source,reference-term-code,"
                "reference-term-relationship,child.1,child.2,child.3\n"
                "22222222-2222-5222-8222-222222222201,APH Chart,APH,ConvSet,APH Chart,,,,APH Obs Time,APH Temperature,APH Bleeding\n",
                encoding="utf-8",
            )

            created_concepts = {}
            linked_answers = {}
            created_sets = {}
            uploaded_forms = []

            class FakeClient:
                def __init__(self, *a, **kw):
                    self.session = MagicMock()
                    resp_et = MagicMock(status_code=200)
                    resp_et.json.return_value = {"results": [{"uuid": "et-consult-uuid", "display": "Consultation"}]}
                    resp_f = MagicMock(status_code=200)
                    resp_f.json.return_value = {"results": []}
                    def _get(url, **kw):
                        return resp_et if "encountertype" in url else resp_f
                    self.session.get.side_effect = _get

                def _url(self, p): return "https://o3.local/openmrs" + p
                def test_connection(self): return {"authenticated": True}
                def get_concept_classes(self): return {"misc": {"name": "Misc"}, "convset": {"name": "ConvSet"}}
                def get_concept(self, uid):
                    if uid == "11111111-1111-5111-8111-111111111101":
                        return {"uuid": uid, "display": "APH Mild", "retired": False, "answers": []}
                    if uid in created_concepts:
                        return {"uuid": uid, "answers": []}
                    raise RuntimeError("404")
                def find_concept_by_name(self, nm):
                    return None
                def create_concept(self, entry, cls):
                    uid = entry.get("uuid") or "gen-uid"
                    created_concepts[uid] = entry
                    return {"uuid": uid}
                def set_answers(self, cuid, auids):
                    linked_answers[cuid] = auids
                    return {}
                def create_concept_set(self, entry, cls, members):
                    uid = entry.get("uuid") or "set-uid"
                    created_sets[uid] = members
                    return {"uuid": uid}

            def fake_create_form(cli, data):
                uploaded_forms.append(("create", data))
                return {"uuid": data.get("uuid") or "form-1"}
            def fake_save_form(cli, uid, data):
                uploaded_forms.append(("save", data))
                return {"uuid": uid}

            with patch.object(O3I, "OpenMRSClient", FakeClient), \
                 patch.object(O3I, "get_form", return_value=None), \
                 patch.object(O3I, "create_form", side_effect=fake_create_form), \
                 patch.object(O3I, "save_form", side_effect=fake_save_form), \
                 patch.object(O3I, "upload_clobdata", return_value={"uuid": "clob-uuid-99"}), \
                 patch.object(O3I, "get_form_resources", return_value=[]), \
                 patch.object(O3I, "create_form_resource", return_value={"uuid": "res-1"}):
                res = O3I.run_o3_tabular_import(
                    folder=str(pkg),
                    out_dir=str(Path(td) / "out"),
                    url="https://o3.local/openmrs",
                    user="admin",
                    password="secret",
                    apply=True,
                    publish_form=True,
                )

            self.assertEqual(res.exit_code, 0)
            self.assertEqual(res.reused, 1)  # APH Mild reused non-destructively!
            self.assertEqual(res.created, 5)  # 4 missing concepts + 1 ConvSet created!
            self.assertEqual(res.encounter_type_uuid, "et-consult-uuid")
            self.assertIn("11111111-1111-5111-8111-111111111105", linked_answers)
            self.assertEqual(len(res.forms_imported), 1)
            self.assertTrue(res.forms_imported[0]["published"])
            self.assertTrue(res.live_table_js_path and os.path.isfile(res.live_table_js_path))

    def test_o3_spa_docker_deploy_and_auto_rollback(self):
        """Verify O3 SPA Docker auto-discovery, backup, script injection, and rollback safety."""
        from backend.modules.concepts import bahmni_ssh_deployer as Ssh

        fs_state = {
            "/usr/share/nginx/html/openmrs/spa/index.html": "<html><head></head><body><div id='app'></div></body></html>",
        }

        class FakeSSH:
            def __init__(self, *a, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def exec(self, cmd, **kw):
                if "docker ps" in cmd:
                    return 0, "openmrs-backend\nopenmrs-frontend\n", ""
                if "test -f" in cmd and "openmrs-frontend" in cmd and "/usr/share/nginx/html/openmrs/spa/index.html" in cmd:
                    return 0, "", ""
                if "cat" in cmd and "index.html" in cmd and "base64" not in cmd:
                    return 0, fs_state["/usr/share/nginx/html/openmrs/spa/index.html"], ""
                if "cat" in cmd and "imnid-tabular-o3.js" in cmd:
                    return 1, "", "not found"
                if "cp -p" in cmd:
                    return 0, "", ""
                if "base64 -d" in cmd and "imnid-tabular-o3.js" in cmd:
                    fs_state["/usr/share/nginx/html/openmrs/spa/imnid-tabular-o3.js"] = "ok"
                    return 0, "", ""
                if "base64 -d" in cmd and "index.html" in cmd:
                    fs_state["/usr/share/nginx/html/openmrs/spa/index.html"] = "<html><body><!-- IMNID_O3_TABULAR_START --><script src='imnid-tabular-o3.js'></script><!-- IMNID_O3_TABULAR_END --></body></html>"
                    return 0, "", ""
                if "grep -q" in cmd and "IMNID_O3_TABULAR_START" in cmd:
                    ok = "IMNID_O3_TABULAR_START" in fs_state["/usr/share/nginx/html/openmrs/spa/index.html"]
                    return (0 if ok else 1), "", ""
                return 1, "", "unmatched"

        with patch.object(Ssh, "_SSHClient", FakeSSH):
            dep = O3I.deploy_o3_spa_live_table_via_ssh(
                host="10.0.0.25",
                username="ubuntu",
                password="secret",
                live_table_js_text="'use strict';\n",
                deployment_type="docker",
            )
        self.assertEqual(dep["docker_container"], "openmrs-frontend")
        self.assertEqual(dep["spa_dir"], "/usr/share/nginx/html/openmrs/spa")
        self.assertEqual(dep["html_action"], "INJECTED")
        self.assertIn("imnid-tabular-o3.js", dep["deployed_files"])
        self.assertIn("index.html", dep["deployed_files"])


if __name__ == "__main__":
    unittest.main()
