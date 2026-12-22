# -*- coding: utf-8 -*-
"""
bahmni_existing_forms.py
------------------------
Handles pre-existing Bahmni forms (Forms 1.0 in ``All Observation Templates``
and Forms 2.0 published via Form Builder / ``/ws/rest/v1/form``) that share a
normalized name with a differing top-level form being imported by CM-13.

Supported ``existing_form_policy`` modes:
  - ``keep`` (default):
      Current behavior. Do nothing to existing forms; the new differing form is
      imported with the ``form`` / ``form 2`` suffix as before.
  - ``readonly_ui`` (Option A):
      Keep existing Forms 1.0 inside ``All Observation Templates`` and existing
      Forms 2.0 ``published: true`` so Patient Chart / Dashboard / Visit History
      remain 100% visible. Emit and idempotently merge a lightweight, ES5-safe
      Bahmni Clinical UI guard block into ``formConditions.js`` that blocks new
      entry and editing on Consultation screens without wiping saved values.
  - ``archive_dashboard`` (Option B):
      Remove matched Forms 1.0 concept-set UUIDs from ``All Observation Templates``
      (concepts stay active and unretired), retire matched Forms 2.0 via REST
      (``retired: true``), and build read-only ``dashboard.json`` observation/forms
      sections (``hideEmptyDisplayControl: true``) so historical patient records
      remain visible. Writes full rollback backup JSON before any live change.
"""
from __future__ import annotations

import csv
import dataclasses
import datetime
import json
import os
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

EXISTING_FORM_POLICIES = ("keep", "readonly_ui", "archive_dashboard")

IMNID_READONLY_START = "// === IMNID_READONLY_FORMS_START ==="
IMNID_READONLY_END = "// === IMNID_READONLY_FORMS_END ==="
_READONLY_BLOCK_RE = re.compile(
    r"(?:\r?\n)*" + re.escape(IMNID_READONLY_START) + r".*?" + re.escape(IMNID_READONLY_END) + r"\r?\n?",
    re.S,
)
_READONLY_DATA_RE = re.compile(r"var\s+IMNID_LOCKED_FORMS\s*=\s*(\[.*?\]);", re.S)


def normalize_existing_form_policy(raw: Optional[str]) -> str:
    val = str(raw or "keep").strip().lower()
    if val in EXISTING_FORM_POLICIES:
        return val
    if val in ("none", "default", "do_nothing"):
        return "keep"
    if val in ("readonly", "read_only", "lock_ui", "option_a"):
        return "readonly_ui"
    if val in ("archive", "retire", "dashboard", "option_b"):
        return "archive_dashboard"
    return "keep"


def _norm(text: Any) -> str:
    import unicodedata

    s = unicodedata.normalize("NFC", str(text or "")).strip().lower()
    return re.sub(r"\s+", " ", s)


@dataclasses.dataclass
class ExistingFormMatch:
    source: str  # 'obs_templates' | 'form_builder'
    name: str
    uuid: str
    replacement_name: str
    replacement_uuid: str
    version: str = ""
    published: Optional[bool] = None
    retired: bool = False

    def to_readonly_entry(self) -> Dict[str, str]:
        return {
            "name": self.name,
            "uuid": self.uuid,
            "source": self.source,
            "replacement": self.replacement_name,
        }


def collect_replaced_form_targets(
    plan: Any,
    require_executed: bool = False,
) -> Dict[str, Tuple[str, str, str]]:
    """Return ``{norm(orig_name): (orig_name, final_name, final_uuid)}`` for imported
    top-level differing forms (``CREATE`` / ``CREATE_RENAMED``, never ``REUSE``)."""
    out: Dict[str, Tuple[str, str, str]] = {}
    seen_rids: Set[int] = set()
    for r in getattr(plan, "recs", []):
        if not getattr(r, "is_form", False):
            continue
        c = plan.canon(r)
        if c.rid in seen_rids:
            continue
        seen_rids.add(c.rid)
        if getattr(c, "kind", "") != "set" or getattr(c, "action", "") not in ("CREATE", "CREATE_RENAMED"):
            continue
        if require_executed and getattr(c, "exec_status", "") not in ("CREATED", "ALREADY"):
            continue
        orig_name = str(getattr(c, "name", "") or "").strip()
        final_name = str(getattr(c, "final_name", "") or "").strip()
        final_uuid = str(getattr(c, "created_uuid", "") or getattr(c, "final_uuid", "") or "").strip()
        if not orig_name or not final_name:
            continue
        key = _norm(orig_name)
        if key not in out:
            out[key] = (orig_name, final_name, final_uuid)
    return out


