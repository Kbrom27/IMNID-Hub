# -*- coding: utf-8 -*-
"""
form_designer.py
================

Unified Form Designer & Rule Studio backend engine for IMNID Hub.

Supports designing forms and applying field behaviors & skip/validation rules to
existing forms on BOTH:
  1. OpenMRS 3.x (O3 Form Engine JSON schemas) — native REST API read/write,
     automatic local JSON backup, dry-run diff preview, save-as-new or update
     in place, preserve/draft/publish control, and 1-click rollback.
  2. Bahmni Legacy 2.1:
     - Existing Observation Templates (`All Observation Templates`): merges
       `conceptSetUI` field behaviors (`app.json`) and idempotent, chained
       `formConditions.js` skip/validation rules delimited by
       `IMNID_DESIGNER_RULES_START` / `IMNID_DESIGNER_RULES_END` (never touches
       hospital rules, CM-16 blocks, or CM-13 read-only locks). Deploys safely
       over SSH via `bahmni_ssh_deployer` (with local + remote backups and
       rollback) or exports a downloadable ZIP package.
     - Form Builder (Form 2) JSON export: compiles the unified model into a
       downloadable Bahmni Form 2 JSON definition (`controls`, `properties`,
       `events.onValueChanged`) for direct import in Bahmni Form Builder.

Safety guarantees:
  - Strictly ZERO concept writes (never creates, edits, or deletes concepts).
  - Atomic writes with `0o644` permissions for drafts, backups, and exports.
  - Refuses live Bahmni SSH overwrite if existing server files could not be read.
  - Validates referenced concept UUIDs on O3 before live save.
"""
from __future__ import annotations

import copy
import datetime
import difflib
import io
import json
import os
import re
import tempfile
import urllib.parse
import uuid
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from backend.core.config import settings
from backend.modules.concepts.bahmni_concept_importer import ApiClient as BahmniApiClient
from backend.modules.concepts.bahmni_existing_forms import (
    collect_readonly_forms_from_texts,
    extract_readonly_forms_entries,
    extract_time_lock_forms_entries,
    inspect_bahmni_form_locks,
    merge_readonly_forms_into_custom_control_js,
    merge_readonly_forms_into_fc,
    merge_time_lock_forms_into_custom_control_js,
    parse_hospital_lock_after_hours,
    remove_readonly_forms_entries,
    remove_time_lock_forms_entries,
    replace_readonly_forms_in_custom_control_js,
    replace_readonly_forms_in_fc,
    replace_time_lock_forms_in_custom_control_js,
    update_hospital_lock_after_hours_in_custom_control_js,
)
from backend.modules.concepts.bahmni_ssh_deployer import (
    DEFAULT_CLINICAL_DIR,
    DEFAULT_DOCKER_DIR,
    deploy_configs_via_ssh,
    deploy_custom_display_control_via_ssh,
    fetch_configs_via_ssh,
    fetch_custom_display_control_via_ssh,
    is_local_windows_docker,
    normalize_deployment_type,
    parse_ssh_target,
    sanitize_remote_dir_for_mode,
)
from backend.modules.concepts.import_form_schemas import (
    RESOURCE_NAME,
    create_form_resource,
    upload_clobdata,
)
from backend.modules.concepts.openmrs3_form_updater import (
    _concept_exists_readonly,
    _fetch_all_active_forms,
    _fetch_live_form_schema,
    _replace_form_schema_resource,
)
from backend.modules.concepts.openmrs_importer import OpenMRSClient

VERSION = "1.0.0"


def _make_o3_client(base_url: str, username: str, password: str, *, insecure: bool = True) -> OpenMRSClient:
    """Create and authenticate an OpenMRSClient compatible with both local HTTP and self-signed HTTPS."""
    url = str(base_url or "").strip().rstrip("/")
    if not url:
        raise ValueError("OpenMRS 3 server URL is required.")
    if url.lower().endswith("/ws/rest/v1"):
        url = url[: -len("/ws/rest/v1")].rstrip("/")
    client = OpenMRSClient(url, username, password)
    if insecure:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        client.session.verify = False
    client.test_connection()
    return client

DESIGNER_RULES_START = "// === IMNID_DESIGNER_RULES_START ==="
DESIGNER_RULES_END = "// === IMNID_DESIGNER_RULES_END ==="
O3_LOCK_META_KEY = "imnidFormLock"
_DESIGNER_RULES_JSON_RE = re.compile(r"^//\s*IMNID_DESIGNER_RULES_JSON:\s*(\[.*?\])\s*$", re.M)
_DESIGNER_BLOCK_RE = re.compile(
    re.escape(DESIGNER_RULES_START) + r".*?" + re.escape(DESIGNER_RULES_END),
    re.S,
)


def _default_form_lock() -> Dict[str, Any]:
    return {
        "readonly": False,
        "readonlyInitial": False,
        "readonlyFoundIn": [],
        "readonlySource": None,
        "lockAfterHoursEnabled": False,
        "lockAfterHours": 24,
        "lockAfterHoursInitial": False,
        "lockAfterHoursSource": None,
        "lockAfterHoursKey": "",
        "lockAfterHoursRaw": "",
        "previouslyReadonlyIds": [],
        "timeLockExpression": "",
    }


def _normalize_form_lock(raw: Any) -> Dict[str, Any]:
    base = _default_form_lock()
    if not isinstance(raw, dict):
        return base
    out = dict(base)
    out["readonly"] = bool(raw.get("readonly"))
    out["readonlyInitial"] = bool(raw.get("readonlyInitial"))
    out["readonlyFoundIn"] = [str(x) for x in (raw.get("readonlyFoundIn") or []) if str(x).strip()]
    out["readonlySource"] = raw.get("readonlySource") or None
    out["lockAfterHoursEnabled"] = bool(raw.get("lockAfterHoursEnabled"))
    try:
        hrs = float(raw.get("lockAfterHours"))
        out["lockAfterHours"] = round(hrs, 6) if hrs > 0 else 24
    except (TypeError, ValueError):
        out["lockAfterHours"] = 24
    out["lockAfterHoursInitial"] = bool(raw.get("lockAfterHoursInitial"))
    out["lockAfterHoursSource"] = raw.get("lockAfterHoursSource") or None
    out["lockAfterHoursKey"] = str(raw.get("lockAfterHoursKey") or "").strip()
    out["lockAfterHoursRaw"] = str(raw.get("lockAfterHoursRaw") or "").strip()
    out["previouslyReadonlyIds"] = [str(x) for x in (raw.get("previouslyReadonlyIds") or []) if str(x).strip()]
    out["timeLockExpression"] = str(raw.get("timeLockExpression") or "").strip()
    return out


def _build_o3_time_lock_expr(hours: float) -> str:
    ms = int(round(float(hours) * 3600000.0))
    return (
        "(typeof mode !== 'undefined' && mode === 'edit' && typeof encounter !== 'undefined' && "
        "encounter && encounter.encounterDatetime && "
        f"((Date.now() - new Date(encounter.encounterDatetime).getTime()) > {ms}))"
    )


def _strip_o3_time_lock_expr(expr: str, prev_expr: str) -> str:
    s = str(expr or "").strip()
    p = str(prev_expr or "").strip()
    if not s or not p:
        return s
    if s == p:
        return ""
    for suffix in (f" || {p}", f" || ({p})"):
        if s.endswith(suffix):
            head = s[: -len(suffix)].strip()
            if head.startswith("(") and head.endswith(")"):
                # Unwrap only a balanced outer pair added by us
                depth = 0
                balanced_outer = True
                for i, ch in enumerate(head):
                    if ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                        if depth == 0 and i < len(head) - 1:
                            balanced_outer = False
                            break
                if balanced_outer:
                    head = head[1:-1].strip()
            return head
    for prefix in (f"{p} || ", f"({p}) || "):
        if s.startswith(prefix):
            return s[len(prefix) :].strip()
    return s


def _combine_o3_time_lock_expr(existing: str, new_expr: str, prev_expr: str) -> str:
    clean = _strip_o3_time_lock_expr(existing, prev_expr)
    if not clean:
        return new_expr
    return f"({clean}) || {new_expr}"

# Supported rendering types in OpenMRS 3 Form Engine
O3_RENDERINGS: Set[str] = {
    "text",
    "textarea",
    "number",
    "select",
    "radio",
    "multiCheckbox",
    "checkbox-searchable",
    "toggle",
    "date",
    "datetime",
    "drug",
    "fixed-value",
    "group",
    "repeating",
    "ui-select-extended",
    "content-switcher",
}

# Supported Bahmni conceptSetUI boolean flags
BAHMNI_BOOL_FLAGS: Tuple[str, ...] = (
    "multiSelect",
    "dropdown",
    "buttonSelect",
    "required",
    "allowAddMore",
    "disableAddNotes",
    "conciseText",
    "stepper",
    "autocomplete",
    "addMore",
    "grid",
    "location",
)


# ---------------------------------------------------------------------------
# Filesystem Storage (Drafts & Backups)
# ---------------------------------------------------------------------------
def _designer_dir() -> Path:
    d = Path(settings.DATA_DIR) / "form_designer"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _drafts_dir() -> Path:
    d = _designer_dir() / "drafts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _backups_dir() -> Path:
    d = _designer_dir() / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_id(raw: str, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(raw or "").strip()).strip("._")
    return cleaned[:80] or fallback


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".fd_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".fd_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _ts_tag() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")


def _slug_id(label: str, existing: Optional[Set[str]] = None) -> str:
    words = re.findall(r"[A-Za-z0-9]+", str(label or ""))
    if not words:
        base = f"field_{uuid.uuid4().hex[:6]}"
    else:
        base = words[0].lower() + "".join(w.capitalize() for w in words[1:])
        base = base[:40]
        if base[0].isdigit():
            base = f"q_{base}"
    if existing is None:
        return base
    cand = base
    n = 2
    while cand in existing:
        cand = f"{base}_{n}"
        n += 1
    existing.add(cand)
    return cand


def _datatype_to_default_rendering(datatype: str) -> str:
    low = str(datatype or "").strip().lower()
    if "numeric" in low or "integer" in low or "float" in low:
        return "number"
    if "datetime" in low:
        return "datetime"
    if "date" in low:
        return "date"
    if "coded" in low:
        return "select"
    if "boolean" in low:
        return "radio"
    if "text" in low:
        return "text"
    if "n/a" in low or "rule" in low or "none" in low:
        return "group"
    return "text"


def _concept_display_name(concept: Dict[str, Any]) -> str:
    if not isinstance(concept, dict):
        return ""
    for nm in concept.get("names") or []:
        if isinstance(nm, dict) and nm.get("conceptNameType") == "FULLY_SPECIFIED" and nm.get("locale") == "en":
            val = str(nm.get("name") or "").strip()
            if val:
                return val
    name_obj = concept.get("name")
    if isinstance(name_obj, dict) and name_obj.get("name"):
        return str(name_obj["name"]).strip()
    return str(concept.get("display") or "").strip()


def _format_concept_summary(concept: Dict[str, Any]) -> Dict[str, Any]:
    dt = concept.get("datatype") or {}
    dt_name = str(dt.get("name") or dt.get("display") or "").strip() if isinstance(dt, dict) else str(dt)
    cc = concept.get("conceptClass") or {}
    cc_name = str(cc.get("name") or cc.get("display") or "").strip() if isinstance(cc, dict) else str(cc)
    answers: List[Dict[str, str]] = []
    for ans in concept.get("answers") or []:
        if isinstance(ans, dict) and ans.get("uuid"):
            lbl = _concept_display_name(ans)
            answers.append({"uuid": str(ans["uuid"]), "label": lbl or str(ans["uuid"])})
    members: List[Dict[str, Any]] = []
    for m in concept.get("setMembers") or []:
        if isinstance(m, dict) and m.get("uuid"):
            m_dt = m.get("datatype") or {}
            m_dt_name = str(m_dt.get("name") or m_dt.get("display") or "").strip() if isinstance(m_dt, dict) else str(m_dt)
            members.append({
                "uuid": str(m["uuid"]),
                "name": _concept_display_name(m) or str(m["uuid"]),
                "datatype": m_dt_name,
            })
    return {
        "uuid": str(concept.get("uuid") or ""),
        "name": _concept_display_name(concept),
        "datatype": dt_name,
        "conceptClass": cc_name,
        "isSet": bool(concept.get("set")),
        "answers": answers,
        "setMembers": members,
        "defaultRendering": _datatype_to_default_rendering(dt_name),
    }


def _js_str(val: Any) -> str:
    return json.dumps(str(val if val is not None else ""), ensure_ascii=False)


# ---------------------------------------------------------------------------
# Condition Expression Compilers (Unified Rule -> O3 JS & Bahmni JS)
# ---------------------------------------------------------------------------
def _compile_condition_o3(cond: Dict[str, Any], field_map: Dict[str, Dict[str, Any]]) -> str:
    src = str(cond.get("sourceFieldId") or "").strip()
    op = str(cond.get("operator") or "equals").strip().lower()
    raw_val = cond.get("value")
    if not src:
        return ""

    src_field = field_map.get(src) or {}
    val_uuid = str(cond.get("valueUuid") or "").strip()
    if not val_uuid and src_field.get("answers"):
        for a in src_field["answers"]:
            if str(a.get("label") or "").strip().casefold() == str(raw_val or "").strip().casefold():
                val_uuid = str(a.get("uuid") or "").strip()
                break

    literal_val = val_uuid if val_uuid else raw_val
    if op in ("is_empty", "empty"):
        return f"isEmpty({src})"
    if op in ("is_not_empty", "not_empty"):
        return f"!isEmpty({src})"
    if op in ("gt", "gte", "lt", "lte"):
        sym = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[op]
        try:
            num = float(str(raw_val).strip())
            num_s = str(int(num)) if num.is_integer() else str(num)
        except Exception:
            num_s = _js_str(raw_val)
        return f"(!isEmpty({src}) && Number({src}) {sym} {num_s})"
    if op == "includes":
        return f"includes({src}, {_js_str(literal_val)})"
    if op == "not_includes":
        return f"!includes({src}, {_js_str(literal_val)})"
    if op in ("not_equals", "neq", "!="):
        if isinstance(raw_val, bool):
            return f"{src} !== {'true' if raw_val else 'false'}"
        return f"{src} !== {_js_str(literal_val)}"
    # equals
    if isinstance(raw_val, bool):
        return f"{src} === {'true' if raw_val else 'false'}"
    return f"{src} === {_js_str(literal_val)}"


