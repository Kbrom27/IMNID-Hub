# -*- coding: utf-8 -*-
"""Unit tests for bahmni_config_rewriter.py and CM-13 config generation."""
import csv
import json
import os
import subprocess
import tempfile
import unittest

try:
    import backend.modules.concepts.bahmni_concept_importer as B
    import backend.modules.concepts.bahmni_config_rewriter as RW
except ImportError:
    import bahmni_concept_importer as B
    import bahmni_config_rewriter as RW

from backend.modules.concepts.test_bahmni_concept_importer import C, S, export_of, plan_for, uid, write_file


MINI_FORM_CONDITIONS = """// Generated test template
Bahmni.ConceptSet.FormConditions.rules = (function () {
  var C = {
   "Any abnormality from System Examination": {
    "codes": {
     "musculoskeletal system": "9"
    },
    "names": {
     "9": "MUSCULOSKELETAL SYSTEM"
    },
    "t": "m"
   },
   "CBC": {
    "codes": {
     "hemoglobin": "2"
    },
    "names": {
     "2": "Hemoglobin"
    },
    "t": "m"
   },
   "History of Abortion": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Instrumental delivery": {
    "codes": {
     "no": "0",
     "yes": "1"
    },
    "names": {
     "0": "No",
     "1": "Yes"
    },
    "t": "c"
   },
   "Temperature measured in (°C) or (°F)?": {
    "codes": {
     "celsius": "1"
    },
    "names": {
     "1": "Celsius"
    },
    "t": "c"
   },
   "Unimported Trigger": {
    "codes": {
     "yes": "1"
    },
    "names": {
     "1": "Yes"
    },
    "t": "c"
   }
  };
  function nm(x) {
    var r = [];
    if (x === null || x === undefined || x === '') return r;
    (Array.isArray(x) ? x : [x]).forEach(function (y) {
      if (y === null || y === undefined) return;
      if (typeof y === 'object') { var n = (y.name && y.name.name) || y.name || y.displayString || y.shortName || (y.concept && y.concept.name); y = (n && typeof n === 'object') ? n.name : n; }
      if (y !== undefined && y !== null && String(y) !== '') r.push(String(y).trim().toLowerCase());
    });
    return r;
  }
  function gv(f, k, byName) {
    var m = C[k] || { t: 't' }, x = f[k];
    if (m.t === 'c' || m.t === 'm') {
      var out = nm(x).map(function (n) { var code = m.codes.hasOwnProperty(n) ? m.codes[n] : n; return byName ? ((m.names && m.names.hasOwnProperty(code)) ? m.names[code] : n) : code; });
      return m.t === 'c' ? (out[0] || '') : out.join(',');
    }
    return (x === null || x === undefined) ? '' : String(x);
  }
  function hv(x) { return x !== '' && x !== null && x !== undefined; }
  function vp(x, p) { try { return new RegExp('^(?:' + p + ')$').test(String(x === null || x === undefined ? '' : x)); } catch (e) { return false; } }
  function ap(c, fn, f, name, pred) { if (pred(f, fn)) { c.hide.push(name); } else { c.show.push(name); } }
  var P = {};
  P["MUSCULOSKELETAL SYSTEM"] = function (f, fn) { return (!vp(gv(f,"Any abnormality from System Examination"),".*\\\\b9\\\\b.*")); };
  P["Hemoglobin"] = function (f, fn) { return (!vp(gv(f,"CBC"),".*\\\\b2\\\\b.*")); };
  P["Induced"] = function (f, fn) { return (gv(f,"History of Abortion")!="1"); };
  P["Spontaneous"] = function (f, fn) { return (gv(f,"History of Abortion")!="1") ||
(gv(f,"History of Abortion")=="0"); };
  P["Delivery Details"] = function (f, fn) { if (fn === "Instrumental Delivery form") return (gv(f,"Instrumental delivery")!="1"); return false; };
  P["Temperature"] = function (f, fn) { if (fn === "NICU Admission Careform") return (gv(f,"Temperature measured in (°C) or (°F)?")!="1"); return false; };
  P["Unimported Target"] = function (f, fn) { return (gv(f,"Unimported Trigger")!="1"); };
  return {
    "Any abnormality from System Examination": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "MUSCULOSKELETAL SYSTEM", P["MUSCULOSKELETAL SYSTEM"]); return c; },
    "CBC": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Hemoglobin", P["Hemoglobin"]); return c; },
    "History of Abortion": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Induced", P["Induced"]); ap(c, formName, f, "Spontaneous", P["Spontaneous"]); return c; },
    "Instrumental delivery": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Delivery Details", P["Delivery Details"]); return c; },
    "Temperature measured in (°C) or (°F)?": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Temperature", P["Temperature"]); return c; },
    "Unimported Trigger": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Unimported Target", P["Unimported Target"]); return c; }
  };
})();
"""

