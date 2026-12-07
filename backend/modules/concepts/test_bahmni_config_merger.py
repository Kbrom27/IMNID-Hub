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
                // Existing hospital rule preserved on hospital forms
                assert.deepStrictEqual(r["Diastolic Data"]("Vitals", {{ Systolic: 120 }}), {{ enable: ["Posture"] }});
                // New IMNID rule works when target is in form scope (Bahmni passes every obs in scope, value=undefined if blank)
                assert.deepStrictEqual(
                  r["History of Abortion"]("Maternal History", {{ "History of Abortion": "Yes.", "Induced?": undefined }}),
                  {{ show: ["Induced?"], hide: [] }}
                );
                // When target is NOT in current flattenedObs scope, ap() silently skips it (no "No element found" error!)
                assert.deepStrictEqual(
                  r["History of Abortion"]("Maternal History", {{ "History of Abortion": "Yes." }}),
                  {{ show: [], hide: [] }}
                );
                // Chained rule on non-IMNID hospital form executes BOTH hospital logic and IMNID logic when targets are in scope
                const both1 = r["Mode of delivery"]("Hospital Delivery", {{ "Mode of delivery": "Other", "Indication?": undefined }});
                assert.deepStrictEqual(both1.show, ["Hospital Custom Specify"]);
                assert.deepStrictEqual(both1.hide, ["Indication?"]);
                const both2 = r["Mode of delivery"]("Hospital Delivery", {{ "Mode of delivery": "Cesarean", "Indication?": undefined }});
                assert.deepStrictEqual(both2.show, ["Indication?"]);
                assert.deepStrictEqual(both2.hide, ["Hospital Custom Specify"]);
                """
                run = subprocess.run(["node", "-e", node_script], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, msg=run.stderr)

    def test_merge_app_json_upgrades_stale_autocomplete_to_dropdown_and_plain_multiselect(self):
        existing = json.dumps({
            "id": "bahmni.clinical",
            "config": {
                "conceptSetUI": {
                    # Non-IMNID hospital entry must stay untouched!
                    "Tuberculosis, Adverse Effects": {"autocomplete": True},
                    # Previously deployed IMNID entries with old autocomplete: true
                    "Chief Complaint": {"autocomplete": True, "required": True},
                    "Admitted to": {"autocomplete": True},
                    "CBC?": {"autocomplete": True, "multiSelect": True, "allowAddMore": True},
                }
            }
        })
        new_ui = json.dumps({
            "Chief Complaint": {"dropdown": True, "required": True},
            "Admitted to": {"dropdown": True},
            "CBC?": {"multiSelect": True},
        })
        merged_text, _, stats = M.merge_app_json(existing, new_ui)
        ui = json.loads(merged_text)["config"]["conceptSetUI"]
        self.assertEqual(ui["Tuberculosis, Adverse Effects"], {"autocomplete": True})
        self.assertEqual(ui["Chief Complaint"], {"dropdown": True, "required": True})
        self.assertEqual(ui["Admitted to"], {"dropdown": True})
        self.assertEqual(ui["CBC?"], {"multiSelect": True, "allowAddMore": True})
        self.assertEqual(stats["merged"], 3)

    def test_merge_app_json_moves_stale_outer_form_allow_add_more_to_inner_section(self):
        existing = json.dumps({
            "id": "bahmni.clinical",
            "config": {
                "conceptSetUI": {
                    # Non-IMNID hospital allowAddMore entries must stay untouched!
                    "Set1": {"allowAddMore": True},
                    "Chief Complaint Data": {"autocomplete": True, "allowAddMore": True},
                    # Stale v1.1.18 outer-form entries
                    "APH CHART": {"allowAddMore": True},
                    "kick chart form": {"allowAddMore": True},
                    "Progress care form for Referral Hospitals": {"allowAddMore": True},
                }
            }
        })
        new_ui = json.dumps({
            "APH CHART Section": {"allowAddMore": True},
            "kick chart Section": {"allowAddMore": True},
            "Progress care form for Referral Hospitals Section": {"allowAddMore": True},
        })
        merged_text, _, _ = M.merge_app_json(existing, new_ui)
        ui = json.loads(merged_text)["config"]["conceptSetUI"]
        self.assertEqual(ui["Set1"], {"allowAddMore": True})
        self.assertEqual(ui["Chief Complaint Data"], {"autocomplete": True, "allowAddMore": True})
        self.assertNotIn("APH CHART", ui)
        self.assertNotIn("kick chart form", ui)
        self.assertNotIn("Progress care form for Referral Hospitals", ui)
        self.assertEqual(ui["APH CHART Section"], {"allowAddMore": True})
        self.assertEqual(ui["kick chart Section"], {"allowAddMore": True})
        self.assertEqual(ui["Progress care form for Referral Hospitals Section"], {"allowAddMore": True})

    def test_cloned_repeatable_section_preserves_form_name_guard_on_add_more(self):
        """Simulates Bahmni 0.93 `+ Add Section` (`event:addMore`) on NICU Progress Care Form Section."""
        from pathlib import Path

        cfg_dir = Path(__file__).resolve().parent / "bahmni_config"
        base_fc = (cfg_dir / "formConditions.js").read_text(encoding="utf-8")
        annotated_fc = (
            '// IMNID_FORM_NAMES: ["NICU Progress Care Form"]\n'
            '// IMNID_REPEATABLE_SECTIONS: {"NICU Progress Care Form Section": "NICU Progress Care Form"}\n'
            + base_fc
        )
        merged_fc, _, _ = M.merge_form_conditions_js("Bahmni.ConceptSet.FormConditions.rules = {};", annotated_fc)
        try:
            node_ok = subprocess.run(["node", "--version"], capture_output=True).returncode == 0
        except FileNotFoundError:
            node_ok = False
        if not node_ok:
            self.skipTest("Node.js not available")

        with tempfile.TemporaryDirectory() as td:
            fc_path = os.path.join(td, "formConditions.js")
            with open(fc_path, "w", encoding="utf-8") as fh:
                fh.write(merged_fc)
            node_script = f"""
            function realFlatten(arr) {{
              let out = [].concat(arr);
              arr.forEach(o => {{ if (o.groupMembers && o.groupMembers.length) out = out.concat(realFlatten(o.groupMembers)); }});
              return out;
            }}
            global.Bahmni = {{
              Common: {{ Obs: {{ ObservationUtil: {{ flattenObsToArray: realFlatten }} }} }},
              ConceptSet: {{ FormConditions: {{}}, ObservationMapper: function () {{ this.map = function (_s, r) {{ return r; }}; }} }}
            }};
            require({json.dumps(fc_path)});
            const rules = Bahmni.ConceptSet.FormConditions.rules;
            const OU = Bahmni.Common.Obs.ObservationUtil;
            const assert = require('assert');
            const mk = (n, m, v) => ({{ concept: {{ name: n }}, value: v, groupMembers: m || [], hide: false }});
            const vmap = fl => {{ const m = {{}}; fl.forEach(o => {{ m[o.concept.name] = o.value; }}); return m; }};

            // Simulate a brand-new clone created by `+ Add Section` (NO __imnidFormRoot stamped yet!)
            const lcd = mk('last culture date');
            const sens = mk('sensitivity');
            const infSec = mk('Infection', [mk('Culture done', [], undefined), lcd, sens]);
            const clonedTop = mk('NICU Progress Care Form Section', [infSec]);

            // 1. event:addMore runs updateFormConditions([clonedTop], clonedTop)
            OU.flattenObsToArray([clonedTop]); // stamps __imnidFormRoot = {{ concept: {{ name: 'NICU Progress Care Form' }} }}!
            const flInit = OU.flattenObsToArray([infSec]);
            const rInit = rules['Culture done']('NICU Progress Care Form Section', vmap(flInit), {{}});
            assert.ok(rInit.hide.includes('last culture date'));
            assert.ok(rInit.hide.includes('sensitivity'));

            // 2. Clinician clicks Culture done = Yes inside Clone #2's Infection sub-section
            infSec.groupMembers[0].value = 'Yes';
            const flClick = OU.flattenObsToArray([infSec]);
            const rClick = rules['Culture done']('Infection', vmap(flClick), {{}});
            assert.ok(rClick.show.includes('last culture date'));
            assert.ok(rClick.show.includes('sensitivity'));
            """
            run = subprocess.run(["node", "-e", node_script], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, msg=run.stderr)

    def test_hospital_rule_guard_and_bahmni_recursive_simulation(self):
        """Simulates exact Bahmni 0.93 observation.html + conceptSet.js lifecycle end-to-end!

        Crucially, in Bahmni 0.93 `observation.html`, every nested field receives
        `root-observation="observation"` (its immediate parent section, NOT the top-level form),
        so on user click `event:observationUpdated` passes `(conceptName, parentSection)` and
        sets `formName = parentSection.concept.name`!
        """
        from pathlib import Path

        cfg_dir = Path(__file__).resolve().parent / "bahmni_config"
        base_fc = (cfg_dir / "formConditions.js").read_text(encoding="utf-8")

        hospital_fc = """Bahmni.ConceptSet.FormConditions.rules = {
            'Maternal Status': function (formName, formFieldValues) {
                if (formFieldValues['Maternal Status'] === 'HIV Positive') {
                    return { show: ['ART Enrollment Status', 'ART Enrolled in'] };
                }
                return { hide: ['ART Enrollment Status', 'ART Enrolled in'] };
            }
        };
        """
        merged_fc, _, _ = M.merge_form_conditions_js(hospital_fc, base_fc)

        try:
            node_ok = subprocess.run(["node", "--version"], capture_output=True).returncode == 0
        except FileNotFoundError:
            node_ok = False
        if not node_ok:
            self.skipTest("Node.js not available")

        with tempfile.TemporaryDirectory() as td:
            fc_path = os.path.join(td, "formConditions.js")
            with open(fc_path, "w", encoding="utf-8") as fh:
                fh.write(merged_fc)
            self.assertIsNone(M.validate_js_syntax(fc_path))

            node_script = f"""
            // Set up authentic Bahmni 0.93 globals BEFORE requiring formConditions.js (exact index.html load order)
            function realFlatten(observations) {{
              let out = [].concat(observations);
              observations.forEach(o => {{
                if (o.groupMembers && o.groupMembers.length) out = out.concat(realFlatten(o.groupMembers));
              }});
              return out;
            }}
            global.Bahmni = {{
              Common: {{ Obs: {{ ObservationUtil: {{ flattenObsToArray: realFlatten }} }} }},
              ConceptSet: {{
                FormConditions: {{}},
                ObservationMapper: function () {{
                  this.map = function (_saved, rootTree) {{ return rootTree; }};
                }}
              }}
            }};

            require({json.dumps(fc_path)});
            const rules = Bahmni.ConceptSet.FormConditions.rules;
            const ObservationUtil = Bahmni.Common.Obs.ObservationUtil;
            const assert = require('assert');

            let seq = 0;
            function mkObs(name, members, value) {{
              return {{ concept: {{ name }}, uniqueId: 'observation_' + (++seq), value, groupMembers: members || [], hide: false, disabled: false }};
            }}
            function buildValueMap(flattened) {{
              const m = {{}};
              flattened.forEach(o => {{ m[o.concept.name] = o.value; }});
              return m;
            }}
            function setObsState(obs, hidden) {{
              obs.hide = hidden;
              obs.disabled = hidden;
              (obs.groupMembers || []).forEach(ch => setObsState(ch, hidden));
            }}
            function applyConditions(flattened, res, formName, trigName, errors) {{
              for (const [k, hidden] of [['show', false], ['hide', true]]) {{
                (res[k] || []).forEach(target => {{
                  const hits = flattened.filter(o => o.concept.name === target);
                  if (!hits.length) errors.push(formName + ' :: ' + trigName + ' -> No element found with name : ' + target);
                  else hits.forEach(h => setObsState(h, hidden));
                }});
              }}
            }}
            // Mirrors Bahmni 0.93 conceptSet.js init: mapper.map() -> runFormConditionForAllObsRecursively()
            function openForm(rootTree, errors) {{
              const mapper = new Bahmni.ConceptSet.ObservationMapper();
              const rootForm = mapper.map([], rootTree, {{}});
              // Verify JSON.stringify never trips on non-enumerable __imnidFormRoot circular ref!
              JSON.stringify(rootForm);
              function recurse(formName, rootObs) {{
                rootObs.groupMembers.forEach(obs => {{
                  const fn = rules[obs.concept.name];
                  if (fn) {{
                    const flattened = ObservationUtil.flattenObsToArray([rootObs]);
                    const res = fn(formName, buildValueMap(flattened), {{}}) || {{}};
                    applyConditions(flattened, res, formName, obs.concept.name, errors);
                  }}
                  if (obs.groupMembers && obs.groupMembers.length) recurse(formName, obs);
                }});
              }}
              recurse(rootForm.concept.name, rootForm);
              return rootForm;
            }}
            // Mirrors Bahmni 0.93 observation.html + deregisterObservationUpdated:
            // passes IMMEDIATE PARENT SECTION (NOT rootForm!) as rootObservation AND formName = parentSection.concept.name!
            function clickFieldInSection(parentSection, conceptName, newValue, errors) {{
              const targetObs = parentSection.groupMembers.find(o => o.concept.name === conceptName);
              assert.ok(targetObs, 'Field not found in section: ' + conceptName);
              targetObs.value = newValue;
              const formName = parentSection.concept.name; // EXACT Bahmni 0.93 behavior!
              const fn = rules[conceptName];
              if (!fn) return;
              const flattened = ObservationUtil.flattenObsToArray([parentSection]);
              const res = fn(formName, buildValueMap(flattened), {{}}) || {{}};
              applyConditions(flattened, res, formName, conceptName, errors);
            }}

            // 1. Delivery summary: open hides Newborn 2/3/4 + Other; clicking Twin/Triplet/other/Single toggles sections!
            const otherNb = mkObs('Other Number of Newborns');
            const nb1Sec = mkObs('Newborn Information', [mkObs('Number of Newborns', [], undefined), otherNb]);
            const nb2 = mkObs('Newborn 2 Information', [mkObs('Sex newborn 2')]);
            const nb3 = mkObs('Newborn 3 Information', [mkObs('Sex newborn 3')]);
            const nb4 = mkObs('Newborn 4 Information', [mkObs('Sex newborn 4')]);
            const deliverySummary = mkObs('Delivery summary', [nb1Sec, nb2, nb3, nb4]);
            const err1 = [];
            openForm(deliverySummary, err1);
            assert.deepStrictEqual(err1, []);
            assert.strictEqual(nb2.hide, true);
            assert.strictEqual(nb3.hide, true);
            assert.strictEqual(nb4.hide, true);
            assert.strictEqual(otherNb.hide, true);

            // Click Twin -> Newborn 2 shown, 3 & 4 stay hidden!
            clickFieldInSection(nb1Sec, 'Number of Newborns', 'Twin', err1);
            assert.deepStrictEqual(err1, []);
            assert.strictEqual(nb2.hide, false);
            assert.strictEqual(nb2.groupMembers[0].hide, false);
            assert.strictEqual(nb3.hide, true);
            assert.strictEqual(nb4.hide, true);
            assert.strictEqual(otherNb.hide, true);

            // Click Triplet -> Newborn 2 & 3 shown, 4 hidden!
            clickFieldInSection(nb1Sec, 'Number of Newborns', 'Triplet', err1);
            assert.deepStrictEqual(err1, []);
            assert.strictEqual(nb2.hide, false);
            assert.strictEqual(nb3.hide, false);
            assert.strictEqual(nb4.hide, true);
            assert.strictEqual(otherNb.hide, true);

            // Click other -> Newborn 2, 3, 4 & Other Number of Newborns all shown!
            clickFieldInSection(nb1Sec, 'Number of Newborns', 'other', err1);
            assert.deepStrictEqual(err1, []);
            assert.strictEqual(nb2.hide, false);
            assert.strictEqual(nb3.hide, false);
            assert.strictEqual(nb4.hide, false);
            assert.strictEqual(otherNb.hide, false);

            // Click Single -> all hidden again!
            clickFieldInSection(nb1Sec, 'Number of Newborns', 'Single', err1);
            assert.deepStrictEqual(err1, []);
            assert.strictEqual(nb2.hide, true);
            assert.strictEqual(nb3.hide, true);
            assert.strictEqual(nb4.hide, true);
            assert.strictEqual(otherNb.hide, true);

            // 2. Instrumental Delivery form: open hides all 5 sibling sections; clicking Yes shows ALL 5 (including fn-guarded Delivery Details)!
            const delSec = mkObs('Delivery', [mkObs('Instrumental delivery', [], undefined)]);
            const dd = mkObs('Delivery Details');
            const iu = mkObs('Instrument Used');
            const ido = mkObs('Instrumental Delivery Outcome');
            const nc = mkObs('Newborn Complications');
            const pda = mkObs('Prerequisite during application');
            const instForm = mkObs('Instrumental Delivery form', [delSec, dd, iu, ido, nc, pda]);
            const err2 = [];
            openForm(instForm, err2);
            assert.deepStrictEqual(err2, []);
            assert.strictEqual(dd.hide, true);
            assert.strictEqual(iu.hide, true);
            assert.strictEqual(ido.hide, true);
            assert.strictEqual(nc.hide, true);
            assert.strictEqual(pda.hide, true);

            clickFieldInSection(delSec, 'Instrumental delivery', 'Yes', err2);
            assert.deepStrictEqual(err2, []);
            assert.strictEqual(dd.hide, false);
            assert.strictEqual(iu.hide, false);
            assert.strictEqual(ido.hide, false);
            assert.strictEqual(nc.hide, false);
            assert.strictEqual(pda.hide, false);

            clickFieldInSection(delSec, 'Instrumental delivery', 'No', err2);
            assert.deepStrictEqual(err2, []);
            assert.strictEqual(dd.hide, true);
            assert.strictEqual(iu.hide, true);

            // 3. NICU Admission Careform: Maternal Status inside HISTORY OF PRESENT ILLNESS has ZERO errors on BOTH open AND click!
            //    AND Temperature inside PHYSICAL EXAM obeys fn === "NICU Admission Careform" on BOTH open AND click!
            const hpiSec = mkObs('HISTORY OF PRESENT ILLNESS', [mkObs('Maternal Status', [], undefined)]);
            const tempObs = mkObs('Temperature');
            const peSec = mkObs('PHYSICAL EXAM', [mkObs('Temperature measured in (°C) or (°F)?', [], undefined), tempObs]);
            const nicuForm = mkObs('NICU Admission Careform', [hpiSec, peSec]);
            const errNicu = [];
            openForm(nicuForm, errNicu);
            assert.deepStrictEqual(errNicu, []);
            assert.strictEqual(tempObs.hide, true);
            clickFieldInSection(hpiSec, 'Maternal Status', 'Alive', errNicu);
            assert.deepStrictEqual(errNicu, []);
            clickFieldInSection(peSec, 'Temperature measured in (°C) or (°F)?', '°C', errNicu);
            assert.deepStrictEqual(errNicu, []);
            assert.strictEqual(tempObs.hide, false);
            clickFieldInSection(peSec, 'Temperature measured in (°C) or (°F)?', '°F', errNicu);
            assert.deepStrictEqual(errNicu, []);
            assert.strictEqual(tempObs.hide, true);

            // 4. Hospital's own ART Intake form (even with a section sharing the name HISTORY OF PRESENT ILLNESS!):
            //    hospital Maternal Status rule STILL works on BOTH open AND click!
            const artStatus = mkObs('ART Enrollment Status');
            const artIn = mkObs('ART Enrolled in');
            const artSec = mkObs('HISTORY OF PRESENT ILLNESS', [mkObs('Maternal Status', [], 'HIV Positive'), artStatus, artIn]);
            const artForm = mkObs('ART Intake', [artSec]);
            const errArt = [];
            openForm(artForm, errArt);
            assert.deepStrictEqual(errArt, []);
            assert.strictEqual(artStatus.hide, false);
            assert.strictEqual(artIn.hide, false);
            clickFieldInSection(artSec, 'Maternal Status', 'HIV Negative', errArt);
            assert.deepStrictEqual(errArt, []);
            assert.strictEqual(artStatus.hide, true);
            assert.strictEqual(artIn.hide, true);

            // 5. Multi-select "None" exclusivity validation (handles Bahmni 0.93's double-push array bug & dotted "None."):
            //    5a) Standalone None-only rule (Uterotonics given)
            const uAlone = rules['Uterotonics given']('Delivery summary', {{ 'Uterotonics given': ['None', 'None'] }});
            assert.strictEqual(uAlone.error, undefined);
            const uDottedAlone = rules['Uterotonics given']('Delivery summary', {{ 'Uterotonics given': ['None.', 'None.'] }});
            assert.strictEqual(uDottedAlone.error, undefined);
            const uConflict = rules['Uterotonics given']('Delivery summary', {{ 'Uterotonics given': ['None', 'None', 'Oxytocin', 'Oxytocin'] }});
            assert.strictEqual(uConflict.error, "None can't be selected with other options");
            const uOthersOnly = rules['Uterotonics given']('Delivery summary', {{ 'Uterotonics given': ['Oxytocin', 'Oxytocin', 'Misoprostol', 'Misoprostol'] }});
            assert.strictEqual(uOthersOnly.error, undefined);

            //    5b) Combined rule with existing show/hide skip logic (Maternal Chronic Conditions:):
            //        error is raised AND existing show/hide rules keep working unaffected!
            const mccScope = {{
              'Maternal Chronic Conditions:': ['None.', 'None.', 'Diabetes', 'Diabetes'],
              'Type of Diabetes': undefined,
              'Type of Hypertension': undefined,
              'If other specify:': undefined,
            }};
            const mccRes = rules['Maternal Chronic Conditions:']('NICU Admission Careform', mccScope);
            assert.strictEqual(mccRes.error, "None can't be selected with other options");
            assert.ok(mccRes.show.includes('Type of Diabetes'));
            assert.ok(mccRes.hide.includes('Type of Hypertension'));
            """
            run = subprocess.run(["node", "-e", node_script], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, msg=run.stderr)

    def test_ssh_deployer_auto_sudo_detection(self):
        from unittest.mock import patch
        from backend.modules.concepts import bahmni_ssh_deployer as Ssh

        calls = []

        class FakeSSH:
            def __init__(self, host, username, password, port=22, timeout=20):
                self.password = password
                self._client = None

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def exec(self, cmd, stdin_data=None, get_pty=False):
                calls.append(("exec", cmd))
                if "BACKUP_DIR=" in cmd:
                    return 0, "UID_NUM=1000\nCAN_WRITE=0\nBACKUP_DIR=/home/admin/bahmni_config_backup_ts\n", ""
                if "JSON_VALID=" in cmd:
                    return 0, "JSON_VALID=1\nHTTP_APP=200\nHTTP_FC=200\n", ""
                return 0, "", ""

            def exec_privileged(self, script, use_sudo):
                calls.append(("exec_privileged", use_sudo, script))
                return 0, "", ""

            def upload_file(self, local_path, remote_path):
                calls.append(("upload", remote_path))

        with tempfile.TemporaryDirectory() as td:
            app_p = os.path.join(td, "app.json")
            fc_p = os.path.join(td, "formConditions.js")
            with open(app_p, "w", encoding="utf-8") as fh:
                fh.write("{}")
            with open(fc_p, "w", encoding="utf-8") as fh:
                fh.write("// ok\n")

            with patch.object(Ssh, "_SSHClient", FakeSSH):
                res = Ssh.deploy_configs_via_ssh(
                    "10.0.0.5", "bahmniadmin", "secret", merged_app_path=app_p, merged_fc_path=fc_p
                )
            self.assertTrue(res["ok"])
            self.assertTrue(res["used_sudo"])
            priv_calls = [c for c in calls if c[0] == "exec_privileged"]
            self.assertEqual(len(priv_calls), 1)
            self.assertTrue(priv_calls[0][1])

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

    def test_generate_and_merge_ethiopia_moh_skip_logics_json(self):
        """Translate bundled IMNID formConditions.js -> Ethiopia MoH skipLogics.json and verify idempotent merge."""
        bundled_fc = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "bahmni_config",
            "formConditions.js",
        )
        with open(bundled_fc, "r", encoding="utf-8") as fh:
            fc_text = fh.read()

        rules = M.generate_skip_logics_from_form_conditions(fc_text)
        self.assertGreaterEqual(len(rules), 380)

        by_dep = {r["dependent"]: r for r in rules}
        # 1. Single-choice equality -> action: show, operator: =
        self.assertEqual(by_dep["Place of ANC Visit"]["action"], "show")
        self.assertEqual(
            by_dep["Place of ANC Visit"]["logics"],
            [{"trigger": "ANC Contact", "value": "Yes", "operator": "="}],
        )
        # 2. Multi-value OR -> action: show, operator: OR
        self.assertEqual(by_dep["Newborn 2 Information"]["action"], "show")
        self.assertEqual(by_dep["Newborn 2 Information"]["logics"][0]["operator"], "OR")
        self.assertEqual(
            by_dep["Newborn 2 Information"]["logics"][0]["orValues"],
            ["Twin", "Triplet", "other"],
        )
        # 3. Multi-select option -> IMNID-only concept uses action: show; shared hospital lab concept uses safe action: hide
        self.assertEqual(by_dep["Abdomen n"]["action"], "show")
        self.assertEqual(
            by_dep["Abdomen n"]["logics"],
            [{"trigger": "Any abnormality from System Examination", "value": "Abdomen", "operator": "="}],
        )
        self.assertEqual(by_dep["Hemoglobin"]["action"], "hide")
        self.assertEqual(
            by_dep["Hemoglobin"]["logics"],
            [{"trigger": "CBC", "value": "Not Done", "operator": "="}],
        )
        # 4. Numeric equality hide (Gravida == 1) -> IMNID-only targets hidden; shared hospital Parity skipped!
        self.assertNotIn("Parity", by_dep)
        self.assertEqual(by_dep["Number of Operative vaginal delivery"]["action"], "hide")
        self.assertEqual(
            by_dep["Number of Operative vaginal delivery"]["logics"],
            [{"trigger": "Gravida", "value": 1, "operator": "="}],
        )
        # 5. Boolean trigger -> native JSON boolean True
        self.assertEqual(by_dep["What method was used to measure gestational age"]["action"], "show")
        self.assertEqual(
            by_dep["What method was used to measure gestational age"]["logics"],
            [{"trigger": "Is the method used to calculate gestational age known?", "value": True, "operator": "="}],
        )
        # 6. Truly multi-form shared concepts -> action: hide (never hides Vitals/Delivery summary/Lab!)
        self.assertEqual(by_dep["Temperature"]["action"], "hide")
        self.assertEqual(by_dep["Temperature"]["logics"][0]["value"], "°F")
        self.assertEqual(by_dep["Apgar Score 1st min"]["action"], "hide")
        self.assertEqual(by_dep["Apgar Score 1st min"]["logics"][0]["value"], "No")
        self.assertEqual(by_dep["Delivery Details"]["action"], "hide")
        self.assertEqual(by_dep["Delivery Details"]["logics"][0]["value"], "No")

        # 7. IMNID clinical fields (Maternal History / Delivery / Discharge / NICU) -> action: show
        #    (hidden by default on page load, visible when clicking Yes, hidden when clicking No!)
        for dep_name in (
            "LNMP Date",
            "Number of Previous Abortions",
            "HIV Result",
            "Appointment date",
            "Indication",
            "on HAART",
            "last culture date",
        ):
            self.assertEqual(by_dep[dep_name]["action"], "show", msg=f"{dep_name} should default hidden (action=show)")

        # Disambiguated form-guarded targets (e.g. Delivery Details set 2, sensitivity?) -> action: show
        disamb_fc = fc_text.replace('P["Delivery Details"]', 'P["Delivery Details set 2"]').replace(
            'P["sensitivity"]', 'P["sensitivity?"]'
        )
        disamb_by_dep = {r["dependent"]: r for r in M.generate_skip_logics_from_form_conditions(disamb_fc)}
        self.assertEqual(disamb_by_dep["Delivery Details set 2"]["action"], "show")
        self.assertEqual(disamb_by_dep["sensitivity?"]["action"], "show")

        # Verify IMNID_NOT_IN_IMPORT_TARGETS header omits unimported form targets
        hdr_fc = '// IMNID_NOT_IN_IMPORT_TARGETS: ["Place of ANC Visit"]\n' + fc_text
        hdr_rules = {r["dependent"]: r for r in M.generate_skip_logics_from_form_conditions(hdr_fc)}
        self.assertNotIn("Place of ANC Visit", hdr_rules)

        # Verify merge skips any dependent already controlled by an existing hospital rule
        existing_with_collision = [
            {"logics": [{"hiddenFields": []}], "action": "none", "dependent": "none", "logic_key": 0},
            {"logics": [{"trigger": "Hospital Trigger", "value": "Yes", "operator": "="}], "action": "show", "dependent": "Place of ANC Visit", "logic_key": 5},
        ]
        m_col, e_col, s_col = M.merge_skip_logics_json(json.dumps(existing_with_collision), new_fc_text=fc_text)
        col_parsed = json.loads(m_col)
        self.assertEqual([r for r in col_parsed if r.get("dependent") == "Place of ANC Visit"], [existing_with_collision[1]])
        self.assertTrue(any(e.key == "Place of ANC Visit" and e.action == "SKIPPED_EXISTING_HOSPITAL_RULE" for e in e_col))

        # Every rule has valid skipLogicProcessor operator and imnid_managed tag
        for r in rules:
            self.assertTrue(r.get("imnid_managed"))
            self.assertIn(r["action"], ("show", "hide"))
            for lg in r["logics"]:
                self.assertIn(lg["operator"], ("=", "OR"))

        # Idempotent merge preserving existing Ethiopia MoH hospital rules (logic_key 0..59)
        existing_hospital = [
            {
                "logics": [{"hiddenFields": ["Placeholder"]}],
                "action": "none",
                "dependent": "none",
                "logic_key": 0,
            },
            {
                "logics": [{"trigger": "Triage Chief Complaint", "value": "Other", "operator": "="}],
                "action": "show",
                "dependent": "Other",
                "logic_key": 6,
            },
            {
                "logics": [{"trigger": "ANC Visit Number", "value": "Visit 7", "operator": "="}],
                "conditionType": "either",
                "action": "show",
                "dependent": "ANC Seventh Visit",
                "logic_key": 59,
            },
        ]
        existing_text = json.dumps(existing_hospital, indent=2)

        merged1, entries1, stats1 = M.merge_skip_logics_json(existing_text, new_fc_text=fc_text)
        self.assertEqual(stats1["existing_count"], 3)
        self.assertEqual(stats1["imnid_count"], len(rules))
        self.assertFalse(stats1["replaced_previous"])

        parsed1 = json.loads(merged1)
        self.assertEqual(parsed1[:3], existing_hospital)
        self.assertEqual(parsed1[3]["logic_key"], 60)
        self.assertEqual(parsed1[-1]["logic_key"], 59 + len(rules))

        # Second merge is byte-for-byte identical (100% idempotent)
        merged2, _, stats2 = M.merge_skip_logics_json(merged1, new_fc_text=fc_text)
        self.assertEqual(merged1, merged2)
        self.assertTrue(stats2["replaced_previous"])
        self.assertEqual(stats2["previous_imnid_removed"], len(rules))

        # write_merged_configs writes skipLogics.json ONLY when existing_skip_logics_text is provided
        with tempfile.TemporaryDirectory() as td:
            res_std = M.write_merged_configs(
                out_dir=os.path.join(td, "std"),
                new_ui_text="{}",
                new_fc_text=fc_text,
                existing_app_text='{"id":"bahmni.clinical","config":{"conceptSetUI":{}}}',
                existing_fc_text="Bahmni.ConceptSet.FormConditions.rules = {};\n",
            )
            self.assertIsNone(res_std.merged_skip_logics_path)
            self.assertFalse(os.path.exists(os.path.join(td, "std", "merged", "skipLogics.json")))

            res_eth = M.write_merged_configs(
                out_dir=os.path.join(td, "eth"),
                new_ui_text="{}",
                new_fc_text=fc_text,
                existing_app_text='{"id":"bahmni.clinical","config":{"conceptSetUI":{}}}',
                existing_fc_text="Bahmni.ConceptSet.FormConditions.rules = {};\n",
                existing_skip_logics_text=existing_text,
            )
            self.assertIsNotNone(res_eth.merged_skip_logics_path)
            self.assertTrue(os.path.isfile(res_eth.merged_skip_logics_path))
            self.assertTrue(os.path.isfile(res_eth.backup_skip_logics_path))
            self.assertIn("skipLogics.json", res_eth.summary_line())
            self.assertEqual(res_eth.skip_existing_count, 3)
            self.assertEqual(res_eth.skip_imnid_count, len(rules))

    def test_cross_section_trigger_alignment_for_ethiopia_moh_skip_logics(self):
        """Verify ensure_cross_section_triggers_aligned_on_server promotes Number of Newborns +
        Other Number of Newborns onto Delivery summary form and replaces 1-field Delivery set 1
        with Instrumental delivery? on Instrumental Delivery form, and is 100% idempotent."""
        from unittest.mock import patch

        fc_meta = (
            '// IMNID_CROSS_SECTION_PARENTS: {"Delivery set 1": "Instrumental Delivery form", '
            '"Newborn Information": "Delivery summary form"}\n'
        )
        parsed_cs = M.extract_cross_section_parents(fc_meta)
        self.assertEqual(
            parsed_cs,
            {
                "Delivery set 1": "Instrumental Delivery form",
                "Newborn Information": "Delivery summary form",
            },
        )

        # Simulated OpenMRS concept store mirroring Boru Hospital's Delivery summary & Instrumental Delivery
        store = {
            "u-ds-form": {
                "uuid": "u-ds-form",
                "display": "Delivery summary form",
                "name": {"name": "Delivery summary form"},
                "names": [{"name": "Delivery summary form", "conceptNameType": "FULLY_SPECIFIED"}],
                "set": True,
                "setMembers": ["u-amtsl", "u-nb1", "u-nb2", "u-nb3", "u-nb4", "u-hiv"],
            },
            "u-amtsl": {"uuid": "u-amtsl", "display": "AMTSL", "name": {"name": "AMTSL"}, "names": [], "set": True, "setMembers": []},
            "u-nb1": {
                "uuid": "u-nb1",
                "display": "Newborn Information",
                "name": {"name": "Newborn Information"},
                "names": [{"name": "Newborn Information", "conceptNameType": "FULLY_SPECIFIED"}],
                "set": True,
                "setMembers": ["u-num-nb", "u-other-nb", "u-birth-out"],
            },
            "u-num-nb": {"uuid": "u-num-nb", "display": "Number of Newborns", "name": {"name": "Number of Newborns"}, "names": [], "set": False},
            "u-other-nb": {"uuid": "u-other-nb", "display": "Other Number of Newborns", "name": {"name": "Other Number of Newborns"}, "names": [], "set": False},
            "u-birth-out": {"uuid": "u-birth-out", "display": "birth outcome?", "name": {"name": "birth outcome?"}, "names": [], "set": False},
            "u-nb2": {"uuid": "u-nb2", "display": "Newborn 2 Information", "name": {"name": "Newborn 2 Information"}, "names": [], "set": True, "setMembers": []},
            "u-nb3": {"uuid": "u-nb3", "display": "Newborn 3 Information", "name": {"name": "Newborn 3 Information"}, "names": [], "set": True, "setMembers": []},
            "u-nb4": {"uuid": "u-nb4", "display": "Newborn 4 Information", "name": {"name": "Newborn 4 Information"}, "names": [], "set": True, "setMembers": []},
            "u-hiv": {"uuid": "u-hiv", "display": "HIV Testing & Prophylaxis", "name": {"name": "HIV Testing & Prophylaxis"}, "names": [], "set": True, "setMembers": []},
            "u-id-form": {
                "uuid": "u-id-form",
                "display": "Instrumental Delivery form",
                "name": {"name": "Instrumental Delivery form"},
                "names": [{"name": "Instrumental Delivery form", "conceptNameType": "FULLY_SPECIFIED"}],
                "set": True,
                "setMembers": ["u-id-date", "u-deliv1", "u-instr-used", "u-dd2"],
            },
            "u-id-date": {"uuid": "u-id-date", "display": "Instrumental Delivery event date", "name": {"name": "Instrumental Delivery event date"}, "names": [], "set": False},
            "u-deliv1": {
                "uuid": "u-deliv1",
                "display": "Delivery set 1",
                "name": {"name": "Delivery set 1"},
                "names": [{"name": "Delivery set 1", "conceptNameType": "FULLY_SPECIFIED"}],
                "set": True,
                "setMembers": ["u-inst-q"],
            },
            "u-inst-q": {"uuid": "u-inst-q", "display": "Instrumental delivery?", "name": {"name": "Instrumental delivery?"}, "names": [], "set": False},
            "u-instr-used": {"uuid": "u-instr-used", "display": "Instrument Used", "name": {"name": "Instrument Used"}, "names": [], "set": True, "setMembers": []},
            "u-dd2": {"uuid": "u-dd2", "display": "Delivery Details set 2", "name": {"name": "Delivery Details set 2"}, "names": [], "set": True, "setMembers": []},
        }
        post_calls = []

        def _hydrate(obj):
            out = dict(obj)
            if "setMembers" in obj:
                out["setMembers"] = [
                    {
                        "uuid": mu,
                        "display": store[mu]["display"],
                        "name": store[mu]["name"],
                        "names": store[mu].get("names", []),
                        "set": store[mu].get("set", False),
                    }
                    for mu in obj["setMembers"]
                ]
            return out

        class FakeResp:
            def __init__(self, status, data):
                self.status = status
                self.data = data
                self.text = json.dumps(data)

        class FakeApiClient:
            def __init__(self, *a, **kw):
                pass

            def preflight(self):
                return {"datatypes": {"n/a": "dt-na"}, "classes": {"misc": "cl-misc"}}

            def get(self, path):
                if path.startswith("/concept?q="):
                    import urllib.parse
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
                    q = (qs.get("q") or [""])[0].lower()
                    res = [_hydrate(v) for v in store.values() if q in v["display"].lower()]
                    return FakeResp(200, {"results": res})
                if path.startswith("/concept/"):
                    u = path.split("/concept/", 1)[1].split("?", 1)[0]
                    if u in store:
                        return FakeResp(200, _hydrate(store[u]))
                return FakeResp(404, {})

            def post(self, path, payload):
                post_calls.append((path, payload))
                u = path.split("/concept/", 1)[1]
                store[u]["setMembers"] = list(payload["setMembers"])
                return FakeResp(200, _hydrate(store[u]))

        skip_rules = [
            {"logics": [{"trigger": "Number of Newborns", "value": "other.", "operator": "="}], "action": "show", "dependent": "Other Number of Newborns"},
            {"logics": [{"trigger": "Number of Newborns", "orValues": ["Twin.", "Triplet", "other."], "operator": "OR"}], "action": "show", "dependent": "Newborn 2 Information"},
            {"logics": [{"trigger": "Number of Newborns", "orValues": ["Triplet", "other."], "operator": "OR"}], "action": "show", "dependent": "Newborn 3 Information"},
            {"logics": [{"trigger": "Number of Newborns", "value": "other.", "operator": "="}], "action": "show", "dependent": "Newborn 4 Information"},
            {"logics": [{"trigger": "Instrumental delivery?", "value": "Yes", "operator": "="}], "action": "show", "dependent": "Instrument Used"},
            {"logics": [{"trigger": "Instrumental delivery?", "value": "Yes", "operator": "="}], "action": "show", "dependent": "Delivery Details set 2"},
        ]

        with patch.object(B, "ApiClient", FakeApiClient):
            res1 = B.ensure_cross_section_triggers_aligned_on_server(
                base_url="https://192.168.10.5/openmrs",
                username="superman",
                password="pw",
                cross_section_parents=parsed_cs,
                skip_rules=skip_rules,
            )
            self.assertEqual(len(res1["aligned"]), 2)
            self.assertEqual(res1["errors"], [])

            # Delivery summary form: Number of Newborns & Other Number of Newborns right before Newborn Information!
            self.assertEqual(
                store["u-ds-form"]["setMembers"],
                ["u-amtsl", "u-num-nb", "u-other-nb", "u-nb1", "u-nb2", "u-nb3", "u-nb4", "u-hiv"],
            )
            # Newborn Information retains all remaining Newborn 1 fields!
            self.assertEqual(store["u-nb1"]["setMembers"], ["u-birth-out"])

            # Instrumental Delivery form: 1-field wrapper Delivery set 1 replaced cleanly by Instrumental delivery?!
            self.assertEqual(
                store["u-id-form"]["setMembers"],
                ["u-id-date", "u-inst-q", "u-instr-used", "u-dd2"],
            )

            # Second run is 100% idempotent (0 POST calls!)
            post_calls.clear()
            res2 = B.ensure_cross_section_triggers_aligned_on_server(
                base_url="https://192.168.10.5/openmrs",
                username="superman",
                password="pw",
                cross_section_parents=parsed_cs,
                skip_rules=skip_rules,
            )
            self.assertEqual(res2["aligned"], [])
            self.assertEqual(sorted(res2["already_aligned"]), ["Delivery summary form", "Instrumental Delivery form"])
            self.assertEqual(post_calls, [])


if __name__ == "__main__":
    unittest.main()