def compile_rule_conditions_o3(
    conditions: Sequence[Dict[str, Any]],
    combinator: str,
    field_map: Dict[str, Dict[str, Any]],
) -> str:
    parts = [p for c in (conditions or []) if (p := _compile_condition_o3(c, field_map))]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    joiner = " || " if str(combinator or "AND").upper() == "OR" else " && "
    return "(" + joiner.join(parts) + ")"


def _compile_condition_bahmni(cond: Dict[str, Any]) -> str:
    src_name = str(cond.get("sourceConceptName") or cond.get("sourceFieldLabel") or cond.get("sourceFieldId") or "").strip()
    op = str(cond.get("operator") or "equals").strip().lower()
    raw_val = cond.get("value")
    if not src_name:
        return ""
    v_expr = f"__imnidVal(form, {_js_str(src_name)})"
    if op in ("is_empty", "empty"):
        return f"__imnidIsEmpty({v_expr})"
    if op in ("is_not_empty", "not_empty"):
        return f"!__imnidIsEmpty({v_expr})"
    if op in ("gt", "gte", "lt", "lte"):
        sym = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[op]
        try:
            num = float(str(raw_val).strip())
            num_s = str(int(num)) if num.is_integer() else str(num)
        except Exception:
            num_s = _js_str(raw_val)
        return f"(!__imnidIsEmpty({v_expr}) && Number({v_expr}) {sym} {num_s})"
    if op == "includes":
        return f"__imnidIncludes({v_expr}, {_js_str(raw_val)})"
    if op == "not_includes":
        return f"!__imnidIncludes({v_expr}, {_js_str(raw_val)})"
    if op in ("not_equals", "neq", "!="):
        return f"!__imnidEq({v_expr}, {_js_str(raw_val)})"
    return f"__imnidEq({v_expr}, {_js_str(raw_val)})"