def _extract_member_display_name(member: Dict[str, Any]) -> str:
    nobj = member.get("name")
    if isinstance(nobj, dict) and nobj.get("name"):
        return str(nobj["name"]).strip()
    if member.get("display"):
        return str(member["display"]).strip()
    for n in (member.get("names") or []):
        if isinstance(n, dict) and n.get("conceptNameType") == "FULLY_SPECIFIED" and n.get("name"):
            return str(n["name"]).strip()
    for n in (member.get("names") or []):
        if isinstance(n, dict) and n.get("name"):
            return str(n["name"]).strip()
    return ""


def _member_all_names(member: Dict[str, Any]) -> Set[str]:
    names: Set[str] = set()
    d = _extract_member_display_name(member)
    if d:
        names.add(_norm(d))
    if member.get("display"):
        names.add(_norm(member["display"]))
    for n in (member.get("names") or []):
        if isinstance(n, dict) and n.get("name"):
            names.add(_norm(n["name"]))
    return names


def fetch_active_form_builder_forms(api: Any) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Fetch non-retired OpenMRS / Bahmni Form Builder forms via REST (with pagination)."""
    if api is None:
        return [], "offline (no API client)"

    for rep in ("custom:(uuid,name,version,published,retired)", "default"):
        forms: List[Dict[str, Any]] = []
        path = "/form?limit=100&v=" + urllib.parse.quote(rep, safe="(),:")
        seen_paths: Set[str] = set()
        failed_msg: Optional[str] = None
        while path and path not in seen_paths:
            seen_paths.add(path)
            try:
                r = api.get(path)
            except Exception as exc:  # noqa: BLE001
                failed_msg = str(exc)
                break
            if r.status >= 400 or not isinstance(r.data, dict):
                failed_msg = "GET %s returned HTTP %s" % (path, r.status)
                break
            for item in (r.data.get("results") or []):
                if not isinstance(item, dict) or not item.get("uuid") or not item.get("name"):
                    continue
                if item.get("retired"):
                    continue
                forms.append(item)
            next_path: Optional[str] = None
            for lk in (r.data.get("links") or []):
                if isinstance(lk, dict) and lk.get("rel") == "next" and lk.get("uri"):
                    uri = str(lk["uri"])
                    parsed = urllib.parse.urlparse(uri)
                    rel = parsed.path
                    idx = rel.find("/ws/rest/v1/")
                    if idx >= 0:
                        rel = rel[idx + len("/ws/rest/v1"):]
                    next_path = rel + (f"?{parsed.query}" if parsed.query else "")
                    break
            path = next_path
        if failed_msg is None:
            return forms, None
        if rep == "default":
            return [], failed_msg
    return [], "could not query /form"


def find_existing_form_matches(
    targets: Dict[str, Tuple[str, str, str]],
    obs_templates_obj: Optional[dict],
    form_builder_forms: Sequence[Dict[str, Any]],
) -> List[ExistingFormMatch]:
    """Match replaced incoming forms against live ``All Observation Templates`` members
    and active Form Builder forms (never matching the newly created form's own UUID)."""
    matches: List[ExistingFormMatch] = []
    seen_keys: Set[Tuple[str, str]] = set()

    if obs_templates_obj and isinstance(obs_templates_obj.get("setMembers"), list):
        for m in obs_templates_obj["setMembers"]:
            if not isinstance(m, dict):
                continue
            mu = str(m.get("uuid") or "").strip()
            if not mu:
                continue
            mnames = _member_all_names(m)
            for tn, (orig_name, repl_name, repl_uuid) in targets.items():
                if repl_uuid and mu.lower() == repl_uuid.lower():
                    continue
                if tn in mnames:
                    sk = ("obs_templates", mu.lower())
                    if sk in seen_keys:
                        continue
                    seen_keys.add(sk)
                    display_nm = _extract_member_display_name(m) or orig_name
                    matches.append(
                        ExistingFormMatch(
                            source="obs_templates",
                            name=display_nm,
                            uuid=mu,
                            replacement_name=repl_name,
                            replacement_uuid=repl_uuid,
                        )
                    )
                    break

    for fm in form_builder_forms:
        if fm.get("retired"):
            continue
        fu = str(fm.get("uuid") or "").strip()
        fn = str(fm.get("name") or "").strip()
        if not fu or not fn:
            continue
        tn = _norm(fn)
        if tn not in targets:
            continue
        _, repl_name, repl_uuid = targets[tn]
        if repl_uuid and fu.lower() == repl_uuid.lower():
            continue
        sk = ("form_builder", fu.lower())
        if sk in seen_keys:
            continue
        seen_keys.add(sk)
        matches.append(
            ExistingFormMatch(
                source="form_builder",
                name=fn,
                uuid=fu,
                replacement_name=repl_name,
                replacement_uuid=repl_uuid,
                version=str(fm.get("version") or ""),
                published=fm.get("published") if isinstance(fm.get("published"), bool) else None,
                retired=bool(fm.get("retired")),
            )
        )

    matches.sort(key=lambda x: (x.source, _norm(x.name), x.uuid))
    return matches


# ---------------------------------------------------------------------------
# Option A ('readonly_ui'): Idempotent ES5 UI guard inside formConditions.js
# ---------------------------------------------------------------------------
def extract_readonly_forms_entries(fc_text: Optional[str]) -> List[Dict[str, str]]:
    text = (fc_text or "").lstrip("\ufeff")
    if IMNID_READONLY_START not in text or IMNID_READONLY_END not in text:
        return []
    m_blk = _READONLY_BLOCK_RE.search(text)
    if not m_blk:
        return []
    m_arr = _READONLY_DATA_RE.search(m_blk.group(0))
    if not m_arr:
        return []
    try:
        parsed = json.loads(m_arr.group(1))
    except ValueError:
        return []
    out: List[Dict[str, str]] = []
    if isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict) and str(item.get("name") or "").strip():
                out.append(
                    {
                        "name": str(item["name"]).strip(),
                        "uuid": str(item.get("uuid") or "").strip(),
                        "source": str(item.get("source") or "obs_templates").strip(),
                        "replacement": str(item.get("replacement") or "").strip(),
                    }
                )
    return out


