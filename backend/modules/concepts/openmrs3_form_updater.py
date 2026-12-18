# -*- coding: utf-8 -*-
"""
openmrs3_form_updater.py
========================

Dedicated OpenMRS 3 (O3) Existing Form Schema & Rules Updater (CM-20).

Updates existing active OpenMRS 3 Form Builder JSON schemas (for example, adding
LNMP -> GA / EDD auto-calculation `calculateExpression`, `validators`, or
`hideWhenExpression` rules to `Maternal History` or `NICU Admission Careform`)
**without creating or modifying any concepts, ConvSets, answers, or new forms**.

Key safety guarantees:
  1. Zero concept writes — never calls POST/DELETE on `/ws/rest/v1/concept`.
  2. Never creates new forms or reactivates retired forms — only updates
     existing active forms matched by UUID, exact normalized name, or optional
     explicit `target_form` override.
  3. Always saves a full backup copy of the server's previous form schema JSON
     (`backups/<safe_name>.<uuid>.backup.json`) before updating so operators
     can roll back immediately if needed.
  4. Two explicit update modes:
       - `rules_only` (default, safest): preserves the live server form's
         `pages`, `sections`, `questions`, `label`s, `concept` UUIDs, and
         `answers`, and surgically patches only rule/logic fields
         (`questionOptions.calculate`, `calculate`, `validators`, `hide`,
         `readonly`, `disabled`, and expression-based `required`) on matched
         questions (never overwriting unset rules unless `clear_removed_rules`
         is enabled).
       - `replace_schema`: replaces the `JSON schema` resource body (`pages`,
         `sections`, `questions`, etc.) with the uploaded file while still
         preserving the live server form's `uuid`, `name`, `description`,
         `version`, `encounterType`, and `published` flag (and warning on any
         concept UUIDs missing from the target server via read-only lookup).
  5. Preserves the live form's existing `published` status by default
     (`publish_mode="preserve"`), with optional `"draft"` or `"publish"`
     override.

Completely isolated from CM-01 through CM-19.
"""
from __future__ import annotations

import copy
import csv
import datetime
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from backend.modules.concepts.import_form_schemas import (
    RESOURCE_NAME,
    create_form_resource,
    delete_form_resource,
    get_form_resources,
    is_form_schema,
    save_form,
    upload_clobdata,
)
from backend.modules.concepts.openmrs_importer import OpenMRSClient, error_detail

VERSION = "1.0.0"

_STRICT_UUID_RE = re.compile(
    r"^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9]{1,8}A{20,35})$"
)

_TOP_LEVEL_RULE_KEYS: Tuple[str, ...] = ("calculate", "validators", "hide", "readonly", "disabled")
_QOPT_RULE_KEYS: Tuple[str, ...] = ("calculate",)


def _norm(val: Any) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(val or "")).strip().lower())


def _norm_id(val: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(val or "").lower())


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "form").strip()).strip("._")
    return cleaned[:100] or "form"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _is_uuid_like(val: Any) -> bool:
    return bool(_STRICT_UUID_RE.match(str(val or "").strip()))