# ---------------------------------------------------------------------------
# Bidirectional O3 Form Engine Schema <-> Unified Designer Model
# ---------------------------------------------------------------------------
def _iter_designer_fields(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []

    def _walk(items: Any) -> None:
        for f in items or []:
            if not isinstance(f, dict):
                continue
            out.append(f)
            if f.get("children"):
                _walk(f["children"])

    for page in model.get("pages") or []:
        if not isinstance(page, dict):
            continue
        for sec in page.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            _walk(sec.get("fields"))
    return out


def _infer_o3_datatype(q: Dict[str, Any], rendering: str, answers: List[Dict[str, str]], children: List[Dict[str, Any]]) -> str:
    if children or rendering in ("group", "repeating"):
        return "N/A"
    if rendering == "number":
        return "Numeric"
    if rendering == "datetime":
        return "Datetime"
    if rendering == "date":
        return "Date"
    if rendering == "toggle":
        return "Boolean"
    if rendering == "drug":
        return "Drug"
    if answers or rendering in ("select", "multiCheckbox", "checkbox-searchable", "content-switcher", "ui-select-extended"):
        return "Coded"
    if rendering == "radio":
        return "Coded" if answers else "Boolean"
    return "Text"


def _o3_question_to_field(q: Dict[str, Any], used_ids: Set[str]) -> Dict[str, Any]:
    qopts = q.get("questionOptions") if isinstance(q.get("questionOptions"), dict) else {}
    qid = str(q.get("id") or "").strip() or _slug_id(q.get("label") or "field", used_ids)
    used_ids.add(qid)
    rendering = str(qopts.get("rendering") or "text").strip()
    required_raw = q.get("required")
    is_required = required_raw is True or str(required_raw).strip().lower() == "true"
    answers: List[Dict[str, str]] = []
    for a in qopts.get("answers") or []:
        if isinstance(a, dict):
            answers.append({
                "uuid": str(a.get("concept") or a.get("uuid") or ""),
                "label": str(a.get("label") or a.get("concept") or ""),
            })
    hide_obj = q.get("hide") if isinstance(q.get("hide"), dict) else {}
    dis_obj = q.get("disabled") if isinstance(q.get("disabled"), dict) else {}
    calc_obj = qopts.get("calculate") if isinstance(qopts.get("calculate"), dict) else (
        q.get("calculate") if isinstance(q.get("calculate"), dict) else {}
    )
    validators_out: List[Dict[str, str]] = []
    for v in q.get("validators") or []:
        if isinstance(v, dict):
            validators_out.append({
                "type": str(v.get("type") or "js_expression"),
                "failsWhenExpression": str(v.get("failsWhenExpression") or ""),
                "message": str(v.get("message") or ""),
            })

    children: List[Dict[str, Any]] = []
    for cq in q.get("questions") or []:
        if isinstance(cq, dict):
            children.append(_o3_question_to_field(cq, used_ids))

    inferred_dt = _infer_o3_datatype(q, rendering, answers, children)
    field: Dict[str, Any] = {
        "id": qid,
        "label": str(q.get("label") or qid),
        "conceptUuid": str(qopts.get("concept") or ""),
        "conceptName": str(q.get("label") or qid),
        "type": str(q.get("type") or ("obsGroup" if children or rendering in ("group", "repeating") else "obs")),
        "datatype": inferred_dt,
        "answers": answers,
        "behaviors": {
            "rendering": rendering,
            "required": is_required,
            "readonly": q.get("readonly") is True or str(q.get("readonly")).strip().lower() == "true",
            "multiSelect": rendering in ("multiCheckbox", "checkbox-searchable"),
            "dropdown": rendering == "select",
            "buttonSelect": rendering in ("radio", "content-switcher"),
            "allowAddMore": rendering == "repeating",
            "disableAddNotes": False,
            "conciseText": rendering == "text",
            "stepper": False,
            "autocomplete": rendering == "ui-select-extended",
            "addMore": rendering == "repeating",
            "grid": False,
            "location": False,
            "rows": qopts.get("rows"),
            "min": qopts.get("min"),
            "max": qopts.get("max"),
            "default": q.get("default") if q.get("default") is not None else "",
            "placeholder": qopts.get("placeholder") or "",
            "datePickerFormat": qopts.get("datePickerFormat") or "",
        },
        "rules": {
            "hideWhenExpression": str(hide_obj.get("hideWhenExpression") or ""),
            "disableWhenExpression": str(dis_obj.get("disableWhenExpression") or ""),
            "calculateExpression": str(calc_obj.get("calculateExpression") or ""),
            "requiredExpression": required_raw.get("requiredWhenExpression", "") if isinstance(required_raw, dict) else "",
            "validators": validators_out,
            "bahmniRules": [],
            "raw": {},
        },
        "children": children,
        "_origQuestion": copy.deepcopy(q),
    }
    return field


def o3_schema_to_designer_model(schema: Dict[str, Any], form_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    meta = form_meta or {}
    used_ids: Set[str] = set()
    pages: List[Dict[str, Any]] = []
    for p_idx, page in enumerate(schema.get("pages") or []):
        if not isinstance(page, dict):
            continue
        sections: List[Dict[str, Any]] = []
        for s_idx, sec in enumerate(page.get("sections") or []):
            if not isinstance(sec, dict):
                continue
            fields = [
                _o3_question_to_field(q, used_ids)
                for q in (sec.get("questions") or [])
                if isinstance(q, dict)
            ]
            is_exp = sec.get("isExpanded")
            sections.append({
                "id": f"sec_{p_idx}_{s_idx}",
                "label": str(sec.get("label") or f"Section {s_idx + 1}"),
                "isExpanded": True if is_exp is None else str(is_exp).lower() != "false",
                "fields": fields,
            })
        pages.append({
            "id": f"page_{p_idx}",
            "label": str(page.get("label") or f"Page {p_idx + 1}"),
            "sections": sections,
        })
    enc_type = meta.get("encounterType")
    if isinstance(enc_type, dict):
        enc_uuid = str(enc_type.get("uuid") or "")
        enc_name = str(enc_type.get("display") or enc_type.get("name") or "")
    else:
        enc_uuid = str(schema.get("encounterType") or enc_type or "")
        enc_name = ""

    # Detect form-level Read-Only & Time-Based Edit Lock metadata on O3 schema
    lock_meta = schema.get(O3_LOCK_META_KEY) if isinstance(schema.get(O3_LOCK_META_KEY), dict) else {}
    form_lock = _default_form_lock()
    leaf_fields: List[Dict[str, Any]] = []
    def _collect_leaves(items: Sequence[Dict[str, Any]]) -> None:
        for item in items or []:
            if item.get("children"):
                _collect_leaves(item["children"])
            else:
                leaf_fields.append(item)
    for pg in pages:
        for sc in pg.get("sections") or []:
            _collect_leaves(sc.get("fields") or [])

    schema_ro = schema.get("readonly") is True or str(schema.get("readonly")).strip().lower() == "true"
    meta_ro = bool(lock_meta.get("readonly"))
    all_leaves_ro = bool(leaf_fields) and all(bool((f.get("behaviors") or {}).get("readonly")) for f in leaf_fields)
    if meta_ro or schema_ro or all_leaves_ro:
        form_lock["readonly"] = True
        form_lock["readonlyInitial"] = True
        form_lock["readonlyFoundIn"] = ["o3_schema"]
        form_lock["readonlySource"] = "o3_schema"
        prev_ro_ids = [str(x) for x in (lock_meta.get("previouslyReadonlyIds") or []) if str(x).strip()]
        form_lock["previouslyReadonlyIds"] = prev_ro_ids
        # When locked by form-level rule, unmark individual field checkboxes for non-originally-readonly fields
        # so toggling the form lock off cleanly restores per-field state.
        if meta_ro:
            prev_ro_set = set(prev_ro_ids)
            for lf in leaf_fields:
                if lf.get("id") not in prev_ro_set:
                    lf["behaviors"]["readonly"] = False

    if lock_meta.get("lockAfterHoursEnabled") and lock_meta.get("lockAfterHours"):
        try:
            tl_hours = float(lock_meta.get("lockAfterHours"))
        except (TypeError, ValueError):
            tl_hours = 0
        if tl_hours > 0:
            prev_tl_expr = str(lock_meta.get("timeLockExpression") or _build_o3_time_lock_expr(tl_hours))
            form_lock["lockAfterHoursEnabled"] = True
            form_lock["lockAfterHours"] = round(tl_hours, 6)
            form_lock["lockAfterHoursInitial"] = True
            form_lock["lockAfterHoursSource"] = "o3_schema"
            form_lock["lockAfterHoursKey"] = "o3_schema"
            form_lock["lockAfterHoursRaw"] = str(int(tl_hours) if tl_hours.is_integer() else tl_hours)
            form_lock["timeLockExpression"] = prev_tl_expr
            for lf in leaf_fields:
                cur_dis = str((lf.get("rules") or {}).get("disableWhenExpression") or "")
                lf["rules"]["disableWhenExpression"] = _strip_o3_time_lock_expr(cur_dis, prev_tl_expr)

    return {
        "platform": "o3",
        "formUuid": str(meta.get("uuid") or schema.get("uuid") or ""),
        "formName": str(meta.get("name") or schema.get("name") or "New Form"),
        "description": str(meta.get("description") or schema.get("description") or ""),
        "version": str(meta.get("version") or schema.get("version") or "1.0"),
        "published": bool(meta.get("published", schema.get("published", False))),
        "encounterTypeUuid": enc_uuid,
        "encounterTypeName": enc_name,
        "processor": str(schema.get("processor") or "EncounterFormProcessor"),
        "pages": pages,
        "bahmniRules": [],
        "formType": "o3_schema",
        "formLock": form_lock,
    }


def _designer_field_to_o3_question(field: Dict[str, Any], field_map: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    orig = copy.deepcopy(field.get("_origQuestion")) if isinstance(field.get("_origQuestion"), dict) else {}
    beh = field.get("behaviors") if isinstance(field.get("behaviors"), dict) else {}
    rules = field.get("rules") if isinstance(field.get("rules"), dict) else {}
    children = field.get("children") or []

    rendering = str(beh.get("rendering") or "").strip()
    if not rendering:
        if beh.get("multiSelect"):
            rendering = "multiCheckbox"
        elif beh.get("dropdown"):
            rendering = "select"
        elif beh.get("buttonSelect"):
            rendering = "radio"
        elif beh.get("allowAddMore") or beh.get("addMore"):
            rendering = "repeating"
        elif children:
            rendering = "group"
        else:
            rendering = _datatype_to_default_rendering(str(field.get("datatype") or ""))
    if rendering not in O3_RENDERINGS:
        rendering = "text"

    q: Dict[str, Any] = orig
    q["id"] = str(field.get("id") or _slug_id(field.get("label") or "field"))
    q["label"] = str(field.get("label") or q["id"])
    q["type"] = "obsGroup" if (children or rendering in ("group", "repeating")) else str(field.get("type") or orig.get("type") or "obs")

    req_expr = str(rules.get("requiredExpression") or "").strip()
    if req_expr:
        q["required"] = {"requiredWhenExpression": req_expr}
    elif beh.get("required"):
        q["required"] = "true"
    else:
        q["required"] = "false"

    if beh.get("readonly"):
        q["readonly"] = "true"
    elif "readonly" in q and str(q.get("readonly")).lower() == "true":
        q.pop("readonly", None)

    if beh.get("default") not in (None, ""):
        q["default"] = beh["default"]
    elif "default" in q and beh.get("default") == "":
        q.pop("default", None)

    qopts = q.get("questionOptions") if isinstance(q.get("questionOptions"), dict) else {}
    if field.get("conceptUuid"):
        qopts["concept"] = str(field["conceptUuid"]).strip()
    qopts["rendering"] = rendering

    answers = field.get("answers")
    if isinstance(answers, list) and answers:
        qopts["answers"] = [
            {
                "concept": str(a.get("uuid") or a.get("concept") or ""),
                "label": str(a.get("label") or ""),
            }
            for a in answers
            if isinstance(a, dict) and (a.get("uuid") or a.get("concept"))
        ]

    for opt_k in ("rows", "min", "max", "placeholder", "datePickerFormat"):
        val = beh.get(opt_k)
        if val not in (None, ""):
            qopts[opt_k] = val
        elif opt_k in qopts and val == "":
            qopts.pop(opt_k, None)

    calc_expr = str(rules.get("calculateExpression") or "").strip()
    if calc_expr:
        qopts["calculate"] = {"calculateExpression": calc_expr}
    elif "calculate" in qopts:
        qopts.pop("calculate", None)

    q["questionOptions"] = qopts

    # Hide / Skip logic
    hide_expr = str(rules.get("hideWhenExpression") or "").strip()
    if hide_expr:
        q["hide"] = {"hideWhenExpression": hide_expr}
    else:
        q.pop("hide", None)

    # Disable logic
    dis_expr = str(rules.get("disableWhenExpression") or "").strip()
    if dis_expr:
        q["disabled"] = {"disableWhenExpression": dis_expr}
    else:
        q.pop("disabled", None)

    # Validators
    validators_in = rules.get("validators") or []
    cleaned_vals = [
        {
            "type": str(v.get("type") or "js_expression"),
            "failsWhenExpression": str(v.get("failsWhenExpression") or "").strip(),
            "message": str(v.get("message") or "Invalid value").strip(),
        }
        for v in validators_in
        if isinstance(v, dict) and str(v.get("failsWhenExpression") or "").strip()
    ]
    if cleaned_vals:
        q["validators"] = cleaned_vals
    else:
        q.pop("validators", None)

    if children:
        q["questions"] = [_designer_field_to_o3_question(c, field_map) for c in children]
    elif "questions" in q and not children:
        q.pop("questions", None)

    return q


def compile_designer_to_o3_schema(model: Dict[str, Any]) -> Dict[str, Any]:
    all_fields = _iter_designer_fields(model)
    field_map = {str(f.get("id") or ""): f for f in all_fields if f.get("id")}
    pages_out: List[Dict[str, Any]] = []
    for page in model.get("pages") or []:
        if not isinstance(page, dict):
            continue
        sections_out: List[Dict[str, Any]] = []
        for sec in page.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            qs = [
                _designer_field_to_o3_question(f, field_map)
                for f in (sec.get("fields") or [])
                if isinstance(f, dict)
            ]
            sections_out.append({
                "label": str(sec.get("label") or "Section"),
                "isExpanded": "true" if sec.get("isExpanded", True) else "false",
                "questions": qs,
            })
        pages_out.append({
            "label": str(page.get("label") or "Page"),
            "sections": sections_out,
        })

    schema: Dict[str, Any] = {
        "name": str(model.get("formName") or "Clinical Form").strip(),
        "description": str(model.get("description") or "").strip(),
        "version": str(model.get("version") or "1.0").strip(),
        "published": bool(model.get("published", False)),
        "retired": False,
        "processor": str(model.get("processor") or "EncounterFormProcessor"),
        "encounterType": str(model.get("encounterTypeUuid") or "").strip(),
        "pages": pages_out,
    }
    if model.get("formUuid"):
        schema["uuid"] = str(model["formUuid"]).strip()

    # Apply / undo form-level Read-Only and Time-Based Edit Lock on O3 schema
    form_lock = _normalize_form_lock(model.get("formLock"))
    prev_ro_ids = list(form_lock["previouslyReadonlyIds"])
    prev_tl_expr = form_lock["timeLockExpression"]
    if form_lock["lockAfterHoursEnabled"] and not prev_tl_expr:
        prev_tl_expr = _build_o3_time_lock_expr(form_lock["lockAfterHours"])

    def _walk_o3_questions(qs: Sequence[Dict[str, Any]], fn: Callable[[Dict[str, Any]], None]) -> None:
        for q in qs or []:
            if not isinstance(q, dict):
                continue
            children = q.get("questions") or []
            if children:
                _walk_o3_questions(children, fn)
            else:
                fn(q)

    all_o3_leaves: List[Dict[str, Any]] = []
    for pg in pages_out:
        for sc in pg.get("sections") or []:
            _walk_o3_questions(sc.get("questions") or [], all_o3_leaves.append)

    if form_lock["readonly"]:
        if not form_lock["readonlyInitial"]:
            prev_ro_ids = [
                str(q.get("id") or "")
                for q in all_o3_leaves
                if q.get("id") and (q.get("readonly") is True or str(q.get("readonly")).strip().lower() == "true")
            ]
        schema["readonly"] = "true"
        for q in all_o3_leaves:
            q["readonly"] = "true"
    elif form_lock["readonlyInitial"]:
        schema.pop("readonly", None)
        keep_ro = set(prev_ro_ids)
        for q in all_o3_leaves:
            if str(q.get("id") or "") not in keep_ro:
                q.pop("readonly", None)

    new_tl_expr = ""
    if form_lock["lockAfterHoursEnabled"]:
        new_tl_expr = _build_o3_time_lock_expr(form_lock["lockAfterHours"])
        for q in all_o3_leaves:
            cur_dis = str((q.get("disabled") or {}).get("disableWhenExpression") or "") if isinstance(q.get("disabled"), dict) else ""
            combined = _combine_o3_time_lock_expr(cur_dis, new_tl_expr, prev_tl_expr)
            q["disabled"] = {"disableWhenExpression": combined}
    elif form_lock["lockAfterHoursInitial"] and prev_tl_expr:
        for q in all_o3_leaves:
            if isinstance(q.get("disabled"), dict):
                cur_dis = str(q["disabled"].get("disableWhenExpression") or "")
                cleaned = _strip_o3_time_lock_expr(cur_dis, prev_tl_expr)
                if cleaned:
                    q["disabled"] = {"disableWhenExpression": cleaned}
                else:
                    q.pop("disabled", None)

    if form_lock["readonly"] or form_lock["lockAfterHoursEnabled"]:
        schema[O3_LOCK_META_KEY] = {
            "readonly": bool(form_lock["readonly"]),
            "previouslyReadonlyIds": prev_ro_ids if form_lock["readonly"] else [],
            "lockAfterHoursEnabled": bool(form_lock["lockAfterHoursEnabled"]),
            "lockAfterHours": float(form_lock["lockAfterHours"]) if form_lock["lockAfterHoursEnabled"] else None,
            "timeLockExpression": new_tl_expr,
        }
    return schema


# ---------------------------------------------------------------------------
# Bahmni Legacy 2.1 Compilers (conceptSetUI + formConditions.js + Form 2 JSON)
# ---------------------------------------------------------------------------
def extract_designer_rules_from_fc(fc_text: Optional[str]) -> List[Dict[str, Any]]:
    if not fc_text:
        return []
    m = _DESIGNER_RULES_JSON_RE.search(fc_text)
    if not m:
        return []
    try:
        parsed = json.loads(m.group(1))
        return [r for r in parsed if isinstance(r, dict)] if isinstance(parsed, list) else []
    except Exception:
        return []


def strip_designer_rules_block(fc_text: str) -> str:
    if not fc_text:
        return ""
    cleaned = _DESIGNER_BLOCK_RE.sub("", fc_text)
    return re.sub(r"\n{3,}", "\n\n", cleaned).rstrip() + ("\n" if cleaned.strip() else "")


def compile_bahmni_concept_set_ui_patch(model: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Build conceptSetUI patch dict keyed by concept name from unified model (including Bahmni sections)."""
    patch: Dict[str, Dict[str, Any]] = {}
    for page in model.get("pages") or []:
        for sec in (page.get("sections") or []):
            sec_cname = str(sec.get("conceptName") or "").strip()
            sec_beh = sec.get("behaviors") if isinstance(sec.get("behaviors"), dict) else {}
            if sec_cname and sec_beh:
                sec_entry: Dict[str, Any] = {}
                for flag in BAHMNI_BOOL_FLAGS:
                    if sec_beh.get(flag) is True:
                        sec_entry[flag] = True
                if sec_beh.get("displayOrder") not in (None, ""):
                    sec_entry["displayOrder"] = sec_beh["displayOrder"]
                if sec_entry:
                    patch[sec_cname] = sec_entry
            for f in _iter_designer_fields({"pages": [{"sections": [sec]}]}):
                cname = str(f.get("conceptName") or f.get("label") or "").strip()
                if not cname:
                    continue
                beh = f.get("behaviors") if isinstance(f.get("behaviors"), dict) else {}
                entry: Dict[str, Any] = {}
                for flag in BAHMNI_BOOL_FLAGS:
                    if beh.get(flag) is True:
                        entry[flag] = True
                if beh.get("displayOrder") not in (None, ""):
                    entry["displayOrder"] = beh["displayOrder"]
                if beh.get("units"):
                    entry["units"] = str(beh["units"]).strip()
                if beh.get("default") not in (None, ""):
                    entry["defaultValue"] = beh["default"]
                if entry:
                    patch[cname] = entry
    return patch


def merge_concept_set_ui_into_app_json(
    existing_app_text: Optional[str],
    patch: Dict[str, Dict[str, Any]],
    *,
    remove_keys_for_fields: Optional[Set[str]] = None,
) -> Tuple[str, List[Dict[str, Any]]]:
    """Safely merge designer `conceptSetUI` entries into Bahmni `clinical/app.json`."""
    if existing_app_text and existing_app_text.strip():
        app_obj = json.loads(existing_app_text)
        if not isinstance(app_obj, dict):
            raise ValueError("Existing Bahmni app.json is not a JSON object.")
    else:
        app_obj = {"id": "bahmni.clinical", "config": {}}

    cfg = app_obj.setdefault("config", {})
    if not isinstance(cfg, dict):
        raise ValueError("Existing Bahmni app.json 'config' field is not an object.")
    csui = cfg.setdefault("conceptSetUI", {})
    if not isinstance(csui, dict):
        raise ValueError("Existing Bahmni app.json 'config.conceptSetUI' is not an object.")

    diffs: List[Dict[str, Any]] = []
    managed = set(remove_keys_for_fields or set())
    for cname in managed:
        if cname in csui and cname not in patch:
            old_val = copy.deepcopy(csui[cname])
            cleaned = {k: v for k, v in old_val.items() if k not in BAHMNI_BOOL_FLAGS}
            if cleaned != old_val:
                diffs.append({"concept": cname, "action": "cleared_flags", "old": old_val, "new": cleaned})
                if cleaned:
                    csui[cname] = cleaned
                else:
                    csui.pop(cname, None)

    for cname, new_entry in patch.items():
        old_val = copy.deepcopy(csui.get(cname)) if isinstance(csui.get(cname), dict) else {}
        merged = dict(old_val)
        if cname in managed:
            for flag in BAHMNI_BOOL_FLAGS:
                merged.pop(flag, None)
        merged.update(new_entry)
        if merged != old_val:
            diffs.append({
                "concept": cname,
                "action": "added" if not old_val else "updated",
                "old": old_val,
                "new": merged,
            })
            csui[cname] = merged

    return json.dumps(app_obj, indent=2, ensure_ascii=False) + "\n", diffs


def compile_bahmni_designer_fc_block(rules: Sequence[Dict[str, Any]]) -> str:
    """Compile structured skip/validation rules into an idempotent, chained formConditions.js block."""
    clean_rules: List[Dict[str, Any]] = []
    for r in rules or []:
        if not isinstance(r, dict):
            continue
        conds = [c for c in (r.get("conditions") or []) if isinstance(c, dict) and (c.get("sourceConceptName") or c.get("sourceFieldLabel") or c.get("sourceFieldId"))]
        targets = [str(t).strip() for t in (r.get("targetConceptNames") or []) if str(t).strip()]
        action = str(r.get("action") or "show").strip().lower()
        if not conds or not targets:
            continue
        if action not in ("show", "hide", "enable", "disable", "error"):
            action = "show"
        clean_rules.append({
            "id": str(r.get("id") or uuid.uuid4().hex[:8]),
            "name": str(r.get("name") or f"{action} {', '.join(targets[:2])}").strip(),
            "combinator": "OR" if str(r.get("combinator") or "AND").upper() == "OR" else "AND",
            "conditions": conds,
            "action": action,
            "targetConceptNames": targets,
            "errorMessage": str(r.get("errorMessage") or "").strip(),
        })

    if not clean_rules:
        return ""

    # Group by every trigger concept so changing ANY trigger re-evaluates the rule
    by_trigger: Dict[str, List[Dict[str, Any]]] = {}
    for r in clean_rules:
        triggers_seen: Set[str] = set()
        for c in r["conditions"]:
            tname = str(c.get("sourceConceptName") or c.get("sourceFieldLabel") or c.get("sourceFieldId") or "").strip()
            if tname and tname not in triggers_seen:
                triggers_seen.add(tname)
                by_trigger.setdefault(tname, []).append(r)

    meta_json = json.dumps(clean_rules, ensure_ascii=False)
    lines: List[str] = [
        DESIGNER_RULES_START,
        f"// IMNID_DESIGNER_RULES_JSON: {meta_json}",
        ";(function () {",
        "  if (typeof Bahmni === 'undefined' || !Bahmni.ConceptSet || !Bahmni.ConceptSet.FormConditions) return;",
        "  var rules = Bahmni.ConceptSet.FormConditions.rules = Bahmni.ConceptSet.FormConditions.rules || {};",
        "  function __imnidNorm(v) { return v == null ? '' : String(v).trim().toLowerCase(); }",
        "  function __imnidIsEmpty(v) {",
        "    if (v == null || v === '') return true;",
        "    if (Array.isArray(v)) return v.length === 0;",
        "    return false;",
        "  }",
        "  function __imnidVal(form, name) {",
        "    if (!form) return undefined;",
        "    var v = form[name];",
        "    if (v && typeof v === 'object' && !Array.isArray(v) && 'value' in v) return v.value;",
        "    return v;",
        "  }",
        "  function __imnidEq(actual, expected) {",
        "    if (actual == null) return false;",
        "    if (typeof actual === 'boolean') {",
        "      var en = __imnidNorm(expected);",
        "      return actual === (en === 'true' || en === 'yes' || en === '1');",
        "    }",
        "    if (typeof actual === 'object' && !Array.isArray(actual)) {",
        "      actual = actual.name || actual.display || actual.value || '';",
        "    }",
        "    return __imnidNorm(actual) === __imnidNorm(expected);",
        "  }",
        "  function __imnidIncludes(actual, expected) {",
        "    if (Array.isArray(actual)) {",
        "      for (var i = 0; i < actual.length; i++) { if (__imnidEq(actual[i], expected)) return true; }",
        "      return false;",
        "    }",
        "    return __imnidEq(actual, expected);",
        "  }",
        "  function __imnidUniqPush(arr, item) { if (arr.indexOf(item) === -1) arr.push(item); }",
        "  function __imnidMerge(a, b) {",
        "    var out = { show: [], hide: [], enable: [], disable: [] };",
        "    ['show', 'hide', 'enable', 'disable'].forEach(function (k) {",
        "      (a && a[k] || []).forEach(function (x) { __imnidUniqPush(out[k], x); });",
        "      (b && b[k] || []).forEach(function (x) { __imnidUniqPush(out[k], x); });",
        "    });",
        "    if ((a && a.error) || (b && b.error)) out.error = (b && b.error) || (a && a.error);",
        "    return out;",
        "  }",
        "  function __imnidChain(key, fn) {",
        "    var prev = rules[key];",
        "    rules[key] = function (formName, form) {",
        "      var r1 = prev ? (prev(formName, form) || {}) : {};",
        "      var r2 = fn(formName, form) || {};",
        "      return __imnidMerge(r1, r2);",
        "    };",
        "  }",
    ]

    for trigger, t_rules in sorted(by_trigger.items()):
        lines.append(f"  __imnidChain({_js_str(trigger)}, function (formName, form) {{")
        lines.append("    var c = { show: [], hide: [], enable: [], disable: [] };")
        for r in t_rules:
            cond_exprs = [p for cd in r["conditions"] if (p := _compile_condition_bahmni(cd))]
            if not cond_exprs:
                continue
            joiner = " || " if r["combinator"] == "OR" else " && "
            expr = joiner.join(cond_exprs)
            action = r["action"]
            targets_js = ", ".join(_js_str(t) for t in r["targetConceptNames"])
            if action == "show":
                lines.append(f"    if ({expr}) {{ [{targets_js}].forEach(function (t) {{ __imnidUniqPush(c.show, t); }}); }} else {{ [{targets_js}].forEach(function (t) {{ __imnidUniqPush(c.hide, t); }}); }}")
            elif action == "hide":
                lines.append(f"    if ({expr}) {{ [{targets_js}].forEach(function (t) {{ __imnidUniqPush(c.hide, t); }}); }} else {{ [{targets_js}].forEach(function (t) {{ __imnidUniqPush(c.show, t); }}); }}")
            elif action == "enable":
                lines.append(f"    if ({expr}) {{ [{targets_js}].forEach(function (t) {{ __imnidUniqPush(c.enable, t); }}); }} else {{ [{targets_js}].forEach(function (t) {{ __imnidUniqPush(c.disable, t); }}); }}")
            elif action == "disable":
                lines.append(f"    if ({expr}) {{ [{targets_js}].forEach(function (t) {{ __imnidUniqPush(c.disable, t); }}); }} else {{ [{targets_js}].forEach(function (t) {{ __imnidUniqPush(c.enable, t); }}); }}")
            elif action == "error":
                msg = r.get("errorMessage") or f"Validation failed for {', '.join(r['targetConceptNames'])}"
                lines.append(f"    if ({expr}) {{ c.error = {_js_str(msg)}; }}")
        lines.append("    return c;")
        lines.append("  });")

    lines.append("})();")
    lines.append(DESIGNER_RULES_END)
    return "\n".join(lines)


def merge_designer_rules_into_fc(
    existing_fc_text: Optional[str],
    rules: Sequence[Dict[str, Any]],
) -> str:
    base = strip_designer_rules_block(existing_fc_text or "")
    block = compile_bahmni_designer_fc_block(rules)
    if not block:
        return base or "Bahmni.ConceptSet.FormConditions.rules = Bahmni.ConceptSet.FormConditions.rules || {};\n"
    if not base.strip():
        return "Bahmni.ConceptSet.FormConditions.rules = Bahmni.ConceptSet.FormConditions.rules || {};\n\n" + block + "\n"
    return base.rstrip() + "\n\n" + block + "\n"


def _gather_bahmni_rules_from_model(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    for r in model.get("bahmniRules") or []:
        if isinstance(r, dict):
            collected.append(r)
    for f in _iter_designer_fields(model):
        frules = (f.get("rules") or {}).get("bahmniRules") if isinstance(f.get("rules"), dict) else None
        if isinstance(frules, list):
            for r in frules:
                if isinstance(r, dict):
                    collected.append(r)
    return collected


def compile_designer_to_bahmni_form2(model: Dict[str, Any]) -> Dict[str, Any]:
    """Compile unified model to a Bahmni Form Builder (Form 2) JSON export definition."""
    controls: List[Dict[str, Any]] = []
    ctrl_id = 1

    def _build_ctrl(f: Dict[str, Any], top: int) -> Dict[str, Any]:
        nonlocal ctrl_id
        my_id = str(ctrl_id)
        ctrl_id += 1
        beh = f.get("behaviors") if isinstance(f.get("behaviors"), dict) else {}
        children = f.get("children") or []
        dt = str(f.get("datatype") or ("N/A" if children else "Text"))
        props: Dict[str, Any] = {
            "mandatory": bool(beh.get("required")),
            "notes": not bool(beh.get("disableAddNotes")),
            "addMore": bool(beh.get("allowAddMore") or beh.get("addMore")),
            "hideLabel": False,
            "controlEvent": bool((f.get("rules") or {}).get("bahmniRules") or (f.get("rules") or {}).get("hideWhenExpression")),
            "multiSelect": bool(beh.get("multiSelect")),
            "dropDown": bool(beh.get("dropdown")),
            "conciseText": bool(beh.get("conciseText")),
            "stepper": bool(beh.get("stepper")),
            "allowDecimal": "numeric" in dt.lower(),
            "disable": bool(beh.get("readonly")),
        }
        concept_obj = {
            "name": str(f.get("conceptName") or f.get("label") or ""),
            "uuid": str(f.get("conceptUuid") or ""),
            "datatype": dt,
            "conceptClass": "Question",
            "answers": [
                {"name": {"display": str(a.get("label") or "")}, "uuid": str(a.get("uuid") or "")}
                for a in (f.get("answers") or [])
                if isinstance(a, dict)
            ],
            "properties": {"allowDecimal": "numeric" in dt.lower()},
        }
        ctrl: Dict[str, Any] = {
            "type": "section" if children else "obsControl",
            "label": {
                "translationKey": f"{f.get('id')}_{my_id}",
                "id": my_id,
                "units": str(beh.get("units") or ""),
                "type": "label",
                "value": str(f.get("label") or f.get("conceptName") or ""),
            },
            "properties": props,
            "id": my_id,
            "concept": concept_obj,
            "units": str(beh.get("units") or "") or None,
            "hiNormal": None,
            "lowNormal": None,
            "hiAbsolute": beh.get("max") if beh.get("max") not in (None, "") else None,
            "lowAbsolute": beh.get("min") if beh.get("min") not in (None, "") else None,
            "location": {"column": 0, "row": top},
            "options": [],
            "translationKey": f"{f.get('id')}_{my_id}",
        }
        if children:
            ctrl["controls"] = [_build_ctrl(ch, i) for i, ch in enumerate(children)]
        return ctrl

    row_idx = 0
    for page in model.get("pages") or []:
        for sec in page.get("sections") or []:
            sec_id = str(ctrl_id)
            ctrl_id += 1
            sub_ctrls = [_build_ctrl(f, i) for i, f in enumerate(sec.get("fields") or []) if isinstance(f, dict)]
            controls.append({
                "type": "section",
                "label": {
                    "translationKey": f"sec_{sec_id}",
                    "id": sec_id,
                    "type": "label",
                    "value": str(sec.get("label") or "Section"),
                },
                "properties": {
                    "addMore": bool((sec.get("behaviors") or {}).get("allowAddMore") or (sec.get("behaviors") or {}).get("addMore")),
                },
                "id": sec_id,
                "location": {"column": 0, "row": row_idx},
                "controls": sub_ctrls,
            })
            row_idx += 1

    # Emit Form 2 events.onValueChanged hint comments if rules exist
    rules = _gather_bahmni_rules_from_model(model)
    events: Dict[str, Any] = {}
    if rules:
        events["onValueChanged"] = compile_bahmni_designer_fc_block(rules)

    return {
        "name": str(model.get("formName") or "Clinical Form").strip(),
        "id": 0,
        "uuid": str(model.get("formUuid") or ""),
        "defaultLocale": "en",
        "controls": controls,
        "events": events,
        "translationsUrl": f"/openmrs/ws/rest/v1/bahmniie/form/translations",
        "referenceVersion": str(model.get("version") or "1"),
    }


# ---------------------------------------------------------------------------
# Live EMR Read Operations (Strictly Read-Only!)
# ---------------------------------------------------------------------------
def list_designer_forms(
    *,
    platform: str,
    base_url: str,
    username: str,
    password: str,
    insecure: bool = True,
) -> Dict[str, Any]:
    plat = "bahmni" if str(platform).lower() in ("bahmni", "legacy", "legacy21", "2.1") else "o3"
    if plat == "o3":
        client = _make_o3_client(base_url, username, password, insecure=insecure)
        forms = _fetch_all_active_forms(client)
        et_resp = client.session.get(client._url("/ws/rest/v1/encountertype"), params={"v": "custom:(uuid,display,name)", "limit": 100}, timeout=30)
        et_resp.raise_for_status()
        encounter_types = [
            {"uuid": str(e["uuid"]), "name": str(e.get("display") or e.get("name") or "")}
            for e in (et_resp.json().get("results") or [])
            if isinstance(e, dict) and e.get("uuid")
        ]
        items = []
        for f in sorted(forms, key=lambda x: str(x.get("name") or "").lower()):
            res_list = f.get("resources") or []
            has_schema = any(
                str(r.get("name") or "") in (RESOURCE_NAME, "jsonSchema", "JSON Schema") or str(r.get("dataType") or "") == "AmpathJsonSchema"
                for r in res_list
                if isinstance(r, dict)
            )
            et = f.get("encounterType") if isinstance(f.get("encounterType"), dict) else {}
            items.append({
                "uuid": str(f["uuid"]),
                "name": str(f.get("name") or ""),
                "version": str(f.get("version") or ""),
                "published": bool(f.get("published")),
                "encounterTypeUuid": str(et.get("uuid") or ""),
                "encounterTypeName": str(et.get("display") or et.get("name") or ""),
                "hasSchema": has_schema,
                "formType": "o3_schema",
            })
        return {"platform": "o3", "forms": items, "encounterTypes": encounter_types}

    # Bahmni Legacy 2.1
    api = BahmniApiClient(base_url, username, password, insecure=insecure)
    try:
        api.resolve_https_redirect()
        items: List[Dict[str, Any]] = []
        seen_uuids: Set[str] = set()
        seen_name_type: Set[Tuple[str, str]] = set()
        # 1. All Observation Templates
        status_c, data_c = _bahmni_get_json(
            api,
            "/concept",
            {
                "q": "All Observation Templates",
                "v": "custom:(uuid,display,name:(name),names:(name,conceptNameType),set,setMembers:(uuid,display,name:(name),names:(name,conceptNameType)))",
            },
        )
        if status_c in (401, 403):
            raise RuntimeError(f"Bahmni authentication failed (HTTP {status_c}). Check username/password.")
        if status_c == 200 and isinstance(data_c, dict):
            for c in (data_c.get("results") or []):
                if _concept_display_name(c).strip().lower() == "all observation templates":
                    for m in (c.get("setMembers") or []):
                        if isinstance(m, dict) and m.get("uuid") and str(m["uuid"]) not in seen_uuids:
                            m_name = _concept_display_name(m)
                            key_nt = (m_name.strip().lower(), "obs_template")
                            if key_nt in seen_name_type:
                                continue
                            seen_uuids.add(str(m["uuid"]))
                            seen_name_type.add(key_nt)
                            items.append({
                                "uuid": str(m["uuid"]),
                                "name": m_name,
                                "version": "",
                                "published": True,
                                "hasSchema": True,
                                "formType": "obs_template",
                            })
        # 2. Form Builder /form (read-only paginated list)
        start_idx = 0
        while True:
            status_f, data_f = _bahmni_get_json(
                api,
                "/form",
                {
                    "v": "custom:(uuid,name,version,published,retired)",
                    "limit": 100,
                    "startIndex": start_idx,
                },
            )
            if status_f in (401, 403):
                raise RuntimeError(f"Bahmni authentication failed (HTTP {status_f}). Check username/password.")
            if status_f != 200 or not isinstance(data_f, dict):
                break
            batch = data_f.get("results") or []
            for f in batch:
                if isinstance(f, dict) and f.get("uuid") and not f.get("retired") and str(f["uuid"]) not in seen_uuids:
                    f_name = str(f.get("name") or "")
                    key_nt = (f_name.strip().lower(), "form_builder")
                    if key_nt in seen_name_type:
                        continue
                    seen_uuids.add(str(f["uuid"]))
                    seen_name_type.add(key_nt)
                    items.append({
                        "uuid": str(f["uuid"]),
                        "name": f_name,
                        "version": str(f.get("version") or ""),
                        "published": bool(f.get("published")),
                        "hasSchema": True,
                        "formType": "form_builder",
                    })
            if len(batch) < 100:
                break
            start_idx += len(batch)
        items.sort(key=lambda x: (x["formType"], x["name"].lower()))
        return {"platform": "bahmni", "forms": items, "encounterTypes": []}
    finally:
        api.close()


def search_designer_concepts(
    *,
    platform: str,
    base_url: str,
    username: str,
    password: str,
    query: str,
    limit: int = 25,
    insecure: bool = True,
) -> List[Dict[str, Any]]:
    q = str(query or "").strip()
    if not q:
        return []
    rep = (
        "custom:(uuid,display,name:(name),names:(name,conceptNameType,locale),set,"
        "datatype:(name,display),conceptClass:(name,display),"
        "answers:(uuid,display,name:(name),names:(name,conceptNameType,locale)),"
        "setMembers:(uuid,display,name:(name),names:(name,conceptNameType,locale),datatype:(name,display)))"
    )
    plat = "bahmni" if str(platform).lower() in ("bahmni", "legacy", "legacy21", "2.1") else "o3"
    if plat == "o3":
        client = _make_o3_client(base_url, username, password, insecure=insecure)
        r = client.session.get(
            client._url("/ws/rest/v1/concept"),
            params={"q": q, "v": rep, "limit": min(50, max(1, limit))},
            timeout=30,
        )
        r.raise_for_status()
        results = r.json().get("results") or []
    else:
        api = BahmniApiClient(base_url, username, password, insecure=insecure)
        try:
            api.resolve_https_redirect()
            status, data = _bahmni_get_json(
                api,
                "/concept",
                {"q": q, "v": rep, "limit": min(50, max(1, limit))},
            )
            if status >= 400:
                raise RuntimeError(f"Bahmni concept search failed (HTTP {status}).")
            results = (data.get("results") or []) if isinstance(data, dict) else []
        finally:
            api.close()
    return [_format_concept_summary(c) for c in results if isinstance(c, dict) and c.get("uuid")]


def _bahmni_get_json(
    api: BahmniApiClient,
    resource_path: str,
    params: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Any]:
    """Call BahmniApiClient.get() with URL-encoded query params (self.base already ends with /ws/rest/v1)."""
    path = resource_path if resource_path.startswith("/") else f"/{resource_path}"
    if params:
        path = f"{path}?{urllib.parse.urlencode(params)}"
    resp = api.get(path)
    return int(resp.status), resp.data


def _fetch_bahmni_concept_tree(
    api: BahmniApiClient,
    concept_uuid: str,
    *,
    csui: Dict[str, Any],
    used_ids: Set[str],
    depth: int = 0,
    max_depth: int = 5,
    seen: Optional[Set[str]] = None,
    error_out: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    visited = seen if seen is not None else set()
    if depth > max_depth or concept_uuid in visited:
        return None
    visited.add(concept_uuid)
    reps = (
        (
            "custom:(uuid,display,name:(name),names:(name,conceptNameType,locale),set,"
            "datatype:(name,display),conceptClass:(name,display),"
            "answers:(uuid,display,name:(name),names:(name,conceptNameType,locale)),"
            "setMembers:(uuid,display,name:(name),names:(name,conceptNameType,locale),set,datatype:(name,display)))"
        ),
        "full",
        "default",
    )
    status = 0
    c: Any = None
    last_err = ""
    for rep in reps:
        status, c = _bahmni_get_json(api, f"/concept/{concept_uuid}", {"v": rep})
        if status == 200 and isinstance(c, dict):
            break
        last_err = f"HTTP {status}"
        if status in (401, 403, 404):
            break
    if status != 200 or not isinstance(c, dict):
        if error_out is not None:
            error_out.append(last_err or f"HTTP {status}")
        return None
    summary = _format_concept_summary(c)
    cname = summary["name"]
    ui = csui.get(cname) if isinstance(csui.get(cname), dict) else {}
    children: List[Dict[str, Any]] = []
    if summary["isSet"] and depth < max_depth:
        for m in summary["setMembers"]:
            ch = _fetch_bahmni_concept_tree(
                api, m["uuid"], csui=csui, used_ids=used_ids, depth=depth + 1, max_depth=max_depth, seen=visited
            )
            if ch:
                children.append(ch)
    fid = _slug_id(cname or concept_uuid[:8], used_ids)
    beh: Dict[str, Any] = {
        "rendering": "group" if children else summary["defaultRendering"],
        "required": bool(ui.get("required")),
        "readonly": False,
        "multiSelect": bool(ui.get("multiSelect")),
        "dropdown": bool(ui.get("dropdown")),
        "buttonSelect": bool(ui.get("buttonSelect")),
        "allowAddMore": bool(ui.get("allowAddMore")),
        "disableAddNotes": bool(ui.get("disableAddNotes")),
        "conciseText": bool(ui.get("conciseText")),
        "stepper": bool(ui.get("stepper")),
        "autocomplete": bool(ui.get("autocomplete")),
        "addMore": bool(ui.get("addMore")),
        "grid": bool(ui.get("grid")),
        "location": bool(ui.get("location")),
        "units": ui.get("units") or "",
        "displayOrder": ui.get("displayOrder") if ui.get("displayOrder") is not None else "",
        "default": ui.get("defaultValue") if ui.get("defaultValue") is not None else "",
    }
    if beh["multiSelect"]:
        beh["rendering"] = "multiCheckbox"
    elif beh["dropdown"]:
        beh["rendering"] = "select"
    elif beh["buttonSelect"]:
        beh["rendering"] = "radio"
    return {
        "id": fid,
        "label": cname,
        "conceptUuid": summary["uuid"],
        "conceptName": cname,
        "type": "obsGroup" if children else "obs",
        "datatype": summary["datatype"],
        "answers": summary["answers"],
        "behaviors": beh,
        "rules": {
            "hideWhenExpression": "",
            "disableWhenExpression": "",
            "calculateExpression": "",
            "requiredExpression": "",
            "validators": [],
            "bahmniRules": [],
            "raw": {},
        },
        "children": children,
    }


def _bahmni_form2_control_to_field(ctrl: Dict[str, Any], csui: Dict[str, Any], used_ids: Set[str]) -> Optional[Dict[str, Any]]:
    if not isinstance(ctrl, dict):
        return None
    ctype = str(ctrl.get("type") or "").strip().lower()
    if ctype == "label":
        return None
    props = ctrl.get("properties") if isinstance(ctrl.get("properties"), dict) else {}
    concept_obj = ctrl.get("concept") if isinstance(ctrl.get("concept"), dict) else {}
    label_obj = ctrl.get("label") if isinstance(ctrl.get("label"), dict) else {}
    cname = str(concept_obj.get("name") or label_obj.get("value") or ctrl.get("name") or "").strip()
    label = str(label_obj.get("value") or cname or f"Field {ctrl.get('id') or ''}").strip()
    if not label:
        return None
    ui = csui.get(cname) if cname and isinstance(csui.get(cname), dict) else {}
    dt = str(concept_obj.get("datatype") or ("N/A" if ctype in ("section", "obsgroupcontrol") else "Text")).strip()
    answers: List[Dict[str, str]] = []
    for a in concept_obj.get("answers") or []:
        if not isinstance(a, dict):
            continue
        aname = a.get("name")
        if isinstance(aname, dict):
            albl = str(aname.get("display") or aname.get("name") or "").strip()
        else:
            albl = str(aname or a.get("display") or "").strip()
        auuid = str(a.get("uuid") or "").strip()
        if albl or auuid:
            answers.append({"uuid": auuid, "label": albl or auuid})

    children: List[Dict[str, Any]] = []
    for sub in ctrl.get("controls") or []:
        ch = _bahmni_form2_control_to_field(sub, csui, used_ids)
        if ch:
            children.append(ch)

    is_multi = bool(props.get("multiSelect") or ui.get("multiSelect"))
    is_drop = bool(props.get("dropDown") or props.get("dropdown") or ui.get("dropdown"))
    is_btn = bool(props.get("buttonSelect") or ui.get("buttonSelect"))
    rendering = "group" if children else _datatype_to_default_rendering(dt)
    if is_multi:
        rendering = "multiCheckbox"
    elif is_drop:
        rendering = "select"
    elif is_btn:
        rendering = "radio"

    fid = _slug_id(label or cname or str(ctrl.get("id") or "field"), used_ids)
    return {
        "id": fid,
        "label": label,
        "conceptUuid": str(concept_obj.get("uuid") or ""),
        "conceptName": cname or label,
        "type": "obsGroup" if children else "obs",
        "datatype": dt,
        "answers": answers,
        "behaviors": {
            "rendering": rendering,
            "required": bool(props.get("mandatory") or ui.get("required")),
            "readonly": bool(props.get("disable")),
            "multiSelect": is_multi,
            "dropdown": is_drop,
            "buttonSelect": is_btn,
            "allowAddMore": bool(props.get("addMore") or ui.get("allowAddMore")),
            "disableAddNotes": (props.get("notes") is False) or bool(ui.get("disableAddNotes")),
            "conciseText": bool(props.get("conciseText") or ui.get("conciseText")),
            "stepper": bool(props.get("stepper") or ui.get("stepper")),
            "autocomplete": bool(ui.get("autocomplete")),
            "addMore": bool(props.get("addMore") or ui.get("addMore")),
            "grid": bool(ui.get("grid")),
            "location": bool(ui.get("location")),
            "units": str(ctrl.get("units") or label_obj.get("units") or ui.get("units") or ""),
            "min": ctrl.get("lowAbsolute") if ctrl.get("lowAbsolute") is not None else "",
            "max": ctrl.get("hiAbsolute") if ctrl.get("hiAbsolute") is not None else "",
            "displayOrder": ui.get("displayOrder") if ui.get("displayOrder") is not None else "",
            "default": ui.get("defaultValue") if ui.get("defaultValue") is not None else "",
        },
        "rules": {
            "hideWhenExpression": "",
            "disableWhenExpression": "",
            "calculateExpression": "",
            "requiredExpression": "",
            "validators": [],
            "bahmniRules": [],
            "raw": {},
        },
        "children": children,
    }


def _extract_form2_from_obj(obj: Any) -> Optional[Dict[str, Any]]:
    """Extract inner Bahmni Form 2 JSON dict (containing 'controls') from a dict or JSON string."""
    if isinstance(obj, str):
        s = obj.strip()
        if s.startswith("{"):
            try:
                obj = json.loads(s)
            except Exception:
                return None
        else:
            return None
    if not isinstance(obj, dict):
        return None
    if isinstance(obj.get("controls"), list):
        return obj
    fj = obj.get("formJson")
    if isinstance(fj, str) and fj.strip().startswith("{"):
        try:
            fj = json.loads(fj)
        except Exception:
            fj = None
    if isinstance(fj, dict) and isinstance(fj.get("controls"), list):
        return fj
    for res in obj.get("resources") or []:
        if not isinstance(res, dict):
            continue
        for k in ("value", "valueReference"):
            parsed = _extract_form2_from_obj(res.get(k))
            if parsed is not None:
                return parsed
    return None


def _try_load_bahmni_form_builder_json(
    api: BahmniApiClient,
    form_uuid: str,
    *,
    ssh_info: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], str]:
    """Try loading a Bahmni Form Builder (Form 2) definition across all Bahmni 0.93 / OpenMRS 2.1 endpoints."""
    diag: List[str] = []
    seen_val_refs: List[str] = []
    f_status, f_obj = _bahmni_get_json(api, f"/form/{form_uuid}", {"v": "full"})
    diag.append(f"form={f_status}")
    form_meta = f_obj if f_status == 200 and isinstance(f_obj, dict) else None
    form_name = str((form_meta or {}).get("name") or "").strip()

    def _scan_resources(resources: Sequence[Any], src_prefix: str) -> Optional[Tuple[Dict[str, Any], str]]:
        for res in resources or []:
            if not isinstance(res, dict):
                continue
            rname = str(res.get("name") or "")
            # 1. Check inline `value` AND `valueReference` (Bahmni 0.93 stores JSON in `value` or `valueReference`)
            for k in ("value", "valueReference"):
                inner = _extract_form2_from_obj(res.get(k))
                if inner is not None:
                    return inner, f"{src_prefix}:{rname}.{k}"
            val_ref = str(res.get("valueReference") or "").strip()
            if val_ref and val_ref not in seen_val_refs:
                seen_val_refs.append(val_ref)
            # 2. Check /form/<uuid>/resource/<ruuid>/value (streams FileSystemStorageDatatype / complex resource bytes!)
            ruuid = str(res.get("uuid") or "").strip()
            if ruuid:
                try:
                    raw_url = f"{api.base}/form/{form_uuid}/resource/{ruuid}/value"
                    req_kw: Dict[str, Any] = {"timeout": (5, 20)}
                    if api.insecure:
                        req_kw["verify"] = False
                    vr_resp = api.s.get(raw_url, **req_kw)
                    diag.append(f"res_val={vr_resp.status_code}")
                    if vr_resp.status_code == 200 and vr_resp.text:
                        inner = _extract_form2_from_obj(vr_resp.text)
                        if inner is not None:
                            return inner, f"resource_value:{ruuid}"
                except Exception:
                    pass
            # 3. Check /clobdata/<uuid> if valueReference looks like a UUID
            if val_ref and not val_ref.startswith("{") and len(val_ref) <= 80 and "/" not in val_ref and not val_ref.lower().endswith(".json"):
                cs, cd = _bahmni_get_json(api, f"/clobdata/{val_ref}")
                if cs == 200:
                    inner = _extract_form2_from_obj(cd)
                    if inner is not None:
                        return inner, f"clob:{val_ref}"
            # 4. Fetch individual /form/<uuid>/resource/<ruuid>
            if ruuid and src_prefix == "form_meta":
                rs, rd = _bahmni_get_json(api, f"/form/{form_uuid}/resource/{ruuid}", {"v": "full"})
                if rs == 200:
                    inner = _extract_form2_from_obj(rd)
                    if inner is not None:
                        return inner, f"resource:{ruuid}"
        return None

    if form_meta:
        found = _scan_resources(form_meta.get("resources") or [], "form_meta")
        if found:
            return form_meta, found[0], found[1]
        r_notes = [
            f"{r.get('name')}:vr={str(r.get('valueReference') or '')[:48]}"
            for r in (form_meta.get("resources") or [])
            if isinstance(r, dict)
        ]
        if r_notes:
            diag.append("res=" + ",".join(r_notes[:3]))
        else:
            diag.append("res=0")

    # Fetch /form/<uuid>/resource?v=full explicitly (OpenMRS 2.1 sometimes populates `value` here only)
    rs_all, rd_all = _bahmni_get_json(api, f"/form/{form_uuid}/resource", {"v": "full"})
    diag.append(f"form_res={rs_all}")
    if rs_all == 200 and isinstance(rd_all, dict):
        found = _scan_resources(rd_all.get("results") or [], "form_res")
        if found:
            return form_meta, found[0], found[1]

    # Bahmni Implementer Interface REST endpoints
    ie_paths = [
        f"/bahmniie/form/allForms?v=full",
        f"/bahmniie/form/latestPublishedForms",
        f"/bahmniie/form/{form_uuid}",
    ]
    for path in ie_paths:
        bs, bd = _bahmni_get_json(api, path)
        diag.append(f"{path.split('?')[0]}={bs}")
        if bs != 200 or bd is None:
            continue
        direct = _extract_form2_from_obj(bd)
        if direct is not None:
            return form_meta or (bd if isinstance(bd, dict) else None), direct, path
        candidates = bd.get("results") if isinstance(bd, dict) else (bd if isinstance(bd, list) else [])
        for item in candidates or []:
            if not isinstance(item, dict):
                continue
            item_uuid = str(item.get("uuid") or item.get("formUuid") or "")
            item_name = str(item.get("name") or item.get("formName") or "").strip()
            if item_uuid == form_uuid or (form_name and item_name.lower() == form_name.lower()):
                inner = _extract_form2_from_obj(item)
                if inner is not None:
                    return form_meta or item, inner, path

    # SSH fallback: read FileSystemStorageDatatype JSON directly from /home/bahmni/clinical_forms/
    if ssh_info and ssh_info.get("available") and seen_val_refs:
        try:
            from backend.modules.concepts.bahmni_ssh_deployer import _SSHClient
            with _SSHClient(
                host=ssh_info["host"],
                username=ssh_info["user"],
                password=ssh_info["password"],
                port=ssh_info["port"],
            ) as cli:
                for vr in seen_val_refs:
                    if vr.startswith("{") or ".." in vr:
                        continue
                    candidates_fs = (
                        [vr] if vr.startswith("/") else [
                            f"/home/bahmni/clinical_forms/{vr}",
                            f"/home/bahmni/clinical_forms/{vr}.json" if not vr.lower().endswith(".json") else f"/home/bahmni/clinical_forms/{vr}",
                        ]
                    )
                    for fp in candidates_fs:
                        txt = cli.read_file(fp)
                        if txt:
                            inner = _extract_form2_from_obj(txt)
                            if inner is not None:
                                return form_meta, inner, f"ssh:{fp}"
        except Exception as ssh_exc:
            diag.append(f"ssh_fs_err={type(ssh_exc).__name__}")

    return form_meta, None, ", ".join(diag)


def _resolve_ssh_params(
    *,
    base_url: str,
    ssh_cfg: Optional[Dict[str, Any]],
    saved_ssh: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    sc = ssh_cfg or {}
    saved = saved_ssh or {}
    deploy_mode = normalize_deployment_type(
        sc.get("deployment_type"),
        ssh_url=sc.get("ssh_host") or saved.get("base_url") or "",
        remote_dir=sc.get("ssh_remote_dir"),
    )
    is_docker = deploy_mode in ("docker", "windows_docker")
    def_dir = DEFAULT_DOCKER_DIR if is_docker else DEFAULT_CLINICAL_DIR
    def_user = "Administrator" if deploy_mode == "windows_docker" else "root"
    host, port, rdir = parse_ssh_target(
        sc.get("ssh_host") or saved.get("base_url") or "",
        fallback_url=base_url or None,
        default_dir=def_dir,
    )
    remote_dir = sanitize_remote_dir_for_mode(
        (sc.get("ssh_remote_dir") or "").strip() or rdir or def_dir,
        deploy_mode,
        default_dir=def_dir,
    )
    user = (sc.get("ssh_user") or "").strip() or saved.get("username") or def_user
    pw = sc.get("ssh_password") or saved.get("secret") or ""
    local_win = is_local_windows_docker(host, deploy_mode, ssh_url=sc.get("ssh_host") or saved.get("base_url") or "", remote_dir=remote_dir)
    return {
        "host": host,
        "port": int(sc.get("ssh_port") or port or 22),
        "user": user,
        "password": pw,
        "remote_dir": remote_dir,
        "deployment_type": deploy_mode,
        "docker_container": sc.get("docker_container"),
        "available": bool(host and (pw or local_win)),
    }


def _apply_bahmni_form_locks_to_texts(
    model: Dict[str, Any],
    fc_text: str,
    cc_text: Optional[str],
) -> Tuple[str, Optional[str], bool, bool, List[str]]:
    """Apply or undo form-level Read-Only & Time-Based Edit Lock rules for Bahmni.

    Returns ``(new_fc_text, new_cc_text, fc_changed, cc_changed, change_notes)``.
    Leaves all unrelated locked forms, hospital rules, and CM-16 blocks untouched.
    """
    form_lock = _normalize_form_lock(model.get("formLock"))
    form_name = str(model.get("formName") or "").strip()
    form_uuid = str(model.get("formUuid") or "").strip()
    form_src = str(model.get("formType") or "obs_templates").strip().lower()
    if form_src not in ("form_builder", "obs_templates"):
        form_src = "form_builder" if "builder" in form_src else "obs_templates"

    new_fc = fc_text
    new_cc = cc_text
    fc_changed = False
    cc_changed = False
    notes: List[str] = []

    if not form_name:
        return new_fc, new_cc, fc_changed, cc_changed, notes

    live_locks = inspect_bahmni_form_locks(form_name, form_uuid, fc_text, cc_text)
    target_ro_entry = [{"name": form_name, "uuid": form_uuid, "source": form_src, "replacement": ""}]

    # 1. Whole-form Read-Only (reuses CM-13 Option A IMNID_READONLY_FORMS block)
    if form_lock["readonly"]:
        # Avoid adding a duplicate entry if a matching normalized form name is already locked
        if not live_locks["readonly"]:
            fc_before = new_fc
            new_fc, _ = merge_readonly_forms_into_fc(new_fc, target_ro_entry)
            if new_fc != fc_before:
                fc_changed = True
            cc_before = new_cc or ""
            updated_cc, _ = merge_readonly_forms_into_custom_control_js(cc_before, target_ro_entry)
            if updated_cc != cc_before:
                new_cc = updated_cc
                cc_changed = True
            notes.append(f"Enable whole-form Read-Only lock for '{form_name}' (formConditions.js + customControl.js).")
        else:
            # Ensure both files carry the lock when one of them is missing it
            found_in = set(live_locks.get("readonlyFoundIn") or [])
            if "formConditions.js" not in found_in:
                fc_before = new_fc
                new_fc, _ = merge_readonly_forms_into_fc(new_fc, target_ro_entry)
                if new_fc != fc_before:
                    fc_changed = True
            if "customControl.js" not in found_in:
                cc_before = new_cc or ""
                updated_cc, _ = merge_readonly_forms_into_custom_control_js(cc_before, target_ro_entry)
                if updated_cc != cc_before:
                    new_cc = updated_cc
                    cc_changed = True
            if fc_changed or cc_changed:
                notes.append(f"Sync whole-form Read-Only lock for '{form_name}'.")
    elif form_lock["readonlyInitial"] or live_locks["readonly"]:
        ex_fc = extract_readonly_forms_entries(new_fc)
        rem_fc, rm_fc = remove_readonly_forms_entries(ex_fc, target_ro_entry, match_by_name=True)
        if rm_fc:
            new_fc = replace_readonly_forms_in_fc(new_fc, rem_fc)
            fc_changed = True
        if new_cc is not None:
            ex_cc = extract_readonly_forms_entries(new_cc)
            rem_cc, rm_cc = remove_readonly_forms_entries(ex_cc, target_ro_entry, match_by_name=True)
            if rm_cc:
                new_cc = replace_readonly_forms_in_custom_control_js(new_cc, rem_cc)
                cc_changed = True
        if fc_changed or cc_changed:
            notes.append(f"Undo/remove Read-Only lock for '{form_name}' (restore data entry & editing).")

    # 2. Time-Based Edit Lock (IMNID_TIME_LOCK_FORMS or existing hospital LOCK_AFTER_HOURS)
    match_hosp_key = form_lock["lockAfterHoursKey"] or live_locks["lockAfterHoursKey"] or form_name
    in_hospital = (
        form_lock["lockAfterHoursSource"] == "hospital"
        or live_locks["lockAfterHoursSource"] == "hospital"
    )
    in_imnid_tl = (
        form_lock["lockAfterHoursSource"] == "imnid"
        or live_locks["lockAfterHoursSource"] == "imnid"
    )

    if form_lock["lockAfterHoursEnabled"]:
        hrs = float(form_lock["lockAfterHours"])
        hrs_lbl = str(int(hrs) if hrs.is_integer() else hrs)
        if in_hospital and new_cc is not None and any(
            x["name"].strip().lower() == match_hosp_key.strip().lower()
            for x in parse_hospital_lock_after_hours(new_cc)
        ):
            updated_cc, hosp_chg = update_hospital_lock_after_hours_in_custom_control_js(
                new_cc, form_name, hrs, match_key=match_hosp_key
            )
            if hosp_chg:
                new_cc = updated_cc
                cc_changed = True
                notes.append(f"Update hospital LOCK_AFTER_HOURS for '{match_hosp_key}' to {hrs_lbl} hour(s).")
        else:
            cc_before = new_cc or ""
            updated_cc, _ = merge_time_lock_forms_into_custom_control_js(
                cc_before,
                [{"name": form_name, "uuid": form_uuid, "source": form_src, "hours": hrs}],
            )
            if updated_cc != cc_before:
                new_cc = updated_cc
                cc_changed = True
                if live_locks["lockAfterHoursSource"] == "imnid":
                    notes.append(f"Update time-based edit lock for '{form_name}' to {hrs_lbl} hour(s).")
                else:
                    notes.append(f"Lock editing on '{form_name}' after {hrs_lbl} hour(s) (customControl.js).")
    elif form_lock["lockAfterHoursInitial"] or in_hospital or in_imnid_tl:
        if new_cc is not None:
            ex_tl = extract_time_lock_forms_entries(new_cc)
            rem_tl, rm_tl = remove_time_lock_forms_entries(
                ex_tl, [{"name": form_name, "uuid": form_uuid}], match_by_name=True
            )
            if rm_tl:
                new_cc = replace_time_lock_forms_in_custom_control_js(new_cc, rem_tl)
                cc_changed = True
                notes.append(f"Undo/remove IMNID time-based edit lock for '{form_name}'.")
            updated_cc, hosp_chg = update_hospital_lock_after_hours_in_custom_control_js(
                new_cc, form_name, None, match_key=match_hosp_key
            )
            if hosp_chg:
                new_cc = updated_cc
                cc_changed = True
                notes.append(f"Undo/remove '{match_hosp_key}' from hospital LOCK_AFTER_HOURS.")

    return new_fc, new_cc, fc_changed, cc_changed, notes


def _fetch_bahmni_custom_control_optional(ssh_info: Dict[str, Any]) -> Tuple[Optional[str], List[str], Optional[Exception]]:
    if not ssh_info.get("available"):
        return None, [], None
    try:
        fetched, warns = fetch_custom_display_control_via_ssh(
            host=ssh_info["host"],
            username=ssh_info["user"],
            password=ssh_info["password"],
            relpaths=("js/customControl.js",),
            port=ssh_info["port"],
            remote_clinical_dir=ssh_info["remote_dir"],
            deployment_type=ssh_info["deployment_type"],
            docker_container=ssh_info["docker_container"],
        )
        return fetched.get("js/customControl.js"), warns, None
    except Exception as exc:
        return None, [f"Could not fetch customControl.js via SSH ({exc})."], exc


def load_designer_form(
    *,
    platform: str,
    base_url: str,
    username: str,
    password: str,
    form_uuid: str,
    form_type: str = "o3_schema",
    insecure: bool = True,
    ssh_cfg: Optional[Dict[str, Any]] = None,
    saved_ssh: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    plat = "bahmni" if str(platform).lower() in ("bahmni", "legacy", "legacy21", "2.1") else "o3"
    if plat == "o3":
        client = _make_o3_client(base_url, username, password, insecure=insecure)
        r = client.session.get(client._url(f"/ws/rest/v1/form/{form_uuid}"), params={"v": "full"}, timeout=30)
        r.raise_for_status()
        form_obj = r.json()
        schema, src = _fetch_live_form_schema(client, form_obj)
        if schema is None:
            raise ValueError(f"Form '{form_obj.get('name') or form_uuid}' does not have a readable JSON schema ({src}).")
        model = o3_schema_to_designer_model(schema, form_meta=form_obj)
        return {"model": model, "source": src, "warnings": []}

    # Bahmni Observation Template / Form Builder
    warnings: List[str] = []
    app_text: Optional[str] = None
    fc_text: Optional[str] = None
    cc_text: Optional[str] = None
    ssh_info = _resolve_ssh_params(base_url=base_url, ssh_cfg=ssh_cfg, saved_ssh=saved_ssh)
    if ssh_info["available"]:
        try:
            app_text, fc_text, warns = fetch_configs_via_ssh(
                host=ssh_info["host"],
                username=ssh_info["user"],
                password=ssh_info["password"],
                port=ssh_info["port"],
                remote_clinical_dir=ssh_info["remote_dir"],
                deployment_type=ssh_info["deployment_type"],
                docker_container=ssh_info["docker_container"],
            )
            warnings.extend(warns)
        except Exception as exc:
            warnings.append(f"Could not fetch live app.json / formConditions.js via SSH ({exc}). Loaded concept tree without live rules.")
        cc_text, cc_warns, _ = _fetch_bahmni_custom_control_optional(ssh_info)
        warnings.extend(cc_warns)

    csui: Dict[str, Any] = {}
    if app_text:
        try:
            csui = ((json.loads(app_text).get("config") or {}).get("conceptSetUI")) or {}
        except Exception as exc:
            warnings.append(f"Existing app.json could not be parsed ({exc}).")
    designer_rules = extract_designer_rules_from_fc(fc_text)

    api = BahmniApiClient(base_url, username, password, insecure=insecure)
    try:
        api.resolve_https_redirect()
        used_ids: Set[str] = set()
        if str(form_type or "").strip().lower() == "form_builder":
            form_meta, form2_json, f_src = _try_load_bahmni_form_builder_json(api, form_uuid, ssh_info=ssh_info)
            if form2_json is not None:
                fname = str((form_meta or {}).get("name") or form2_json.get("name") or "Form Builder Form").strip()
                sections: List[Dict[str, Any]] = []
                loose_fields: List[Dict[str, Any]] = []
                for idx_c, ctrl in enumerate(form2_json.get("controls") or []):
                    if not isinstance(ctrl, dict):
                        continue
                    if str(ctrl.get("type") or "").strip().lower() == "section":
                        s_lbl = str((ctrl.get("label") or {}).get("value") or f"Section {idx_c + 1}").strip()
                        s_props = ctrl.get("properties") if isinstance(ctrl.get("properties"), dict) else {}
                        s_fields = [
                            ch
                            for sub in (ctrl.get("controls") or [])
                            if (ch := _bahmni_form2_control_to_field(sub, csui, used_ids))
                        ]
                        sections.append({
                            "id": f"sec_{idx_c}",
                            "label": s_lbl,
                            "conceptUuid": "",
                            "conceptName": s_lbl,
                            "behaviors": {"allowAddMore": bool(s_props.get("addMore"))},
                            "isExpanded": True,
                            "fields": s_fields,
                        })
                    else:
                        fld = _bahmni_form2_control_to_field(ctrl, csui, used_ids)
                        if fld:
                            loose_fields.append(fld)
                if loose_fields or not sections:
                    sections.insert(0, {
                        "id": "sec_general",
                        "label": "General" if sections else fname,
                        "conceptUuid": "",
                        "conceptName": "",
                        "behaviors": {},
                        "isExpanded": True,
                        "fields": loose_fields,
                    })
                model = {
                    "platform": "bahmni",
                    "formUuid": str((form_meta or {}).get("uuid") or form_uuid),
                    "formName": fname,
                    "description": "Bahmni Form Builder (Form 2)",
                    "version": str((form_meta or {}).get("version") or form2_json.get("referenceVersion") or "1.0"),
                    "published": bool((form_meta or {}).get("published", True)),
                    "encounterTypeUuid": "",
                    "encounterTypeName": "",
                    "processor": "BahmniForm2",
                    "formType": "form_builder",
                    "pages": [{"id": "page_0", "label": fname, "sections": sections}],
                    "bahmniRules": designer_rules,
                    "formLock": inspect_bahmni_form_locks(fname, str((form_meta or {}).get("uuid") or form_uuid), fc_text, cc_text),
                }
                return {
                    "model": model,
                    "source": f"form2:{f_src}",
                    "warnings": warnings,
                    "hasExistingAppJson": app_text is not None,
                    "hasExistingFormConditions": fc_text is not None,
                    "hasExistingCustomControl": cc_text is not None,
                }
            # Fallback: try concept UUID only if user passed an Obs Template UUID under form_builder
            err_notes: List[str] = []
            root_node = _fetch_bahmni_concept_tree(api, form_uuid, csui=csui, used_ids=used_ids, error_out=err_notes)
            if root_node is None:
                f_name = str((form_meta or {}).get("name") or form_uuid)
                raise ValueError(
                    f"Could not load Bahmni Form Builder definition for '{f_name}' ({f_src}). "
                    "Ensure this form has a published Form 2 JSON resource or select an Observation Template."
                )
        else:
            err_notes = []
            root_node = _fetch_bahmni_concept_tree(api, form_uuid, csui=csui, used_ids=used_ids, error_out=err_notes)
            if root_node is None:
                # Auto-retry as Form Builder /form in case the caller omitted form_type
                form_meta, form2_json, f_src = _try_load_bahmni_form_builder_json(api, form_uuid, ssh_info=ssh_info)
                if form2_json is not None:
                    return load_designer_form(
                        platform=platform,
                        base_url=base_url,
                        username=username,
                        password=password,
                        form_uuid=form_uuid,
                        form_type="form_builder",
                        insecure=insecure,
                        ssh_cfg=ssh_cfg,
                        saved_ssh=saved_ssh,
                    )
                reason = f" ({'; '.join(err_notes)})" if err_notes else ""
                raise ValueError(f"Could not load Bahmni template concept {form_uuid}{reason}.")
        root_children = root_node.get("children") or []
        # Bahmni has NO pages: promote top-level child concept sets into native Bahmni Sections,
        # grouping any direct leaf concepts at the root into a 'General' section.
        sections: List[Dict[str, Any]] = []
        direct_leaves: List[Dict[str, Any]] = []
        for idx_ch, ch in enumerate(root_children):
            if ch.get("children"):
                sections.append({
                    "id": f"sec_{idx_ch}",
                    "label": ch["label"],
                    "conceptUuid": ch["conceptUuid"],
                    "conceptName": ch["conceptName"],
                    "behaviors": ch.get("behaviors") or {},
                    "isExpanded": True,
                    "fields": ch["children"],
                })
            else:
                direct_leaves.append(ch)
        if direct_leaves or not sections:
            sections.insert(0, {
                "id": "sec_general",
                "label": root_node["conceptName"] if not sections else "General",
                "conceptUuid": root_node["conceptUuid"] if not sections else "",
                "conceptName": root_node["conceptName"] if not sections else "",
                "behaviors": root_node.get("behaviors") or {} if not sections else {},
                "isExpanded": True,
                "fields": direct_leaves if root_children else [root_node],
            })
        model = {
            "platform": "bahmni",
            "formUuid": root_node["conceptUuid"],
            "formName": root_node["conceptName"],
            "description": "Bahmni Observation Template",
            "version": "1.0",
            "published": True,
            "encounterTypeUuid": "",
            "encounterTypeName": "",
            "processor": "BahmniConceptSet",
            "formType": form_type or "obs_template",
            "pages": [
                {
                    "id": "page_0",
                    "label": root_node["conceptName"],
                    "sections": sections,
                }
            ],
            "bahmniRules": designer_rules,
            "formLock": inspect_bahmni_form_locks(root_node["conceptName"], root_node["conceptUuid"], fc_text, cc_text),
        }
        return {
            "model": model,
            "source": "ssh+rest" if ssh_info["available"] and (app_text or fc_text or cc_text) else "rest",
            "warnings": warnings,
            "hasExistingAppJson": app_text is not None,
            "hasExistingFormConditions": fc_text is not None,
            "hasExistingCustomControl": cc_text is not None,
        }
    finally:
        api.close()


# ---------------------------------------------------------------------------
# Preview & Apply Engines (with Backups & Rollback)
# ---------------------------------------------------------------------------
def _make_json_diff(before: Any, after: Any, label: str) -> str:
    b_lines = json.dumps(before, indent=2, ensure_ascii=False, sort_keys=True).splitlines(keepends=True)
    a_lines = json.dumps(after, indent=2, ensure_ascii=False, sort_keys=True).splitlines(keepends=True)
    return "".join(difflib.unified_diff(b_lines, a_lines, fromfile=f"live/{label}", tofile=f"designed/{label}", n=2))[:24000]


def _save_backup_record(meta: Dict[str, Any], files: Dict[str, str]) -> str:
    backup_id = f"{_safe_id(meta.get('platform', 'emr'))}_{_safe_id(meta.get('formName', 'form'))}_{_ts_tag()}_{uuid.uuid4().hex[:6]}"
    bdir = _backups_dir() / backup_id
    bdir.mkdir(parents=True, exist_ok=True)
    for fname, content in files.items():
        _atomic_write_text(bdir / fname, content)
    rec = {**meta, "backupId": backup_id, "createdAt": _now_iso(), "files": sorted(files.keys())}
    _atomic_write_json(bdir / "manifest.json", rec)
    return backup_id


def preview_designer_output(
    *,
    model: Dict[str, Any],
    base_url: str = "",
    username: str = "",
    password: str = "",
    insecure: bool = True,
    ssh_cfg: Optional[Dict[str, Any]] = None,
    saved_ssh: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    plat = "bahmni" if str(model.get("platform") or "").lower() in ("bahmni", "legacy", "legacy21", "2.1") else "o3"
    if plat == "o3":
        compiled = compile_designer_to_o3_schema(model)
        diff_text = ""
        warnings: List[str] = []
        if base_url and username and password and model.get("formUuid"):
            try:
                client = _make_o3_client(base_url, username, password, insecure=insecure)
                r = client.session.get(client._url(f"/ws/rest/v1/form/{model['formUuid']}"), params={"v": "full"}, timeout=20)
                if r.status_code == 200:
                    live_schema, _ = _fetch_live_form_schema(client, r.json())
                    if live_schema:
                        diff_text = _make_json_diff(live_schema, compiled, f"{model.get('formName', 'form')}.json")
            except Exception as exc:
                warnings.append(f"Could not compare against live server form ({exc}).")
        return {
            "platform": "o3",
            "compiledSchema": compiled,
            "diff": diff_text,
            "warnings": warnings,
            "stats": {
                "pages": len(compiled.get("pages") or []),
                "fields": len(_iter_designer_fields(model)),
            },
        }

    # Bahmni preview: conceptSetUI patch + formConditions.js + Form 2 JSON
    csui_patch = compile_bahmni_concept_set_ui_patch(model)
    rules = _gather_bahmni_rules_from_model(model)
    fc_block = compile_bahmni_designer_fc_block(rules)
    form2_json = compile_designer_to_bahmni_form2(model)

    existing_app: Optional[str] = None
    existing_fc: Optional[str] = None
    existing_cc: Optional[str] = None
    warnings = []
    ssh_info = _resolve_ssh_params(base_url=base_url, ssh_cfg=ssh_cfg, saved_ssh=saved_ssh)
    if ssh_info["available"]:
        try:
            existing_app, existing_fc, warns = fetch_configs_via_ssh(
                host=ssh_info["host"],
                username=ssh_info["user"],
                password=ssh_info["password"],
                port=ssh_info["port"],
                remote_clinical_dir=ssh_info["remote_dir"],
                deployment_type=ssh_info["deployment_type"],
                docker_container=ssh_info["docker_container"],
            )
            warnings.extend(warns)
        except Exception as exc:
            warnings.append(f"SSH preview unavailable ({exc}); showing standalone generated snippets.")
        existing_cc, cc_warns, _ = _fetch_bahmni_custom_control_optional(ssh_info)
        warnings.extend(cc_warns)

    managed_names = {
        str(f.get("conceptName") or f.get("label") or "").strip()
        for f in _iter_designer_fields(model)
        if (f.get("conceptName") or f.get("label"))
    } | {
        str(sec.get("conceptName") or "").strip()
        for pg in (model.get("pages") or [])
        for sec in (pg.get("sections") or [])
        if str(sec.get("conceptName") or "").strip()
    }
    merged_app_text, csui_diffs = merge_concept_set_ui_into_app_json(
        existing_app, csui_patch, remove_keys_for_fields=managed_names
    )
    merged_fc_text = merge_designer_rules_into_fc(existing_fc, rules)
    merged_fc_text, merged_cc_text, fc_lock_changed, cc_changed, lock_notes = _apply_bahmni_form_locks_to_texts(
        model, merged_fc_text, existing_cc
    )
    return {
        "platform": "bahmni",
        "conceptSetUiPatch": csui_patch,
        "conceptSetUiDiffs": csui_diffs,
        "formConditionsSnippet": fc_block,
        "mergedFormConditions": merged_fc_text,
        "mergedCustomControl": merged_cc_text or "",
        "customControlChanged": cc_changed,
        "formConditionsLockChanged": fc_lock_changed,
        "formLockChanges": lock_notes,
        "mergedAppJson": merged_app_text,
        "form2Schema": form2_json,
        "warnings": warnings,
        "sshAvailable": ssh_info["available"],
        "stats": {
            "fields": len(_iter_designer_fields(model)),
            "behaviorEntries": len(csui_patch),
            "behaviorChanges": len(csui_diffs),
            "rules": len(rules),
            "lockChanges": len(lock_notes),
        },
    }


def apply_designer_to_emr(
    *,
    model: Dict[str, Any],
    base_url: str,
    username: str,
    password: str,
    insecure: bool = True,
    apply: bool = False,
    save_as_new: bool = False,
    publish_mode: str = "preserve",
    ssh_cfg: Optional[Dict[str, Any]] = None,
    saved_ssh: Optional[Dict[str, Any]] = None,
    deploy_via_ssh: bool = False,
) -> Dict[str, Any]:
    plat = "bahmni" if str(model.get("platform") or "").lower() in ("bahmni", "legacy", "legacy21", "2.1") else "o3"
    if plat == "o3":
        compiled = compile_designer_to_o3_schema(model)
        if not apply:
            return {"status": "dry_run", **preview_designer_output(model=model, base_url=base_url, username=username, password=password, insecure=insecure)}

        client = _make_o3_client(base_url, username, password, insecure=insecure)

        # Read-only concept validation
        cache: Dict[str, bool] = {}
        missing_concepts: List[str] = []
        for f in _iter_designer_fields(model):
            cuuid = str(f.get("conceptUuid") or "").strip()
            if cuuid and not _concept_exists_readonly(client, cuuid, cache):
                missing_concepts.append(f"{f.get('label') or f.get('id')} ({cuuid})")
        if missing_concepts:
            raise ValueError(
                f"Cannot save form: {len(missing_concepts)} referenced concept UUID(s) were not found on the server: "
                + ", ".join(missing_concepts[:8])
            )

        form_uuid = str(model.get("formUuid") or "").strip()
        if save_as_new or not form_uuid:
            et_uuid = str(model.get("encounterTypeUuid") or "").strip()
            if not et_uuid:
                raise ValueError("Please select an Encounter Type before creating a new OpenMRS 3 form.")
            target_pub = publish_mode == "publish"
            compiled.pop("uuid", None)
            compiled["published"] = target_pub
            create_resp = client.session.post(
                client._url("/ws/rest/v1/form"),
                data=json.dumps(
                    {
                        "name": compiled["name"],
                        "description": compiled.get("description") or "",
                        "version": compiled.get("version") or "1.0",
                        "encounterType": et_uuid,
                        "published": target_pub,
                    }
                ),
                timeout=30,
            )
            if create_resp.status_code >= 400:
                raise RuntimeError(f"Failed creating OpenMRS 3 form (HTTP {create_resp.status_code}): {create_resp.text[:400]}")
            created = create_resp.json()
            new_uuid = str(created["uuid"])
            schema_str = json.dumps(compiled, indent=2, ensure_ascii=False)
            try:
                clob = upload_clobdata(client, schema_str)
                val_ref = str(clob["uuid"])
            except Exception:
                val_ref = schema_str
            create_form_resource(
                client,
                new_uuid,
                {"name": RESOURCE_NAME, "dataType": "AmpathJsonSchema", "valueReference": val_ref},
            )
            return {
                "status": "created",
                "platform": "o3",
                "formUuid": new_uuid,
                "formName": compiled["name"],
                "published": target_pub,
                "backupId": None,
                "message": f"Created OpenMRS 3 form '{compiled['name']}' ({new_uuid}) [published={target_pub}].",
            }

        # Update existing active form (always backup first!)
        r = client.session.get(client._url(f"/ws/rest/v1/form/{form_uuid}"), params={"v": "full"}, timeout=30)
        r.raise_for_status()
        form_obj = r.json()
        live_schema, _ = _fetch_live_form_schema(client, form_obj)
        backup_id = _save_backup_record(
            {
                "platform": "o3",
                "baseUrl": base_url,
                "formUuid": form_uuid,
                "formName": str(form_obj.get("name") or compiled["name"]),
                "published": bool(form_obj.get("published")),
            },
            {"previous_schema.json": json.dumps(live_schema or {}, indent=2, ensure_ascii=False)},
        )
        compiled["uuid"] = form_uuid
        final_pub = _replace_form_schema_resource(
            client,
            form_obj,
            compiled,
            publish_mode=publish_mode,
            log_fn=lambda _m: None,
        )
        return {
            "status": "updated",
            "platform": "o3",
            "formUuid": form_uuid,
            "formName": str(form_obj.get("name") or compiled["name"]),
            "published": final_pub,
            "backupId": backup_id,
            "message": f"Updated OpenMRS 3 form '{form_obj.get('name') or compiled['name']}' (backup: {backup_id}).",
        }

    # Bahmni Legacy 2.1
    preview = preview_designer_output(
        model=model,
        base_url=base_url,
        username=username,
        password=password,
        insecure=insecure,
        ssh_cfg=ssh_cfg,
        saved_ssh=saved_ssh,
    )
    if not apply or not deploy_via_ssh:
        # Build downloadable ZIP bundle for manual upload/import
        exports_dir = Path(settings.exports_dir)
        exports_dir.mkdir(parents=True, exist_ok=True)
        zip_name = f"bahmni_form_designer_{_safe_id(model.get('formName', 'form'))}_{_ts_tag()}.zip"
        zip_path = exports_dir / zip_name
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("app.json", preview["mergedAppJson"])
            zf.writestr("formConditions.js", preview["mergedFormConditions"])
            if preview.get("mergedCustomControl"):
                zf.writestr("customControl.js", preview["mergedCustomControl"])
            zf.writestr("form2_schema.json", json.dumps(preview["form2Schema"], indent=2, ensure_ascii=False))
            zf.writestr("conceptSetUI_patch.json", json.dumps(preview["conceptSetUiPatch"], indent=2, ensure_ascii=False))
            zf.writestr("designer_model.json", json.dumps(model, indent=2, ensure_ascii=False))
        fd, tmp_name = tempfile.mkstemp(prefix=".fdz_", suffix=".tmp", dir=str(exports_dir))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(buf.getvalue())
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, zip_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return {
            "status": "package_ready" if apply else "dry_run",
            **preview,
            "downloadFilename": zip_name,
            "message": f"Prepared Bahmni config & Form 2 package ({zip_name}).",
        }

    # Live SSH Deploy (refuse overwrite if live configs couldn't be read!)
    ssh_info = _resolve_ssh_params(base_url=base_url, ssh_cfg=ssh_cfg, saved_ssh=saved_ssh)
    if not ssh_info["available"]:
        raise ValueError("SSH credentials are required to deploy live Bahmni rules. Uncheck 'Deploy via SSH' to download a ZIP instead.")

    live_app, live_fc, fetch_warns = fetch_configs_via_ssh(
        host=ssh_info["host"],
        username=ssh_info["user"],
        password=ssh_info["password"],
        port=ssh_info["port"],
        remote_clinical_dir=ssh_info["remote_dir"],
        deployment_type=ssh_info["deployment_type"],
        docker_container=ssh_info["docker_container"],
    )
    if live_app is None or live_fc is None:
        raise RuntimeError(
            "Refusing to overwrite live Bahmni config because existing app.json or formConditions.js could not be read over SSH. "
            + "; ".join(fetch_warns)
        )

    csui_patch = compile_bahmni_concept_set_ui_patch(model)
    managed_names = {
        str(f.get("conceptName") or f.get("label") or "").strip()
        for f in _iter_designer_fields(model)
        if (f.get("conceptName") or f.get("label"))
    } | {
        str(sec.get("conceptName") or "").strip()
        for pg in (model.get("pages") or [])
        for sec in (pg.get("sections") or [])
        if str(sec.get("conceptName") or "").strip()
    }
    merged_app_text, csui_diffs = merge_concept_set_ui_into_app_json(live_app, csui_patch, remove_keys_for_fields=managed_names)
    rules = _gather_bahmni_rules_from_model(model)
    merged_fc_text = merge_designer_rules_into_fc(live_fc, rules)

    live_cc, cc_warns, cc_err = _fetch_bahmni_custom_control_optional(ssh_info)
    form_lock = _normalize_form_lock(model.get("formLock"))
    needs_cc_safety = bool(
        form_lock["readonly"]
        or form_lock["readonlyInitial"]
        or form_lock["lockAfterHoursEnabled"]
        or form_lock["lockAfterHoursInitial"]
    )
    if cc_err is not None and needs_cc_safety:
        raise RuntimeError(
            "Refusing to overwrite live Bahmni customControl.js because existing file could not be read over SSH. "
            + "; ".join(cc_warns)
        )
    merged_fc_text, merged_cc_text, _fc_lock_chg, cc_changed, lock_notes = _apply_bahmni_form_locks_to_texts(
        model, merged_fc_text, live_cc
    )

    backup_files: Dict[str, str] = {
        "app.json": live_app,
        "formConditions.js": live_fc,
    }
    if live_cc is not None:
        backup_files["customControl.js"] = live_cc

    backup_id = _save_backup_record(
        {
            "platform": "bahmni",
            "formUuid": str(model.get("formUuid") or ""),
            "formName": str(model.get("formName") or "Bahmni Form"),
            "sshHost": ssh_info["host"],
            "sshPort": ssh_info["port"],
            "remoteDir": ssh_info["remote_dir"],
            "deploymentType": ssh_info["deployment_type"],
            "dockerContainer": ssh_info["docker_container"],
            "customControlExisted": live_cc is not None,
        },
        backup_files,
    )

    remote_cc_backup_dir = None
    with tempfile.TemporaryDirectory(prefix="imnid_fd_deploy_") as td:
        app_fp = Path(td) / "app.json"
        fc_fp = Path(td) / "formConditions.js"
        app_fp.write_text(merged_app_text, encoding="utf-8")
        fc_fp.write_text(merged_fc_text, encoding="utf-8")
        dep = deploy_configs_via_ssh(
            host=ssh_info["host"],
            username=ssh_info["user"],
            password=ssh_info["password"],
            merged_app_path=str(app_fp),
            merged_fc_path=str(fc_fp),
            port=ssh_info["port"],
            remote_clinical_dir=ssh_info["remote_dir"],
            deployment_type=ssh_info["deployment_type"],
            docker_container=ssh_info["docker_container"],
            verify_base_url=base_url or None,
        )
        if cc_changed and merged_cc_text is not None:
            cc_fp = Path(td) / "customControl.js"
            cc_fp.write_text(merged_cc_text, encoding="utf-8")
            cc_dep = deploy_custom_display_control_via_ssh(
                host=ssh_info["host"],
                username=ssh_info["user"],
                password=ssh_info["password"],
                files={"js/customControl.js": str(cc_fp)},
                port=ssh_info["port"],
                remote_clinical_dir=ssh_info["remote_dir"],
                deployment_type=ssh_info["deployment_type"],
                docker_container=ssh_info["docker_container"],
                verify_base_url=base_url or None,
            )
            remote_cc_backup_dir = cc_dep.get("remote_backup_dir") if isinstance(cc_dep, dict) else None

    lock_suffix = f" Lock changes: {'; '.join(lock_notes)}" if lock_notes else ""
    return {
        "status": "deployed",
        "platform": "bahmni",
        "backupId": backup_id,
        "remoteBackupDir": dep.get("backup_dir") if isinstance(dep, dict) else None,
        "remoteCustomControlBackupDir": remote_cc_backup_dir,
        "behaviorChanges": len(csui_diffs),
        "rulesApplied": len(rules),
        "lockChanges": lock_notes,
        "message": f"Deployed Bahmni behaviors ({len(csui_diffs)} change(s)) and {len(rules)} skip/validation rule(s) (backup: {backup_id}).{lock_suffix}",
    }


# ---------------------------------------------------------------------------
# Drafts & Backups Management
# ---------------------------------------------------------------------------
def list_drafts() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for p in sorted(_drafts_dir().glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({
                "draftId": d.get("draftId") or p.stem,
                "name": d.get("name") or p.stem,
                "platform": (d.get("model") or {}).get("platform") or "o3",
                "updatedAt": d.get("updatedAt") or "",
                "fieldsCount": len(_iter_designer_fields(d.get("model") or {})),
                "model": d.get("model") or {},
            })
        except Exception:
            continue
    return out


def save_draft(name: str, model: Dict[str, Any], draft_id: Optional[str] = None) -> Dict[str, Any]:
    did = _safe_id(draft_id or f"{name}_{uuid.uuid4().hex[:6]}", f"draft_{uuid.uuid4().hex[:6]}")
    rec = {
        "draftId": did,
        "name": str(name or model.get("formName") or "Untitled Draft").strip(),
        "updatedAt": _now_iso(),
        "model": model,
    }
    _atomic_write_json(_drafts_dir() / f"{did}.json", rec)
    return rec


def delete_draft(draft_id: str) -> bool:
    did = _safe_id(draft_id)
    fp = _drafts_dir() / f"{did}.json"
    if fp.is_file():
        fp.unlink()
        return True
    return False


def list_backups() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for mf in sorted(_backups_dir().glob("*/manifest.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            out.append(json.loads(mf.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out


def rollback_backup(
    *,
    backup_id: str,
    base_url: str = "",
    username: str = "",
    password: str = "",
    insecure: bool = True,
    ssh_cfg: Optional[Dict[str, Any]] = None,
    saved_ssh: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    bid = _safe_id(backup_id)
    bdir = _backups_dir() / bid
    mf = bdir / "manifest.json"
    if not mf.is_file():
        raise FileNotFoundError(f"Backup not found: {backup_id}")
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    plat = manifest.get("platform")

    if plat == "o3":
        prev_fp = bdir / "previous_schema.json"
        if not prev_fp.is_file():
            raise FileNotFoundError("Backup schema file is missing.")
        prev_schema = json.loads(prev_fp.read_text(encoding="utf-8"))
        client = _make_o3_client(base_url, username, password, insecure=insecure)
        form_uuid = str(manifest["formUuid"])
        r = client.session.get(client._url(f"/ws/rest/v1/form/{form_uuid}"), params={"v": "full"}, timeout=30)
        r.raise_for_status()
        form_obj = r.json()
        _replace_form_schema_resource(client, form_obj, prev_schema, publish_mode="preserve", log_fn=lambda _m: None)
        return {"status": "rolled_back", "platform": "o3", "backupId": bid, "message": f"Restored OpenMRS 3 form '{manifest.get('formName')}' from backup {bid}."}

    # Bahmni SSH rollback (push exact saved local backup app.json + formConditions.js back via deploy_configs_via_ssh)
    app_fp = bdir / "app.json"
    fc_fp = bdir / "formConditions.js"
    cc_fp = bdir / "customControl.js"
    ssh_info = _resolve_ssh_params(
        base_url=base_url,
        ssh_cfg=ssh_cfg or {
            "ssh_host": manifest.get("sshHost"),
            "ssh_port": manifest.get("sshPort"),
            "ssh_remote_dir": manifest.get("remoteDir"),
            "deployment_type": manifest.get("deploymentType"),
            "docker_container": manifest.get("dockerContainer"),
        },
        saved_ssh=saved_ssh,
    )
    if not ssh_info["available"]:
        raise ValueError("SSH credentials are required to roll back Bahmni configuration.")
    deploy_configs_via_ssh(
        host=ssh_info["host"],
        username=ssh_info["user"],
        password=ssh_info["password"],
        merged_app_path=str(app_fp) if app_fp.is_file() else None,
        merged_fc_path=str(fc_fp) if fc_fp.is_file() else None,
        port=ssh_info["port"],
        remote_clinical_dir=ssh_info["remote_dir"],
        deployment_type=ssh_info["deployment_type"],
        docker_container=ssh_info["docker_container"],
        verify_base_url=base_url or None,
    )
    if cc_fp.is_file():
        deploy_custom_display_control_via_ssh(
            host=ssh_info["host"],
            username=ssh_info["user"],
            password=ssh_info["password"],
            files={"js/customControl.js": str(cc_fp)},
            port=ssh_info["port"],
            remote_clinical_dir=ssh_info["remote_dir"],
            deployment_type=ssh_info["deployment_type"],
            docker_container=ssh_info["docker_container"],
            verify_base_url=base_url or None,
        )
    restored = "app.json, formConditions.js" + (", customControl.js" if cc_fp.is_file() else "")
    return {"status": "rolled_back", "platform": "bahmni", "backupId": bid, "message": f"Restored Bahmni {restored} from backup {bid}."}
