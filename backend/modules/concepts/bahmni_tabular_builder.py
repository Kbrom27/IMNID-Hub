# -*- coding: utf-8 -*-
"""
bahmni_tabular_builder.py
=========================

Generalized Interactive HTML Table Custom Display Control (`<imnid-tabular-form>`),
Bahmni Forms 2.0 (Form Builder) JSON builder + REST auto-publisher, and live OpenMRS
form-hierarchy resolver for ALL non-LCG tabular forms in Bahmni 0.93 (CM-17 ONLY).

Why this module exists:
  - Bahmni 0.93's stock `obsToObsFlowSheet` / `flowSheet` dashboard controls fail or
    render empty when forms have 1-level flat rows, nested sections, or invalid
    `groupBy: "obstime"` configs — and previously CM-17 only generated an interactive
    HTML table for WHO LCG.
  - This module gives EVERY tabular form (Preeclampsia Chart, APH Chart, DM Follow-up
    Chart, TOLAC Chart, PROM Chart, MGSO4 Follow-up, Latent Phase Follow-up, Induction
    & Augmentation Chart, Medication Administration Record, Kick Chart, CPAP Follow-up
    Sheet, Nurse Follow-up Sheet, KMC Ward Follow-up Sheet, or any custom tabular ZIP)
    a full interactive HTML/AngularJS table widget on the Patient Dashboard (with both
    Flowsheet columns-by-entry and Spreadsheet rows-by-entry views, inline Add/Edit/Void,
    abnormal normal-range highlighting, live UUID resolution, and 1-click Print), PLUS
    a valid Bahmni Forms 2.0 JSON import bundle and optional REST auto-publishing.
  - Also injects clean, scoped `.vitals table` horizontal-scroll CSS into Bahmni Clinical
    so Bahmni 0.93's native Consultation -> Observations `isTabular: true` tables look
    crisp, bordered, and scroll horizontally without clipping.

Completely isolated from `bahmni_concept_importer.py` (CM-13 / CM-16).
"""
from __future__ import annotations

import base64
import copy
import datetime
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid as uuidlib
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

TABULAR_CONTROL_START_MARKER = "// === IMNID_TABULAR_CONTROL_START ==="
TABULAR_CONTROL_END_MARKER = "// === IMNID_TABULAR_CONTROL_END ==="

_FORMS2_NAMESPACE = uuidlib.UUID("4f86d3c1-8e7b-4f9e-b2c4-19a8f6e2d011")
_FORM_RESOURCE_DATATYPE = "org.bahmni.customdatatype.datatype.FileSystemStorageDatatype"


def _norm_key(text: Optional[str]) -> str:
    return " ".join(str(text or "").strip().split()).casefold()