def strip_readonly_forms_block(fc_text: Optional[str]) -> str:
    text = (fc_text or "").lstrip("\ufeff")
    if IMNID_READONLY_START in text and IMNID_READONLY_END in text:
        text = _READONLY_BLOCK_RE.sub("\n", text)
    return text.rstrip()


def _merge_readonly_entries(
    existing: Sequence[Dict[str, str]],
    incoming: Sequence[Dict[str, str]],
) -> List[Dict[str, str]]:
    merged: List[Dict[str, str]] = []
    idx_by_key: Dict[Tuple[str, str], int] = {}
    for item in list(existing) + list(incoming):
        name = str(item.get("name") or "").strip()
        uid = str(item.get("uuid") or "").strip()
        if not name:
            continue
        key = (_norm(name), uid.lower())
        rec = {
            "name": name,
            "uuid": uid,
            "source": str(item.get("source") or "obs_templates").strip(),
            "replacement": str(item.get("replacement") or "").strip(),
        }
        if key in idx_by_key:
            merged[idx_by_key[key]] = rec
        else:
            idx_by_key[key] = len(merged)
            merged.append(rec)
    return merged


def merge_readonly_forms_into_fc(
    fc_text: Optional[str],
    entries: Sequence[Dict[str, str]],
) -> Tuple[str, List[Dict[str, str]]]:
    """Idempotently append/update the IMNID read-only UI guard inside ``formConditions.js``.

    Never uses ``formConditions.js`` ``disable`` arrays (which can wipe saved values in
    Bahmni AngularJS). Instead, intercepts template selection and locks open Consultation
    edit inputs via DOM flags while keeping Patient Chart / Dashboard history untouched.
    """
    existing_entries = extract_readonly_forms_entries(fc_text)
    merged_entries = _merge_readonly_entries(existing_entries, entries)
    base = strip_readonly_forms_block(fc_text)
    if not merged_entries:
        return base + ("\n" if base else ""), []

    entries_json = json.dumps(merged_entries, ensure_ascii=False, indent=2)
    lines = [
        IMNID_READONLY_START,
        "// Generated by IMNID-Hub CM-13 (Option A: Keep published & lock read-only in UI).",
        "// Keeps replaced forms visible in Patient Chart / Dashboard / Visit History while",
        "// preventing new data entry or editing inside Bahmni Consultation screens.",
        "(function () {",
        "  if (typeof window === 'undefined' || typeof document === 'undefined') return;",
        "  var IMNID_LOCKED_FORMS = " + entries_json + ";",
        "  window.__imnidLockedForms = IMNID_LOCKED_FORMS;",
        "  if (window.__imnidReadonlyGuardInstalled) return;",
        "  window.__imnidReadonlyGuardInstalled = true;",
        "",
        "  function _norm(s) {",
        "    return String(s || '').replace(/\\s*\\(Read-only\\)\\s*$/i, '').replace(/\\s+/g, ' ').trim().toLowerCase();",
        "  }",
        "  function _findLocked(label) {",
        "    var key = _norm(label);",
        "    if (!key) return null;",
        "    var list = window.__imnidLockedForms || [];",
        "    for (var i = 0; i < list.length; i++) {",
        "      if (_norm(list[i].name) === key) return list[i];",
        "    }",
        "    return null;",
        "  }",
        "  function _isConsultationRoute() {",
        "    var h = String((window.location && window.location.hash) || '').toLowerCase();",
        "    var p = String((window.location && window.location.pathname) || '').toLowerCase();",
        "    return h.indexOf('/concept-set-group/observations') !== -1 ||",
        "           h.indexOf('/consultation') !== -1 ||",
        "           p.indexOf('/clinical/') !== -1 && h.indexOf('/dashboard') === -1;",
        "  }",
        "  function _isInDashboard(el) {",
        "    if (!el || !el.closest) return false;",
        "    return Boolean(el.closest('.patient-dashboard, .dashboard-section, .dashboard-content, .obs-display-control, #dashboard, .visit-summary'));",
        "  }",
        "  function _lockTooltip(entry) {",
        "    return 'Read-only (replaced by ' + (entry.replacement || 'newer form') + '). History remains visible in Patient Chart.';",
        "  }",
        "  function _decorateLockedItem(el, entry) {",
        "    if (!el || el.getAttribute('data-imnid-locked') === 'true') return;",
        "    el.setAttribute('data-imnid-locked', 'true');",
        "    el.setAttribute('aria-disabled', 'true');",
        "    el.setAttribute('title', _lockTooltip(entry));",
        "    if (el.tagName === 'BUTTON' || el.tagName === 'INPUT') el.disabled = true;",
        "    el.style.opacity = '0.58';",
        "    el.style.cursor = 'not-allowed';",
        "    if (!el.querySelector || !el.querySelector('.imnid-readonly-badge')) {",
        "      var badge = document.createElement('span');",
        "      badge.className = 'imnid-readonly-badge';",
        "      badge.textContent = ' (Read-only)';",
        "      badge.style.fontSize = '11px';",
        "      badge.style.fontWeight = '600';",
        "      badge.style.color = '#92400e';",
        "      el.appendChild(badge);",
        "    }",
        "  }",
        "  function _lockContainerInputs(container, entry) {",
        "    if (!container || _isInDashboard(container)) return;",
        "    container.setAttribute('data-imnid-locked-container', 'true');",
        "    if (!container.querySelector('.imnid-readonly-banner')) {",
        "      var banner = document.createElement('div');",
        "      banner.className = 'imnid-readonly-banner';",
        "      banner.setAttribute('role', 'status');",
        "      banner.textContent = 'Archived / Read-only: ' + entry.name + ' (replaced by ' + (entry.replacement || 'newer version') + '). New entries and edits are disabled; history remains viewable.';",
        "      banner.style.cssText = 'margin:6px 0;padding:8px 10px;border:1px solid #f59e0b;background:#fffbeb;color:#78350f;border-radius:4px;font-size:12px;font-weight:600;';",
        "      container.insertBefore(banner, container.firstChild);",
        "    }",
        "    var fields = container.querySelectorAll('input, select, textarea, button');",
        "    for (var i = 0; i < fields.length; i++) {",
        "      var f = fields[i];",
        "      var txt = _norm(f.textContent || f.value || '');",
        "      if (f.tagName === 'BUTTON' && (txt === 'cancel' || txt === 'close' || txt === 'back' || f.classList.contains('toggle-btn') || f.classList.contains('accordion-toggle'))) {",
        "        continue;",
        "      }",
        "      f.setAttribute('data-imnid-locked-field', 'true');",
        "      f.setAttribute('aria-disabled', 'true');",
        "      if (f.tagName === 'INPUT' || f.tagName === 'TEXTAREA') f.readOnly = true;",
        "      f.disabled = true;",
        "    }",
        "  }",
        "  function _applyLocks() {",
        "    if (!_isConsultationRoute()) return;",
        "    // 1. Lock template picker items in Consultation -> Observations",
        "    var pickers = document.querySelectorAll('.template-control button, .template-control a, .concept-set-list button, .concept-set-list a, .templates-list button, .templates-list a, .obs-templates button, .obs-templates a, .left-panel-list li, [ng-click*=\"selectTemplate\"], [ng-click*=\"addTemplate\"], [ng-click*=\"showTemplate\"]');",
        "    for (var i = 0; i < pickers.length; i++) {",
        "      var p = pickers[i];",
        "      if (_isInDashboard(p)) continue;",
        "      var entry = _findLocked(p.textContent || p.getAttribute('aria-label') || '');",
        "      if (entry) _decorateLockedItem(p, entry);",
        "    }",
        "    // 2. Lock already-opened form containers inside Consultation (never Patient Dashboard)",
        "    var headers = document.querySelectorAll('.concept-set-container > legend, .concept-set-container > h2, .concept-set-container > h3, .concept-set-group > .concept-set-title, .form-builder-form .form-title, .obs-template-heading');",
        "    for (var j = 0; j < headers.length; j++) {",
        "      var h = headers[j];",
        "      if (_isInDashboard(h)) continue;",
        "      var hentry = _findLocked(h.textContent || '');",
        "      if (hentry && h.parentElement) _lockContainerInputs(h.parentElement, hentry);",
        "    }",
        "  }",
        "  document.addEventListener('click', function (ev) {",
        "    if (!_isConsultationRoute() || !ev.target || !ev.target.closest) return;",
        "    var locked = ev.target.closest('[data-imnid-locked=\"true\"], [data-imnid-locked-field=\"true\"]');",
        "    if (locked && !_isInDashboard(locked)) {",
        "      ev.preventDefault();",
        "      ev.stopImmediatePropagation();",
        "    }",
        "  }, true);",
        "  document.addEventListener('submit', function (ev) {",
        "    if (ev.target && ev.target.closest && ev.target.closest('[data-imnid-locked-container=\"true\"]')) {",
        "      ev.preventDefault();",
        "      ev.stopImmediatePropagation();",
        "    }",
        "  }, true);",
        "  var _timer = null;",
        "  function _schedule() {",
        "    if (_timer) clearTimeout(_timer);",
        "    _timer = setTimeout(_applyLocks, 80);",
        "  }",
        "  if (typeof MutationObserver !== 'undefined' && document.documentElement) {",
        "    new MutationObserver(_schedule).observe(document.documentElement, { childList: true, subtree: true });",
        "  }",
        "  window.addEventListener('hashchange', _schedule);",
        "  if (document.readyState === 'loading') {",
        "    document.addEventListener('DOMContentLoaded', _schedule);",
        "  } else {",
        "    _schedule();",
        "  }",
        "})();",
        IMNID_READONLY_END,
    ]
    block = "\n".join(lines) + "\n"
    out = (base + "\n\n" + block) if base else block
    return out, merged_entries


