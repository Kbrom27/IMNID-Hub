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

        # Dashboard merge produces valid Bahmni 0.93 hideEmptyDisplayControl read-only sections
        existing_dash = json.dumps({
            "general": {
                "sections": {
                    "existing": {"type": "obs"},
                    "Forms-2.0": {"type": "formsV2", "dashboardConfig": {"title": None, "maximumNoOfVisits": 1}, "formGroup": []},
                }
            }
        })
        sections = bef.build_archived_dashboard_sections(matches, existing_dashboard_text=existing_dash)
        merged_dash, _, stats = merge_dashboard_json(existing_dash, sections, tab_placement="general")
        parsed_dash = json.loads(merged_dash)
        self.assertEqual(stats["added"], 2)
        sec_vals = list(parsed_dash["general"]["sections"].values())
        obs_sec = next(s for s in sec_vals if s.get("type") == "observation")
        fm_sec = next(s for s in sec_vals if s.get("type") == "formsV2" and s.get("formGroup"))
        self.assertNotIn("config", obs_sec)
        self.assertTrue(obs_sec["isObservation"])
        self.assertTrue(obs_sec["hideEmptyDisplayControl"])
        self.assertEqual(obs_sec["dashboardConfig"]["conceptNames"], ["Maternal History"])
        self.assertTrue(obs_sec["dashboardConfig"]["showDetailsButton"])
        self.assertEqual(obs_sec["dashboardConfig"]["numberOfVisits"], 10)
        self.assertEqual(obs_sec["expandedViewConfig"]["conceptNames"], ["Maternal History"])
        self.assertEqual(fm_sec["formGroup"], ["Delivery Summary"])
        self.assertTrue(fm_sec["hideEmptyDisplayControl"])
        self.assertIn("title", fm_sec["dashboardConfig"])
        self.assertEqual(fm_sec["dashboardConfig"]["maximumNoOfVisits"], 10)

    def test_option_b_normalize_upgrades_legacy_v285_config_schema_and_detects_form_type(self):
        legacy_sections = {
            "imnid_archived_obs_maternal_history_oldmh": {
                "type": "observation",
                "displayOrder": 900,
                "title": "Maternal History (Archived History)",
                "config": {
                    "conceptNames": ["Maternal History"],
                    "numberOfVisits": 10,
                    "showDetailsButton": True,
                    "hideEmptyDisplayControl": True,
                },
            },
            "imnid_archived_form_delivery_summary_fbds": {
                "type": "forms",
                "displayOrder": 901,
                "title": "Delivery Summary (Archived History)",
                "formGroup": ["Delivery Summary"],
                "dashboardConfig": {"maximumNoOfVisits": 10},
                "hideEmptyDisplayControl": True,
            },
        }
        dash_v2_react = json.dumps({"general": {"sections": {"f": {"type": "formsV2React"}}}})
        upgraded = bef.normalize_archived_dashboard_sections(legacy_sections, existing_dashboard_text=dash_v2_react)
        obs = upgraded["imnid_archived_obs_maternal_history_oldmh"]
        fm = upgraded["imnid_archived_form_delivery_summary_fbds"]
        self.assertNotIn("config", obs)
        self.assertTrue(obs["isObservation"])
        self.assertTrue(obs["hideEmptyDisplayControl"])
        self.assertEqual(obs["dashboardConfig"]["conceptNames"], ["Maternal History"])
        self.assertEqual(fm["type"], "formsV2React")
        self.assertIsNone(fm["dashboardConfig"]["title"])

    def test_extract_member_display_name_prefers_fully_specified_over_display(self):
        member = {
            "uuid": "m-1",
            "display": "MH Short",
            "names": [
                {"name": "MH Short", "conceptNameType": "SHORT"},
                {"name": "Maternal History", "conceptNameType": "FULLY_SPECIFIED"},
            ],
        }
        self.assertEqual(bef._extract_member_display_name(member), "Maternal History")

    def test_option_a_node_vm_blocks_new_entry_consultation_edit_and_dashboard_edit(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        entries = [{
            "name": "Maternal History",
            "uuid": "old-mh-uuid",
            "source": "obs_templates",
            "replacement": "Maternal History form",
        }]
        fc_js, _ = bef.merge_readonly_forms_into_fc("", entries)
        cc_js, cc_list = bef.merge_readonly_forms_into_custom_control_js("", entries)
        self.assertEqual(len(cc_list), 1)
        # Idempotency check for customControl.js
        cc_js_2, cc_list_2 = bef.merge_readonly_forms_into_custom_control_js(cc_js, entries)
        self.assertEqual(len(cc_list_2), 1)
        self.assertEqual(cc_js_2.count(bef.IMNID_READONLY_START), 1)

        with tempfile.TemporaryDirectory() as td:
            fc_path = Path(td) / "fc.js"
            cc_path = Path(td) / "cc.js"
            harness_path = Path(td) / "harness.js"
            fc_path.write_text(fc_js, encoding="utf-8")
            cc_path.write_text(cc_js, encoding="utf-8")

            # Syntax check both generated JS files
            for p in (fc_path, cc_path):
                chk = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
                self.assertEqual(chk.returncode, 0, chk.stderr)

            harness = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

// Minimal DOM implementation supporting matches, closest, querySelector, querySelectorAll, events
function parseSimple(sel) {
  sel = sel.trim();
  const attrRe = /\[([^\]=~*^$|]+)(?:([*^$~|]?=)"?([^"\]]*?)"?(?:\s+i)?)?\]/g;
  const attrs = [];
  let stripped = sel.replace(attrRe, (_, k, op, v) => {
    const ci = /\s+i\s*\]$/i.test(_);
    attrs.push({ k: k.trim(), op: op || '', v: v === undefined ? null : v, ci });
    return '';
  });
  const classes = [];
  stripped = stripped.replace(/\.([a-zA-Z0-9_-]+)/g, (_, c) => { classes.push(c); return ''; });
  let id = null;
  stripped = stripped.replace(/#([a-zA-Z0-9_-]+)/g, (_, i) => { id = i; return ''; });
  const tag = stripped.trim().toUpperCase() || null;
  return { tag, id, classes, attrs };
}
function matchSimple(el, sel) {
  if (!el || el.nodeType !== 1) return false;
  const p = parseSimple(sel);
  if (p.tag && el.tagName !== p.tag) return false;
  if (p.id && el.id !== p.id) return false;
  for (const c of p.classes) if (!el.classList.contains(c)) return false;
  for (const a of p.attrs) {
    if (!el.hasAttribute(a.k)) return false;
    const got = String(el.getAttribute(a.k) || '');
    if (a.op === '=') {
      if (a.ci ? got.toLowerCase() !== a.v.toLowerCase() : got !== a.v) return false;
    } else if (a.op === '*=') {
      if (a.ci ? !got.toLowerCase().includes(a.v.toLowerCase()) : !got.includes(a.v)) return false;
    }
  }
  return true;
}
function splitTopLevelCommas(raw) {
  const parts = [];
  let cur = '', inBracket = false, quote = '';
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    if (quote) { cur += ch; if (ch === quote) quote = ''; continue; }
    if (ch === '"' || ch === "'") { quote = ch; cur += ch; continue; }
    if (ch === '[') { inBracket = true; cur += ch; continue; }
    if (ch === ']') { inBracket = false; cur += ch; continue; }
    if (ch === ',' && !inBracket) { parts.push(cur.trim()); cur = ''; continue; }
    cur += ch;
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts;
}
function splitDescendant(part) {
  const segs = [];
  let cur = '', inBracket = false, quote = '';
  for (let i = 0; i < part.length; i++) {
    const ch = part[i];
    if (quote) { cur += ch; if (ch === quote) quote = ''; continue; }
    if (ch === '"' || ch === "'") { quote = ch; cur += ch; continue; }
    if (ch === '[') { inBracket = true; cur += ch; continue; }
    if (ch === ']') { inBracket = false; cur += ch; continue; }
    if (/\s/.test(ch) && !inBracket) { if (cur.trim()) segs.push(cur.trim()); cur = ''; continue; }
    cur += ch;
  }
  if (cur.trim()) segs.push(cur.trim());
  return segs;
}
function matchOne(el, raw) {
  if (!el || el.nodeType !== 1) return false;
  return splitTopLevelCommas(raw).some(part => {
    const segs = splitDescendant(part);
    if (!segs.length || !matchSimple(el, segs[segs.length - 1])) return false;
    let cur = el.parentElement;
    for (let s = segs.length - 2; s >= 0; s--) {
      while (cur && !matchSimple(cur, segs[s])) cur = cur.parentElement;
      if (!cur) return false;
      cur = cur.parentElement;
    }
    return true;
  });
}
class El {
  constructor(tag, attrs = {}, children = [], text = '') {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.children = [];
    this.parentElement = null;
    this.style = {};
    this.value = attrs.value || '';
    this.disabled = Boolean(attrs.disabled);
    this.readOnly = Boolean(attrs.readOnly);
    this._ownText = text;
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'disabled' || k === 'readOnly' || k === 'value') continue;
      this.attrs[k] = String(v);
    }
    this.classList = {
      contains: (c) => this.className.split(/\s+/).filter(Boolean).includes(c),
    };
    for (const ch of children) this.appendChild(ch);
  }
  get id() { return this.attrs.id || ''; }
  get className() { return this.attrs.class || ''; }
  set className(v) { this.attrs.class = String(v || ''); }
  get textContent() {
    if (this._ownText && this.children.length === 0) return this._ownText;
    return this._ownText + this.children.map(c => c.textContent).join('');
  }
  set textContent(v) { this._ownText = String(v || ''); this.children = []; }
  get firstChild() { return this.children[0] || null; }
  appendChild(c) { c.parentElement = this; this.children.push(c); return c; }
  insertBefore(c, ref) {
    c.parentElement = this;
    const idx = this.children.indexOf(ref);
    if (idx === -1) this.children.push(c); else this.children.splice(idx, 0, c);
    return c;
  }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  matches(sel) { return matchOne(this, sel); }
  closest(sel) {
    let cur = this;
    while (cur && cur.nodeType === 1) {
      if (cur.matches(sel)) return cur;
      cur = cur.parentElement;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => {
      for (const ch of n.children) {
        if (ch.nodeType === 1) {
          if (matchOne(ch, sel)) out.push(ch);
          walk(ch);
        }
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

const listeners = {};
const winListeners = {};
const pickerOld = new El('button', {}, [], 'Maternal History');
const pickerNew = new El('button', {}, [], 'Maternal History form');
const obsPicker = new El('div', { class: 'template-control' }, [pickerOld, pickerNew]);

// Bahmni 0.93 sibling <form> layout for OLD locked form
const oldExpandBtn = new El('button', { title: 'Expand All' }, [], 'Expand All');
const oldRemoveBtn = new El('button', { title: 'Remove' }, [], '');
const oldInput = new El('input', { value: 'Para 2' });
const oldTextarea = new El('textarea', { value: 'Saved note' });
const oldSelect = new El('select', {}, []);
const oldCodedBtn = new El('button', {}, [], 'Yes');
const oldAddMoreBtn = new El('button', {}, [], 'Add More');
const oldEditableDiv = new El('div', { contenteditable: 'true' }, [], 'Editable');
const oldForm = new El('form', {}, [oldInput, oldTextarea, oldSelect, oldCodedBtn, oldAddMoreBtn, oldEditableDiv]);
const oldHeaderDiv = new El('div', { class: 'header' }, [new El('h2', {}, [], 'Maternal History'), oldExpandBtn, oldRemoveBtn]);
const oldSection = new El('section', { class: 'obs-section' }, [oldHeaderDiv, oldForm]);

// Sibling NEW replacement form must remain completely unlocked!
const newInput = new El('input', { value: 'New entry' });
const newCodedBtn = new El('button', {}, [], 'Yes');
const newForm = new El('form', {}, [newInput, newCodedBtn]);
const newHeaderDiv = new El('div', { class: 'header' }, [new El('h2', {}, [], 'Maternal History form')]);
const newSection = new El('section', { class: 'obs-section' }, [newHeaderDiv, newForm]);

// Patient Dashboard table rows with Edit + View buttons
const dashOldEdit = new El('button', { title: 'Edit', 'ng-click': 'editForm(row)' }, [], 'Edit');
const dashOldView = new El('button', { title: 'Details' }, [], 'View');
const dashOldRow = new El('tr', {}, [
  new El('td', {}, [], '12 Dec 2026'),
  new El('td', {}, [], 'Maternal History'),
  new El('td', {}, [dashOldEdit, dashOldView]),
]);
const dashNewEdit = new El('button', { title: 'Edit', 'ng-click': 'editForm(row)' }, [], 'Edit');
const dashNewRow = new El('tr', {}, [
  new El('td', {}, [], '22 Dec 2026'),
  new El('td', {}, [], 'Maternal History form'),
  new El('td', {}, [dashNewEdit]),
]);
const dashTable = new El('table', {}, [new El('tbody', {}, [dashOldRow, dashNewRow])]);
const dashSection = new El('div', { class: 'dashboard-section' }, [dashTable]);

const body = new El('body', {}, [obsPicker, oldSection, newSection, dashSection]);
const docEl = new El('html', {}, [body]);

const document = {
  documentElement: docEl,
  readyState: 'complete',
  createElement: (tag) => new El(tag),
  querySelectorAll: (sel) => docEl.querySelectorAll(sel),
  querySelector: (sel) => docEl.querySelector(sel),
  addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
};
const window = {
  location: {
    pathname: '/bahmni/clinical/index.html',
    hash: '#/default/patient/p1/dashboard/concept-set-group/observations',
  },
  addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); },
};

const ctx = {
  window,
  document,
  setTimeout: (fn) => { fn(); return 1; },
  clearTimeout: () => {},
  Date,
  console,
};
vm.runInNewContext(fs.readFileSync(process.argv[2], 'utf8'), ctx);

// Picker assertions
assert.strictEqual(pickerOld.getAttribute('data-imnid-locked'), 'true');
assert.strictEqual(pickerOld.disabled, true);
assert.strictEqual(pickerNew.getAttribute('data-imnid-locked'), null);
assert.strictEqual(pickerNew.disabled, false);

// Open saved OLD form (sibling <form>) assertions: ALL edit controls locked, values preserved, Expand usable
assert.strictEqual(oldSection.getAttribute('data-imnid-locked-container'), 'true');
assert.ok(oldSection.querySelector('.imnid-readonly-banner'));
assert.strictEqual(oldInput.disabled, true);
assert.strictEqual(oldInput.readOnly, true);
assert.strictEqual(oldInput.value, 'Para 2');
assert.strictEqual(oldTextarea.disabled, true);
assert.strictEqual(oldTextarea.value, 'Saved note');
assert.strictEqual(oldSelect.disabled, true);
assert.strictEqual(oldCodedBtn.disabled, true);
assert.strictEqual(oldAddMoreBtn.disabled, true);
assert.strictEqual(oldRemoveBtn.disabled, true);
assert.strictEqual(oldEditableDiv.getAttribute('contenteditable'), 'false');
assert.strictEqual(oldExpandBtn.disabled, false);

// Sibling NEW form ("Maternal History form") MUST stay completely unlocked
assert.strictEqual(newSection.getAttribute('data-imnid-locked-container'), null);
assert.strictEqual(newInput.disabled, false);
assert.strictEqual(newCodedBtn.disabled, false);

// Dashboard Edit button locked ONLY on OLD row; View stays unlocked; NEW row Edit stays unlocked
assert.strictEqual(dashOldEdit.getAttribute('data-imnid-locked-edit'), 'true');
assert.strictEqual(dashOldEdit.disabled, true);
assert.strictEqual(dashOldView.disabled, false);
assert.strictEqual(dashOldView.getAttribute('data-imnid-locked-edit'), null);
assert.strictEqual(dashNewEdit.disabled, false);
assert.strictEqual(dashNewEdit.getAttribute('data-imnid-locked-edit'), null);

// Capture-phase click blocker stops clicks on locked Edit & locked field
let prevented = 0, stopped = 0;
const ev = {
  type: 'click',
  target: dashOldEdit,
  preventDefault() { prevented++; },
  stopImmediatePropagation() { stopped++; },
};
for (const fn of listeners.click) fn(ev);
assert.ok(prevented >= 1 && stopped >= 1);

// Also verify sibling <div> rows WITHOUT <tr>/<li> do NOT falsely lock the new form's Edit button!
const divOldEdit = new El('button', { title: 'Edit' }, [], 'Edit');
const divNewEdit = new El('button', { title: 'Edit' }, [], 'Edit');
const divList = new El('div', { class: 'custom-forms-list' }, [
  new El('div', { class: 'custom-row' }, [new El('span', { class: 'form-name' }, [], 'Maternal History'), divOldEdit]),
  new El('div', { class: 'custom-row' }, [new El('span', { class: 'form-name' }, [], 'Maternal History form'), divNewEdit]),
]);
dashSection.appendChild(divList);

// Also verify pure Patient Dashboard route (#/default/patient/p1/dashboard) locks Dashboard Edit
const dashOnlyEdit = new El('button', { title: 'Edit' }, [], 'Edit');
const dashOnlyRow = new El('tr', {}, [new El('td', {}, [], 'Maternal History'), new El('td', {}, [dashOnlyEdit])]);
dashTable.children[0].appendChild(dashOnlyRow);
window.location.hash = '#/default/patient/p1/dashboard';
for (const fn of (winListeners.hashchange || [])) fn();
assert.strictEqual(dashOnlyEdit.getAttribute('data-imnid-locked-edit'), 'true');
assert.strictEqual(dashOnlyEdit.disabled, true);
assert.strictEqual(divOldEdit.getAttribute('data-imnid-locked-edit'), 'true');
assert.strictEqual(divNewEdit.getAttribute('data-imnid-locked-edit'), null);
assert.strictEqual(divNewEdit.disabled, false);

// Keyboard safety: Tab and Ctrl+C stay allowed; typing/Enter blocked on locked input
let tabPrev = 0, copyPrev = 0, typePrev = 0;
const tabEv = { type: 'keydown', key: 'Tab', target: oldInput, preventDefault() { tabPrev++; }, stopImmediatePropagation() {} };
const copyEv = { type: 'keydown', key: 'c', ctrlKey: true, target: oldInput, preventDefault() { copyPrev++; }, stopImmediatePropagation() {} };
const typeEv = { type: 'keydown', key: 'a', target: oldInput, preventDefault() { typePrev++; }, stopImmediatePropagation() {} };
for (const fn of listeners.keydown) { fn(tabEv); fn(copyEv); fn(typeEv); }
assert.strictEqual(tabPrev, 0);
assert.strictEqual(copyPrev, 0);
assert.ok(typePrev >= 1);

// Now test customControl.js formsTableDirective wrapper (passes $scope/$element/$attrs; handles missing directive & string controller)
let runFn = null;
const invokedLocals = [];
const directiveDef = {
  controller: function ($scope, $element, $attrs) {
    invokedLocals.push({ hasScope: Boolean($scope), hasElement: Boolean($element), hasAttrs: Boolean($attrs) });
    $scope.doesUserHaveAccessToTheForm = (data, action) => !(data.blockedByHospital && action === 'edit');
  },
};
const ccCtx = {
  window: {
    angular: {
      module: () => ({
        run: (arr) => { runFn = arr[arr.length - 1]; },
      }),
    },
  },
  console,
};
vm.runInNewContext(fs.readFileSync(process.argv[3], 'utf8'), ccCtx);
const fakeInjector = {
  has: (name) => name === 'formsTableDirective',
  get: () => [directiveDef],
  invoke: (fn, self, locals) => fn.call(self, locals.$scope, locals.$element, locals.$attrs),
};
runFn(fakeInjector);
const scope = {};
directiveDef.controller[3](scope, { el: true }, { attr: true });
assert.deepStrictEqual(invokedLocals[0], { hasScope: true, hasElement: true, hasAttrs: true });
assert.strictEqual(scope.doesUserHaveAccessToTheForm({ concept: { name: { name: 'Maternal History' } } }, 'edit'), false);
assert.strictEqual(scope.doesUserHaveAccessToTheForm({ concept: { name: { name: 'Maternal History' } } }, 'view'), true);
assert.strictEqual(scope.doesUserHaveAccessToTheForm({ concept: { name: { name: 'Maternal History form' } } }, 'edit'), true);
assert.strictEqual(scope.doesUserHaveAccessToTheForm({ formName: 'Other', formUuid: 'old-mh-uuid' }, 'edit'), false);
assert.strictEqual(scope.doesUserHaveAccessToTheForm({ concept: { name: { name: 'Other' } }, blockedByHospital: true }, 'edit'), false);

// String-named controller must be left untouched (no crash)
const strDirDef = { controller: 'LegacyNamedController' };
runFn({ has: () => true, get: () => [strDirDef], invoke: () => { throw new Error('must not invoke'); } });
assert.strictEqual(strDirDef.controller, 'LegacyNamedController');
// Missing formsTableDirective must be a harmless no-op
runFn({ has: () => false, get: () => { throw new Error('must not get'); } });
console.log('NODE_VM_OK');
"""
            harness_path.write_text(harness, encoding="utf-8")
            proc = subprocess.run(
                ["node", str(harness_path), str(fc_path), str(cc_path)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
            self.assertIn("NODE_VM_OK", proc.stdout)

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

    def test_generic_similarity_matcher_and_extra_merge(self):
        # Examples from user + unrelated hospital forms (zero hardcoded disease names)
        for imnid, existing, expected_tier in [
            ("APH chart", "APH folloup sheet", "suspected"),
            ("PROM chart", "PROM followup", "suspected"),
            ("Preeclampsia chart", "Eclampsia and Preeclampsia", "suspected"),
            ("Triage Form", "Triage Assessment Sheet", "suspected"),
            ("Diabetic Intake", "Diabetes Followup Sheet", "suspected"),
            ("Maternal History", "Maternal History", "exact"),
            ("Maternal History", "Maternal History form", "replacement"),
            ("Maternal History", "Maternal History form 2", "replacement"),
            ("Kick chart", "PROM chart", "none"),
            ("Maternal History", "Maternal Discharge Summary", "none"),
        ]:
            tier, score, reason = bef.compute_form_similarity(imnid, existing)
            self.assertEqual(tier, expected_tier, f"{imnid!r} vs {existing!r}: got {(tier, score, reason)}")

        aot = {
            "uuid": "aot-uuid",
            "setMembers": [
                {"uuid": "ex-aph", "display": "APH folloup sheet"},
                {"uuid": "ex-pre", "display": "Eclampsia and Preeclampsia"},
                {"uuid": "ex-mh-old", "display": "Maternal History"},
                {"uuid": "ex-mh-new", "display": "Maternal History form"},
                {"uuid": "ex-other", "display": "Dental Consultation"},
            ],
        }
        fb = [
            {"uuid": "fb-prom", "name": "PROM followup", "version": "1", "published": True, "retired": False},
        ]
        res = bef.find_similar_existing_forms(
            ["APH chart", "PROM chart", "Preeclampsia chart", "Maternal History"],
            aot,
            fb,
        )
        self.assertEqual([m["existing_name"] for m in res["exact_matches"]], ["Maternal History"])
        sus_names = {m["existing_name"] for m in res["suspected_matches"]}
        self.assertEqual(sus_names, {"APH folloup sheet", "Eclampsia and Preeclampsia", "PROM followup"})
        self.assertNotIn("Maternal History form", sus_names)
        self.assertNotIn("Dental Consultation", sus_names)
        self.assertEqual(len(res["all_existing_forms"]), 6)

        # User ticks APH folloup sheet & PROM followup; merge avoids duplicates and skips replacement UUID
        extras = bef.parse_extra_existing_form_matches(
            [
                {"source": "obs_templates", "name": "APH folloup sheet", "uuid": "ex-aph", "imnid_form": "APH chart"},
                {"source": "form_builder", "name": "PROM followup", "uuid": "fb-prom", "imnid_form": "PROM chart"},
                {"source": "obs_templates", "name": "Maternal History", "uuid": "ex-mh-old", "imnid_form": "Maternal History"},
                {"source": "obs_templates", "name": "Maternal History form", "uuid": "ex-mh-new", "replacement_uuid": "ex-mh-new"},
            ],
            default_targets={"aph chart": ("APH chart", "APH chart form", "new-aph-uuid")},
        )
        self.assertEqual([e.name for e in extras], ["PROM followup", "APH folloup sheet", "Maternal History"])
        aph_extra = next(e for e in extras if e.uuid == "ex-aph")
        self.assertEqual(aph_extra.replacement_name, "APH chart form")
        primary = [bef.ExistingFormMatch("obs_templates", "Maternal History", "ex-mh-old", "Maternal History form", "ex-mh-new")]
        merged = bef.merge_existing_form_matches(primary, extras)
        self.assertEqual([m.uuid for m in merged], ["fb-prom", "ex-aph", "ex-mh-old"])

    def test_cli_accepts_extra_existing_forms_file_and_cm16_zip_readonly_extractor(self):
        import zipfile
        from backend.modules.concepts.service import _extract_readonly_forms_from_zip

        parser = bci.build_parser()
        args = parser.parse_args([
            "--export", "e.csv",
            "--folder", "f",
            "--existing-form-policy", "readonly_ui",
            "--extra-existing-forms-file", "extras.json",
        ])
        self.assertEqual(args.extra_existing_forms_file, "extras.json")

        with tempfile.TemporaryDirectory() as td:
            zp_with = Path(td) / "with_ro.zip"
            with zipfile.ZipFile(zp_with, "w") as zf:
                zf.writestr("config/existing_forms_readonly.json", json.dumps([
                    {"name": "APH folloup sheet", "uuid": "ex-aph", "source": "obs_templates", "replacement": "APH chart"}
                ]))
            zp_without = Path(td) / "without_ro.zip"
            with zipfile.ZipFile(zp_without, "w") as zf:
                zf.writestr("config/formConditions.js", "Bahmni.ConceptSet.FormConditions.rules = {};\n")

            got_with = _extract_readonly_forms_from_zip(zp_with)
            self.assertEqual(len(got_with), 1)
            self.assertEqual(got_with[0]["name"], "APH folloup sheet")
            self.assertEqual(_extract_readonly_forms_from_zip(zp_without), [])

    def test_apply_existing_forms_worker_readonly_offline_writes_guard_and_snippet(self):
        import zipfile
        from unittest.mock import patch
        from backend.core.config import settings
        from backend.modules.concepts import service as svc

        with tempfile.TemporaryDirectory() as td:
            orig_data = settings.DATA_DIR
            settings.DATA_DIR = td
            try:
                fake_ctx = MagicMock()
                fake_ctx.job_id = "test_ef_1"
                fake_ctx.artifacts = {}
                fake_ctx.logs = []
                fake_ctx.log = lambda msg: fake_ctx.logs.append(msg)
                result_paths = {}
                fake_ctx.set_result_file = lambda file_path: result_paths.update({"p": file_path})

                with self.assertRaises(ValueError):
                    svc.run_legacy21_apply_existing_forms_worker(fake_ctx, policy="keep", selected_forms=[{"source": "obs_templates", "name": "X", "uuid": "u1"}])

                with patch.object(svc, "get_server_connection", return_value=None):
                    svc.run_legacy21_apply_existing_forms_worker(
                        fake_ctx,
                        policy="readonly_ui",
                        selected_forms=[
                            {"source": "obs_templates", "name": "APH folloup sheet", "uuid": "ex-aph", "imnid_form": "APH chart"},
                            {"source": "form_builder", "name": "PROM followup", "uuid": "fb-prom", "imnid_form": "PROM chart"},
                        ],
                        deploy_configs_ssh=False,
                    )
                zp = Path(result_paths["p"])
                self.assertTrue(zp.is_file())
                with zipfile.ZipFile(zp, "r") as zf:
                    names = set(zf.namelist())
                    self.assertIn("config/merged/formConditions.js", names)
                    self.assertIn("config/readonly_customControl_snippet.js", names)
                    self.assertIn("existing_forms_action_report.csv", names)
                    fc_txt = zf.read("config/merged/formConditions.js").decode("utf-8")
                    self.assertIn(bef.IMNID_READONLY_START, fc_txt)
                    self.assertIn("APH folloup sheet", fc_txt)
                    self.assertIn("PROM followup", fc_txt)
            finally:
                settings.DATA_DIR = orig_data

    def test_resolve_uploaded_path_accepts_directory_local_prefix_and_zip(self):
        import zipfile
        from backend.modules.concepts.service import _resolve_uploaded_path

        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "IMNID concepts for Primary and General Hospitals"
            d.mkdir()
            z = Path(td) / "bundle.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("a.txt", "ok")
            self.assertEqual(_resolve_uploaded_path(str(d), "Concept folder or archive"), d)
            self.assertEqual(_resolve_uploaded_path(f"[Local Folder] {d}", "Concept folder or archive"), d)
            self.assertEqual(_resolve_uploaded_path(str(z), "Concept folder or archive"), z)

    def test_apiclient_insecure_passes_verify_false_and_scan_uses_server_export_load(self):
        import os
        from unittest.mock import patch
        from backend.modules.concepts import service as svc

        seen_calls = []

        class _FakeSession:
            def __init__(self):
                self.auth = None
                self.headers = {}
                self.verify = True

            def request(self, method, url, **kw):
                seen_calls.append((method, url, kw.get("verify")))
                resp = MagicMock()
                resp.status_code = 200
                resp.json.return_value = {"results": []}
                resp.text = '{"results":[]}'
                resp.headers = {}
                resp.history = []
                resp.url = url
                return resp

            def get(self, url, **kw):
                seen_calls.append(("GET_PROBE", url, kw.get("verify")))
                resp = MagicMock()
                resp.status_code = 301
                resp.headers = {"Location": url.replace("http://", "https://")}
                return resp

            def delete(self, url, **kw):
                seen_calls.append(("DELETE", url, kw.get("verify")))

            def close(self):
                seen_calls.append(("CLOSE", "", None))

        orig_ca = os.environ.get("REQUESTS_CA_BUNDLE")
        os.environ["REQUESTS_CA_BUNDLE"] = "/nonexistent/ca.pem"
        try:
            api = bci.ApiClient("http://10.190.60.6/openmrs", "u", "p", delay_ms=0, insecure=True, session=_FakeSession())
            api.resolve_https_redirect()
            self.assertEqual(api.base, "https://10.190.60.6/openmrs/ws/rest/v1")
            api.get("/form?limit=100")
            api.close()
        finally:
            if orig_ca is None:
                os.environ.pop("REQUESTS_CA_BUNDLE", None)
            else:
                os.environ["REQUESTS_CA_BUNDLE"] = orig_ca

        self.assertIn(("GET_PROBE", "http://10.190.60.6/openmrs/ws/rest/v1/session", False), seen_calls)
        self.assertIn(("GET", "https://10.190.60.6/openmrs/ws/rest/v1/form?limit=100", False), seen_calls)
        self.assertIn(("DELETE", "https://10.190.60.6/openmrs/ws/rest/v1/session", False), seen_calls)

        with tempfile.TemporaryDirectory() as td:
            csv_p = Path(td) / "export.csv"
            csv_p.write_text(
                "EMR Concept UUID,EMR Concept Fully Specified Name,EMR Concept short name,EMR Concept ID,EMR concept Data Type,EMR Options (Answers),EMR Concept Is Set\n"
                "aot-1,All Observation Templates,,1,N/A,,true\n",
                encoding="utf-8",
            )
            fake_api = MagicMock()
            fake_api.resolve_https_redirect = MagicMock()
            fake_api.close = MagicMock()
            with (
                patch.object(svc, "get_server_connection", return_value={"base_url": "https://10.190.60.6/openmrs", "username": "u", "secret": "p"}),
                patch.object(bci, "ApiClient", return_value=fake_api),
                patch.object(bci, "find_obs_templates_concept", return_value=({"uuid": "aot-1", "setMembers": []}, None)),
                patch.object(bef, "fetch_active_form_builder_forms", return_value=([], None)),
            ):
                out = svc.scan_similar_existing_forms_sync(export_file=str(csv_p))
            self.assertEqual(out["warnings"], [])
            fake_api.resolve_https_redirect.assert_called_once()
            fake_api.close.assert_called_once()

    def test_cm21_unlock_partial_and_full_preserves_other_forms_and_hospital_rules(self):
        base_fc = (
            "Bahmni.ConceptSet.FormConditions.rules = {\n"
            "  'Hospital Trigger': function () { return { show: ['Keep Me'] }; }\n"
            "};\n"
        )
        base_cc = (
            "var LOCK_AFTER_HOURS = {\n"
            "  'ANC Form': 1/60,\n"
            "  'Delivery summary form': 24\n"
            "};\n"
            "angular.module('customHospital', []);\n"
        )
        entries = [
            {"name": "Maternal History", "uuid": "old-mh", "source": "obs_templates", "replacement": "Maternal History form"},
            {"name": "APH folloup sheet", "uuid": "old-aph", "source": "obs_templates", "replacement": "APH chart"},
            {"name": "PROM followup", "uuid": "fb-prom", "source": "form_builder", "replacement": "PROM chart"},
        ]
        locked_fc, _ = bef.merge_readonly_forms_into_fc(base_fc, entries)
        locked_cc, _ = bef.merge_readonly_forms_into_custom_control_js(base_cc, entries[:2])

        # Collect union across both files and detect hospital LOCK_AFTER_HOURS read-only
        collected = bef.collect_readonly_forms_from_texts(locked_fc, locked_cc)
        self.assertEqual(len(collected), 3)
        by_uuid = {c["uuid"]: c for c in collected}
        self.assertEqual(by_uuid["old-mh"]["found_in"], ["formConditions.js", "customControl.js"])
        self.assertEqual(by_uuid["fb-prom"]["found_in"], ["formConditions.js"])
        self.assertEqual(bef.detect_lock_after_hours_forms(locked_cc), ["ANC Form", "Delivery summary form"])

        # Partial unlock: remove APH folloup sheet only; others remain locked & hospital rules preserved
        rem_fc, rm_fc = bef.remove_readonly_forms_entries(bef.extract_readonly_forms_entries(locked_fc), [{"name": "APH folloup sheet", "uuid": "old-aph"}])
        self.assertEqual([r["uuid"] for r in rm_fc], ["old-aph"])
        self.assertEqual({r["uuid"] for r in rem_fc}, {"old-mh", "fb-prom"})
        part_fc = bef.replace_readonly_forms_in_fc(locked_fc, rem_fc)
        self.assertIn("Hospital Trigger", part_fc)
        self.assertIn(bef.IMNID_READONLY_START, part_fc)
        self.assertNotIn("old-aph", part_fc)
        self.assertIn("old-mh", part_fc)
        self.assertIn("fb-prom", part_fc)

        rem_cc, rm_cc = bef.remove_readonly_forms_entries(bef.extract_readonly_forms_entries(locked_cc), [{"name": "APH folloup sheet", "uuid": "old-aph"}])
        self.assertEqual([r["uuid"] for r in rm_cc], ["old-aph"])
        part_cc = bef.replace_readonly_forms_in_custom_control_js(locked_cc, rem_cc)
        self.assertIn("LOCK_AFTER_HOURS", part_cc)
        self.assertIn("customHospital", part_cc)
        self.assertNotIn("old-aph", part_cc)
        self.assertIn("old-mh", part_cc)

        # Full unlock: strips guard blocks completely while keeping hospital rules & non-empty fallback when file had only guard
        full_fc = bef.replace_readonly_forms_in_fc(part_fc, [])
        self.assertNotIn(bef.IMNID_READONLY_START, full_fc)
        self.assertIn("Hospital Trigger", full_fc)
        full_cc = bef.replace_readonly_forms_in_custom_control_js(part_cc, [])
        self.assertNotIn(bef.IMNID_READONLY_START, full_cc)
        self.assertIn("LOCK_AFTER_HOURS", full_cc)
        self.assertIn("customHospital", full_cc)

        only_guard_fc, _ = bef.merge_readonly_forms_into_fc("", entries[:1])
        stripped_empty_fc = bef.replace_readonly_forms_in_fc(only_guard_fc, [])
        self.assertTrue(len(stripped_empty_fc.strip()) > 0)
        self.assertIn("Bahmni.ConceptSet.FormConditions.rules", stripped_empty_fc)

        if shutil.which("node"):
            with tempfile.TemporaryDirectory() as td:
                for idx, content in enumerate((part_fc, part_cc, full_fc, full_cc, stripped_empty_fc)):
                    fp = Path(td) / f"chk_{idx}.js"
                    fp.write_text(content, encoding="utf-8")
                    proc = subprocess.run(["node", "--check", str(fp)], capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_cm21_unlock_worker_deploys_only_modified_files_and_validates_set_result_file(self):
        import zipfile
        from unittest.mock import patch
        from backend.core.config import settings
        from backend.modules.concepts import service as svc
        from backend.modules.concepts import bahmni_ssh_deployer as sshd

        entries = [
            {"name": "Maternal History", "uuid": "old-mh", "source": "obs_templates", "replacement": "Maternal History form"},
            {"name": "PROM followup", "uuid": "fb-prom", "source": "form_builder", "replacement": "PROM chart"},
        ]
        live_fc, _ = bef.merge_readonly_forms_into_fc("Bahmni.ConceptSet.FormConditions.rules = { 'Keep': function () { return {}; } };\n", entries)
        live_cc, _ = bef.merge_readonly_forms_into_custom_control_js("/* hospital */\n", entries[:1])

        deployed_fc = []
        deployed_cc = []

        def _fake_deploy_configs(**kwargs):
            deployed_fc.append(Path(kwargs["merged_fc_path"]).read_text(encoding="utf-8"))
            return {"ok": True, "host": "h1", "remote_clinical_dir": "/var/www", "remote_backup_dir": "/root/bak_fc", "deployed_files": ["formConditions.js"]}

        def _fake_deploy_cc(**kwargs):
            deployed_cc.append(Path(kwargs["files"]["js/customControl.js"]).read_text(encoding="utf-8"))
            return {"ok": True, "host": "h1", "remote_custom_dir": "/var/www/cdc", "remote_backup_dir": "/root/bak_cc", "deployed_files": ["js/customControl.js"]}

        with tempfile.TemporaryDirectory() as td:
            orig_data = settings.DATA_DIR
            settings.DATA_DIR = td
            try:
                fake_ctx = MagicMock()
                fake_ctx.job_id = "cm21_t1"
                fake_ctx.artifacts = {}
                fake_ctx.logs = []
                fake_ctx.log = lambda msg: fake_ctx.logs.append(msg)
                result_paths = {}
                fake_ctx.set_result_file = lambda file_path: result_paths.update({"p": file_path})

                with (
                    patch.object(svc, "get_server_connection", return_value={"base_url": "https://h1/openmrs", "username": "root", "secret": "pw"}),
                    patch.object(sshd, "fetch_configs_via_ssh", return_value=(None, live_fc, [])),
                    patch.object(sshd, "fetch_custom_display_control_via_ssh", return_value=({"js/customControl.js": live_cc}, [])),
                    patch.object(sshd, "deploy_configs_via_ssh", side_effect=_fake_deploy_configs),
                    patch.object(sshd, "deploy_custom_display_control_via_ssh", side_effect=_fake_deploy_cc),
                ):
                    # Unlock PROM followup (only present in formConditions.js, NOT in customControl.js)
                    svc.run_legacy21_unlock_readonly_forms_worker(
                        fake_ctx,
                        selected_forms=[{"name": "PROM followup", "uuid": "fb-prom", "source": "form_builder"}],
                        deploy_configs_ssh=True,
                    )
                self.assertEqual(len(deployed_fc), 1)
                self.assertEqual(len(deployed_cc), 0)  # untouched customControl.js must NOT be redeployed!
                self.assertNotIn("fb-prom", deployed_fc[0])
                self.assertIn("old-mh", deployed_fc[0])
                self.assertIn("Keep", deployed_fc[0])
                zp = Path(result_paths["p"])
                self.assertTrue(zp.is_file())
                with zipfile.ZipFile(zp, "r") as zf:
                    names = set(zf.namelist())
                    self.assertIn("unlocked_forms_report.csv", names)
                    self.assertIn("config/backup/formConditions.js", names)
                    self.assertIn("config/merged/formConditions.js", names)
                    self.assertNotIn("config/merged/customControl.js", names)

                # Now unlock Maternal History (present in BOTH files)
                deployed_fc.clear()
                deployed_cc.clear()
                with (
                    patch.object(svc, "get_server_connection", return_value={"base_url": "https://h1/openmrs", "username": "root", "secret": "pw"}),
                    patch.object(sshd, "fetch_configs_via_ssh", return_value=(None, live_fc, [])),
                    patch.object(sshd, "fetch_custom_display_control_via_ssh", return_value=({"js/customControl.js": live_cc}, [])),
                    patch.object(sshd, "deploy_configs_via_ssh", side_effect=_fake_deploy_configs),
                    patch.object(sshd, "deploy_custom_display_control_via_ssh", side_effect=_fake_deploy_cc),
                ):
                    fetched = svc.fetch_readonly_forms_sync()
                    self.assertEqual(fetched["count"], 2)
                    self.assertEqual(fetched["source"], "ssh")
                    svc.run_legacy21_unlock_readonly_forms_worker(
                        fake_ctx,
                        selected_forms=[{"name": "Maternal History", "uuid": "old-mh", "source": "obs_templates"}],
                        deploy_configs_ssh=True,
                    )
                self.assertEqual(len(deployed_fc), 1)
                self.assertEqual(len(deployed_cc), 1)
                self.assertNotIn("old-mh", deployed_fc[0])
                self.assertIn("fb-prom", deployed_fc[0])
                self.assertNotIn(bef.IMNID_READONLY_START, deployed_cc[0])
                self.assertIn("/* hospital */", deployed_cc[0])
            finally:
                settings.DATA_DIR = orig_data


if __name__ == "__main__":
    unittest.main()