MINI_CONCEPT_SET_UI = json.dumps(
    {
        "Any abnormality from System Examination": {"multiSelect": True},
        "CBC": {"multiSelect": True},
        "Unimported UI Field": {"required": True},
    },
    indent=2,
)


def _build_fixture_plan():
    """Builds a realistic multi-form plan exercising all rename & reuse patterns."""
    tree = {
        # Form 1: Maternal History (Induced/Spontaneous clash with server N/A -> Induced?, Spontaneous?; Yes -> Yes.)
        "Maternal History/concepts.csv": ("concept", [
            C(1, "Yes", "N/A"),
            C(2, "No", "N/A"),
            C(3, "History of Abortion", "Coded", refs=["Yes", "No"]),
            C(4, "Induced", "Numeric"),
            C(5, "Spontaneous", "Numeric"),
        ]),
        "Maternal History/concept_sets.csv": ("set", [
            S(6, "Maternal History", refs=["History of Abortion", "Induced", "Spontaneous"]),
        ]),
        # Form 2: NICU Admission Careform (form clashes -> 'NICU Admission Careform form';
        # MUSCULOSKELETAL SYSTEM reused as 'Musculoskeletal System' while answer -> 'MUSCULOSKELETAL SYSTEM.';
        # Temperature is server-reused Numeric concept)
        "NICU Admission Careform/concepts.csv": ("concept", [
            C(10, "MUSCULOSKELETAL SYSTEM", "N/A"),
            C(11, "MUSCULOSKELETAL SYSTEM", "Text"),
            C(12, "Any abnormality from System Examination", "Coded", refs=["MUSCULOSKELETAL SYSTEM"]),
            C(13, "Celsius", "N/A"),
            C(14, "Temperature measured in (°C) or (°F)?", "Coded", refs=["Celsius"]),
        ]),
        "NICU Admission Careform/concept_sets.csv": ("set", [
            S(15, "System Examination", refs=["Any abnormality from System Examination", "MUSCULOSKELETAL SYSTEM"]),
            S(16, "PHYSICAL EXAM", refs=["Temperature measured in (°C) or (°F)?", "Temperature"]),
            S(17, "NICU Admission Careform", refs=["System Examination", "PHYSICAL EXAM"]),
        ]),
        # Form 3: Delivery Monitoring partograph (has a SET named 'Temperature' -> 'Temperature set')
        "Delivery Monitoring partograph/concept_sets.csv": ("set", [
            S(20, "Temperature", refs=["Temperature"]),
            S(21, "Delivery Monitoring partograph", refs=["Temperature"]),
        ]),
        # Form 4 & 5: Delivery summary vs Instrumental Delivery form (two differing 'Delivery Details' sets!)
        "Delivery summary/concepts.csv": ("concept", [
            C(30, "Field A", "Text"),
        ]),
        "Delivery summary/concept_sets.csv": ("set", [
            S(31, "Delivery Details", refs=["Field A"]),
            S(32, "Delivery summary", refs=["Delivery Details"]),
        ]),
        "Instrumental Delivery form/concepts.csv": ("concept", [
            C(40, "Instrumental delivery", "Coded", refs=["Yes", "No"]),
            C(41, "Field B", "Text"),
        ]),
        "Instrumental Delivery form/concept_sets.csv": ("set", [
            S(42, "Delivery Details", refs=["Field B"]),
            S(43, "Instrumental Delivery form", refs=["Instrumental delivery", "Delivery Details"]),
        ]),
        # Form 6: Laboratory (CBC Coded clashes with server Text -> CBC?, CBC set -> CBC set,
        # Hemoglobin Numeric -> Hemoglobin?, Hemoglobin answer -> Hemoglobin.)
        "Laboratory/concepts.csv": ("concept", [
            C(50, "Hemoglobin", "N/A"),
            C(51, "Hemoglobin", "Numeric"),
            C(52, "CBC", "Coded", refs=["Hemoglobin"]),
        ]),
        "Laboratory/concept_sets.csv": ("set", [
            S(53, "CBC", refs=["CBC", "Hemoglobin"]),
            S(54, "Laboratory", refs=["CBC"]),
        ]),
    }

    export_rows = [
        ("Yes", "Text", "", uid(901)),                           # forces Yes (N/A) -> Yes.
        ("Induced", "N/A", "", uid(902)),                        # forces Induced (Numeric) -> Induced?
        ("Spontaneous", "N/A", "", uid(903)),                    # forces Spontaneous (Numeric) -> Spontaneous?
        ("Musculoskeletal System", "Text", "", uid(904)),        # reused with Title Case!
        ("Temperature", "Numeric", "", uid(905)),                # reused server Numeric concept!
        ("NICU Admission Careform", "Text", "", uid(906)),       # forces form -> 'NICU Admission Careform form'
        ("CBC", "Text", "", uid(907)),                           # forces CBC (Coded) -> CBC?
        ("Hemoglobin", "Text", "", uid(908)),                    # forces Hemoglobin (Numeric) -> Hemoglobin?
        ("Instrumental delivery", "Text", "", uid(909)),         # forces Instrumental delivery (Coded) -> Instrumental delivery?
    ]
    plan, _ = plan_for(tree, export_rows)
    return plan, tree, export_rows