# ---------------------------------------------------------------------------
# Option B ('archive_dashboard'): Dashboard sections + safe archive & backup
# ---------------------------------------------------------------------------
def _safe_section_key(prefix: str, name: str, uid: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(name or "")).strip("_").lower()[:40] or "form"
    short_id = re.sub(r"[^a-fA-F0-9]", "", str(uid or ""))[:6].lower() or "hist"
    return f"{prefix}_{slug}_{short_id}"


def build_archived_dashboard_sections(matches: Sequence[ExistingFormMatch]) -> Dict[str, Dict[str, Any]]:
    """Build read-only ``dashboard.json`` sections for archived forms so historical data
    remains visible on Patient Dashboard whenever a patient has prior entries."""
    sections: Dict[str, Dict[str, Any]] = {}
    order = 900
    for m in matches:
        if m.source == "obs_templates":
            key = _safe_section_key("imnid_archived_obs", m.name, m.uuid)
            sections[key] = {
                "type": "observation",
                "displayOrder": order,
                "title": f"{m.name} (Archived History)",
                "translationKey": f"{m.name} (Archived History)",
                "config": {
                    "conceptNames": [m.name],
                    "numberOfVisits": 10,
                    "showDetailsButton": True,
                    "hideEmptyDisplayControl": True,
                },
            }
        else:
            key = _safe_section_key("imnid_archived_form", m.name, m.uuid)
            sections[key] = {
                "type": "forms",
                "displayOrder": order,
                "title": f"{m.name} (Archived History)",
                "translationKey": f"{m.name} (Archived History)",
                "formGroup": [m.name],
                "dashboardConfig": {
                    "maximumNoOfVisits": 10,
                },
                "hideEmptyDisplayControl": True,
            }
        order += 1
    return sections