def sanitize_forms2_name(name: str) -> str:
    """Sanitize a form name to satisfy Bahmni Form Builder's `FormHelper.validateFormName`
    (`/^[^\\.\\/\\-\\^\\s][^\\.\\/\\-\\^]*$/`)."""
    cleaned = re.sub(r"[./\-^]+", " ", str(name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "Tabular Form"


def _slug_key(text: str, fallback: str = "col") -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", str(text or ""))
    if not tokens:
        return fallback
    raw = "_".join(t.lower() for t in tokens[:6])
    return raw[:48] or fallback


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _normalize_rest_root(base_url: str) -> str:
    u = str(base_url or "").strip().rstrip("/")
    if not u:
        return ""
    if u.endswith("/ws/rest/v1"):
        return u
    if u.endswith("/openmrs"):
        return u + "/ws/rest/v1"
    if "/openmrs/" in u:
        return u.split("/openmrs/", 1)[0] + "/openmrs/ws/rest/v1"
    return u + "/openmrs/ws/rest/v1"


def _rest_request_json(
    url: str,
    username: str,
    password: str,
    *,
    method: str = "GET",
    payload: Any = None,
    timeout: int = 20,
    insecure: bool = True,
) -> Tuple[int, Any, str]:
    """Perform a Basic-Auth JSON request against OpenMRS/Bahmni REST API using stdlib only."""
    headers = {
        "Accept": "application/json",
        "User-Agent": "IMNID-Hub-CM17/2.3",
    }
    if username or password:
        tok = base64.b64encode(f"{username or ''}:{password or ''}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {tok}"
    data_bytes: Optional[bytes] = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method.upper())
    ctx = None
    if insecure and url.lower().startswith("https://"):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, (json.loads(raw) if raw.strip() else None), ""
            except json.JSONDecodeError:
                return resp.status, raw, ""
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:600]
        except Exception:
            pass
        return exc.code, None, f"HTTP {exc.code}: {body or exc.reason}"
    except Exception as exc:  # noqa: BLE001
        return 0, None, str(exc)


# ---------------------------------------------------------------------------
# Live OpenMRS Concept Hierarchy & UUID Lookup
# ---------------------------------------------------------------------------
_LIVE_CONCEPT_CUSTOM_V = (
    "custom:(uuid,display,allowDecimal,units,hiNormal,lowNormal,set,"
    "name:(name),names:(name,conceptNameType),datatype:(name),conceptClass:(name),"
    "answers:(uuid,display,name:(name),names:(name,conceptNameType)),"
    "setMembers:(uuid,display,allowDecimal,units,hiNormal,lowNormal,set,"
    "name:(name),names:(name,conceptNameType),datatype:(name),conceptClass:(name),"
    "answers:(uuid,display,name:(name),names:(name,conceptNameType)),"
    "setMembers:(uuid,display,allowDecimal,units,hiNormal,lowNormal,set,"
    "name:(name),names:(name,conceptNameType),datatype:(name),conceptClass:(name),"
    "answers:(uuid,display,name:(name),names:(name,conceptNameType)),"
    "setMembers:(uuid,display,allowDecimal,units,hiNormal,lowNormal,set,"
    "name:(name),names:(name,conceptNameType),datatype:(name),conceptClass:(name),"
    "answers:(uuid,display,name:(name),names:(name,conceptNameType))))))"
)


def _extract_concept_names(cobj: Dict[str, Any]) -> Tuple[str, str]:
    full_name = ""
    short_name = ""
    n = cobj.get("name")
    if isinstance(n, dict) and n.get("name"):
        full_name = str(n["name"]).strip()
    elif isinstance(n, str) and n.strip():
        full_name = n.strip()
    for item in (cobj.get("names") or []):
        if not isinstance(item, dict):
            continue
        nm = str(item.get("name") or "").strip()
        ntype = str(item.get("conceptNameType") or "").upper()
        if ntype == "SHORT" and nm and not short_name:
            short_name = nm
        elif ntype == "FULLY_SPECIFIED" and nm and not full_name:
            full_name = nm
    if not full_name:
        full_name = str(cobj.get("display") or "").strip()
    if not short_name:
        short_name = full_name
    return full_name, short_name


def fetch_live_form_tree(
    base_url: str,
    username: str,
    password: str,
    form_name: str,
    *,
    insecure: bool = True,
    timeout: int = 20,
) -> Optional[Dict[str, Any]]:
    """Fetch a live OpenMRS form concept tree (up to 4 levels deep) by exact concept name."""
    root = _normalize_rest_root(base_url)
    if not root or not (form_name or "").strip():
        return None
    qs = urllib.parse.urlencode({"q": form_name.strip(), "v": _LIVE_CONCEPT_CUSTOM_V})
    status, data, _ = _rest_request_json(
        f"{root}/concept?{qs}", username, password, insecure=insecure, timeout=timeout
    )
    if status != 200 or not isinstance(data, dict):
        return None
    target_norm = _norm_key(form_name)
    results = data.get("results") or []
    best: Optional[Dict[str, Any]] = None
    for item in results:
        if not isinstance(item, dict):
            continue
        fn, sn = _extract_concept_names(item)
        if _norm_key(fn) == target_norm or _norm_key(sn) == target_norm:
            if item.get("set"):
                return item
            best = best or item
    return best


def fetch_live_concept_uuid_map(
    base_url: str,
    username: str,
    password: str,
    concept_names: Sequence[str],
    *,
    root_form_name: Optional[str] = None,
    insecure: bool = True,
    timeout: int = 20,
) -> Dict[str, Tuple[str, str]]:
    """Resolve `{normalized_name: (exact_name, uuid)}` from a live OpenMRS server.

    First walks `root_form_name` in a single deep GET (fast — 1 request for the entire form!),
    then falls back to targeted lookups only for any remaining unresolved concept names.
    """
    resolved: Dict[str, Tuple[str, str]] = {}

    def _walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        fn, sn = _extract_concept_names(node)
        uid = str(node.get("uuid") or "").strip()
        if uid:
            if fn:
                resolved.setdefault(_norm_key(fn), (fn, uid))
            if sn:
                resolved.setdefault(_norm_key(sn), (fn or sn, uid))
        for ans in (node.get("answers") or []):
            _walk(ans)
        for mem in (node.get("setMembers") or []):
            _walk(mem)

    if root_form_name:
        tree = fetch_live_form_tree(base_url, username, password, root_form_name, insecure=insecure, timeout=timeout)
        if tree:
            _walk(tree)

    root = _normalize_rest_root(base_url)
    if not root:
        return resolved

    missing = [nm for nm in concept_names if nm and _norm_key(nm) not in resolved]
    # Limit fallback probes to avoid hammering slow servers
    for nm in missing[:60]:
        qs = urllib.parse.urlencode({"q": nm.strip(), "v": "custom:(uuid,display,name:(name),names:(name,conceptNameType))"})
        status, data, _ = _rest_request_json(f"{root}/concept?{qs}", username, password, insecure=insecure, timeout=12)
        if status != 200 or not isinstance(data, dict):
            continue
        t_norm = _norm_key(nm)
        for item in (data.get("results") or []):
            if not isinstance(item, dict):
                continue
            fn, sn = _extract_concept_names(item)
            uid = str(item.get("uuid") or "").strip()
            if uid and (_norm_key(fn) == t_norm or _norm_key(sn) == t_norm):
                resolved[t_norm] = (fn or nm, uid)
                break
    return resolved


# ---------------------------------------------------------------------------
# Generic Tabular Schema Extraction (from Plan, Live OpenMRS Tree, or CSV Rows)
# ---------------------------------------------------------------------------
def _make_column_entry(
    *,
    name: str,
    short_name: str,
    uuid_str: str,
    datatype: str,
    units: str = "",
    low_normal: Optional[float] = None,
    hi_normal: Optional[float] = None,
    allow_decimal: bool = False,
    required: bool = False,
    section_name: str = "",
    section_uuid: str = "",
    answers: Optional[List[Dict[str, str]]] = None,
    used_keys: Set[str],
) -> Dict[str, Any]:
    base_k = _slug_key(short_name or name, "field")
    key = base_k
    n = 2
    while key in used_keys:
        key = f"{base_k}_{n}"
        n += 1
    used_keys.add(key)

    dt_norm = (datatype or "Text").strip()
    if dt_norm.lower() == "datetime":
        dt_norm = "Datetime"
    elif dt_norm.lower() == "date":
        dt_norm = "Date"
    elif dt_norm.lower() == "numeric":
        dt_norm = "Numeric"
    elif dt_norm.lower() == "coded":
        dt_norm = "Coded"
    elif dt_norm.lower() == "boolean":
        dt_norm = "Boolean"
    elif dt_norm.lower() in ("text", "n/a", ""):
        dt_norm = "Text"

    col: Dict[str, Any] = {
        "key": key,
        "name": name,
        "shortName": short_name or name,
        "uuid": uuid_str or "",
        "datatype": dt_norm,
        "units": units or "",
        "allowDecimal": bool(allow_decimal),
        "required": bool(required),
    }
    if low_normal is not None:
        col["lowNormal"] = low_normal
    if hi_normal is not None:
        col["hiNormal"] = hi_normal
    if section_name:
        col["section"] = section_name
    if section_uuid:
        col["sectionUuid"] = section_uuid
    if answers:
        col["answers"] = answers
    return col


def build_generic_tabular_schema_from_plan(
    form_rec: Any,
    row_set_rec: Any,
    plan: Any,
    *,
    required_names: Optional[Set[str]] = None,
    live_uuid_map: Optional[Dict[str, Tuple[str, str]]] = None,
) -> Dict[str, Any]:
    """Build a self-contained `tableSchema` dict from a `bahmni_concept_importer.Plan` form."""
    req_norm = {_norm_key(x) for x in (required_names or set())}
    live_map = live_uuid_map or {}

    def _uuid_of(rec: Any) -> str:
        c = plan.canon(rec)
        nm = getattr(c, "final_name", None) or getattr(c, "name", "")
        if _norm_key(nm) in live_map and live_map[_norm_key(nm)][1]:
            return live_map[_norm_key(nm)][1]
        return str(getattr(c, "created_uuid", None) or getattr(c, "final_uuid", None) or "")

    def _rec_to_col(rec: Any, section_name: str, section_uuid: str, used_keys: Set[str]) -> Dict[str, Any]:
        c = plan.canon(rec)
        nm = str(c.final_name or c.name)
        sn = str((c.row.short if getattr(c, "row", None) else "") or nm)
        row = getattr(c, "row", None)
        answers: List[Dict[str, str]] = []
        if c.dtype == "Coded":
            for aref in getattr(c, "final_refs", []) or []:
                if aref.rec is None:
                    continue
                ac = plan.canon(aref.rec)
                anm = str(ac.final_name or ac.name)
                asn = str((ac.row.short if getattr(ac, "row", None) else "") or anm)
                answers.append({"name": anm, "shortName": asn, "uuid": _uuid_of(ac)})
        return _make_column_entry(
            name=nm,
            short_name=sn,
            uuid_str=_uuid_of(c),
            datatype=str(c.dtype or "Text"),
            units=str((row.units if row else "") or ""),
            low_normal=_safe_float(row.low if row else None),
            hi_normal=_safe_float(row.high if row else None),
            allow_decimal=str((row.allow_decimal if row else "") or "").strip().lower() in ("true", "1", "yes"),
            required=_norm_key(nm) in req_norm,
            section_name=section_name,
            section_uuid=section_uuid,
            answers=answers,
            used_keys=used_keys,
        )

    form_c = plan.canon(form_rec)
    row_c = plan.canon(row_set_rec) if row_set_rec is not None else form_c
    used_keys: Set[str] = set()
    header_fields: List[Dict[str, Any]] = []
    columns: List[Dict[str, Any]] = []

    def _collect_set_leaves(set_rec: Any, target_list: List[Dict[str, Any]], parent_sec_name: str, parent_sec_uuid: str, visited: Set[int]) -> None:
        sc = plan.canon(set_rec)
        if sc.rid in visited:
            return
        visited.add(sc.rid)
        for ref in getattr(sc, "final_refs", []) or []:
            if ref.rec is None:
                continue
            ch = plan.canon(ref.rec)
            if ch.kind == "set":
                sub_name = str(ch.final_name or ch.name)
                sub_uuid = _uuid_of(ch)
                _collect_set_leaves(ch, target_list, sub_name, sub_uuid, visited)
            else:
                target_list.append(_rec_to_col(ch, parent_sec_name, parent_sec_uuid, used_keys))

    # Header fields = siblings of row_c inside form_c (if row_c is distinct from form_c)
    if row_c.rid != form_c.rid:
        visited_h: Set[int] = {form_c.rid, row_c.rid}
        for ref in getattr(form_c, "final_refs", []) or []:
            if ref.rec is None:
                continue
            ch = plan.canon(ref.rec)
            if ch.rid == row_c.rid:
                continue
            if ch.kind == "set":
                _collect_set_leaves(ch, header_fields, str(ch.final_name or ch.name), _uuid_of(ch), visited_h)
            else:
                header_fields.append(_rec_to_col(ch, "", "", used_keys))

    _collect_set_leaves(row_c, columns, "", "", set())

    time_key = ""
    for col in columns:
        if col["datatype"] in ("Datetime", "Date"):
            time_key = col["key"]
            break

    title = str((form_c.row.short if getattr(form_c, "row", None) else "") or form_c.final_name or form_c.name)
    return {
        "title": title,
        "formName": str(form_c.final_name or form_c.name),
        "formUuid": _uuid_of(form_c),
        "rowSetName": str(row_c.final_name or row_c.name),
        "rowSetUuid": _uuid_of(row_c),
        "timeColumnKey": time_key,
        "defaultOrientation": "flowsheet" if len(columns) > 8 else "rows",
        "headerFields": header_fields,
        "columns": columns,
    }


def build_generic_tabular_schema_from_live_tree(
    live_tree: Dict[str, Any],
    *,
    preferred_row_set_name: Optional[str] = None,
    required_names: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Build a `tableSchema` directly from a live OpenMRS concept tree (used in Config-Only mode)."""
    req_norm = {_norm_key(x) for x in (required_names or set())}
    form_name, form_short = _extract_concept_names(live_tree)
    form_uuid = str(live_tree.get("uuid") or "")

    members = [m for m in (live_tree.get("setMembers") or []) if isinstance(m, dict)]
    child_sets = [m for m in members if m.get("set") and (m.get("setMembers") or [])]

    row_node = live_tree
    if child_sets:
        if preferred_row_set_name:
            pref_n = _norm_key(preferred_row_set_name)
            for cs in child_sets:
                cn, csn = _extract_concept_names(cs)
                if _norm_key(cn) == pref_n or _norm_key(csn) == pref_n:
                    row_node = cs
                    break
        if row_node is live_tree:
            for cs in child_sets:
                cn, _ = _extract_concept_names(cs)
                if any(k in cn.lower() for k in ("section", "observation", "monitoring", "record", "entry", "row", "followup", "follow up")):
                    row_node = cs
                    break
        if row_node is live_tree:
            row_node = child_sets[-1]

    row_name, _ = _extract_concept_names(row_node)
    row_uuid = str(row_node.get("uuid") or "")
    used_keys: Set[str] = set()
    header_fields: List[Dict[str, Any]] = []
    columns: List[Dict[str, Any]] = []

    def _node_to_col(node: Dict[str, Any], sec_name: str, sec_uuid: str) -> Dict[str, Any]:
        nm, sn = _extract_concept_names(node)
        dt_obj = node.get("datatype")
        dt = str(dt_obj.get("name") if isinstance(dt_obj, dict) else (dt_obj or "Text"))
        answers: List[Dict[str, str]] = []
        if dt.lower() == "coded":
            for a in (node.get("answers") or []):
                if not isinstance(a, dict):
                    continue
                anm, asn = _extract_concept_names(a)
                answers.append({"name": anm, "shortName": asn, "uuid": str(a.get("uuid") or "")})
        return _make_column_entry(
            name=nm,
            short_name=sn,
            uuid_str=str(node.get("uuid") or ""),
            datatype=dt,
            units=str(node.get("units") or ""),
            low_normal=_safe_float(node.get("lowNormal")),
            hi_normal=_safe_float(node.get("hiNormal")),
            allow_decimal=bool(node.get("allowDecimal")),
            required=_norm_key(nm) in req_norm,
            section_name=sec_name,
            section_uuid=sec_uuid,
            answers=answers,
            used_keys=used_keys,
        )

    def _collect(node: Dict[str, Any], target: List[Dict[str, Any]], sec_name: str, sec_uuid: str, seen_uuids: Set[str]) -> None:
        uid = str(node.get("uuid") or "")
        if uid and uid in seen_uuids:
            return
        if uid:
            seen_uuids.add(uid)
        for mem in (node.get("setMembers") or []):
            if not isinstance(mem, dict):
                continue
            if mem.get("set") and (mem.get("setMembers") or []):
                mn, _ = _extract_concept_names(mem)
                _collect(mem, target, mn, str(mem.get("uuid") or ""), seen_uuids)
            else:
                target.append(_node_to_col(mem, sec_name, sec_uuid))

    if row_node is not live_tree:
        seen_h: Set[str] = {u for u in (form_uuid, row_uuid) if u}
        for mem in members:
            if mem is row_node or (row_uuid and mem.get("uuid") == row_uuid):
                continue
            if mem.get("set") and (mem.get("setMembers") or []):
                mn, _ = _extract_concept_names(mem)
                _collect(mem, header_fields, mn, str(mem.get("uuid") or ""), seen_h)
            else:
                header_fields.append(_node_to_col(mem, "", ""))

    _collect(row_node, columns, "", "", set())

    time_key = ""
    for col in columns:
        if col["datatype"] in ("Datetime", "Date"):
            time_key = col["key"]
            break

    return {
        "title": form_short or form_name,
        "formName": form_name,
        "formUuid": form_uuid,
        "rowSetName": row_name,
        "rowSetUuid": row_uuid,
        "timeColumnKey": time_key,
        "defaultOrientation": "flowsheet" if len(columns) > 8 else "rows",
        "headerFields": header_fields,
        "columns": columns,
    }


# ---------------------------------------------------------------------------
# Generic Interactive Tabular Dashboard Section + HTML Template + JS Directive
# ---------------------------------------------------------------------------
def build_generic_tabular_dashboard_section(
    schema: Dict[str, Any],
    *,
    section_key: Optional[str] = None,
    title: Optional[str] = None,
    display_order: int = 3,
) -> Dict[str, Dict[str, Any]]:
    """Build a Bahmni `clinical/dashboard.json` `type: "custom"` Full-Page section for `<imnid-tabular-form>`."""
    eff_title = (title or "").strip() or str(schema.get("title") or schema.get("formName") or "Tabular Form")
    toks = re.findall(r"[A-Za-z0-9]+", eff_title)
    auto_key = (toks[0].lower() + "".join(t.capitalize() for t in toks[1:]))[:40] + "Interactive" if toks else "tabularFormInteractive"
    sec_key = section_key or auto_key
    return {
        sec_key: {
            "title": eff_title,
            "type": "custom",
            "displayType": "Full-Page",
            "displayOrder": display_order,
            "config": {
                "title": eff_title,
                "template": "<imnid-tabular-form patient='patient' config='config' visit-uuid='visitUuid'></imnid-tabular-form>",
                "tableSchema": copy.deepcopy(schema),
            },
        }
    }


# Clean scoped CSS injected once into Bahmni Clinical so native `isTabular: true`
# tables in Consultation -> Observations scroll horizontally cleanly on their wrapper div,
# keep readable select/input widths, hide redundant comment clutter, and have crisp borders.
NATIVE_TABULAR_OBS_CSS = """
.observations-tab fieldset.leaf-observation-node > div {
  width: 100%;
  max-width: 100%;
  overflow-x: auto;
  overflow-y: visible;
  margin-bottom: 10px;
}
.observations-tab fieldset.leaf-observation-node > div > table {
  display: table !important;
  width: 100%;
  border-collapse: collapse;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  margin-bottom: 0;
}
.observations-tab fieldset.leaf-observation-node > div > table caption {
  display: table-caption;
  caption-side: top;
  font-size: 13px;
  font-weight: 700;
  color: #0f4c5c;
  padding: 6px 10px;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  border-bottom: none;
  text-align: left;
}
.observations-tab fieldset.leaf-observation-node > div > table thead tr th {
  background: #f8fafc !important;
  color: #0f172a !important;
  font-size: 11px !important;
  font-weight: 700 !important;
  border: 1px solid #cbd5e1 !important;
  padding: 6px 8px !important;
  min-width: 128px;
  vertical-align: middle !important;
  text-align: left !important;
  white-space: normal;
  line-height: 1.3;
}
.observations-tab fieldset.leaf-observation-node > div > table td {
  border: 1px solid #cbd5e1 !important;
  padding: 6px 7px !important;
  min-width: 128px;
  vertical-align: top !important;
  background: #ffffff !important;
}
.observations-tab fieldset.leaf-observation-node > div > table td .field-value,
.observations-tab fieldset.leaf-observation-node > div > table td input,
.observations-tab fieldset.leaf-observation-node > div > table td select,
.observations-tab fieldset.leaf-observation-node > div > table td textarea {
  width: 100% !important;
  max-width: 100% !important;
  min-width: 116px !important;
  box-sizing: border-box;
  float: none !important;
  margin: 0 !important;
}
.observations-tab fieldset.leaf-observation-node > div > table td .form-group,
.observations-tab fieldset.leaf-observation-node > div > table td .form-field {
  margin: 0 0 4px 0 !important;
  padding: 0 !important;
}
.observations-tab fieldset.leaf-observation-node > div > table td label.control-label {
  width: auto !important;
  float: none !important;
  display: block;
  text-align: left !important;
  font-size: 11px;
  margin-bottom: 3px;
}
.observations-tab fieldset.leaf-observation-node > div > table td .concept-set-description {
  display: none !important;
}
.observations-tab fieldset.leaf-observation-node > div > table td .comment-toggle {
  margin-top: 2px;
  padding: 2px 6px;
  height: auto;
}
.observations-tab fieldset.leaf-observation-node > div > table td:last-child .add-more-btn {
  white-space: nowrap;
}
""".strip()


def render_generic_tabular_html_template() -> str:
    """Return the complete HTML + scoped CSS view for `<imnid-tabular-form>`."""
    return """<div class="imnid-tab-root" ng-class="{'imnid-tab-busy': tab.loading || tab.saving}">
  <style>
    .imnid-tab-root {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
      color: #1e293b;
      background: #ffffff;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      padding: 12px 14px;
      font-size: 12px;
      line-height: 1.35;
    }
    .imnid-tab-topbar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      border-bottom: 2px solid #0f766e;
      padding-bottom: 8px;
      margin-bottom: 10px;
    }
    .imnid-tab-title { font-size: 16px; font-weight: 700; color: #0f4c5c; margin: 0; }
    .imnid-tab-subtitle { font-size: 11px; color: #475569; margin-top: 2px; }
    .imnid-tab-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .imnid-tab-btn {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 5px 10px;
      border-radius: 4px;
      border: 1px solid #cbd5e1;
      background: #f8fafc;
      color: #0f172a;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    .imnid-tab-btn:hover { background: #e2e8f0; }
    .imnid-tab-btn-primary { background: #0f766e; border-color: #0f766e; color: #ffffff; }
    .imnid-tab-btn-primary:hover { background: #115e59; }
    .imnid-tab-btn-danger { background: #fff1f2; border-color: #fda4af; color: #be123c; }
    .imnid-tab-btn[disabled] { opacity: 0.55; cursor: not-allowed; }
    .imnid-tab-banner { padding: 7px 10px; border-radius: 4px; margin-bottom: 8px; font-size: 12px; font-weight: 600; }
    .imnid-tab-banner-ok { background: #ecfdf5; border: 1px solid #6ee7b7; color: #065f46; }
    .imnid-tab-banner-err { background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; }
    .imnid-tab-header-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 6px 12px;
      padding: 8px 10px;
      background: #f8fafc;
      border: 1px solid #cbd5e1;
      border-radius: 4px;
      margin-bottom: 10px;
    }
    .imnid-tab-hf-label { font-size: 10px; font-weight: 700; text-transform: uppercase; color: #475569; }
    .imnid-tab-hf-val { font-size: 12px; font-weight: 600; color: #0f172a; margin-top: 1px; }
    .imnid-tab-wrap {
      width: 100%;
      overflow-x: auto;
      border: 1px solid #94a3b8;
      border-radius: 4px;
    }
    table.imnid-tab-table {
      width: 100%;
      border-collapse: collapse;
      background: #ffffff;
    }
    table.imnid-tab-table th, table.imnid-tab-table td {
      border: 1px solid #cbd5e1;
      padding: 5px 7px;
      font-size: 11.5px;
      vertical-align: middle;
      text-align: left;
    }
    .imnid-tab-root table.imnid-tab-table thead tr th {
      background: #0f766e !important;
      color: #ffffff !important;
      font-weight: 700 !important;
      white-space: nowrap;
      border-color: #0d9488 !important;
    }
    table.imnid-tab-table tbody tr:nth-child(even) td { background: #f8fafc; }
    table.imnid-tab-table tbody tr:hover td { background: #f0fdfa; }
    .imnid-tab-sticky-col {
      position: sticky;
      left: 0;
      z-index: 2;
      background: #f1f5f9 !important;
      font-weight: 700;
      color: #0f172a;
      min-width: 155px;
    }
    .imnid-tab-sec-hdr td {
      background: #e2e8f0 !important;
      color: #0f4c5c !important;
      font-weight: 800;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.4px;
    }
    .imnid-tab-cell-click { cursor: pointer; text-align: center !important; min-width: 86px; }
    .imnid-tab-cell-alert { background: #fee2e2 !important; color: #991b1b !important; font-weight: 800 !important; }
    .imnid-tab-alert-pill {
      display: inline-block;
      padding: 1px 5px;
      border: 1.5px solid #dc2626;
      border-radius: 999px;
      background: #ffffff;
      color: #b91c1c;
      font-weight: 800;
    }
    .imnid-tab-empty {
      padding: 20px 14px;
      text-align: center;
      color: #475569;
      background: #f8fafc;
      border: 1px dashed #94a3b8;
      border-radius: 4px;
    }
    .imnid-tab-modal-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.55);
      z-index: 9999;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 16px;
    }
    .imnid-tab-modal {
      background: #ffffff;
      border-radius: 8px;
      box-shadow: 0 20px 50px rgba(0, 0, 0, 0.28);
      width: 100%;
      max-width: 920px;
      max-height: 90vh;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .imnid-tab-root .imnid-tab-modal-hdr {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 10px 16px;
      background: #0f766e;
      color: #ffffff;
    }
    .imnid-tab-root .imnid-tab-modal-hdr h4 { margin: 0; font-size: 14px; font-weight: 700; color: #ffffff !important; }
    .imnid-tab-modal-body {
      padding: 14px 16px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .imnid-tab-modal-ftr {
      display: flex;
      justify-content: flex-end;
      gap: 8px;
      padding: 10px 16px;
      border-top: 1px solid #e2e8f0;
      background: #f8fafc;
    }
    .imnid-tab-fsec {
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      padding: 8px 10px;
      background: #ffffff;
    }
    .imnid-tab-fsec-title {
      font-size: 11px;
      font-weight: 800;
      text-transform: uppercase;
      color: #0f766e;
      margin-bottom: 8px;
      border-bottom: 1px solid #e2e8f0;
      padding-bottom: 4px;
    }
    .imnid-tab-fgrid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 8px 10px;
    }
    .imnid-tab-field label {
      display: block;
      font-size: 11px;
      font-weight: 600;
      color: #334155;
      margin-bottom: 3px;
    }
    .imnid-tab-field input, .imnid-tab-field select {
      width: 100%;
      box-sizing: border-box;
      padding: 5px 7px;
      border: 1px solid #94a3b8;
      border-radius: 4px;
      font-size: 12px;
      background: #ffffff;
      color: #0f172a;
    }
    .imnid-tab-field-alert input { border-color: #dc2626; background: #fef2f2; }
    @media print {
      .imnid-tab-actions, .imnid-tab-modal-backdrop { display: none !important; }
      .imnid-tab-root { border: none; padding: 0; }
    }
  </style>

  <div class="imnid-tab-topbar">
    <div>
      <h3 class="imnid-tab-title">{{tab.schema.title || tab.schema.formName}}</h3>
      <div class="imnid-tab-subtitle">
        Interactive Tabular Chart &bull; {{tab.entries.length}} entry(ies) recorded
        <span ng-if="tab.patientName">&bull; {{tab.patientName}}</span>
      </div>
    </div>
    <div class="imnid-tab-actions">
      <button type="button" class="imnid-tab-btn imnid-tab-btn-primary" ng-click="tab.openEntryModal(null)" ng-disabled="tab.loading || tab.saving">
        + Add Entry
      </button>
      <button type="button" class="imnid-tab-btn" ng-if="tab.schema.headerFields && tab.schema.headerFields.length > 0" ng-click="tab.openHeaderModal()" ng-disabled="tab.loading || tab.saving">
        Edit Header
      </button>
      <button type="button" class="imnid-tab-btn" ng-click="tab.toggleOrientation()">
        {{tab.orientation === 'flowsheet' ? 'Switch to Rows Table' : 'Switch to Flowsheet Grid'}}
      </button>
      <button type="button" class="imnid-tab-btn" ng-click="tab.reload()" ng-disabled="tab.loading">
        Refresh
      </button>
      <button type="button" class="imnid-tab-btn" ng-click="tab.printChart()">
        Print
      </button>
    </div>
  </div>

  <div class="imnid-tab-banner imnid-tab-banner-ok" ng-if="tab.statusMessage">{{tab.statusMessage}}</div>
  <div class="imnid-tab-banner imnid-tab-banner-err" ng-if="tab.errorMessage">{{tab.errorMessage}}</div>

  <!-- Optional Header Info -->
  <div class="imnid-tab-header-grid" ng-if="tab.schema.headerFields && tab.schema.headerFields.length > 0">
    <div ng-repeat="hf in tab.schema.headerFields track by hf.key">
      <div class="imnid-tab-hf-label">{{hf.shortName || hf.name}}</div>
      <div class="imnid-tab-hf-val">{{tab.headerDisplay[hf.key] || '-'}}</div>
    </div>
  </div>

  <!-- Empty state -->
  <div class="imnid-tab-empty" ng-if="!tab.loading && tab.entries.length === 0">
    No entries recorded yet for <strong>{{tab.schema.title || tab.schema.formName}}</strong>.
    Click <strong>+ Add Entry</strong> above (or record in Consultation &rarr; Observations) to populate this table.
  </div>

  <!-- VIEW 1: Flowsheet Grid (Parameters as Rows x Entries as Columns) -->
  <div class="imnid-tab-wrap" ng-if="tab.entries.length > 0 && tab.orientation === 'flowsheet'">
    <table class="imnid-tab-table">
      <thead>
        <tr>
          <th class="imnid-tab-sticky-col" style="background:#0f4c5c !important;color:#ffffff !important;">Parameter</th>
          <th ng-repeat="entry in tab.entries track by entry.uid" class="imnid-tab-cell-click"
              title="Click to edit entry #{{$index + 1}}" ng-click="tab.openEntryModal(entry)">
            #{{$index + 1}}<br/>
            <span style="font-weight:400;font-size:10px;">{{tab.formatEntryHeader(entry)}}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr ng-repeat-start="grp in tab.columnGroups track by grp.name" class="imnid-tab-sec-hdr" ng-if="grp.name">
          <td colspan="{{tab.entries.length + 1}}">{{grp.name}}</td>
        </tr>
        <tr ng-repeat="col in grp.columns track by col.key" ng-repeat-end="false">
          <td class="imnid-tab-sticky-col">
            {{col.shortName || col.name}}
            <span ng-if="col.units" style="color:#64748b;font-weight:400;">({{col.units}})</span>
          </td>
          <td ng-repeat="entry in tab.entries track by entry.uid"
              class="imnid-tab-cell-click"
              ng-class="{'imnid-tab-cell-alert': entry.alerts[col.key]}"
              title="{{entry.alerts[col.key] || 'Click to edit'}}"
              ng-click="tab.openEntryModal(entry)">
            <span ng-if="entry.display[col.key]" ng-class="{'imnid-tab-alert-pill': entry.alerts[col.key]}">
              {{entry.display[col.key]}}
            </span>
          </td>
        </tr>
        <tr ng-repeat-end ng-if="false"></tr>
      </tbody>
    </table>
  </div>

  <!-- VIEW 2: Spreadsheet Table (Entries as Rows x Parameters as Columns) -->
  <div class="imnid-tab-wrap" ng-if="tab.entries.length > 0 && tab.orientation !== 'flowsheet'">
    <table class="imnid-tab-table">
      <thead>
        <tr>
          <th style="width:44px;">#</th>
          <th>Recorded</th>
          <th ng-repeat="col in tab.schema.columns track by col.key">
            {{col.shortName || col.name}}
            <span ng-if="col.units" style="font-weight:400;opacity:0.85;">({{col.units}})</span>
          </th>
          <th style="width:74px;">Action</th>
        </tr>
      </thead>
      <tbody>
        <tr ng-repeat="entry in tab.entries track by entry.uid">
          <td style="font-weight:700;text-align:center;">{{$index + 1}}</td>
          <td style="white-space:nowrap;">{{tab.formatEntryHeader(entry)}}</td>
          <td ng-repeat="col in tab.schema.columns track by col.key"
              ng-class="{'imnid-tab-cell-alert': entry.alerts[col.key]}"
              title="{{entry.alerts[col.key] || ''}}">
            <span ng-if="entry.display[col.key]" ng-class="{'imnid-tab-alert-pill': entry.alerts[col.key]}">
              {{entry.display[col.key]}}
            </span>
          </td>
          <td>
            <button type="button" class="imnid-tab-btn" style="padding:2px 7px;font-size:11px;" ng-click="tab.openEntryModal(entry)">
              Edit
            </button>
          </td>
        </tr>
      </tbody>
    </table>
  </div>

  <!-- Add / Edit Entry Modal -->
  <div class="imnid-tab-modal-backdrop" ng-if="tab.showEntryModal">
    <div class="imnid-tab-modal">
      <div class="imnid-tab-modal-hdr">
        <h4>{{tab.draft.editingObsUuid ? 'Edit Entry — ' : 'Add Entry — '}}{{tab.schema.title || tab.schema.formName}}</h4>
        <button type="button" class="imnid-tab-btn" ng-click="tab.closeModals()">Close</button>
      </div>
      <div class="imnid-tab-modal-body">
        <div class="imnid-tab-fsec" ng-repeat="grp in tab.columnGroups track by grp.name">
          <div class="imnid-tab-fsec-title" ng-if="grp.name">{{grp.name}}</div>
          <div class="imnid-tab-fgrid">
            <div class="imnid-tab-field" ng-repeat="col in grp.columns track by col.key"
                 ng-class="{'imnid-tab-field-alert': tab.isDraftAlert(col)}">
              <label>
                {{col.shortName || col.name}}
                <span ng-if="col.units">({{col.units}})</span>
                <span ng-if="col.required" style="color:#dc2626;">*</span>
              </label>
              <input ng-if="col.datatype === 'Datetime'" type="datetime-local" ng-model="tab.draft.values[col.key]" />
              <input ng-if="col.datatype === 'Date'" type="date" ng-model="tab.draft.values[col.key]" />
              <input ng-if="col.datatype === 'Numeric'" type="number" step="{{col.allowDecimal ? '0.1' : 'any'}}" ng-model="tab.draft.values[col.key]" />
              <select ng-if="col.datatype === 'Coded'" ng-model="tab.draft.values[col.key]">
                <option value="">-- Select --</option>
                <option ng-repeat="ans in col.answers track by $index" value="{{ans.name}}">{{ans.shortName || ans.name}}</option>
              </select>
              <select ng-if="col.datatype === 'Boolean'" ng-model="tab.draft.values[col.key]">
                <option value="">-- Select --</option>
                <option value="true">Yes</option>
                <option value="false">No</option>
              </select>
              <input ng-if="col.datatype !== 'Datetime' && col.datatype !== 'Date' && col.datatype !== 'Numeric' && col.datatype !== 'Coded' && col.datatype !== 'Boolean'"
                     type="text" ng-model="tab.draft.values[col.key]" />
            </div>
          </div>
        </div>
      </div>
      <div class="imnid-tab-modal-ftr">
        <button type="button" class="imnid-tab-btn imnid-tab-btn-danger" ng-if="tab.draft.editingObsUuid"
                ng-click="tab.deleteEntry(tab.draft.editingObsUuid)" ng-disabled="tab.saving">
          Void Entry
        </button>
        <button type="button" class="imnid-tab-btn" ng-click="tab.closeModals()" ng-disabled="tab.saving">Cancel</button>
        <button type="button" class="imnid-tab-btn imnid-tab-btn-primary" ng-click="tab.saveEntry()" ng-disabled="tab.saving">
          {{tab.saving ? 'Saving...' : 'Save Entry'}}
        </button>
      </div>
    </div>
  </div>

  <!-- Optional Header Modal -->
  <div class="imnid-tab-modal-backdrop" ng-if="tab.showHeaderModal">
    <div class="imnid-tab-modal" style="max-width:680px;">
      <div class="imnid-tab-modal-hdr">
        <h4>Edit Header &mdash; {{tab.schema.title || tab.schema.formName}}</h4>
        <button type="button" class="imnid-tab-btn" ng-click="tab.closeModals()">Close</button>
      </div>
      <div class="imnid-tab-modal-body">
        <div class="imnid-tab-fgrid">
          <div class="imnid-tab-field" ng-repeat="hf in tab.schema.headerFields track by hf.key">
            <label>{{hf.shortName || hf.name}}<span ng-if="hf.units"> ({{hf.units}})</span></label>
            <input ng-if="hf.datatype === 'Datetime'" type="datetime-local" ng-model="tab.headerDraft[hf.key]" />
            <input ng-if="hf.datatype === 'Date'" type="date" ng-model="tab.headerDraft[hf.key]" />
            <input ng-if="hf.datatype === 'Numeric'" type="number" step="{{hf.allowDecimal ? '0.1' : 'any'}}" ng-model="tab.headerDraft[hf.key]" />
            <select ng-if="hf.datatype === 'Coded'" ng-model="tab.headerDraft[hf.key]">
              <option value="">-- Select --</option>
              <option ng-repeat="ans in hf.answers track by $index" value="{{ans.name}}">{{ans.shortName || ans.name}}</option>
            </select>
            <select ng-if="hf.datatype === 'Boolean'" ng-model="tab.headerDraft[hf.key]">
              <option value="">-- Select --</option>
              <option value="true">Yes</option>
              <option value="false">No</option>
            </select>
            <input ng-if="hf.datatype !== 'Datetime' && hf.datatype !== 'Date' && hf.datatype !== 'Numeric' && hf.datatype !== 'Coded' && hf.datatype !== 'Boolean'"
                   type="text" ng-model="tab.headerDraft[hf.key]" />
          </div>
        </div>
      </div>
      <div class="imnid-tab-modal-ftr">
        <button type="button" class="imnid-tab-btn" ng-click="tab.closeModals()" ng-disabled="tab.saving">Cancel</button>
        <button type="button" class="imnid-tab-btn imnid-tab-btn-primary" ng-click="tab.saveHeader()" ng-disabled="tab.saving">
          {{tab.saving ? 'Saving...' : 'Save Header'}}
        </button>
      </div>
    </div>
  </div>
</div>
"""


def render_generic_tabular_control_block(template_version: Optional[str] = None) -> str:
    """Return the self-contained, marker-wrapped AngularJS directive JS block for `<imnid-tabular-form>`."""
    ver = template_version or datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    tpl_json = json.dumps(render_generic_tabular_html_template(), ensure_ascii=False)
    css_json = json.dumps(NATIVE_TABULAR_OBS_CSS, ensure_ascii=False)
    return f"""{TABULAR_CONTROL_START_MARKER}
;(function () {{
    'use strict';

    var IMNID_TABULAR_VERSION = {json.dumps(ver)};
    var IMNID_TABULAR_TEMPLATE_HTML = {tpl_json};
    var IMNID_NATIVE_TABULAR_OBS_CSS = {css_json};

    // Inject crisp horizontal-scroll styling once for Bahmni native Observations isTabular tables
    if (typeof document !== 'undefined' && document.head && !document.getElementById('imnid-tabular-obs-css')) {{
        var st = document.createElement('style');
        st.id = 'imnid-tabular-obs-css';
        st.type = 'text/css';
        st.appendChild(document.createTextNode(IMNID_NATIVE_TABULAR_OBS_CSS));
        document.head.appendChild(st);
    }}

    function normStr(s) {{
        return String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
    }}

    function pad2(n) {{
        return (n < 10 ? '0' : '') + n;
    }}

    function toLocalDatetimeModel(v) {{
        // AngularJS 1.4.x <input type="datetime-local"> requires a Date instance (seconds/ms = 0), NOT a string!
        if (!v) return null;
        var d = (v instanceof Date) ? new Date(v.getTime()) : new Date(v);
        if (isNaN(d.getTime())) return null;
        d.setSeconds(0, 0);
        return d;
    }}

    function toDateModel(v) {{
        // AngularJS 1.4.x <input type="date"> requires a Date instance (local midnight), NOT a string!
        if (!v) return null;
        if (typeof v === 'string') {{
            var m = v.trim().match(/^(\\d{{4}})-(\\d{{2}})-(\\d{{2}})/);
            if (m) return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 0, 0, 0, 0);
        }}
        var d = (v instanceof Date) ? new Date(v.getTime()) : new Date(v);
        if (isNaN(d.getTime())) return null;
        return new Date(d.getFullYear(), d.getMonth(), d.getDate(), 0, 0, 0, 0);
    }}

    function toDateInput(v) {{
        if (!v) return '';
        if (typeof v === 'string' && /^\\d{{4}}-\\d{{2}}-\\d{{2}}/.test(v.trim())) {{
            return v.trim().slice(0, 10);
        }}
        var d = (v instanceof Date) ? v : new Date(v);
        if (isNaN(d.getTime())) return '';
        return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
    }}

    function toOpenmrsDatetime(v) {{
        if (!v) return null;
        var d = (v instanceof Date) ? v : new Date(v);
        if (isNaN(d.getTime())) return null;
        return d.toISOString().replace('Z', '+0000');
    }}

    function formatDisplayVal(col, rawVal) {{
        if (rawVal === undefined || rawVal === null || rawVal === '') return '';
        if (col.datatype === 'Boolean') {{
            if (rawVal === true || rawVal === 'true') return 'Yes';
            if (rawVal === false || rawVal === 'false') return 'No';
            return String(rawVal);
        }}
        if (col.datatype === 'Date') {{
            return toDateInput(rawVal) || String(rawVal);
        }}
        if (col.datatype === 'Datetime') {{
            var d = new Date(rawVal);
            if (!isNaN(d.getTime())) {{
                return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) +
                    ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
            }}
            return String(rawVal);
        }}
        if (col.datatype === 'Coded' && Array.isArray(col.answers)) {{
            var n = normStr(rawVal);
            for (var i = 0; i < col.answers.length; i++) {{
                var a = col.answers[i];
                if (normStr(a.name) === n || (a.uuid && normStr(a.uuid) === n)) {{
                    return a.shortName || a.name;
                }}
            }}
        }}
        return String(rawVal);
    }}

    function evaluateColumnAlert(col, rawVal) {{
        if (!col || col.datatype !== 'Numeric') return '';
        if (rawVal === undefined || rawVal === null || rawVal === '') return '';
        var num = Number(rawVal);
        if (isNaN(num)) return '';
        if (col.lowNormal !== undefined && col.lowNormal !== null && num < Number(col.lowNormal)) {{
            return (col.shortName || col.name) + ' low (<' + col.lowNormal + '): ' + num;
        }}
        if (col.hiNormal !== undefined && col.hiNormal !== null && num > Number(col.hiNormal)) {{
            return (col.shortName || col.name) + ' high (>' + col.hiNormal + '): ' + num;
        }}
        return '';
    }}

    function buildColumnLookup(schema) {{
        var byUuid = {{}};
        var byName = {{}};
        function reg(list, bucket) {{
            (list || []).forEach(function (c) {{
                var item = {{ col: c, bucket: bucket }};
                if (c.uuid) byUuid[normStr(c.uuid)] = item;
                if (c.name) byName[normStr(c.name)] = item;
                if (c.shortName && !byName[normStr(c.shortName)]) byName[normStr(c.shortName)] = item;
            }});
        }}
        reg(schema.columns, 'col');
        reg(schema.headerFields, 'header');
        return {{ byUuid: byUuid, byName: byName }};
    }}

    function matchConcept(obj, targetUuid, targetName) {{
        if (!obj) return false;
        if (targetUuid && obj.uuid && normStr(obj.uuid) === normStr(targetUuid)) return true;
        var nm = (obj.name && typeof obj.name === 'object') ? obj.name.name : (obj.name || obj.display || '');
        if (targetName && nm && normStr(nm) === normStr(targetName)) return true;
        return false;
    }}

    function lookupColumn(conceptObj, lookup) {{
        if (!conceptObj) return null;
        if (conceptObj.uuid && lookup.byUuid[normStr(conceptObj.uuid)]) {{
            return lookup.byUuid[normStr(conceptObj.uuid)];
        }}
        var nm = (conceptObj.name && typeof conceptObj.name === 'object') ? conceptObj.name.name : (conceptObj.name || conceptObj.display || '');
        if (nm && lookup.byName[normStr(nm)]) {{
            return lookup.byName[normStr(nm)];
        }}
        return null;
    }}

    function extractObsVal(obs, col) {{
        var v = obs.value;
        if (v === undefined || v === null || v === '') return null;
        if (typeof v === 'object') {{
            var vName = (v.name && typeof v.name === 'object') ? v.name.name : (v.name || v.display || '');
            if (col && col.datatype === 'Coded' && Array.isArray(col.answers)) {{
                for (var i = 0; i < col.answers.length; i++) {{
                    var a = col.answers[i];
                    if ((a.uuid && v.uuid && normStr(a.uuid) === normStr(v.uuid)) ||
                        (a.name && vName && normStr(a.name) === normStr(vName))) {{
                        return a.name;
                    }}
                }}
            }}
            return vName || v.uuid || '';
        }}
        if (col && col.datatype === 'Boolean') {{
            return (v === true || v === 'true') ? 'true' : 'false';
        }}
        return v;
    }}

    function parseObsTreeToTabularData(obsList, schema) {{
        var lookup = buildColumnLookup(schema || {{}});
        var headerValues = {{}};
        var headerDisplay = {{}};
        var headerObsUuids = {{}};
        var entries = [];
        var sameFormAndRow = normStr(schema.formName) === normStr(schema.rowSetName) ||
            (schema.formUuid && schema.rowSetUuid && normStr(schema.formUuid) === normStr(schema.rowSetUuid));

        function collectEntryLeaves(node, targetValues) {{
            if (!node || node.voided) return;
            var gms = node.groupMembers || [];
            if (gms.length > 0) {{
                for (var i = 0; i < gms.length; i++) collectEntryLeaves(gms[i], targetValues);
                return;
            }}
            var found = lookupColumn(node.concept, lookup);
            if (!found || found.bucket !== 'col') return;
            var val = extractObsVal(node, found.col);
            if (val !== null && val !== undefined && val !== '') {{
                targetValues[found.col.key] = val;
            }}
        }}

        function pushEntryFromNode(node, encUuid) {{
            var vals = {{}};
            collectEntryLeaves(node, vals);
            if (Object.keys(vals).length === 0) return;
            var tsRaw = (schema.timeColumnKey && vals[schema.timeColumnKey]) || node.obsDatetime || '';
            var dt = tsRaw ? new Date(tsRaw) : null;
            var ms = (dt && !isNaN(dt.getTime())) ? dt.getTime() : 0;
            var disp = {{}};
            var alerts = {{}};
            (schema.columns || []).forEach(function (col) {{
                var rv = vals[col.key];
                if (rv !== undefined && rv !== null && rv !== '') {{
                    disp[col.key] = formatDisplayVal(col, rv);
                    var al = evaluateColumnAlert(col, rv);
                    if (al) alerts[col.key] = al;
                }}
            }});
            entries.push({{
                uid: node.uuid || ('row_' + entries.length),
                obsUuid: node.uuid || null,
                encounterUuid: (node.encounter && node.encounter.uuid) || encUuid || null,
                obsDatetime: tsRaw || node.obsDatetime || '',
                obsTimeMs: ms,
                values: vals,
                display: disp,
                alerts: alerts
            }});
        }}

        function collectHeaderLeaf(node) {{
            if (!node || node.voided) return;
            var gms = node.groupMembers || [];
            if (gms.length > 0) {{
                for (var i = 0; i < gms.length; i++) collectHeaderLeaf(gms[i]);
                return;
            }}
            var found = lookupColumn(node.concept, lookup);
            if (!found || found.bucket !== 'header') return;
            var val = extractObsVal(node, found.col);
            if (val !== null && val !== undefined && val !== '') {{
                headerValues[found.col.key] = val;
                headerDisplay[found.col.key] = formatDisplayVal(found.col, val);
                if (node.uuid) headerObsUuids[found.col.key] = node.uuid;
            }}
        }}

        function visitNode(node, encUuid) {{
            if (!node || node.voided) return;
            var effEnc = (node.encounter && node.encounter.uuid) || encUuid || null;
            if (!sameFormAndRow && matchConcept(node.concept, schema.rowSetUuid, schema.rowSetName)) {{
                pushEntryFromNode(node, effEnc);
                return;
            }}
            if (matchConcept(node.concept, schema.formUuid, schema.formName)) {{
                var gms = node.groupMembers || [];
                if (sameFormAndRow) {{
                    pushEntryFromNode(node, effEnc);
                    return;
                }}
                var foundRowChild = false;
                for (var i = 0; i < gms.length; i++) {{
                    if (matchConcept(gms[i].concept, schema.rowSetUuid, schema.rowSetName)) {{
                        foundRowChild = true;
                        pushEntryFromNode(gms[i], effEnc);
                    }} else {{
                        collectHeaderLeaf(gms[i]);
                    }}
                }}
                if (!foundRowChild && gms.length > 0) {{
                    pushEntryFromNode(node, effEnc);
                }}
                return;
            }}
            if (matchConcept(node.concept, schema.rowSetUuid, schema.rowSetName)) {{
                pushEntryFromNode(node, effEnc);
                return;
            }}
            collectHeaderLeaf(node);
        }}

        (obsList || []).forEach(function (o) {{ visitNode(o, null); }});
        entries.sort(function (a, b) {{ return (a.obsTimeMs || 0) - (b.obsTimeMs || 0); }});

        return {{
            headerValues: headerValues,
            headerDisplay: headerDisplay,
            headerObsUuids: headerObsUuids,
            entries: entries
        }};
    }}

    if (typeof globalThis !== 'undefined') {{
        globalThis.__IMNID_TABULAR_ENGINE__ = {{
            version: IMNID_TABULAR_VERSION,
            evaluateColumnAlert: evaluateColumnAlert,
            formatDisplayVal: formatDisplayVal,
            parseObsTreeToTabularData: parseObsTreeToTabularData
        }};
    }}

    if (typeof angular === 'undefined') return;

    var mod;
    try {{
        mod = angular.module('bahmni.common.displaycontrol.custom');
    }} catch (e) {{
        mod = angular.module('bahmni.common.displaycontrol.custom', []);
    }}

    mod.directive('imnidTabularForm', ['$http', '$q', '$window', '$location', function ($http, $q, $window, $location) {{
        return {{
            restrict: 'E',
            scope: {{
                patient: '=?',
                config: '=?',
                visitUuid: '=?'
            }},
            template: IMNID_TABULAR_TEMPLATE_HTML,
            link: function (scope) {{
                var cfg = scope.config || (scope.$parent && scope.$parent.config) ||
                    (scope.$parent && scope.$parent.section && scope.$parent.section.config) || {{}};
                var schema = angular.copy(cfg.tableSchema || {{ title: cfg.title || 'Tabular Form', columns: [], headerFields: [] }});

                // Group columns by section (preserving order)
                var colGroups = [];
                var grpIndex = {{}};
                (schema.columns || []).forEach(function (col) {{
                    var sname = col.section || '';
                    if (grpIndex[sname] === undefined) {{
                        grpIndex[sname] = colGroups.length;
                        colGroups.push({{ name: sname, uuid: col.sectionUuid || '', columns: [] }});
                    }}
                    colGroups[grpIndex[sname]].columns.push(col);
                }});

                var ctrl = {{
                    schema: schema,
                    columnGroups: colGroups,
                    orientation: schema.defaultOrientation || 'rows',
                    loading: false,
                    saving: false,
                    statusMessage: '',
                    errorMessage: '',
                    patientName: '',
                    entries: [],
                    headerValues: {{}},
                    headerDisplay: {{}},
                    headerObsUuids: {{}},
                    showEntryModal: false,
                    showHeaderModal: false,
                    draft: {{ editingObsUuid: null, values: {{}} }},
                    headerDraft: {{}},
                    uuidsResolved: false
                }};

                function getPatientUuid() {{
                    if (scope.patient && scope.patient.uuid) return scope.patient.uuid;
                    if (scope.$parent && scope.$parent.patient && scope.$parent.patient.uuid) return scope.$parent.patient.uuid;
                    var path = ($location && $location.path ? $location.path() : '') || ($window.location && $window.location.hash) || '';
                    var m = path.match(/patient\\/([0-9a-f-]{{36}})/i);
                    return m ? m[1] : null;
                }}

                function getPatientDisplay() {{
                    var p = scope.patient || (scope.$parent && scope.$parent.patient);
                    if (!p) return '';
                    return p.name || p.fullName || ((p.givenName || '') + ' ' + (p.familyName || '')).trim() || p.identifier || '';
                }}

                function getVisitUuid() {{
                    return scope.visitUuid || (scope.$parent && scope.$parent.visitUuid) || null;
                }}

                function lookupConceptByName(name) {{
                    return $http.get('/openmrs/ws/rest/v1/concept', {{
                        params: {{ q: name, v: 'custom:(uuid,display,name:(name),names:(name,conceptNameType),answers:(uuid,display,name:(name),names:(name,conceptNameType)))' }}
                    }}).then(function (res) {{
                        var list = (res && res.data && res.data.results) || [];
                        var target = normStr(name);
                        for (var i = 0; i < list.length; i++) {{
                            var c = list[i];
                            var cn = (c.name && c.name.name) || c.display || '';
                            if (normStr(cn) === target) return c;
                        }}
                        return list[0] || null;
                    }}, function () {{ return null; }});
                }}

                function ensureUuidsResolved() {{
                    if (ctrl.uuidsResolved && schema.formUuid && schema.rowSetUuid) {{
                        return $q.when(true);
                    }}
                    var tasks = [];
                    if (!schema.formUuid && schema.formName) {{
                        tasks.push(lookupConceptByName(schema.formName).then(function (c) {{
                            if (c && c.uuid) schema.formUuid = c.uuid;
                        }}));
                    }}
                    if (!schema.rowSetUuid && schema.rowSetName) {{
                        tasks.push(lookupConceptByName(schema.rowSetName).then(function (c) {{
                            if (c && c.uuid) schema.rowSetUuid = c.uuid;
                        }}));
                    }}
                    var allFields = (schema.columns || []).concat(schema.headerFields || []);
                    allFields.forEach(function (col) {{
                        if (!col.uuid && col.name) {{
                            tasks.push(lookupConceptByName(col.name).then(function (c) {{
                                if (c && c.uuid) {{
                                    col.uuid = c.uuid;
                                    if (col.datatype === 'Coded' && Array.isArray(c.answers) && c.answers.length) {{
                                        var byN = {{}};
                                        c.answers.forEach(function (a) {{
                                            var an = (a.name && a.name.name) || a.display || '';
                                            if (an) byN[normStr(an)] = a.uuid;
                                        }});
                                        (col.answers || []).forEach(function (ca) {{
                                            if (!ca.uuid && byN[normStr(ca.name)]) ca.uuid = byN[normStr(ca.name)];
                                        }});
                                    }}
                                }}
                            }}));
                        }}
                    }});
                    return $q.all(tasks).then(function () {{
                        ctrl.uuidsResolved = true;
                        return true;
                    }});
                }}

                ctrl.toggleOrientation = function () {{
                    ctrl.orientation = (ctrl.orientation === 'flowsheet') ? 'rows' : 'flowsheet';
                }};

                ctrl.formatEntryHeader = function (entry) {{
                    if (!entry || !entry.obsDatetime) return '';
                    var d = new Date(entry.obsDatetime);
                    if (isNaN(d.getTime())) return String(entry.obsDatetime).slice(0, 16);
                    return pad2(d.getDate()) + '/' + pad2(d.getMonth() + 1) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
                }};

                ctrl.isDraftAlert = function (col) {{
                    return Boolean(evaluateColumnAlert(col, ctrl.draft.values[col.key]));
                }};

                ctrl.reload = function () {{
                    var patUuid = getPatientUuid();
                    ctrl.patientName = getPatientDisplay();
                    if (!patUuid) {{
                        ctrl.errorMessage = 'Patient context not available yet.';
                        return;
                    }}
                    ctrl.loading = true;
                    ctrl.errorMessage = '';
                    ensureUuidsResolved().then(function () {{
                        var customRep = 'custom:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value,encounter:(uuid,encounterDatetime),groupMembers:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value,groupMembers:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value,groupMembers:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value))))';
                        var reqs = [];
                        if (schema.formUuid) {{
                            reqs.push($http.get('/openmrs/ws/rest/v1/obs', {{ params: {{ patient: patUuid, concept: schema.formUuid, v: customRep }} }}));
                        }}
                        if (schema.rowSetUuid && schema.rowSetUuid !== schema.formUuid) {{
                            reqs.push($http.get('/openmrs/ws/rest/v1/obs', {{ params: {{ patient: patUuid, concept: schema.rowSetUuid, v: customRep }} }}));
                        }}
                        if (!reqs.length) {{
                            ctrl.errorMessage = 'Concept UUIDs for ' + (schema.formName || 'form') + ' were not found on this server.';
                            return $q.when([]);
                        }}
                        return $q.all(reqs);
                    }}).then(function (responses) {{
                        var combined = [];
                        var seen = {{}};
                        (responses || []).forEach(function (resp) {{
                            var list = (resp && resp.data && resp.data.results) || [];
                            list.forEach(function (o) {{
                                if (o && o.uuid && !seen[o.uuid]) {{
                                    seen[o.uuid] = true;
                                    combined.push(o);
                                }}
                                (o && o.groupMembers || []).forEach(function (gm) {{
                                    if (gm && gm.uuid) seen[gm.uuid] = true;
                                }});
                            }});
                        }});
                        var parsed = parseObsTreeToTabularData(combined, schema);
                        ctrl.headerValues = parsed.headerValues;
                        ctrl.headerDisplay = parsed.headerDisplay;
                        ctrl.headerObsUuids = parsed.headerObsUuids;
                        ctrl.entries = parsed.entries;
                    }}, function (err) {{
                        ctrl.errorMessage = 'Failed to load observations: ' + ((err && err.data && err.data.error && err.data.error.message) || (err && err.statusText) || 'HTTP error');
                    }}).finally(function () {{
                        ctrl.loading = false;
                    }});
                }};

                ctrl.openEntryModal = function (entry) {{
                    ctrl.statusMessage = '';
                    ctrl.errorMessage = '';
                    var vals = {{}};
                    (schema.columns || []).forEach(function (col) {{
                        var raw = entry && entry.values ? entry.values[col.key] : undefined;
                        if (raw !== undefined && raw !== null && raw !== '') {{
                            if (col.datatype === 'Datetime') vals[col.key] = toLocalDatetimeModel(raw);
                            else if (col.datatype === 'Date') vals[col.key] = toDateModel(raw);
                            else if (col.datatype === 'Numeric') vals[col.key] = Number(raw);
                            else vals[col.key] = String(raw);
                        }} else if (!entry && col.key === schema.timeColumnKey) {{
                            vals[col.key] = col.datatype === 'Date' ? toDateModel(new Date()) : toLocalDatetimeModel(new Date());
                        }} else {{
                            vals[col.key] = (col.datatype === 'Datetime' || col.datatype === 'Date') ? null : '';
                        }}
                    }});
                    ctrl.draft = {{
                        editingObsUuid: entry ? entry.obsUuid : null,
                        values: vals
                    }};
                    ctrl.showEntryModal = true;
                }};

                ctrl.openHeaderModal = function () {{
                    ctrl.statusMessage = '';
                    ctrl.errorMessage = '';
                    var hd = {{}};
                    (schema.headerFields || []).forEach(function (hf) {{
                        var raw = ctrl.headerValues[hf.key];
                        if (raw !== undefined && raw !== null && raw !== '') {{
                            if (hf.datatype === 'Datetime') hd[hf.key] = toLocalDatetimeModel(raw);
                            else if (hf.datatype === 'Date') hd[hf.key] = toDateModel(raw);
                            else if (hf.datatype === 'Numeric') hd[hf.key] = Number(raw);
                            else hd[hf.key] = String(raw);
                        }} else {{
                            hd[hf.key] = (hf.datatype === 'Datetime' || hf.datatype === 'Date') ? null : '';
                        }}
                    }});
                    ctrl.headerDraft = hd;
                    ctrl.showHeaderModal = true;
                }};

                ctrl.closeModals = function () {{
                    ctrl.showEntryModal = false;
                    ctrl.showHeaderModal = false;
                }};

                function resolveEncounterContext(patUuid) {{
                    return $q.all([
                        $http.get('/openmrs/ws/rest/v1/session'),
                        $http.get('/openmrs/ws/rest/v1/encountertype'),
                        $http.get('/openmrs/ws/rest/v1/visit', {{ params: {{ patient: patUuid, includeInactive: false, v: 'custom:(uuid,location:(uuid),encounters:(uuid,encounterType:(uuid,display)))' }} }})
                    ]).then(function (res) {{
                        var sess = (res[0] && res[0].data) || {{}};
                        var etList = (res[1] && res[1].data && res[1].data.results) || [];
                        var vList = (res[2] && res[2].data && res[2].data.results) || [];
                        var activeVisit = vList[0] || null;
                        var locUuid = (sess.sessionLocation && sess.sessionLocation.uuid) ||
                            (activeVisit && activeVisit.location && activeVisit.location.uuid) || null;
                        var etUuid = null;
                        for (var i = 0; i < etList.length; i++) {{
                            if (/consultation/i.test(etList[i].display || etList[i].name || '')) {{
                                etUuid = etList[i].uuid;
                                break;
                            }}
                        }}
                        if (!etUuid && etList.length) etUuid = etList[0].uuid;
                        var existingEncUuid = null;
                        if (activeVisit && activeVisit.encounters && activeVisit.encounters.length) {{
                            for (var j = 0; j < activeVisit.encounters.length; j++) {{
                                var enc = activeVisit.encounters[j];
                                if (enc.encounterType && enc.encounterType.uuid === etUuid) {{
                                    existingEncUuid = enc.uuid;
                                    break;
                                }}
                            }}
                            if (!existingEncUuid) existingEncUuid = activeVisit.encounters[0].uuid;
                        }}
                        return {{
                            visitUuid: getVisitUuid() || (activeVisit && activeVisit.uuid) || null,
                            locationUuid: locUuid,
                            encounterTypeUuid: etUuid,
                            existingEncounterUuid: existingEncUuid
                        }};
                    }});
                }}

                function buildLeafObs(patUuid, obsDt, col, rawVal) {{
                    if (rawVal === undefined || rawVal === null || rawVal === '') return null;
                    if (!col || !col.uuid) return null;
                    var finalVal = rawVal;
                    if (col.datatype === 'Datetime') {{
                        finalVal = toOpenmrsDatetime(rawVal);
                        if (!finalVal) return null;
                    }} else if (col.datatype === 'Date') {{
                        finalVal = toDateInput(rawVal);
                        if (!finalVal) return null;
                    }} else if (col.datatype === 'Numeric') {{
                        finalVal = Number(rawVal);
                        if (isNaN(finalVal)) return null;
                    }} else if (col.datatype === 'Boolean') {{
                        finalVal = (rawVal === true || rawVal === 'true');
                    }} else if (col.datatype === 'Coded') {{
                        var ansUuid = null;
                        var target = normStr(rawVal);
                        (col.answers || []).forEach(function (a) {{
                            if (normStr(a.name) === target || (a.uuid && normStr(a.uuid) === target)) {{
                                ansUuid = a.uuid;
                            }}
                        }});
                        if (!ansUuid) return null;
                        finalVal = ansUuid;
                    }}
                    return {{
                        person: patUuid,
                        obsDatetime: obsDt,
                        concept: col.uuid,
                        value: finalVal
                    }};
                }}

                ctrl.saveEntry = function () {{
                    var patUuid = getPatientUuid();
                    if (!patUuid) return;
                    ctrl.saving = true;
                    ctrl.errorMessage = '';

                    ensureUuidsResolved().then(function () {{
                        var rawTime = schema.timeColumnKey ? ctrl.draft.values[schema.timeColumnKey] : null;
                        var obsDt = toOpenmrsDatetime(rawTime) || toOpenmrsDatetime(new Date());

                        var rowMembers = [];
                        colGroups.forEach(function (grp) {{
                            var leaves = [];
                            grp.columns.forEach(function (col) {{
                                var ob = buildLeafObs(patUuid, obsDt, col, ctrl.draft.values[col.key]);
                                if (ob) leaves.push(ob);
                            }});
                            if (!leaves.length) return;
                            if (grp.name && grp.uuid) {{
                                rowMembers.push({{
                                    person: patUuid,
                                    obsDatetime: obsDt,
                                    concept: grp.uuid,
                                    groupMembers: leaves
                                }});
                            }} else {{
                                rowMembers = rowMembers.concat(leaves);
                            }}
                        }});

                        if (!rowMembers.length) {{
                            return $q.reject({{ data: {{ error: {{ message: 'Please enter at least one field value.' }} }} }});
                        }}

                        var sameFormAndRow = !schema.rowSetUuid || schema.rowSetUuid === schema.formUuid;
                        var topObs = sameFormAndRow
                            ? {{ person: patUuid, obsDatetime: obsDt, concept: schema.formUuid, groupMembers: rowMembers }}
                            : {{
                                person: patUuid,
                                obsDatetime: obsDt,
                                concept: schema.formUuid,
                                groupMembers: [{{
                                    person: patUuid,
                                    obsDatetime: obsDt,
                                    concept: schema.rowSetUuid,
                                    groupMembers: rowMembers
                                }}]
                            }};

                        var voidP = ctrl.draft.editingObsUuid
                            ? $http.delete('/openmrs/ws/rest/v1/obs/' + ctrl.draft.editingObsUuid + '?reason=Updated+in+Tabular+Chart')
                            : $q.when(null);

                        return voidP.then(function () {{
                            return resolveEncounterContext(patUuid);
                        }}).then(function (ectx) {{
                            if (ectx.existingEncounterUuid) {{
                                topObs.encounter = ectx.existingEncounterUuid;
                                return $http.post('/openmrs/ws/rest/v1/obs', topObs);
                            }}
                            var encPayload = {{
                                patient: patUuid,
                                encounterDatetime: obsDt,
                                obs: [topObs]
                            }};
                            if (ectx.encounterTypeUuid) encPayload.encounterType = ectx.encounterTypeUuid;
                            if (ectx.locationUuid) encPayload.location = ectx.locationUuid;
                            if (ectx.visitUuid) encPayload.visit = ectx.visitUuid;
                            return $http.post('/openmrs/ws/rest/v1/encounter', encPayload);
                        }});
                    }}).then(function () {{
                        ctrl.showEntryModal = false;
                        ctrl.statusMessage = 'Entry saved to OpenMRS.';
                        ctrl.reload();
                    }}, function (err) {{
                        ctrl.errorMessage = 'Could not save entry: ' + ((err && err.data && err.data.error && err.data.error.message) || (err && err.statusText) || 'HTTP error');
                    }}).finally(function () {{
                        ctrl.saving = false;
                    }});
                }};

                ctrl.deleteEntry = function (obsUuid) {{
                    if (!obsUuid) return;
                    ctrl.saving = true;
                    ctrl.errorMessage = '';
                    $http.delete('/openmrs/ws/rest/v1/obs/' + obsUuid + '?reason=Removed+in+Tabular+Chart').then(function () {{
                        ctrl.showEntryModal = false;
                        ctrl.statusMessage = 'Entry voided.';
                        ctrl.reload();
                    }}, function (err) {{
                        ctrl.errorMessage = 'Could not void entry: ' + ((err && err.data && err.data.error && err.data.error.message) || 'HTTP error');
                    }}).finally(function () {{
                        ctrl.saving = false;
                    }});
                }};

                ctrl.saveHeader = function () {{
                    var patUuid = getPatientUuid();
                    if (!patUuid) return;
                    ctrl.saving = true;
                    ctrl.errorMessage = '';
                    var obsDt = toOpenmrsDatetime(new Date());
                    var headerObs = [];
                    (schema.headerFields || []).forEach(function (hf) {{
                        var ob = buildLeafObs(patUuid, obsDt, hf, ctrl.headerDraft[hf.key]);
                        if (ob) headerObs.push(ob);
                    }});
                    if (!headerObs.length) {{
                        ctrl.showHeaderModal = false;
                        ctrl.saving = false;
                        return;
                    }}
                    var voidReqs = Object.keys(ctrl.headerObsUuids || {{}}).map(function (hk) {{
                        return $http.delete('/openmrs/ws/rest/v1/obs/' + ctrl.headerObsUuids[hk] + '?reason=Updated+Header');
                    }});
                    $q.all(voidReqs).then(function () {{
                        return resolveEncounterContext(patUuid);
                    }}).then(function (ectx) {{
                        var rootGroup = {{ person: patUuid, obsDatetime: obsDt, concept: schema.formUuid, groupMembers: headerObs }};
                        if (ectx.existingEncounterUuid) {{
                            rootGroup.encounter = ectx.existingEncounterUuid;
                            return $http.post('/openmrs/ws/rest/v1/obs', rootGroup);
                        }}
                        var encPayload = {{ patient: patUuid, encounterDatetime: obsDt, obs: [rootGroup] }};
                        if (ectx.encounterTypeUuid) encPayload.encounterType = ectx.encounterTypeUuid;
                        if (ectx.locationUuid) encPayload.location = ectx.locationUuid;
                        if (ectx.visitUuid) encPayload.visit = ectx.visitUuid;
                        return $http.post('/openmrs/ws/rest/v1/encounter', encPayload);
                    }}).then(function () {{
                        ctrl.showHeaderModal = false;
                        ctrl.statusMessage = 'Header saved.';
                        ctrl.reload();
                    }}, function (err) {{
                        ctrl.errorMessage = 'Could not save header: ' + ((err && err.data && err.data.error && err.data.error.message) || 'HTTP error');
                    }}).finally(function () {{
                        ctrl.saving = false;
                    }});
                }};

                ctrl.printChart = function () {{ $window.print(); }};

                scope.tab = ctrl;
                ctrl.reload();
            }}
        }};
    }}]);
}})();
{TABULAR_CONTROL_END_MARKER}
"""


def merge_tabular_custom_control_js(
    existing_js: Optional[str],
    template_version: Optional[str] = None,
) -> Tuple[str, str]:
    """Idempotently merge the generalized `<imnid-tabular-form>` directive + native table CSS into
    `customDisplayControl/js/customControl.js`, preserving ALL existing hospital code AND WHO LCG code."""
    block = render_generic_tabular_control_block(template_version=template_version)
    if not existing_js or not existing_js.strip():
        return "'use strict';\n\n" + block, "CREATED"

    cleaned = existing_js.lstrip("\ufeff")
    pattern = re.compile(
        re.escape(TABULAR_CONTROL_START_MARKER) + r".*?" + re.escape(TABULAR_CONTROL_END_MARKER) + r"\s*",
        re.S,
    )
    if pattern.search(cleaned):
        updated = pattern.sub(lambda _m: block, cleaned, count=1)
        if not updated.endswith("\n"):
            updated += "\n"
        return updated, "UPDATED"

    return cleaned.rstrip("\n") + "\n\n" + block, "ADDED"


# ---------------------------------------------------------------------------
# Generic Bahmni Forms 2.0 (Form Builder) Import Bundle + Auto-Publisher
# ---------------------------------------------------------------------------
def _f2_tkey(label: str, cid: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", (label or "FIELD").upper()).strip("_") or "FIELD"
    return f"{slug}_{cid}"


def wrap_forms2_import_envelope(
    inner_form_json: Dict[str, Any],
    labels_en: Dict[str, str],
    concepts_en: Optional[Dict[str, str]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Wrap an inner Forms 2.0 definition in the EXACT `{formJson, translations}` envelope
    expected by Bahmni `/implementer-interface` Form Builder's Import button (`FormBuilder.jsx`)."""
    safe_name = sanitize_forms2_name(inner_form_json.get("name") or "Tabular Form")
    inner_copy = copy.deepcopy(inner_form_json)
    inner_copy["name"] = safe_name
    inner_copy.setdefault("formDefVersion", 2.0)
    inner_copy.setdefault("version", "1")
    inner_copy.setdefault("defaultLocale", "en")

    trans_entry = {
        "formName": safe_name,
        "version": str(inner_copy.get("version") or "1"),
        "language": "en",
        "translations": {
            "concepts": dict(concepts_en or {}),
            "labels": dict(labels_en or {}),
        },
    }
    envelope = {
        "formJson": {
            "name": safe_name,
            "version": str(inner_copy.get("version") or "1"),
            "published": False,
            "resources": [
                {
                    "name": f"{safe_name}.json",
                    "dataType": _FORM_RESOURCE_DATATYPE,
                    "value": json.dumps(inner_copy, ensure_ascii=False),
                }
            ],
        },
        "translations": [trans_entry],
    }
    translations_bundle = {
        "en": {
            "concepts": dict(concepts_en or {}),
            "labels": dict(labels_en or {}),
        }
    }
    return envelope, translations_bundle


def build_generic_forms2_bundle(
    schema: Dict[str, Any],
    form_name: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Build a valid Bahmni Forms 2.0 Form Builder bundle for ANY tabular form.

    Returns `(import_envelope, inner_form_json, translations_bundle)`.
    Uses multi-column rows (3 columns per row) inside a repeatable `obsGroupControl` (`addMore: true`).
    """
    eff_name = sanitize_forms2_name(form_name or f"{schema.get('title') or schema.get('formName') or 'Tabular'} Tabular")
    labels_en: Dict[str, str] = {}
    concepts_en: Dict[str, str] = {}
    counter = [0]

    def next_id() -> str:
        counter[0] += 1
        return str(counter[0])

    def make_obs_ctrl(col: Dict[str, Any], r: int, c: int) -> Dict[str, Any]:
        cid = next_id()
        lbl = str(col.get("shortName") or col.get("name") or col.get("key") or "Field")
        tk = _f2_tkey(lbl, cid)
        labels_en[tk] = lbl
        concepts_en[tk] = str(col.get("name") or lbl)
        answers_out = []
        for ans in (col.get("answers") or []):
            anm = str(ans.get("name") or "")
            asn = str(ans.get("shortName") or anm)
            auid = str(ans.get("uuid") or "")
            answers_out.append({
                "conceptName": anm,
                "name": {"display": asn, "uuid": auid, "name": anm, "conceptNameType": "FULLY_SPECIFIED"},
                "uuid": auid,
                "displayString": asn,
            })
        dt = str(col.get("datatype") or "Text")
        if dt == "Datetime":
            dt = "DateTime"
        ctrl: Dict[str, Any] = {
            "type": "obsControl",
            "id": cid,
            "label": {"type": "label", "id": cid, "value": lbl, "translationKey": tk},
            "properties": {
                "mandatory": bool(col.get("required")),
                "notes": False,
                "addMore": False,
                "hideLabel": False,
                "controlEvent": False,
                "location": {"column": c, "row": r},
            },
            "concept": {
                "name": str(col.get("name") or lbl),
                "uuid": str(col.get("uuid") or ""),
                "datatype": dt,
                "conceptClass": "Misc",
                "answers": answers_out,
                "properties": {"allowDecimal": bool(col.get("allowDecimal"))},
            },
        }
        if col.get("units"):
            ctrl["units"] = col["units"]
        if col.get("hiNormal") is not None:
            ctrl["hiNormal"] = col["hiNormal"]
        if col.get("lowNormal") is not None:
            ctrl["lowNormal"] = col["lowNormal"]
        return ctrl

    root_children: List[Dict[str, Any]] = []
    next_root_row = 0

    header_fields = schema.get("headerFields") or []
    if header_fields:
        hsec_id = next_id()
        hsec_tk = _f2_tkey("Header Information", hsec_id)
        labels_en[hsec_tk] = "Header Information"
        h_ctrls = [make_obs_ctrl(hf, idx // 3, idx % 3) for idx, hf in enumerate(header_fields)]
        root_children.append({
            "type": "section",
            "id": hsec_id,
            "label": {"type": "label", "id": hsec_id, "value": "Header Information", "translationKey": hsec_tk},
            "properties": {"addMore": False, "location": {"column": 0, "row": next_root_row}},
            "controls": h_ctrls,
        })
        next_root_row += 1

    # Lay out repeating row columns in a compact 3-column grid
    cols = schema.get("columns") or []
    row_ctrls = [make_obs_ctrl(col, idx // 3, idx % 3) for idx, col in enumerate(cols)]
    row_grp_id = next_id()
    row_lbl = f"{schema.get('title') or schema.get('rowSetName') or 'Entry'} Row (+ Add Row)"
    row_tk = _f2_tkey(row_lbl, row_grp_id)
    labels_en[row_tk] = row_lbl
    row_group = {
        "type": "obsGroupControl",
        "id": row_grp_id,
        "label": {"type": "label", "id": row_grp_id, "value": row_lbl, "translationKey": row_tk},
        "properties": {"addMore": True, "location": {"column": 0, "row": next_root_row}},
        "concept": {
            "name": str(schema.get("rowSetName") or schema.get("formName") or eff_name),
            "uuid": str(schema.get("rowSetUuid") or schema.get("formUuid") or ""),
            "datatype": "N/A",
            "conceptClass": "ConvSet",
            "set": True,
        },
        "controls": row_ctrls,
    }

    same_root = _norm_key(schema.get("formName")) == _norm_key(schema.get("rowSetName"))
    if same_root and not header_fields:
        top_controls = [row_group]
    else:
        root_children.append(row_group)
        root_id = next_id()
        root_tk = _f2_tkey(eff_name, root_id)
        labels_en[root_tk] = eff_name
        top_controls = [{
            "type": "obsGroupControl",
            "id": root_id,
            "label": {"type": "label", "id": root_id, "value": eff_name, "translationKey": root_tk},
            "properties": {"addMore": False, "location": {"column": 0, "row": 0}},
            "concept": {
                "name": str(schema.get("formName") or eff_name),
                "uuid": str(schema.get("formUuid") or ""),
                "datatype": "N/A",
                "conceptClass": "ConvSet",
                "set": True,
            },
            "controls": root_children,
        }]

    form_uuid = str(uuidlib.uuid5(_FORMS2_NAMESPACE, eff_name.lower()))
    inner_json: Dict[str, Any] = {
        "name": eff_name,
        "uuid": form_uuid,
        "version": "1",
        "formDefVersion": 2.0,
        "defaultLocale": "en",
        "controls": top_controls,
        "translations": {"en": labels_en},
    }
    envelope, trans_bundle = wrap_forms2_import_envelope(inner_json, labels_en, concepts_en)
    return envelope, inner_json, trans_bundle


def publish_forms2_to_bahmni(
    base_url: str,
    username: str,
    password: str,
    forms2_envelope: Dict[str, Any],
    *,
    insecure: bool = True,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Best-effort auto-import and publish of a Bahmni Forms 2.0 bundle via OpenMRS/bahmniie REST API.

    Safe and non-fatal: if the server does not have Bahmni Form Builder (`bahmniie`) installed,
    returns `{"published": False, "reason": ...}` without raising.
    """
    root = _normalize_rest_root(base_url)
    if not root:
        return {"published": False, "reason": "No OpenMRS REST URL provided."}

    form_json = forms2_envelope.get("formJson") or {}
    form_name = sanitize_forms2_name(form_json.get("name") or "Tabular Form")
    resources = form_json.get("resources") or []
    if not resources or not resources[0].get("value"):
        return {"published": False, "reason": "Empty Forms 2.0 resource payload."}

    inner_value_str = str(resources[0]["value"])
    try:
        inner_obj = json.loads(inner_value_str)
    except json.JSONDecodeError as exc:
        return {"published": False, "reason": f"Invalid inner Forms 2.0 JSON: {exc}"}

    # 1. Check existing versions of this Form 2.0 name on OpenMRS
    qs = urllib.parse.urlencode({
        "q": form_name,
        "v": "custom:(id,uuid,name,version,published,resources:(uuid,name,dataType))",
    })
    st_q, data_q, err_q = _rest_request_json(f"{root}/form?{qs}", username, password, insecure=insecure)
    existing_matches: List[Dict[str, Any]] = []
    if st_q == 200 and isinstance(data_q, dict):
        for item in (data_q.get("results") or []):
            if isinstance(item, dict) and _norm_key(item.get("name")) == _norm_key(form_name):
                existing_matches.append(item)

    form_uuid = ""
    form_version = "1"
    resource_uuid = ""

    unpublished = [m for m in existing_matches if not m.get("published")]
    if unpublished:
        target = unpublished[-1]
        form_uuid = str(target.get("uuid") or "")
        form_version = str(target.get("version") or "1")
        for r in (target.get("resources") or []):
            if isinstance(r, dict) and r.get("dataType") == _FORM_RESOURCE_DATATYPE and r.get("uuid"):
                resource_uuid = str(r["uuid"])
                break
    else:
        max_ver = 0
        for m in existing_matches:
            try:
                max_ver = max(max_ver, int(str(m.get("version") or "0").split(".")[0]))
            except ValueError:
                pass
        form_version = str(max_ver + 1 if existing_matches else 1)
        st_c, data_c, err_c = _rest_request_json(
            f"{root}/form",
            username,
            password,
            method="POST",
            payload={"name": form_name, "version": form_version, "published": False},
            insecure=insecure,
        )
        if st_c not in (200, 201) or not isinstance(data_c, dict) or not data_c.get("uuid"):
            return {"published": False, "form_name": form_name, "reason": f"Could not create OpenMRS form record ({err_c})"}
        form_uuid = str(data_c["uuid"])

    inner_obj["uuid"] = form_uuid
    inner_obj["version"] = form_version
    inner_obj["name"] = form_name

    # 2. Save Form 2.0 resource via Bahmni Implementer Interface API
    save_payload = {
        "form": {"name": form_name, "uuid": form_uuid},
        "value": json.dumps(inner_obj, ensure_ascii=False),
        "uuid": resource_uuid,
    }
    st_s, data_s, err_s = _rest_request_json(
        f"{root}/bahmniie/form/save",
        username,
        password,
        method="POST",
        payload=save_payload,
        insecure=insecure,
    )
    if st_s not in (200, 201):
        reason = (
            "Bahmni Form Builder module (/bahmniie) is not installed on this server (saved JSON locally in config/forms2/)."
            if st_s == 404
            else f"Could not save Forms 2.0 resource ({err_s})"
        )
        return {"published": False, "form_name": form_name, "form_uuid": form_uuid, "reason": reason}

    if isinstance(data_s, dict) and isinstance(data_s.get("form"), dict):
        form_uuid = str(data_s["form"].get("uuid") or form_uuid)
        form_version = str(data_s["form"].get("version") or form_version)

    # 3. Save translations (best-effort)
    raw_trans = forms2_envelope.get("translations") or []
    trans_payload = []
    for tr in raw_trans:
        if not isinstance(tr, dict):
            continue
        t_copy = copy.deepcopy(tr)
        t_copy["formName"] = form_name
        t_copy["formUuid"] = form_uuid
        t_copy["version"] = form_version
        trans_payload.append(t_copy)
    if trans_payload:
        _rest_request_json(
            f"{root}/bahmniie/form/saveTranslation",
            username,
            password,
            method="POST",
            payload=trans_payload,
            insecure=insecure,
        )

    # 4. Publish Form 2.0 so it appears directly in Consultation -> Observations -> Add New Obs Form
    pub_qs = urllib.parse.urlencode({"formUuid": form_uuid})
    st_p, _, err_p = _rest_request_json(
        f"{root}/bahmniie/form/publish?{pub_qs}",
        username,
        password,
        method="POST",
        payload={},
        insecure=insecure,
    )
    if st_p not in (200, 201, 204):
        return {
            "published": False,
            "saved_draft": True,
            "form_name": form_name,
            "form_uuid": form_uuid,
            "version": form_version,
            "reason": f"Saved Forms 2.0 draft in Form Builder, but publish returned {err_p}",
        }

    if log_fn:
        log_fn(f"Published Bahmni Forms 2.0 form '{form_name}' (v{form_version}, uuid={form_uuid}).")
    return {
        "published": True,
        "form_name": form_name,
        "form_uuid": form_uuid,
        "version": form_version,
    }
