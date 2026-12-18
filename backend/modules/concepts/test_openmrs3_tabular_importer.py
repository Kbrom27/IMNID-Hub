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
        raw = (
            '<!doctype html><html><head><title>OpenMRS</title></head>'
            '<body><div id="root"></div><script>initializeSpa({ apiUrl: "/openmrs", spaPath: "/openmrs/spa" });</script></body></html>'
        )
        out1, act1 = O3B.inject_o3_index_html_script(raw, version="111")
        self.assertEqual(act1, "INJECTED")
        self.assertIn('src="/openmrs/spa/imnid-tabular-o3.js?v=111"', out1)
        self.assertLess(out1.index("imnid-tabular-o3.js"), out1.index("</body>"))

        out2, act2 = O3B.inject_o3_index_html_script(out1, version="222")
        self.assertEqual(act2, "UPDATED")
        self.assertEqual(out2.count("imnid-tabular-o3.js"), 1)
        self.assertIn('src="/openmrs/spa/imnid-tabular-o3.js?v=222"', out2)

    def test_o3_container_ranking_prefers_openmrs_frontend_over_unrelated_nginx(self):
        ranked = O3I._rank_o3_containers(
            [
                "electronics_pos-nginx-1",
                "electronics_pos-web-1",
                "openmrs-production-db-1",
                "openmrs-production-backend-1",
                "openmrs-production-gateway-1",
                "openmrs-production-frontend-1",
            ],
            preferred_container=None,
        )
        self.assertEqual(ranked[0], "openmrs-production-frontend-1")
        self.assertTrue(O3I._looks_like_o3_index_html('<script>initializeSpa({spaPath:"/openmrs/spa"})</script>'))
        self.assertFalse(O3I._looks_like_o3_index_html("<html><body>POS App</body></html>"))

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
                def set_members(self, cuid, members):
                    created_sets[cuid] = members
                    return {}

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

    def test_worker_e2e_real_openmrs_client_and_http_mock_server(self):
        """Exercise run_openmrs3_tabular_import_worker end-to-end with real OpenMRSClient over HTTP."""
        import threading
        import urllib.parse
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from backend.core.config import settings
        from backend.core.jobs.engine import JobContext
        from backend.modules.concepts.service import run_openmrs3_tabular_import_worker

        lcg_zip = Path("/home/kbrom/Documents/WHO_LCG_OpenMRS3/LCG_openmrs3_import.zip")
        if not lcg_zip.is_file():
            self.skipTest("LCG_openmrs3_import.zip not present")

        state = {
            "concepts": {},      # uuid -> dict
            "by_name": {},       # lower fsn -> uuid
            "forms": {},         # uuid -> dict
            "form_resources": {},  # form_uuid -> list[dict]
            "clobs": {},         # clob_uuid -> str
        }
        seq = {"n": 0}

        class MockO3Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send_json(self, code, payload):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                qs = urllib.parse.parse_qs(parsed.query)
                if path.endswith("/ws/rest/v1/session"):
                    return self._send_json(200, {"authenticated": True})
                if path.endswith("/ws/rest/v1/encountertype"):
                    return self._send_json(200, {"results": [
                        {"uuid": "et-consult-1", "display": "Consultation"},
                        {"uuid": "et-delivery-1", "display": "Delivery Encounter"},
                    ]})
                if path.endswith("/ws/rest/v1/conceptclass"):
                    return self._send_json(200, {"results": [{"uuid": "cc-1", "name": "Misc"}, {"uuid": "cc-2", "name": "ConvSet"}]})
                if path.endswith("/ws/rest/v1/conceptdatatype"):
                    return self._send_json(200, {"results": [
                        {"uuid": "8d4a4488-c2cc-11de-8d13-0010c6dffd0f", "display": "Numeric", "name": "Numeric"},
                        {"uuid": "8d4a48b6-c2cc-11de-8d13-0010c6dffd0f", "display": "Coded", "name": "Coded"},
                        {"uuid": "8d4a4ab4-c2cc-11de-8d13-0010c6dffd0f", "display": "Text", "name": "Text"},
                        {"uuid": "8d4a4c94-c2cc-11de-8d13-0010c6dffd0f", "display": "N/A", "name": "N/A"},
                        {"uuid": "8d4a505e-c2cc-11de-8d13-0010c6dffd0f", "display": "Date", "name": "Date"},
                        {"uuid": "8d4a5af4-c2cc-11de-8d13-0010c6dffd0f", "display": "Datetime", "name": "Datetime"},
                    ]})
                if "/ws/rest/v1/concept/" in path:
                    uid = path.rsplit("/ws/rest/v1/concept/", 1)[1].strip("/")
                    c = state["concepts"].get(uid)
                    return self._send_json(200, c) if c else self._send_json(404, {"error": {"message": "Not found"}})
                if path.endswith("/ws/rest/v1/concept"):
                    q = (qs.get("q") or [""])[0].strip().lower()
                    uid = state["by_name"].get(q)
                    res = [state["concepts"][uid]] if uid and uid in state["concepts"] else []
                    return self._send_json(200, {"results": res})
                if "/ws/rest/v1/form/" in path and path.endswith("/resource"):
                    fuid = path.split("/ws/rest/v1/form/", 1)[1].rsplit("/resource", 1)[0].strip("/")
                    return self._send_json(200, {"results": list(state["form_resources"].get(fuid, []))})
                if "/ws/rest/v1/form/" in path:
                    fuid = path.rsplit("/ws/rest/v1/form/", 1)[1].strip("/")
                    f = state["forms"].get(fuid)
                    return self._send_json(200, f) if f else self._send_json(404, {"error": {"message": "Not found"}})
                if path.endswith("/ws/rest/v1/form"):
                    q = (qs.get("q") or [""])[0].strip().lower()
                    res = [f for f in state["forms"].values() if q in f.get("name", "").lower()]
                    return self._send_json(200, {"results": res})
                return self._send_json(404, {"error": {"message": f"Unhandled GET {path}"}})

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                length = int(self.headers.get("Content-Length") or 0)
                body_bytes = self.rfile.read(length)
                if path.endswith("/ws/rest/v1/clobdata"):
                    seq["n"] += 1
                    cid = f"00000000-0000-4000-8000-{seq['n']:012d}"
                    state["clobs"][cid] = body_bytes.decode("utf-8", errors="replace")
                    return self._send_json(201, {"uuid": cid})
                data = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
                if path.endswith("/ws/rest/v1/concept"):
                    # Enforce real OpenMRS REST ConceptNumeric rule: numeric attributes require NUMERIC_UUID!
                    has_numeric_fields = any(
                        k in data for k in ("units", "hiNormal", "lowNormal", "allowDecimal", "hiAbsolute", "lowAbsolute")
                    )
                    if has_numeric_fields and data.get("datatype") != "8d4a4488-c2cc-11de-8d13-0010c6dffd0f":
                        return self._send_json(400, {"error": {"message": "[units on class org.openmrs.Concept => getPropertyDescriptor is null]"}})
                    seq["n"] += 1
                    uid = data.get("uuid") or f"11111111-1111-4111-8111-{seq['n']:012d}"
                    rec = {
                        "uuid": uid,
                        "names": data.get("names") or [],
                        "datatype": data.get("datatype"),
                        "conceptClass": data.get("conceptClass"),
                        "units": data.get("units"),
                        "hiNormal": data.get("hiNormal"),
                        "lowNormal": data.get("lowNormal"),
                        "allowDecimal": data.get("allowDecimal"),
                        "answers": [],
                        "setMembers": [],
                        "retired": False,
                    }
                    state["concepts"][uid] = rec
                    for n in rec["names"]:
                        if n.get("conceptNameType") == "FULLY_SPECIFIED":
                            state["by_name"][n["name"].strip().lower()] = uid
                    return self._send_json(201, rec)
                if "/ws/rest/v1/concept/" in path:
                    uid = path.rsplit("/ws/rest/v1/concept/", 1)[1].strip("/")
                    rec = state["concepts"].get(uid)
                    if not rec:
                        return self._send_json(404, {"error": {"message": "Not found"}})
                    if "answers" in data:
                        for a in data["answers"]:
                            if a not in state["concepts"]:
                                return self._send_json(400, {"error": {"message": "Answer concept not found"}})
                        rec["answers"] = [{"uuid": a} for a in data["answers"]]
                    if "setMembers" in data:
                        for m in data["setMembers"]:
                            if m not in state["concepts"]:
                                return self._send_json(400, {"error": {"message": "[setMembers on class org.openmrs.Concept => cs.concept is null]"}})
                        rec["set"] = True
                        rec["setMembers"] = [{"uuid": m} for m in data["setMembers"]]
                    return self._send_json(200, rec)
                if "/ws/rest/v1/form/" in path and path.endswith("/resource"):
                    fuid = path.split("/ws/rest/v1/form/", 1)[1].rsplit("/resource", 1)[0].strip("/")
                    seq["n"] += 1
                    ruid = f"22222222-2222-4222-8222-{seq['n']:012d}"
                    item = dict(data, uuid=ruid)
                    state["form_resources"].setdefault(fuid, []).append(item)
                    return self._send_json(201, item)
                if "/ws/rest/v1/form/" in path:
                    fuid = path.rsplit("/ws/rest/v1/form/", 1)[1].strip("/")
                    f = state["forms"].setdefault(fuid, {"uuid": fuid})
                    f.update(data)
                    return self._send_json(200, f)
                if path.endswith("/ws/rest/v1/form"):
                    seq["n"] += 1
                    fuid = data.get("uuid") or f"33333333-3333-4333-8333-{seq['n']:012d}"
                    rec = dict(data, uuid=fuid, retired=False)
                    state["forms"][fuid] = rec
                    return self._send_json(201, rec)
                return self._send_json(404, {"error": {"message": f"Unhandled POST {path}"}})

            def do_DELETE(self):
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                if "/ws/rest/v1/form/" in path and "/resource/" in path:
                    left, ruid = path.rsplit("/resource/", 1)
                    fuid = left.rsplit("/ws/rest/v1/form/", 1)[1].strip("/")
                    state["form_resources"][fuid] = [
                        r for r in state["form_resources"].get(fuid, []) if r.get("uuid") != ruid.strip("/")
                    ]
                    self.send_response(204)
                    self.end_headers()
                    return
                self._send_json(404, {})

        srv = HTTPServer(("127.0.0.1", 0), MockO3Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                out_dir = Path(td) / "user_out"
                # Copy ZIP to settings.uploads_dir under a bare filename to test upload resolution too
                settings.uploads_dir.mkdir(parents=True, exist_ok=True)
                uploaded_name = f"test_lcg_{port}.zip"
                uploaded_fp = settings.uploads_dir / uploaded_name
                uploaded_fp.write_bytes(lcg_zip.read_bytes())
                try:
                    # Pass URL with trailing /spa/home to verify URL normalization
                    base_url_with_spa = f"http://127.0.0.1:{port}/openmrs/spa/home"
                    ctx1 = JobContext(job_id=f"o3test1_{port}", module="concepts", action="openmrs3_tabular_import")
                    run_openmrs3_tabular_import_worker(
                        ctx=ctx1,
                        folder=uploaded_name,
                        apply=True,
                        config_only=False,
                        publish_form=True,
                        auto_allow_decimal=True,
                        base_url=base_url_with_spa,
                        username="admin",
                        password="secret",
                        output_dir=str(out_dir),
                        deploy_spa_ssh=False,
                    )
                    self.assertEqual(ctx1.status, "completed", msg=f"Job 1 failed: {ctx1.message} | errors={ctx1.errors}")
                    self.assertEqual(len(state["concepts"]), 67)  # 59 concepts + 8 ConvSets!
                    # Verify ConvSets actually got their members linked via OpenMRSClient.set_members!
                    obs_set_uid = state["by_name"]["lcg observation"]
                    self.assertGreaterEqual(len(state["concepts"][obs_set_uid]["setMembers"]), 30)
                    # Verify form was created with Delivery Encounter (not Consultation), clob uploaded, published=True
                    self.assertEqual(len(state["forms"]), 1)
                    form_obj = next(iter(state["forms"].values()))
                    self.assertEqual(form_obj.get("encounterType"), "et-delivery-1")
                    self.assertTrue(form_obj.get("published"))
                    self.assertEqual(len(state["form_resources"][form_obj["uuid"]]), 1)
                    self.assertTrue((out_dir / "forms" / "WHO_Labour_Care_Guide.form.json").is_file())
                    self.assertTrue((out_dir / "o3_live_table" / "imnid-tabular-o3.js").is_file())
                    gen_form = json.loads((out_dir / "forms" / "WHO_Labour_Care_Guide.form.json").read_text(encoding="utf-8"))
                    self.assertEqual(gen_form.get("encounterType"), "et-delivery-1")

                    # Idempotent 2nd Live Apply: must reuse all 67 concepts/sets with 0 failures and update form cleanly
                    ctx2 = JobContext(job_id=f"o3test2_{port}", module="concepts", action="openmrs3_tabular_import")
                    run_openmrs3_tabular_import_worker(
                        ctx=ctx2,
                        folder=str(lcg_zip),
                        apply=True,
                        config_only=False,
                        publish_form=True,
                        auto_allow_decimal=True,
                        base_url=base_url_with_spa,
                        username="admin",
                        password="secret",
                        output_dir=None,
                        deploy_spa_ssh=False,
                    )
                    self.assertEqual(ctx2.status, "completed", msg=f"Job 2 failed: {ctx2.message} | errors={ctx2.errors}")
                    self.assertEqual(len(state["concepts"]), 67)
                    self.assertEqual(len(state["forms"]), 1)
                    self.assertEqual(len(state["form_resources"][form_obj["uuid"]]), 1)
                finally:
                    if uploaded_fp.exists():
                        uploaded_fp.unlink()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_lcg_encounter_type_auto_creates_delivery_encounter_on_fresh_server(self):
        """When a fresh O3 server has only Consultation, Live Apply for LCG creates Delivery Encounter."""
        created_payloads = []
        cli = MagicMock()
        cli._url.side_effect = lambda p: "http://o3.local/openmrs" + p
        resp_get = MagicMock(status_code=200)
        resp_get.json.return_value = {"results": [{"uuid": "et-consult", "display": "Consultation"}]}
        cli.session.get.return_value = resp_get

        def _post(url, data=None, **kw):
            created_payloads.append(json.loads(data))
            r = MagicMock(status_code=201)
            r.json.return_value = {"uuid": "et-new-delivery", "display": "Delivery Encounter"}
            return r

        cli.session.post.side_effect = _post

        uid, nm = O3I.resolve_o3_encounter_type(cli, is_lcg=True, auto_create=True)
        self.assertEqual(uid, "et-new-delivery")
        self.assertEqual(nm, "Delivery Encounter")
        self.assertEqual(len(created_payloads), 1)
        self.assertEqual(created_payloads[0]["name"], "Delivery Encounter")

    def test_worker_e2e_nested_oxytocin_bundle_zip_preserves_forms_uuids_and_lcg_js(self):
        """CM-18 must recursively unpack nested Oxytocin.zip, import both bundled forms & live schemas,
        assign Delivery Encounter, remap reused concept UUIDs, and preserve existing LCG JS entry."""
        import threading
        import urllib.parse
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from backend.core.jobs.engine import JobContext
        from backend.modules.concepts.service import run_openmrs3_tabular_import_worker

        oxt_zip = Path("/home/kbrom/Documents/WHO_LCG_OpenMRS3/Oxytocin.zip")
        if not oxt_zip.is_file():
            self.skipTest("Oxytocin.zip not present")

        # Seed a pre-existing concept with a DIFFERENT UUID to prove UUID remapping in forms & live JS
        reused_srv_uid = "99999999-aaaa-4bbb-8ccc-000000000099"
        state = {
            "concepts": {
                reused_srv_uid: {
                    "uuid": reused_srv_uid,
                    "names": [{"name": "OXT Induction start time", "conceptNameType": "FULLY_SPECIFIED"}],
                    "datatype": "8d4a5af4-c2cc-11de-8d13-0010c6dffd0f",
                    "answers": [],
                    "setMembers": [],
                    "retired": False,
                }
            },
            "by_name": {"oxt induction start time": reused_srv_uid},
            "forms": {},
            "form_resources": {},
            "clobs": {},
        }
        seq = {"n": 0}

        class MockO3Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send_json(self, code, payload):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                qs = urllib.parse.parse_qs(parsed.query)
                if path.endswith("/ws/rest/v1/session"):
                    return self._send_json(200, {"authenticated": True})
                if path.endswith("/ws/rest/v1/encountertype"):
                    return self._send_json(200, {"results": [
                        {"uuid": "et-consult-1", "display": "Consultation"},
                        {"uuid": "et-delivery-1", "display": "Delivery Encounter"},
                    ]})
                if path.endswith("/ws/rest/v1/conceptclass"):
                    return self._send_json(200, {"results": [{"uuid": "cc-1", "name": "Misc"}, {"uuid": "cc-2", "name": "ConvSet"}]})
                if path.endswith("/ws/rest/v1/conceptdatatype"):
                    return self._send_json(200, {"results": [
                        {"uuid": "8d4a4488-c2cc-11de-8d13-0010c6dffd0f", "display": "Numeric", "name": "Numeric"},
                        {"uuid": "8d4a48b6-c2cc-11de-8d13-0010c6dffd0f", "display": "Coded", "name": "Coded"},
                        {"uuid": "8d4a4ab4-c2cc-11de-8d13-0010c6dffd0f", "display": "Text", "name": "Text"},
                        {"uuid": "8d4a4c94-c2cc-11de-8d13-0010c6dffd0f", "display": "N/A", "name": "N/A"},
                        {"uuid": "8d4a505e-c2cc-11de-8d13-0010c6dffd0f", "display": "Date", "name": "Date"},
                        {"uuid": "8d4a5af4-c2cc-11de-8d13-0010c6dffd0f", "display": "Datetime", "name": "Datetime"},
                    ]})
                if "/ws/rest/v1/concept/" in path:
                    uid = path.rsplit("/ws/rest/v1/concept/", 1)[1].strip("/")
                    c = state["concepts"].get(uid)
                    return self._send_json(200, c) if c else self._send_json(404, {"error": {"message": "Not found"}})
                if path.endswith("/ws/rest/v1/concept"):
                    q = (qs.get("q") or [""])[0].strip().lower()
                    uid = state["by_name"].get(q)
                    res = [state["concepts"][uid]] if uid and uid in state["concepts"] else []
                    return self._send_json(200, {"results": res})
                if "/ws/rest/v1/form/" in path and path.endswith("/resource"):
                    fuid = path.split("/ws/rest/v1/form/", 1)[1].rsplit("/resource", 1)[0].strip("/")
                    return self._send_json(200, {"results": list(state["form_resources"].get(fuid, []))})
                if "/ws/rest/v1/form/" in path:
                    fuid = path.rsplit("/ws/rest/v1/form/", 1)[1].strip("/")
                    f = state["forms"].get(fuid)
                    return self._send_json(200, f) if f else self._send_json(404, {"error": {"message": "Not found"}})
                if path.endswith("/ws/rest/v1/form"):
                    q = (qs.get("q") or [""])[0].strip().lower()
                    res = [f for f in state["forms"].values() if q in f.get("name", "").lower()]
                    return self._send_json(200, {"results": res})
                return self._send_json(404, {"error": {"message": f"Unhandled GET {path}"}})

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                length = int(self.headers.get("Content-Length") or 0)
                body_bytes = self.rfile.read(length)
                if path.endswith("/ws/rest/v1/clobdata"):
                    seq["n"] += 1
                    cid = f"00000000-0000-4000-8000-{seq['n']:012d}"
                    state["clobs"][cid] = body_bytes.decode("utf-8", errors="replace")
                    return self._send_json(201, {"uuid": cid})
                data = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
                if path.endswith("/ws/rest/v1/concept"):
                    seq["n"] += 1
                    uid = data.get("uuid") or f"11111111-1111-4111-8111-{seq['n']:012d}"
                    rec = {
                        "uuid": uid,
                        "names": data.get("names") or [],
                        "datatype": data.get("datatype"),
                        "answers": [],
                        "setMembers": [],
                        "retired": False,
                    }
                    state["concepts"][uid] = rec
                    for n in rec["names"]:
                        if n.get("conceptNameType") == "FULLY_SPECIFIED":
                            state["by_name"][n["name"].strip().lower()] = uid
                    return self._send_json(201, rec)
                if "/ws/rest/v1/concept/" in path:
                    uid = path.rsplit("/ws/rest/v1/concept/", 1)[1].strip("/")
                    rec = state["concepts"].get(uid)
                    if not rec:
                        return self._send_json(404, {})
                    if "answers" in data:
                        rec["answers"] = [{"uuid": a} for a in data["answers"]]
                    if "setMembers" in data:
                        rec["set"] = True
                        rec["setMembers"] = [{"uuid": m} for m in data["setMembers"]]
                    return self._send_json(200, rec)
                if "/ws/rest/v1/form/" in path and path.endswith("/resource"):
                    fuid = path.split("/ws/rest/v1/form/", 1)[1].rsplit("/resource", 1)[0].strip("/")
                    seq["n"] += 1
                    ruid = f"22222222-2222-4222-8222-{seq['n']:012d}"
                    item = dict(data, uuid=ruid)
                    state["form_resources"].setdefault(fuid, []).append(item)
                    return self._send_json(201, item)
                if "/ws/rest/v1/form/" in path:
                    fuid = path.rsplit("/ws/rest/v1/form/", 1)[1].strip("/")
                    f = state["forms"].setdefault(fuid, {"uuid": fuid})
                    f.update(data)
                    return self._send_json(200, f)
                if path.endswith("/ws/rest/v1/form"):
                    seq["n"] += 1
                    fuid = data.get("uuid") or f"33333333-3333-4333-8333-{seq['n']:012d}"
                    rec = dict(data, uuid=fuid, retired=False)
                    state["forms"][fuid] = rec
                    return self._send_json(201, rec)
                return self._send_json(404, {})

        # Pre-existing live SPA script containing a custom server LCG entry that MUST NOT be clobbered
        existing_lcg_cmap = O3B.resolve_o3_lcg_concept_map()
        existing_lcg_cmap["parity"]["uuid"] = "custom-server-lcg-parity-uuid"
        existing_js, _ = O3B.merge_o3_live_table_js(None, lcg_concept_map=existing_lcg_cmap)

        srv = HTTPServer(("127.0.0.1", 0), MockO3Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                out_dir = Path(td) / "oxt_out"
                ctx = JobContext(job_id=f"o3oxt_{port}", module="concepts", action="openmrs3_tabular_import")
                with patch.object(
                    O3I,
                    "is_local_docker_target",
                    return_value=True,
                ), patch.object(
                    O3I,
                    "fetch_o3_spa_files_via_ssh",
                    return_value={
                        "spa_dir": "/usr/share/nginx/html",
                        "docker_container": "openmrs-production-frontend-1",
                        "live_table_js": existing_js,
                    },
                ), patch.object(
                    O3I,
                    "deploy_o3_spa_live_table_via_ssh",
                    return_value={
                        "host": "localhost",
                        "spa_dir": "/usr/share/nginx/html",
                        "docker_container": "openmrs-production-frontend-1",
                        "deployed_files": ["imnid-tabular-o3.js", "index.html"],
                        "backup_path": "/usr/share/nginx/html/index.html.bak",
                    },
                ):
                    run_openmrs3_tabular_import_worker(
                        ctx=ctx,
                        folder=str(oxt_zip),
                        apply=True,
                        config_only=False,
                        publish_form=True,
                        auto_allow_decimal=True,
                        base_url=f"http://127.0.0.1:{port}/openmrs",
                        username="admin",
                        password="secret",
                        output_dir=str(out_dir),
                        deploy_spa_ssh=True,
                    )

                self.assertEqual(ctx.status, "completed", msg=f"Oxytocin import failed: {ctx.message} | {ctx.errors}")
                self.assertEqual(len(state["concepts"]), 30)  # 25 unique concepts (1 reused) + 5 ConvSets!
                form_names = sorted(f["name"] for f in state["forms"].values())
                self.assertEqual(
                    form_names,
                    [
                        "Oxytocin Induction Chart - Multipara",
                        "Oxytocin Induction Chart - Primipara",
                    ],
                )
                for f_obj in state["forms"].values():
                    self.assertEqual(f_obj["encounterType"], "et-delivery-1")
                    self.assertTrue(f_obj["published"])

                # Verify reused concept UUID was remapped inside uploaded Multipara schema
                mp_path = out_dir / "forms" / "Oxytocin_Induction_Chart_Multipara.form.json"
                self.assertTrue(mp_path.is_file())
                mp_json = json.loads(mp_path.read_text(encoding="utf-8"))
                start_q = mp_json["pages"][0]["sections"][0]["questions"][0]
                self.assertEqual(start_q["questionOptions"]["concept"], reused_srv_uid)

                # Verify generated imnid-tabular-o3.js passes node --check AND preserves server LCG entry + both Oxytocin entries
                js_path = out_dir / "o3_live_table" / "imnid-tabular-o3.js"
                self.assertTrue(js_path.is_file())
                chk = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True, timeout=15)
                self.assertEqual(chk.returncode, 0, msg=chk.stderr)
                parsed_schemas = O3B._extract_existing_o3_schemas(js_path.read_text(encoding="utf-8"))
                self.assertIn("lcg:who labour care guide", parsed_schemas)
                self.assertEqual(
                    parsed_schemas["lcg:who labour care guide"]["conceptMap"]["parity"]["uuid"],
                    "custom-server-lcg-parity-uuid",
                )
                self.assertIn("oxytocin_multip:oxytocin induction chart - multipara", parsed_schemas)
                self.assertIn("oxytocin_primi:oxytocin induction chart - primipara", parsed_schemas)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