def apply_archive_existing_forms(
    api: Any,
    obs_templates_obj: Optional[dict],
    matches: Sequence[ExistingFormMatch],
    say: Any = print,
) -> Tuple[List[Dict[str, str]], Dict[str, Any]]:
    """Remove matched Forms 1.0 UUIDs from ``All Observation Templates`` (without retiring
    the underlying concepts) and retire matched Forms 2.0 via ``POST /form/<uuid>``.

    Returns ``(action_rows, backup_payload)``.
    """
    action_rows: List[Dict[str, str]] = []
    backup: Dict[str, Any] = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "policy": "archive_dashboard",
        "obs_templates": None,
        "form_builder_forms": [],
    }

    ot_matches = [m for m in matches if m.source == "obs_templates"]
    fb_matches = [m for m in matches if m.source == "form_builder"]

    if ot_matches and obs_templates_obj and obs_templates_obj.get("uuid"):
        aot_uuid = str(obs_templates_obj["uuid"]).strip()
        existing_uuids = [
            str(m.get("uuid") or "").strip()
            for m in (obs_templates_obj.get("setMembers") or [])
            if isinstance(m, dict) and m.get("uuid")
        ]
        remove_set = {m.uuid.lower() for m in ot_matches}
        remaining = [u for u in existing_uuids if u.lower() not in remove_set]
        backup["obs_templates"] = {
            "uuid": aot_uuid,
            "previous_set_members": existing_uuids,
            "removed_members": [{"name": m.name, "uuid": m.uuid} for m in ot_matches],
        }
        if len(remaining) != len(existing_uuids):
            say(
                "Archiving %d replaced form(s) from 'All Observation Templates' (%d -> %d members; concepts stay unretired)..."
                % (len(existing_uuids) - len(remaining), len(existing_uuids), len(remaining))
            )
            r = api.post("/concept/%s" % aot_uuid, {"set": True, "setMembers": remaining})
            if r.status >= 400:
                detail = "HTTP %s updating 'All Observation Templates'" % r.status
                for m in ot_matches:
                    action_rows.append(
                        {
                            "source": m.source,
                            "existing_name": m.name,
                            "existing_uuid": m.uuid,
                            "replacement_name": m.replacement_name,
                            "replacement_uuid": m.replacement_uuid,
                            "action": "ERROR",
                            "detail": detail,
                        }
                    )
            else:
                for m in ot_matches:
                    action_rows.append(
                        {
                            "source": m.source,
                            "existing_name": m.name,
                            "existing_uuid": m.uuid,
                            "replacement_name": m.replacement_name,
                            "replacement_uuid": m.replacement_uuid,
                            "action": "REMOVED_FROM_OBS_TEMPLATES",
                            "detail": "Removed from All Observation Templates; concepts kept active & added to dashboard.json",
                        }
                    )

    for m in fb_matches:
        backup["form_builder_forms"].append(
            {
                "uuid": m.uuid,
                "name": m.name,
                "version": m.version,
                "previous_published": m.published,
                "previous_retired": m.retired,
            }
        )
        reason = "Replaced by %s via IMNID CM-13" % m.replacement_name
        r = api.post("/form/%s" % m.uuid, {"retired": True, "retireReason": reason})
        if r.status >= 400:
            action_rows.append(
                {
                    "source": m.source,
                    "existing_name": m.name,
                    "existing_uuid": m.uuid,
                    "replacement_name": m.replacement_name,
                    "replacement_uuid": m.replacement_uuid,
                    "action": "ERROR",
                    "detail": "HTTP %s retiring Form Builder form" % r.status,
                }
            )
        else:
            say("  Retired Form Builder form '%s' (%s) — %s" % (m.name, m.uuid, reason))
            action_rows.append(
                {
                    "source": m.source,
                    "existing_name": m.name,
                    "existing_uuid": m.uuid,
                    "replacement_name": m.replacement_name,
                    "replacement_uuid": m.replacement_uuid,
                    "action": "RETIRED_FORM_BUILDER",
                    "detail": reason,
                }
            )

    return action_rows, backup