def _iter_all_questions(schema: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Collect every question dict recursively (including inside nested obsGroups)."""
    found: List[Dict[str, Any]] = []

    def _walk_q(q: Any) -> None:
        if not isinstance(q, dict):
            return
        found.append(q)
        for child in q.get("questions") or []:
            _walk_q(child)

    for page in schema.get("pages") or []:
        if not isinstance(page, dict):
            continue
        for sec in page.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            for q in sec.get("questions") or []:
                _walk_q(q)
    return found


def _count_schema_rules(schema: Dict[str, Any]) -> Dict[str, int]:
    calc_n = 0
    val_n = 0
    hide_n = 0
    other_n = 0
    for q in _iter_all_questions(schema):
        qopts = q.get("questionOptions") if isinstance(q.get("questionOptions"), dict) else {}
        if qopts.get("calculate") or q.get("calculate"):
            calc_n += 1
        if q.get("validators"):
            val_n += len(q["validators"]) if isinstance(q["validators"], list) else 1
        if q.get("hide"):
            hide_n += 1
        if q.get("readonly") or q.get("disabled") or isinstance(q.get("required"), dict):
            other_n += 1
    return {
        "questions": len(_iter_all_questions(schema)),
        "calculate": calc_n,
        "validators": val_n,
        "hide": hide_n,
        "other": other_n,
        "total_rules": calc_n + val_n + hide_n + other_n,
    }


def _collect_concept_uuids(schema: Dict[str, Any]) -> Set[str]:
    refs: Set[str] = set()

    def _walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("encounterType", "referencedForms", "uuid"):
                    continue
                if k == "concept" and isinstance(v, str) and _is_uuid_like(v):
                    refs.add(v.strip())
                else:
                    _walk(v)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item)

    _walk(schema)
    return refs


def _has_rule_value(val: Any) -> bool:
    if val is None or val is False or val == "" or val == [] or val == {}:
        return False
    return True


def _serialize_val(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    return json.dumps(val, sort_keys=True, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Input Discovery & Preview
# ---------------------------------------------------------------------------
@dataclass
class UploadedFormSchema:
    name: str
    uuid: str
    rel_path: str
    file_path: Path
    schema: Dict[str, Any]
    rule_counts: Dict[str, int]


def scan_form_update_inputs(target_path: str | Path) -> List[UploadedFormSchema]:
    p = Path(target_path)
    if not p.exists():
        raise ValueError(f"Form schema path not found: {p}")

    files: List[Path] = []
    root_dir = p.parent if p.is_file() else p
    if p.is_file():
        if p.suffix.lower() != ".json":
            raise ValueError(f"Expected a .json / .form.json schema file (or folder / .zip), got: {p.name}")
        files = [p]
    else:
        files = sorted(p.rglob("*.json"))

    results: List[UploadedFormSchema] = []
    for fp in files:
        try:
            data = json.loads(fp.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if not isinstance(data, dict) or not is_form_schema(data):
            continue
        try:
            rel = fp.relative_to(root_dir).as_posix()
        except Exception:
            rel = fp.name
        fname = str(data.get("name") or fp.stem.replace(".form", "")).strip()
        results.append(
            UploadedFormSchema(
                name=fname,
                uuid=str(data.get("uuid") or "").strip(),
                rel_path=rel,
                file_path=fp,
                schema=data,
                rule_counts=_count_schema_rules(data),
            )
        )
    return results


def preview_form_update_inputs(target_path: str | Path) -> Dict[str, Any]:
    forms = scan_form_update_inputs(target_path)
    return {
        "forms_count": len(forms),
        "forms": [
            {
                "name": f.name,
                "uuid": f.uuid,
                "rel_path": f.rel_path,
                "questions": f.rule_counts["questions"],
                "calculate": f.rule_counts["calculate"],
                "validators": f.rule_counts["validators"],
                "hide": f.rule_counts["hide"],
                "total_rules": f.rule_counts["total_rules"],
            }
            for f in forms
        ],
    }


# ---------------------------------------------------------------------------
# Surgical Rules-Only Patcher (preserves live form structure & concept UUIDs)
# ---------------------------------------------------------------------------
def merge_rules_into_live_schema(
    live_schema: Dict[str, Any],
    source_schema: Dict[str, Any],
    *,
    clear_removed_rules: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, str]], List[str]]:
    """Patch only rule/logic fields from `source_schema` onto matched questions of `live_schema`.

    Returns `(patched_schema, diffs, unmatched_source_rule_questions)`.
    Never adds/removes questions, never modifies labels, answers, or concept UUIDs.
    """
    patched = copy.deepcopy(live_schema)
    live_questions = _iter_all_questions(patched)

    by_id: Dict[str, Dict[str, Any]] = {}
    by_norm_id: Dict[str, Dict[str, Any]] = {}
    by_concept: Dict[str, Dict[str, Any]] = {}
    by_label: Dict[str, Dict[str, Any]] = {}
    for lq in live_questions:
        qid = str(lq.get("id") or "").strip()
        if qid:
            by_id.setdefault(qid, lq)
            by_norm_id.setdefault(_norm_id(qid), lq)
        qopts = lq.get("questionOptions") if isinstance(lq.get("questionOptions"), dict) else {}
        conc = str(qopts.get("concept") or "").strip().lower()
        if conc:
            by_concept.setdefault(conc, lq)
        lbl = _norm(lq.get("label"))
        if lbl:
            by_label.setdefault(lbl, lq)

    diffs: List[Dict[str, str]] = []
    unmatched_rules: List[str] = []

    for sq in _iter_all_questions(source_schema):
        sq_id = str(sq.get("id") or "").strip()
        sq_lbl = str(sq.get("label") or "").strip()
        sq_opts = sq.get("questionOptions") if isinstance(sq.get("questionOptions"), dict) else {}
        sq_conc = str(sq_opts.get("concept") or "").strip().lower()

        src_has_any_rule = (
            _has_rule_value(sq_opts.get("calculate"))
            or any(_has_rule_value(sq.get(k)) for k in _TOP_LEVEL_RULE_KEYS)
            or isinstance(sq.get("required"), dict)
        )

        # Match live question: id -> normalized id -> concept UUID -> normalized label
        match: Optional[Dict[str, Any]] = None
        match_by = ""
        if sq_id and sq_id in by_id:
            match = by_id[sq_id]
            match_by = "id"
        elif sq_id and _norm_id(sq_id) in by_norm_id:
            match = by_norm_id[_norm_id(sq_id)]
            match_by = "norm_id"
        elif sq_conc and sq_conc in by_concept:
            match = by_concept[sq_conc]
            match_by = "concept"
        elif _norm(sq_lbl) and _norm(sq_lbl) in by_label:
            match = by_label[_norm(sq_lbl)]
            match_by = "label"

        if match is None:
            if src_has_any_rule:
                unmatched_rules.append(f"{sq_id or sq_lbl or '(unnamed)'}")
            continue

        mq_id = str(match.get("id") or match.get("label") or sq_id)
        mq_opts = match.setdefault("questionOptions", {}) if isinstance(match.get("questionOptions"), dict) else None

        # 1. questionOptions.calculate (primary location for O3 auto-calculation expressions)
        if mq_opts is not None:
            for rk in _QOPT_RULE_KEYS:
                new_v = sq_opts.get(rk)
                old_v = mq_opts.get(rk)
                if _has_rule_value(new_v):
                    if _serialize_val(old_v) != _serialize_val(new_v):
                        diffs.append(
                            {
                                "question_id": mq_id,
                                "match_by": match_by,
                                "field": f"questionOptions.{rk}",
                                "action": "added" if not _has_rule_value(old_v) else "updated",
                                "old_value": _serialize_val(old_v),
                                "new_value": _serialize_val(new_v),
                            }
                        )
                        mq_opts[rk] = copy.deepcopy(new_v)
                elif clear_removed_rules and _has_rule_value(old_v):
                    diffs.append(
                        {
                            "question_id": mq_id,
                            "match_by": match_by,
                            "field": f"questionOptions.{rk}",
                            "action": "cleared",
                            "old_value": _serialize_val(old_v),
                            "new_value": "",
                        }
                    )
                    mq_opts.pop(rk, None)

        # 2. Top-level rule keys (calculate, validators, hide, readonly, disabled)
        for rk in _TOP_LEVEL_RULE_KEYS:
            new_v = sq.get(rk)
            old_v = match.get(rk)
            if _has_rule_value(new_v):
                if _serialize_val(old_v) != _serialize_val(new_v):
                    diffs.append(
                        {
                            "question_id": mq_id,
                            "match_by": match_by,
                            "field": rk,
                            "action": "added" if not _has_rule_value(old_v) else "updated",
                            "old_value": _serialize_val(old_v),
                            "new_value": _serialize_val(new_v),
                        }
                    )
                    match[rk] = copy.deepcopy(new_v)
            elif clear_removed_rules and _has_rule_value(old_v):
                diffs.append(
                    {
                        "question_id": mq_id,
                        "match_by": match_by,
                        "field": rk,
                        "action": "cleared",
                        "old_value": _serialize_val(old_v),
                        "new_value": "",
                    }
                )
                match.pop(rk, None)

        # 3. Conditional expression `required` (only when dict/expression object)
        new_req = sq.get("required")
        old_req = match.get("required")
        if isinstance(new_req, dict) and _has_rule_value(new_req):
            if _serialize_val(old_req) != _serialize_val(new_req):
                diffs.append(
                    {
                        "question_id": mq_id,
                        "match_by": match_by,
                        "field": "required",
                        "action": "added" if not isinstance(old_req, dict) else "updated",
                        "old_value": _serialize_val(old_req),
                        "new_value": _serialize_val(new_req),
                    }
                )
                match["required"] = copy.deepcopy(new_req)
        elif clear_removed_rules and isinstance(old_req, dict):
            diffs.append(
                {
                    "question_id": mq_id,
                    "match_by": match_by,
                    "field": "required",
                    "action": "cleared",
                    "old_value": _serialize_val(old_req),
                    "new_value": "false",
                }
            )
            match["required"] = False

    return patched, diffs, unmatched_rules


# ---------------------------------------------------------------------------
# OpenMRS 3 REST Helpers (strictly read concepts, never write concepts!)
# ---------------------------------------------------------------------------
def _fetch_all_active_forms(client: OpenMRSClient) -> List[Dict[str, Any]]:
    forms: List[Dict[str, Any]] = []
    next_url: Optional[str] = client._url("/ws/rest/v1/form")
    params: Optional[Dict[str, Any]] = {"v": "full", "limit": 50}
    seen: Set[str] = set()
    while next_url and next_url not in seen:
        seen.add(next_url)
        r = client.session.get(next_url, params=params, timeout=30)
        r.raise_for_status()
        payload = r.json() if hasattr(r, "json") else {}
        for f in payload.get("results") or []:
            if isinstance(f, dict) and f.get("uuid") and not f.get("retired"):
                forms.append(f)
        next_url = None
        params = None
        for lk in payload.get("links") or []:
            if lk.get("rel") == "next" and lk.get("uri"):
                next_url = str(lk["uri"])
                break
    return forms


def _fetch_live_form_schema(client: OpenMRSClient, form_obj: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """Return `(schema_dict_or_none, source_clob_or_inline_note)`."""
    form_uuid = str(form_obj.get("uuid") or "").strip()
    resources = form_obj.get("resources")
    if not isinstance(resources, list):
        resources = get_form_resources(client, form_uuid)
    for res in resources:
        if not isinstance(res, dict):
            continue
        rname = str(res.get("name") or "")
        rdt = str(res.get("dataType") or "")
        if rname in (RESOURCE_NAME, "jsonSchema", "JSON Schema") or rdt == "AmpathJsonSchema":
            val_ref = str(res.get("valueReference") or "").strip()
            if not val_ref:
                continue
            if val_ref.startswith("{"):
                try:
                    return json.loads(val_ref), "inline"
                except Exception:
                    return None, "invalid_inline"
            rc = client.session.get(client._url(f"/ws/rest/v1/clobdata/{val_ref}"), timeout=30)
            if rc.status_code == 200:
                return json.loads(rc.text), f"clob:{val_ref}"
    return None, "missing_schema_resource"


def _concept_exists_readonly(client: OpenMRSClient, concept_uuid: str, cache: Dict[str, bool]) -> bool:
    low = concept_uuid.strip().lower()
    if low in cache:
        return cache[low]
    try:
        r = client.session.get(
            client._url(f"/ws/rest/v1/concept/{concept_uuid}"),
            params={"v": "custom:(uuid)"},
            timeout=15,
        )
        ok = r.status_code == 200
    except Exception:
        ok = False
    cache[low] = ok
    return ok


def _replace_form_schema_resource(
    client: OpenMRSClient,
    form_obj: Dict[str, Any],
    updated_schema: Dict[str, Any],
    *,
    publish_mode: str,
    log_fn: Callable[[str], None],
) -> bool:
    """Replace only the `JSON schema` resource while preserving form metadata (and published flag unless overridden)."""
    form_uuid = str(form_obj["uuid"])
    current_pub = bool(form_obj.get("published"))
    if publish_mode == "publish":
        target_pub = True
    elif publish_mode == "draft":
        target_pub = False
    else:
        target_pub = current_pub

    # Only touch /form/{uuid} metadata if publish status actually needs to change
    if target_pub != current_pub:
        save_form(client, form_uuid, {"published": target_pub})
        log_fn(f"  Updated published flag on '{form_obj.get('name')}' ({form_uuid}) -> {target_pub}")

    schema_str = json.dumps(updated_schema, indent=2, ensure_ascii=False)
    try:
        clob = upload_clobdata(client, schema_str)
        value_ref = str(clob["uuid"])
    except Exception as clob_exc:
        log_fn(f"  WARNING uploading clobdata ({error_detail(clob_exc)}); using inline schema payload.")
        value_ref = schema_str

    for res in get_form_resources(client, form_uuid):
        rn = str(res.get("name") or "")
        rd = str(res.get("dataType") or "")
        if (rn in (RESOURCE_NAME, "jsonSchema", "JSON Schema") or rd == "AmpathJsonSchema") and res.get("uuid"):
            delete_form_resource(client, form_uuid, str(res["uuid"]))

    create_form_resource(
        client,
        form_uuid,
        {
            "name": RESOURCE_NAME,
            "dataType": "AmpathJsonSchema",
            "valueReference": value_ref,
        },
    )
    return target_pub


def _write_csv(path: Path, headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        for row in rows:
            w.writerow(row)


# ---------------------------------------------------------------------------
# End-to-End Orchestrator
# ---------------------------------------------------------------------------
@dataclass
class FormUpdateResult:
    updated: int = 0
    unchanged: int = 0
    not_found: int = 0
    failed: int = 0
    total_rule_changes: int = 0
    warnings: List[str] = field(default_factory=list)
    report_csv_path: Optional[str] = None
    diff_csv_path: Optional[str] = None
    summary_path: Optional[str] = None


def run_o3_form_update(
    *,
    forms_path: str | Path,
    out_dir: str | Path,
    client: OpenMRSClient,
    update_mode: str = "rules_only",  # 'rules_only' | 'replace_schema'
    publish_mode: str = "preserve",  # 'preserve' | 'draft' | 'publish'
    clear_removed_rules: bool = False,
    target_form_override: Optional[str] = None,
    apply: bool = False,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, int, str], None]] = None,
    cancel_fn: Optional[Callable[[], bool]] = None,
) -> FormUpdateResult:
    """Safely update existing OpenMRS 3 form schema(s) without adding or editing any concepts."""
    log = log_fn or (lambda _m: None)
    prog = progress_fn or (lambda _d, _t, _m: None)
    is_canceled = cancel_fn or (lambda: False)

    mode = str(update_mode or "rules_only").strip().lower()
    if mode not in ("rules_only", "replace_schema"):
        mode = "rules_only"
    pub_mode = str(publish_mode or "preserve").strip().lower()
    if pub_mode not in ("preserve", "draft", "publish"):
        pub_mode = "preserve"

    out_root = Path(out_dir)
    backups_dir = out_root / "backups"
    updated_dir = out_root / "updated_schemas"
    backups_dir.mkdir(parents=True, exist_ok=True)
    updated_dir.mkdir(parents=True, exist_ok=True)

    res = FormUpdateResult()
    uploaded_forms = scan_form_update_inputs(forms_path)
    if not uploaded_forms:
        raise ValueError("No valid OpenMRS 3 form schema (.json) files were found in the selected input.")

    log(f"Loaded {len(uploaded_forms)} updated form schema(s) | mode={mode} | publish_mode={pub_mode} | apply={apply}")
    prog(12, 100, "Fetching active forms from OpenMRS 3...")

    active_forms = _fetch_all_active_forms(client)
    by_uuid = {str(f["uuid"]).lower(): f for f in active_forms}
    by_name = {_norm(f.get("name")): f for f in active_forms if f.get("name")}
    log(f"  Found {len(active_forms)} active (non-retired) form(s) on target server.")

    target_ov = str(target_form_override or "").strip()
    if target_ov and len(uploaded_forms) > 1:
        log("  NOTE: target_form override applies cleanly when updating a single form schema; ignoring override for multi-form batch.")
        target_ov = ""

    concept_cache: Dict[str, bool] = {}
    report_rows: List[List[Any]] = []
    diff_rows: List[List[Any]] = []

    for idx, uf in enumerate(uploaded_forms, 1):
        if is_canceled():
            log("Form schema update stopped by user.")
            break

        prog(15 + int((idx / max(1, len(uploaded_forms))) * 78), 100, f"Processing form ({idx}/{len(uploaded_forms)}): {uf.name}")

        target_obj: Optional[Dict[str, Any]] = None
        if target_ov:
            target_obj = by_uuid.get(target_ov.lower()) or by_name.get(_norm(target_ov))
        else:
            target_obj = (by_uuid.get(uf.uuid.lower()) if uf.uuid else None) or by_name.get(_norm(uf.name))

        if target_obj is None:
            res.not_found += 1
            msg = f"No active form on server matched '{target_ov or uf.name}' (skipped — CM-20 never creates new forms)."
            log(f"  NOT_FOUND: {msg}")
            report_rows.append([uf.name, uf.rel_path, "", "", "NOT_FOUND_SKIPPED", 0, "no", msg])
            continue

        live_uuid = str(target_obj["uuid"])
        live_name = str(target_obj.get("name") or uf.name)

        try:
            live_schema, src_ref = _fetch_live_form_schema(client, target_obj)
            if live_schema is None:
                raise RuntimeError(f"Could not read existing JSON schema resource from server ({src_ref}).")
        except Exception as exc:
            res.failed += 1
            err = error_detail(exc)
            log(f"  ERROR reading '{live_name}' ({live_uuid}): {err}")
            report_rows.append([uf.name, uf.rel_path, live_name, live_uuid, "ERROR", 0, "no", err])
            continue

        # Save backup of live schema before making any change (even on Dry-Run for inspection!)
        backup_file = backups_dir / f"{_safe_filename(live_name)}.{live_uuid}.backup.json"
        _atomic_write_text(backup_file, json.dumps(live_schema, indent=2, ensure_ascii=False) + "\n")

        unmatched_rules: List[str] = []
        if mode == "rules_only":
            proposed, diffs, unmatched_rules = merge_rules_into_live_schema(
                live_schema,
                uf.schema,
                clear_removed_rules=clear_removed_rules,
            )
            for d in diffs:
                diff_rows.append([live_name, live_uuid, d["question_id"], d["match_by"], d["field"], d["action"], d["old_value"], d["new_value"]])
            change_count = len(diffs)
            if unmatched_rules:
                w = f"'{live_name}': {len(unmatched_rules)} rule question(s) in uploaded file did not match live form ({', '.join(unmatched_rules[:5])})."
                res.warnings.append(w)
                log(f"  WARNING: {w}")
        else:
            proposed = copy.deepcopy(uf.schema)
            # Always preserve target server form identity & encounterType!
            for preserve_key in ("uuid", "name", "description", "version", "encounterType", "published"):
                if preserve_key in live_schema:
                    proposed[preserve_key] = copy.deepcopy(live_schema[preserve_key])
            # Read-only check for missing concept UUIDs in uploaded schema
            missing_concepts = [
                cu for cu in sorted(_collect_concept_uuids(proposed))
                if not _concept_exists_readonly(client, cu, concept_cache)
            ]
            if missing_concepts:
                w = f"'{live_name}': {len(missing_concepts)} concept UUID(s) in replacement schema were not found on server (no concepts were created)."
                res.warnings.append(w)
                log(f"  WARNING: {w}")
            old_cmp = json.dumps(live_schema.get("pages") or [], sort_keys=True, ensure_ascii=False)
            new_cmp = json.dumps(proposed.get("pages") or [], sort_keys=True, ensure_ascii=False)
            change_count = 0 if old_cmp == new_cmp else 1
            if change_count:
                diff_rows.append([live_name, live_uuid, "(full schema)", "replace_schema", "pages", "updated", "live schema", uf.rel_path])

        _atomic_write_text(updated_dir / uf.rel_path, json.dumps(proposed, indent=2, ensure_ascii=False) + "\n")

        current_pub = bool(target_obj.get("published"))
        target_pub = True if pub_mode == "publish" else (False if pub_mode == "draft" else current_pub)

        if change_count == 0 and target_pub == current_pub:
            res.unchanged += 1
            log(f"  UNCHANGED: '{live_name}' ({live_uuid}) — no rule/schema differences detected.")
            report_rows.append([uf.name, uf.rel_path, live_name, live_uuid, "UNCHANGED", 0, str(current_pub).lower(), "No changes needed"])
            continue

        res.total_rule_changes += change_count
        if not apply:
            res.updated += 1
            log(f"  [DRY RUN] WOULD_UPDATE '{live_name}' ({live_uuid}): {change_count} change(s) | published={current_pub} -> {target_pub}")
            report_rows.append([uf.name, uf.rel_path, live_name, live_uuid, "WOULD_UPDATE", change_count, str(target_pub).lower(), f"Backup saved: {backup_file.name}"])
            continue

        try:
            final_pub = _replace_form_schema_resource(
                client,
                target_obj,
                proposed,
                publish_mode=pub_mode,
                log_fn=log,
            )
            res.updated += 1
            log(f"  UPDATED '{live_name}' ({live_uuid}): {change_count} change(s) applied | published={final_pub}")
            report_rows.append([uf.name, uf.rel_path, live_name, live_uuid, "UPDATED", change_count, str(final_pub).lower(), f"Backup saved: {backup_file.name}"])
        except Exception as exc:
            res.failed += 1
            err = error_detail(exc)
            log(f"  ERROR updating '{live_name}' ({live_uuid}): {err}")
            report_rows.append([uf.name, uf.rel_path, live_name, live_uuid, "ERROR", change_count, str(current_pub).lower(), err])

    report_csv = out_root / "update_report.csv"
    _write_csv(
        report_csv,
        ["uploaded_name", "rel_path", "target_form_name", "target_form_uuid", "action", "changes", "published", "detail"],
        report_rows,
    )
    res.report_csv_path = str(report_csv)

    diff_csv = out_root / "rules_diff.csv"
    _write_csv(
        diff_csv,
        ["form_name", "form_uuid", "question_id", "match_by", "field", "action", "old_value", "new_value"],
        diff_rows,
    )
    res.diff_csv_path = str(diff_csv)

    summary_lines = [
        f"IMNID Hub — OpenMRS 3 Form Schema & Rules Updater (CM-20 v{VERSION})",
        f"Timestamp: {datetime.datetime.now(datetime.timezone.utc).isoformat()}",
        f"Mode: {'LIVE APPLY' if apply else 'DRY RUN'} | update_mode={mode} | publish_mode={pub_mode} | clear_removed_rules={clear_removed_rules}",
        f"Concepts modified/created: 0 (zero concept writes by design)",
        f"Forms: updated={res.updated}, unchanged={res.unchanged}, not_found={res.not_found}, failed={res.failed}",
        f"Total Rule/Schema Changes: {res.total_rule_changes}",
    ]
    if res.warnings:
        summary_lines.append("Warnings:")
        summary_lines.extend([f" - {w}" for w in res.warnings])
    summary_path = out_root / "summary.txt"
    _atomic_write_text(summary_path, "\n".join(summary_lines) + "\n")
    res.summary_path = str(summary_path)

    log("\n" + "\n".join(summary_lines))
    prog(100, 100, "Form schema update complete." if apply else "Form schema dry-run diff complete.")
    return res