class BahmniConfigRewriterTests(unittest.TestCase):
    def test_rewrites_suffixes_casing_forms_answers_and_ui(self):
        plan, _, _ = _build_fixture_plan()
        with tempfile.TemporaryDirectory() as td:
            tpl_dir = os.path.join(td, "tpl")
            out_dir = os.path.join(td, "out")
            os.makedirs(tpl_dir)
            with open(os.path.join(tpl_dir, "formConditions.js"), "w", encoding="utf-8") as fh:
                fh.write(MINI_FORM_CONDITIONS)
            with open(os.path.join(tpl_dir, "conceptSetUI.json"), "w", encoding="utf-8") as fh:
                fh.write(MINI_CONCEPT_SET_UI)

            res = RW.write_rewritten_configs(plan, out_dir, template_dir=tpl_dir)
            self.assertIsNotNone(res)
            self.assertGreater(res.renamed_count, 0)
            self.assertGreater(res.not_in_import_count, 0)

            fc_out = os.path.join(out_dir, "config", "formConditions.js")
            ui_out = os.path.join(out_dir, "config", "conceptSetUI.json")
            rep_out = os.path.join(out_dir, "config", "config_rewrite_report.csv")
            self.assertTrue(os.path.isfile(fc_out))
            self.assertTrue(os.path.isfile(ui_out))
            self.assertTrue(os.path.isfile(rep_out))

            # 1. Verify conceptSetUI.json picked 'CBC?' (Coded question), NOT 'CBC set', and preserved unimported key
            with open(ui_out, encoding="utf-8") as fh:
                ui = json.loads(fh.read())
            self.assertIn("CBC?", ui)
            self.assertNotIn("CBC", ui)
            self.assertNotIn("CBC set", ui)
            self.assertIn("Any abnormality from System Examination", ui)
            self.assertIn("Unimported UI Field", ui)

            # 2. Verify formConditions.js content directly
            with open(fc_out, encoding="utf-8") as fh:
                fc_text = fh.read()
            self.assertIn('fn === "NICU Admission Careform form"', fc_text)
            self.assertIn('P["Musculoskeletal System"]', fc_text)
            self.assertIn('P["Induced?"]', fc_text)
            self.assertIn('P["Spontaneous?"]', fc_text)
            self.assertIn('P["Delivery Details set 2"]', fc_text)
            self.assertIn('P["Temperature"]', fc_text)
            self.assertNotIn('P["Temperature set"]', fc_text)
            self.assertIn('"CBC?": function', fc_text)
            self.assertIn('"Instrumental delivery?": function', fc_text)
            self.assertIn('"Unimported Trigger": function', fc_text)

            # 3. Verify report CSV has RENAMED rows first
            with open(rep_out, encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["status"], "RENAMED")
            renamed_pairs = {(r["section"], r["original_name"], r["final_name"]) for r in rows if r["status"] == "RENAMED"}
            self.assertIn(("show_hide_target", "MUSCULOSKELETAL SYSTEM", "Musculoskeletal System"), renamed_pairs)
            self.assertIn(("show_hide_target", "Induced", "Induced?"), renamed_pairs)
            self.assertIn(("show_hide_target", "Delivery Details", "Delivery Details set 2"), renamed_pairs)
            self.assertIn(("form_name_guard", "NICU Admission Careform", "NICU Admission Careform form"), renamed_pairs)
            self.assertIn(("ui_config", "CBC", "CBC?"), renamed_pairs)

            # 4. Execute rewritten JS in Node (if node is installed) to verify runtime behavior
            try:
                node_check = subprocess.run(["node", "--version"], capture_output=True, text=True)
            except FileNotFoundError:
                node_check = None

            if node_check and node_check.returncode == 0:
                node_script = f"""
                global.Bahmni = {{ ConceptSet: {{ FormConditions: {{}} }} }};
                require({json.dumps(fc_out)});
                const r = Bahmni.ConceptSet.FormConditions.rules;
                const assert = require('assert');
                // Induced? and Spontaneous? hidden initially, shown for both "Yes." (FSN) and "Yes" (shortname)
                assert.deepStrictEqual(r["History of Abortion"]("Maternal History", {{}}).hide, ["Induced?", "Spontaneous?"]);
                assert.deepStrictEqual(r["History of Abortion"]("Maternal History", {{"History of Abortion": "Yes."}}).show, ["Induced?", "Spontaneous?"]);
                assert.deepStrictEqual(r["History of Abortion"]("Maternal History", {{"History of Abortion": "Yes"}}).show, ["Induced?", "Spontaneous?"]);
                // Reused server Title Case target + dotted answer
                assert.deepStrictEqual(r["Any abnormality from System Examination"]("NICU Admission Careform form", {{"Any abnormality from System Examination": ["MUSCULOSKELETAL SYSTEM."]}}).show, ["Musculoskeletal System"]);
                // Scoped Delivery Details set 2 in Instrumental Delivery form
                assert.deepStrictEqual(r["Instrumental delivery?"]("Instrumental Delivery form", {{}}).hide, ["Delivery Details set 2"]);
                // CBC? coded trigger + Hemoglobin? numeric target + Hemoglobin. answer
                assert.deepStrictEqual(r["CBC?"]("Laboratory", {{"CBC?": ["Hemoglobin."]}}).show, ["Hemoglobin?"]);
                // Temperature numeric (not Temperature set) + renamed form guard
                assert.deepStrictEqual(r["Temperature measured in (°C) or (°F)?"]("NICU Admission Careform form", {{}}).hide, ["Temperature"]);
                assert.deepStrictEqual(r["Temperature measured in (°C) or (°F)?"]("Other Form", {{}}).show, ["Temperature"]);
                """
                run = subprocess.run(["node", "-e", node_script], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, msg=run.stderr)

    def test_bundled_templates_are_discoverable(self):
        cfg_dir = RW.default_config_dir()
        self.assertIsNotNone(cfg_dir)
        fc_path = cfg_dir / "formConditions.js"
        ui_path = cfg_dir / "conceptSetUI.json"
        self.assertTrue(fc_path.is_file())
        self.assertTrue(ui_path.is_file())

        # Verify bundled conceptSetUI.json uses dropdowns for >3 answers (zero autocomplete: true)
        # and allowAddMore: true for all 23 repeatable inner `<Form> Section` wrapper sets
        ui = json.loads(ui_path.read_text(encoding="utf-8"))
        self.assertEqual(len(ui), 221)
        self.assertEqual([k for k, v in ui.items() if isinstance(v, dict) and v.get("autocomplete")], [])
        self.assertEqual(sum(1 for v in ui.values() if isinstance(v, dict) and v.get("dropdown")), 140)
        self.assertEqual(sum(1 for v in ui.values() if isinstance(v, dict) and v.get("multiSelect")), 38)
        am_keys = [k for k, v in ui.items() if isinstance(v, dict) and v.get("allowAddMore")]
        self.assertEqual(len(am_keys), 23)
        self.assertTrue(all(k.endswith(" Section") for k in am_keys))

        # Verify bundled formConditions.js has scope-guarded ap(), ne() None-exclusivity helper, and section triggers
        fc = fc_path.read_text(encoding="utf-8")
        self.assertIn("Object.prototype.hasOwnProperty.call(f, name)", fc)
        self.assertIn("function ne(c, f, k)", fc)
        self.assertEqual(fc.count('ne(c, f, "'), 16)
        self.assertIn('"Newborn Information": function (formName, f)', fc)
        self.assertIn('"Delivery": function (formName, f)', fc)

    def test_rewrites_section_triggers_and_emits_imnid_form_names_header(self):
        tree = {
            "Delivery summary/concepts.csv": ("concept", [
                C(1, "1", "N/A"),
                C(2, "2", "N/A"),
                C(3, "Number of Newborns", "Coded", refs=["1", "2"]),
                C(4, "Birth weight 2", "Numeric"),
            ]),
            "Delivery summary/concept_sets.csv": ("set", [
                S(5, "Newborn Information", refs=["Number of Newborns"]),
                S(6, "Newborn 2 Information", refs=["Birth weight 2"]),
                S(7, "Delivery summary", refs=["Newborn Information", "Newborn 2 Information"]),
            ]),
        }
        # Server clashes 'Newborn Information' (Text) -> forces 'Newborn Information set'
        # and 'Delivery summary' (Text) -> forces 'Delivery summary form'
        export_rows = [
            ("Newborn Information", "Text", "", uid(950)),
            ("Delivery summary", "Text", "", uid(951)),
        ]
        plan, _ = plan_for(tree, export_rows)

        tpl_fc = """// Test template
Bahmni.ConceptSet.FormConditions.rules = (function () {
  var C = {
   "Number of Newborns": { "codes": { "1": "1", "2": "2" }, "names": { "1": "1", "2": "2" }, "t": "c" }
  };
  function ap(c, fn, f, name, pred) { if (!f || !Object.prototype.hasOwnProperty.call(f, name)) return; if (pred(f, fn)) { c.hide.push(name); } else { c.show.push(name); } }
  var P = {};
  P["Newborn 2 Information"] = function (f, fn) { return (f["Number of Newborns"] != "2"); };
  return {
    "Number of Newborns": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Newborn 2 Information", P["Newborn 2 Information"]); return c; },
    "Newborn Information": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, "Newborn 2 Information", P["Newborn 2 Information"]); return c; }
  };
})();
"""
        with tempfile.TemporaryDirectory() as td:
            tpl_dir = os.path.join(td, "tpl")
            out_dir = os.path.join(td, "out")
            os.makedirs(tpl_dir)
            with open(os.path.join(tpl_dir, "formConditions.js"), "w", encoding="utf-8") as fh:
                fh.write(tpl_fc)
            with open(os.path.join(tpl_dir, "conceptSetUI.json"), "w", encoding="utf-8") as fh:
                json.dump({"Delivery summary": {"allowAddMore": True}}, fh)
            res = RW.write_rewritten_configs(plan, out_dir, template_dir=tpl_dir)
            self.assertIsNotNone(res)
            with open(os.path.join(out_dir, "config", "formConditions.js"), encoding="utf-8") as fh:
                fc_text = fh.read()
            self.assertIn('// IMNID_FORM_NAMES: ["Delivery summary form"]', fc_text)
            self.assertIn('// IMNID_CROSS_SECTION_PARENTS: {"Newborn Information set": "Delivery summary form"}', fc_text)
            self.assertIn('"Newborn Information set": function (formName, f)', fc_text)
            with open(os.path.join(out_dir, "config", "conceptSetUI.json"), encoding="utf-8") as fh:
                ui_out = json.load(fh)
            self.assertEqual(ui_out, {"Delivery summary form": {"allowAddMore": True}})

    def test_repeatable_forms_auto_wrapped_in_inner_section_and_server_migration_is_idempotent(self):
        from unittest.mock import patch

        tree = {
            "Progress care form for Referral Hospitals/concepts.csv": ("concept", [
                C(1, "Active DX", "Text"),
            ]),
            "Progress care form for Referral Hospitals/concept_sets.csv": ("set", [
                S(2, "Details", refs=["Active DX"]),
                S(3, "Progress care form for Referral Hospitals", refs=["Details"]),
            ]),
            "kick chart/concepts.csv": ("concept", [
                C(10, "Kick chart event date", "Date"),
                C(11, "Number of kicks", "Numeric"),
            ]),
            "kick chart/concept_sets.csv": ("set", [
                S(12, "kick chart", refs=["Number of kicks"]),
                S(13, "kick chart", refs=["Kick chart event date", "kick chart"]),
            ]),
        }
        plan, _ = plan_for(tree, [("kick chart", "Text", "", uid(990))])
        # Verify both repeatable forms were automatically wrapped in `<Form> Section`
        by_orig = {(r.kind, r.row.name, tuple(r.row.refs)): r for r in plan.recs}
        prog_form = [r for r in plan.recs if r.kind == "set" and r.row.name == "Progress care form for Referral Hospitals"][0]
        self.assertEqual(prog_form.row.refs, ["Progress care form for Referral Hospitals Section"])
        prog_sec = [r for r in plan.recs if r.kind == "set" and r.row.name == "Progress care form for Referral Hospitals Section"][0]
        self.assertEqual(prog_sec.row.refs, ["Details"])

        kc_forms = [r for r in plan.recs if r.kind == "set" and r.row.name == "kick chart"]
        self.assertEqual(len(kc_forms), 2)
        self.assertEqual(kc_forms[1].row.refs, ["kick chart Section"])
        self.assertEqual(kc_forms[1].final_name, "kick chart form")

        # Verify rewriter emits IMNID_REPEATABLE_SECTIONS and resolves allowAddMore to inner Section sets
        with tempfile.TemporaryDirectory() as td:
            res = RW.write_rewritten_configs(plan, td)
            self.assertIsNotNone(res)
            with open(os.path.join(td, "config", "formConditions.js"), encoding="utf-8") as fh:
                fc_text = fh.read()
            self.assertIn(
                '// IMNID_REPEATABLE_SECTIONS: {"Progress care form for Referral Hospitals Section": "Progress care form for Referral Hospitals", "kick chart Section": "kick chart form"}',
                fc_text,
            )

        # Verify ensure_repeatable_section_wrappers_on_server runs against the REAL ApiClient
        # (exercising ApiClient.__init__ and ApiClient.preflight(), mocking only HTTP get/post)
        # so any attribute/method mismatch on ApiClient fails immediately.
        created_posts = []
        updated_posts = []
        live_concepts = {
            "aph chart": {
                "uuid": "form-aph-uuid",
                "set": True,
                "name": {"name": "APH CHART"},
                "conceptClass": {"name": "Misc"},
                "setMembers": [{"uuid": "fld-1", "name": {"name": "Date APH"}}],
            },
            "prom chart": {
                "uuid": "form-prom-uuid",
                "set": True,
                "name": {"name": "PROM chart"},
                "conceptClass": {"name": "Misc"},
                "setMembers": [{"uuid": "sec-prom-uuid", "name": {"name": "PROM chart Section"}}],
            },
        }
        by_uuid = {c["uuid"]: c for c in live_concepts.values()}

        def fake_get(self_api, path):
            import urllib.parse as up
            if path == "/session":
                return B.Resp(200, {"authenticated": True})
            if path.startswith("/conceptdatatype"):
                return B.Resp(200, {"results": [{"uuid": "dt-na", "name": "N/A"}]})
            if path.startswith("/conceptclass"):
                return B.Resp(200, {"results": [{"uuid": "cls-misc", "name": "Misc"}]})
            q = up.parse_qs(up.urlparse(path).query).get("q", [""])[0].lower()
            hit = live_concepts.get(q)
            return B.Resp(200, {"results": [hit] if hit else []})

        def fake_post(self_api, path, body):
            if path == "/concept":
                created_posts.append(body)
                sec_name = body["names"][0]["name"]
                sec_uuid = body.get("uuid", "new-sec-uuid")
                sec_obj = {
                    "uuid": sec_uuid,
                    "set": True,
                    "name": {"name": sec_name},
                    "conceptClass": {"name": "Misc"},
                    "setMembers": [{"uuid": u} for u in body.get("setMembers", [])],
                }
                live_concepts[sec_name.lower()] = sec_obj
                by_uuid[sec_uuid] = sec_obj
                return B.Resp(201, {"uuid": sec_uuid})
            updated_posts.append((path, body))
            target_uuid = path.split("/")[-1]
            if target_uuid in by_uuid:
                by_uuid[target_uuid]["setMembers"] = [
                    by_uuid.get(u, {"uuid": u}) for u in body.get("setMembers", [])
                ]
            return B.Resp(200, {"uuid": target_uuid})

        with patch.object(B.ApiClient, "get", fake_get), patch.object(B.ApiClient, "post", fake_post):
            wres = B.ensure_repeatable_section_wrappers_on_server(
                "https://10.0.0.5/openmrs",
                "admin",
                "pw",
                {"APH CHART Section": "APH CHART", "PROM chart Section": "PROM chart"},
                delay_ms=0,
            )
            # Second run must be completely idempotent (0 new POSTs)
            wres2 = B.ensure_repeatable_section_wrappers_on_server(
                "https://10.0.0.5/openmrs",
                "admin",
                "pw",
                {"APH CHART Section": "APH CHART", "PROM chart Section": "PROM chart"},
                delay_ms=0,
            )
        self.assertEqual(len(wres["wrapped"]), 1)
        self.assertEqual(wres["already_wrapped"], ["PROM chart"])
        self.assertEqual(wres["errors"], [])
        self.assertEqual(len(created_posts), 1)
        self.assertEqual(created_posts[0]["names"][0]["name"], "APH CHART Section")
        self.assertEqual(created_posts[0]["datatype"], "dt-na")
        self.assertEqual(created_posts[0]["conceptClass"], "cls-misc")
        self.assertNotIn("descriptions", created_posts[0])
        self.assertEqual(created_posts[0]["setMembers"], ["fld-1"])
        self.assertEqual(updated_posts[0], ("/concept/form-aph-uuid", {"set": True, "setMembers": [created_posts[0]["uuid"]]}))
        self.assertEqual(wres2["wrapped"], [])
        self.assertEqual(sorted(wres2["already_wrapped"]), ["APH CHART", "PROM chart"])
        self.assertEqual(wres2["errors"], [])

    def test_cli_main_produces_config_outputs_and_respects_no_config(self):
        _, tree, export_rows = _build_fixture_plan()
        with tempfile.TemporaryDirectory() as td:
            folder = os.path.join(td, "pkg")
            for rel, (kind, rows) in tree.items():
                write_file(folder, rel, kind, rows)
            exp_csv = os.path.join(td, "export.csv")
            with open(exp_csv, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow(["EMR Concept Fully Specified Name", "EMR concept Data Type",
                            "EMR Options (Answers)", "EMR Concept UUID"])
                for row in export_rows:
                    w.writerow(row)

            out_with = os.path.join(td, "out_with_cfg")
            rc = B.main(["--export", exp_csv, "--folder", folder, "--out-dir", out_with])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.isfile(os.path.join(out_with, "config", "formConditions.js")))
            self.assertTrue(os.path.isfile(os.path.join(out_with, "config", "conceptSetUI.json")))
            self.assertTrue(os.path.isfile(os.path.join(out_with, "config", "config_rewrite_report.csv")))
            with open(os.path.join(out_with, "summary.txt"), encoding="utf-8") as fh:
                summary = fh.read()
            self.assertIn("Bahmni config files generated", summary)

            out_without = os.path.join(td, "out_no_cfg")
            rc2 = B.main(["--export", exp_csv, "--folder", folder, "--out-dir", out_without, "--no-config"])
            self.assertEqual(rc2, 0)
            self.assertFalse(os.path.exists(os.path.join(out_without, "config")))

    def test_reused_answer_short_name_added_as_alias_and_hospital_allow_add_more_preserved(self):
        """Reused hospital answer shortNames (e.g. Amikacin -> AMK) must be aliased in C[q].codes
        so Bahmni conceptDropdown triggers skip logic; merge_app_json must never strip allowAddMore
        from a hospital's own pre-existing form when IMNID renamed its form around a collision."""
        from backend.modules.concepts import bahmni_config_merger as M
        from backend.modules.concepts import bahmni_config_rewriter as R

        tree = {
            "Med/concepts.csv": ("concept", [
                C(1, "Amikacin", "N/A"),
                C(2, "If yes - select antibiotic(s)", "Coded", ["Amikacin"]),
                C(3, "Date of Amikacin administration", "Date"),
            ]),
            "Med/concept_sets.csv": ("set", [
                S(10, "Medication and Intervention", ["If yes - select antibiotic(s)", "Date of Amikacin administration"]),
            ]),
        }
        # Server already has Amikacin with short_name = "AMK"
        ex = B.ServerExport.from_rows([{
            "EMR Concept Fully Specified Name": "Amikacin",
            "EMR Concept short name": "AMK",
            "EMR Concept UUID": uid(777),
            "EMR concept Data Type": "N/A",
            "EMR Options (Answers)": "",
        }])
        with tempfile.TemporaryDirectory() as td:
            for rel, (kind, rows) in tree.items():
                write_file(td, rel, kind, rows)
            rows = B.scan_folder(td, [])
        plan = B.Plan(rows, ex, B.LiveReads(None, 0), False)
        idx = R._PlanNameIndex(plan)
        entries = []
        base_fc = (
            "Bahmni.ConceptSet.FormConditions.rules = (function () {\n"
            "  var C = {\n"
            "   \"If yes - select antibiotic(s)\": {\n"
            "    \"codes\": {\"amikacin\": \"3\"},\n"
            "    \"names\": {\"3\": \"Amikacin\"},\n"
            "    \"t\": \"m\"\n"
            "   }\n"
            "  };\n"
            "  var P = {};\n"
            "  P[\"Date of Amikacin administration\"] = function (f, fn) { return (!vp(gv(f,\"If yes - select antibiotic(s)\"),\".*\\\\b3\\\\b.*\")); };\n"
            "  return {\n"
            "    \"If yes - select antibiotic(s)\": function (formName, f) { var c = { show: [], hide: [] }; ap(c, formName, f, \"Date of Amikacin administration\", P[\"Date of Amikacin administration\"]); return c; }\n"
            "  };\n"
            "})();\n"
        )
        out_fc = R.rewrite_form_conditions(base_fc, idx, entries)
        self.assertIn('"amikacin": "3"', out_fc)
        self.assertIn('"amk": "3"', out_fc)

        # Hospital owns "Medication Administration Record" with allowAddMore: true, while IMNID
        # renamed its own form to "Medication Administration record form" (with inner Section).
        # Hospital's form MUST keep allowAddMore: true; IMNID's own "APH CHART" gets cleaned up!
        hosp_app = json.dumps({
            "id": "bahmni.clinical",
            "config": {
                "conceptSetUI": {
                    "Medication Administration Record": {"allowAddMore": True},
                    "APH CHART": {"allowAddMore": True},
                }
            }
        })
        imnid_ui = json.dumps({
            "Medication Administration record Section": {"allowAddMore": True},
            "APH CHART Section": {"allowAddMore": True},
        })
        merged_txt, _, _ = M.merge_app_json(
            hosp_app,
            imnid_ui,
            imnid_form_names=["Medication Administration record form", "APH CHART"],
        )
        merged_ui = json.loads(merged_txt)["config"]["conceptSetUI"]
        self.assertEqual(merged_ui.get("Medication Administration Record"), {"allowAddMore": True})
        self.assertNotIn("APH CHART", merged_ui)
        self.assertEqual(merged_ui.get("APH CHART Section"), {"allowAddMore": True})
        self.assertEqual(merged_ui.get("Medication Administration record Section"), {"allowAddMore": True})


if __name__ == "__main__":
    unittest.main()