def write_existing_forms_artifacts(
    out_dir: str,
    policy: str,
    matches: Sequence[ExistingFormMatch],
    action_rows: Sequence[Dict[str, str]],
    backup_payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Write report CSV, backup JSON, and optional config handoff JSON files."""
    written: Dict[str, str] = {}
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    cfg_path = out_path / "config"
    cfg_path.mkdir(parents=True, exist_ok=True)

    csv_file = out_path / "existing_forms_action_report.csv"
    with csv_file.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["source", "existing_name", "existing_uuid", "replacement_name", "replacement_uuid", "action", "detail"])
        for row in action_rows:
            w.writerow([
                row.get("source", ""),
                row.get("existing_name", ""),
                row.get("existing_uuid", ""),
                row.get("replacement_name", ""),
                row.get("replacement_uuid", ""),
                row.get("action", ""),
                row.get("detail", ""),
            ])
    written["report_csv"] = str(csv_file)

    if backup_payload is not None:
        bak_file = out_path / "existing_forms_backup.json"
        bak_file.write_text(json.dumps(backup_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written["backup_json"] = str(bak_file)

    if policy == "readonly_ui" and matches:
        ro_file = cfg_path / "existing_forms_readonly.json"
        ro_file.write_text(
            json.dumps([m.to_readonly_entry() for m in matches], indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        written["readonly_json"] = str(ro_file)

    if policy == "archive_dashboard" and matches:
        dash_sec = build_archived_dashboard_sections(matches)
        ds_file = cfg_path / "existing_forms_dashboard_sections.json"
        ds_file.write_text(json.dumps(dash_sec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written["dashboard_sections_json"] = str(ds_file)

    return written
