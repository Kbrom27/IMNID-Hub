# -*- coding: utf-8 -*-
"""
openmrs3_tabular_importer.py
============================

Dedicated OpenMRS 3 (O3) Tabular Form & Live In-Form Table Importer (CM-18).

Accepts an OpenMRS 3 ZIP/folder (`LCG_openmrs3_import.zip`, O3 JSON packages, or
even Bahmni CSV packages like `LCG_bahmni_import.zip` / `APH CHART` / `PREECLAMPSIA CHART`)
and performs a non-destructive end-to-end import:

  1. Loads concepts, ConvSets, and optional bundled O3 form JSONs (auto-converting
     Bahmni CSV packages on the fly and auto-enabling `allowDecimal` on decimal numerics).
  2. Non-destructively imports/reuses concepts & ConvSets via OpenMRS 3 REST
     (`/ws/rest/v1/concept`) — never overwrites existing hospital concepts — and
     records exact live server UUIDs in `uuid_map.csv`.
  3. Builds & uploads valid OpenMRS 3 React Form Engine JSON schema(s) with 1-level
     repeating `obsGroup` and non-blocking WHO/normal-range `warnsWhenExpression`
     validators via `/ws/rest/v1/form` + `/ws/rest/v1/clobdata` + `/resource`,
     optionally publishing (`published: true`) immediately.
  4. Generates `o3_live_table/imnid-tabular-o3.js` (idempotently merged with any
     already-deployed O3 tabular forms) and optionally deploys it to the OpenMRS 3
     SPA (`/openmrs/spa/index.html`) via SSH / Docker with timestamped backups and
     automatic rollback on validation errors.

Completely isolated from `bahmni_concept_importer.py` (CM-13).
"""
from __future__ import annotations

import base64
import copy
import csv
import datetime
import json
import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.modules.concepts.bahmni_config_merger import _atomic_write_text, validate_js_syntax
from backend.modules.concepts.openmrs_importer import OpenMRSClient, error_detail
from backend.modules.concepts.import_form_schemas import (
    RESOURCE_NAME,
    create_form,
    create_form_resource,
    delete_form_resource,
    get_form,
    get_form_resources,
    save_form,
    upload_clobdata,
)
from backend.modules.concepts.openmrs3_tabular_builder import (
    O3_INDEX_HTML_START,
    O3PackageData,
    _norm,
    build_o3_generic_tabular_forms_and_schemas,
    build_o3_lcg_form_schema,
    inject_o3_index_html_script,
    load_o3_tabular_package,
    merge_o3_live_table_js,
    resolve_o3_lcg_concept_map,
)

O3_SPA_CANDIDATE_DIRS: Tuple[str, ...] = (
    "/usr/share/nginx/html/openmrs/spa",
    "/usr/share/nginx/html",
    "/var/www/html/openmrs/spa",
    "/var/www/openmrs/spa",
    "/opt/openmrs/spa",
    "/app/spa",
    "/srv/openmrs/spa",
)

_O3_DOCKER_CONTAINER_HINTS: Tuple[str, ...] = (
    "frontend",
    "o3-frontend",
    "openmrs-frontend",
    "gateway",
    "proxy",
    "nginx",
    "spa",
    "openmrs",
)

# Standard OpenMRS ConceptDatatype UUIDs (OpenMRS 1.6 through 3.x).
# Passing the UUID (especially NUMERIC_UUID) ensures OpenMRS REST `ConceptResource.newDelegate()`
# instantiates `org.openmrs.ConceptNumeric` instead of plain `org.openmrs.Concept`, allowing
# `units`, `allowDecimal`, `hiNormal`, `lowNormal`, etc. on POST /ws/rest/v1/concept.
_DEFAULT_CONCEPT_DATATYPE_UUIDS: Dict[str, str] = {
    "numeric": "8d4a4488-c2cc-11de-8d13-0010c6dffd0f",
    "coded": "8d4a48b6-c2cc-11de-8d13-0010c6dffd0f",
    "text": "8d4a4ab4-c2cc-11de-8d13-0010c6dffd0f",
    "n/a": "8d4a4c94-c2cc-11de-8d13-0010c6dffd0f",
    "date": "8d4a505e-c2cc-11de-8d13-0010c6dffd0f",
    "time": "8d4a591e-c2cc-11de-8d13-0010c6dffd0f",
    "datetime": "8d4a5af4-c2cc-11de-8d13-0010c6dffd0f",
    "boolean": "8d4a5cca-c2cc-11de-8d13-0010c6dffd0f",
    "complex": "8d4a6242-c2cc-11de-8d13-0010c6dffd0f",
}

_NUMERIC_ATTR_KEYS: Tuple[str, ...] = (
    "units",
    "allowDecimal",
    "lowAbsolute",
    "hiAbsolute",
    "lowNormal",
    "hiNormal",
    "lowCritical",
    "hiCritical",
)


@dataclass
class O3TabularImportResult:
    exit_code: int = 0
    stop_msg: str = ""
    is_lcg: bool = False
    source_format: str = "json"
    counts: Dict[str, int] = field(default_factory=dict)
    created: int = 0
    reused: int = 0
    failed: int = 0
    decimal_inferred: List[str] = field(default_factory=list)
    encounter_type_uuid: str = ""
    encounter_type_name: str = ""
    forms_generated: List[str] = field(default_factory=list)
    forms_imported: List[Dict[str, Any]] = field(default_factory=list)
    live_table_js_path: Optional[str] = None
    install_guide_path: Optional[str] = None
    uuid_map_path: Optional[str] = None
    plan_csv_path: Optional[str] = None
    summary_path: Optional[str] = None
    warnings: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# OpenMRS 3 REST Helpers (Encounter Types, Concepts, ConvSets, Form Publish)
# ---------------------------------------------------------------------------
def resolve_o3_encounter_type(
    client: OpenMRSClient,
    preferred: Optional[str] = None,
    *,
    is_lcg: bool = False,
    auto_create: bool = False,
) -> Tuple[str, str]:
    """Return `(uuid, name)` for the preferred or best-matching OpenMRS 3 encounterType.

    For WHO Labour Care Guide (`is_lcg=True`), prioritizes `"Delivery Encounter"` (and
    creates it automatically on Live Apply if a fresh server does not have one yet) so
    all labour/delivery nurses see the form under their Delivery Encounter privileges.
    """
    types: List[Dict[str, Any]] = []
    try:
        next_url: Optional[str] = client._url("/ws/rest/v1/encountertype")
        params: Optional[Dict[str, Any]] = {"v": "default", "limit": 100}
        seen_urls: set[str] = set()
        while next_url and next_url not in seen_urls:
            seen_urls.add(next_url)
            r = client.session.get(next_url, params=params, timeout=20)
            r.raise_for_status()
            payload = r.json() if hasattr(r, "json") else {}
            for t in (payload.get("results") or []):
                if isinstance(t, dict) and not t.get("retired"):
                    types.append(t)
            next_url = None
            params = None
            for lk in (payload.get("links") or []):
                if isinstance(lk, dict) and lk.get("rel") == "next" and lk.get("uri"):
                    next_url = str(lk["uri"])
                    break
    except Exception:
        return (preferred or "").strip(), ""

    pref = (preferred or "").strip()
    if pref:
        for t in types:
            if str(t.get("uuid") or "").strip().lower() == pref.lower():
                return str(t["uuid"]), str(t.get("display") or t.get("name") or "")
        for t in types:
            nm = str(t.get("display") or t.get("name") or "")
            if _norm(nm) == _norm(pref):
                return str(t["uuid"]), nm
        for t in types:
            nm = str(t.get("display") or t.get("name") or "")
            if _norm(pref) in _norm(nm):
                return str(t["uuid"]), nm
        # Allow explicit UUID even if not listed
        if re.match(r"^[0-9a-fA-F-]{36}$", pref):
            return pref, pref

    if is_lcg:
        # 1. Exact match "Delivery Encounter" first
        for t in types:
            nm = str(t.get("display") or t.get("name") or "")
            if _norm(nm) == "delivery encounter":
                return str(t["uuid"]), nm
        # 2. Best delivery / labour encounter match on the server
        for hint in ("delivery encounter", "delivery", "labour", "labor"):
            for t in types:
                nm = str(t.get("display") or t.get("name") or "")
                if hint in nm.lower():
                    return str(t["uuid"]), nm
        # 3. On a fresh OpenMRS 3 server without Delivery Encounter yet, create it during Live Apply
        if auto_create and not pref:
            try:
                r_cr = client.session.post(
                    client._url("/ws/rest/v1/encountertype"),
                    data=json.dumps({
                        "name": "Delivery Encounter",
                        "description": "Maternal labour and delivery encounter",
                    }),
                    timeout=20,
                )
                if r_cr.status_code in (200, 201):
                    created_et = r_cr.json()
                    if isinstance(created_et, dict) and created_et.get("uuid"):
                        return str(created_et["uuid"]), str(created_et.get("display") or created_et.get("name") or "Delivery Encounter")
            except Exception:
                pass

    if not types:
        return (preferred or "").strip(), ""

    for hint in ("consultation", "delivery encounter", "labour", "labor", "delivery", "adult return", "visit note", "vitals"):
        for t in types:
            nm = str(t.get("display") or t.get("name") or "")
            if hint in nm.lower():
                return str(t["uuid"]), nm

    first = types[0]
    return str(first.get("uuid") or ""), str(first.get("display") or first.get("name") or "")


def _normalize_o3_base_url(raw_url: str) -> str:
    """Normalize an OpenMRS 3 base URL so REST calls always target `<base>/ws/rest/v1/...`."""
    cleaned = str(raw_url or "").strip().rstrip("/")
    if not cleaned:
        return ""
    lower = cleaned.lower()
    for cut in ("/ws/rest/v1", "/spa/", "/spa"):
        idx = lower.find(cut)
        if idx != -1:
            cleaned = cleaned[:idx].rstrip("/")
            lower = cleaned.lower()
    return cleaned


def _find_existing_concept_uuid(client: OpenMRSClient, name: str, preferred_uuid: Optional[str] = None) -> Optional[str]:
    if preferred_uuid:
        try:
            c = client.get_concept(preferred_uuid)
            if isinstance(c, dict) and c.get("uuid") and not c.get("retired"):
                return str(c["uuid"])
        except Exception:
            pass
    try:
        found = client.find_concept_by_name(name)
        if found and found != "AMBIGUOUS":
            return str(found)
        if found == "AMBIGUOUS":
            # Avoid duplicate-name creation error: reuse the first non-retired exact match
            r = client.session.get(
                client._url("/ws/rest/v1/concept"),
                params={"q": name, "v": "full"},
                timeout=30,
            )
            if r.status_code == 200:
                target = name.strip().lower()
                for c in (r.json().get("results") or []):
                    if not isinstance(c, dict) or c.get("retired"):
                        continue
                    fnames = [
                        str(n.get("name") or "").strip().lower()
                        for n in (c.get("names") or [])
                        if isinstance(n, dict) and n.get("conceptNameType") == "FULLY_SPECIFIED"
                    ]
                    if target in fnames and c.get("uuid"):
                        return str(c["uuid"])
    except Exception:
        pass
    return None


def _order_sets_bottom_up(sets: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_norm = {_norm(s.get("fully_specified_name") or s.get("name")): s for s in sets}
    visited: set[str] = set()
    ordered: List[Dict[str, Any]] = []

    def visit(nk: str) -> None:
        if nk in visited or nk not in by_norm:
            return
        visited.add(nk)
        s = by_norm[nk]
        for m in (s.get("set_members") or []):
            mk = _norm(m)
            if mk in by_norm:
                visit(mk)
        ordered.append(s)

    for k in by_norm:
        visit(k)
    return ordered


def _import_or_resolve_o3_concepts(
    pkg: O3PackageData,
    client: Optional[OpenMRSClient],
    *,
    apply: bool,
    config_only: bool,
    log_fn: Callable[[str], None],
    cancel_fn: Optional[Callable[[], bool]] = None,
) -> Tuple[Dict[str, str], List[List[str]], Dict[str, int]]:
    """Non-destructively plan/import OpenMRS 3 concepts & ConvSets.

    Returns `(live_uuid_map_by_name, plan_rows, stats)`.
    """
    live_uuids: Dict[str, str] = {}
    confirmed_uuids: Dict[str, str] = {}  # normalized name -> UUID confirmed on live server
    plan_rows: List[List[str]] = []
    stats = {"create": 0, "reuse": 0, "created": 0, "reused": 0, "failed": 0}

    # Seed with package UUIDs first (overridden by actual server UUIDs below)
    for item in list(pkg.concepts) + list(pkg.concept_sets):
        nm = str(item.get("fully_specified_name") or item.get("name") or "").strip()
        uid = str(item.get("uuid") or "").strip()
        if nm and uid:
            live_uuids[nm] = uid

    server_classes: Dict[str, dict] = {}
    datatype_uuids: Dict[str, str] = dict(_DEFAULT_CONCEPT_DATATYPE_UUIDS)
    if client is not None and apply and not config_only:
        try:
            server_classes = client.get_concept_classes()
        except Exception as exc:
            log_fn(f"WARNING: Could not fetch concept classes ({error_detail(exc)}); will use package class names.")
        try:
            r_dt = client.session.get(
                client._url("/ws/rest/v1/conceptdatatype"),
                params={"v": "default"},
                timeout=20,
            )
            if r_dt.status_code == 200:
                for dt_obj in (r_dt.json().get("results") or []):
                    if isinstance(dt_obj, dict) and dt_obj.get("uuid"):
                        dt_name = str(dt_obj.get("display") or dt_obj.get("name") or "").strip().lower()
                        if dt_name:
                            datatype_uuids[dt_name] = str(dt_obj["uuid"])
        except Exception:
            pass

    def _resolve_datatype(raw_dtype: str) -> str:
        d = (raw_dtype or "N/A").strip() or "N/A"
        if re.match(r"^[0-9a-fA-F-]{36}$", d):
            return d
        return datatype_uuids.get(d.lower(), d)

    def _resolve_class(raw_cls: str) -> str:
        c = (raw_cls or "Misc").strip() or "Misc"
        if not server_classes:
            return c
        if c.lower() in server_classes:
            return server_classes[c.lower()]["name"]
        if client is not None and apply and not config_only:
            try:
                created_c = client.create_concept_class(c)
                cname = created_c.get("name") or c
                server_classes[cname.lower()] = created_c
                return cname
            except Exception:
                pass
        return server_classes.get("misc", {}).get("name") or "Misc"

    # Separate non-coded concepts first, then coded concepts, then ConvSets bottom-up
    non_coded = [c for c in pkg.concepts if str(c.get("datatype") or "").strip().lower() != "coded"]
    coded = [c for c in pkg.concepts if str(c.get("datatype") or "").strip().lower() == "coded"]
    ordered_sets = _order_sets_bottom_up(pkg.concept_sets)

    def _handle_concept(entry: Dict[str, Any], is_coded: bool) -> None:
        if cancel_fn and cancel_fn():
            return
        nm = str(entry.get("fully_specified_name") or entry.get("name") or "").strip()
        pkg_uid = str(entry.get("uuid") or "").strip()
        dtype = str(entry.get("datatype") or "N/A")
        ccls = str(entry.get("concept_class") or entry.get("conceptClass") or "Misc")

        existing_uid = _find_existing_concept_uuid(client, nm, pkg_uid) if client is not None else None
        if existing_uid:
            live_uuids[nm] = existing_uid
            confirmed_uuids[_norm(nm)] = existing_uid
            stats["reuse"] += 1
            stats["reused"] += 1
            plan_rows.append(["concept", nm, dtype, ccls, "REUSE", existing_uid, "Existing concept reused"])
            return

        if config_only or not apply or client is None:
            stats["create"] += 1
            plan_rows.append(["concept", nm, dtype, ccls, "CREATE" if not config_only else "MISSING", pkg_uid, "Dry-run / offline"])
            return

        try:
            resolved_cls = _resolve_class(ccls)
            entry_to_create = dict(entry)
            entry_to_create["datatype"] = _resolve_datatype(dtype)
            is_numeric = dtype.strip().lower() == "numeric"
            numeric_extras = {
                k: entry[k] for k in _NUMERIC_ATTR_KEYS if k in entry and entry[k] is not None
            } if is_numeric else {}

            try:
                created = client.create_concept(entry_to_create, resolved_cls)
            except Exception as first_exc:
                # Fallback for older OpenMRS REST builds that reject ConceptNumeric fields on initial POST:
                # create the ConceptNumeric with datatype UUID first, then POST numeric attributes to /concept/{uuid}.
                if is_numeric and numeric_extras:
                    base_entry = {k: v for k, v in entry_to_create.items() if k not in _NUMERIC_ATTR_KEYS}
                    created = client.create_concept(base_entry, resolved_cls)
                    new_uid_tmp = str(created["uuid"])
                    try:
                        r_num = client.session.post(
                            client._url(f"/ws/rest/v1/concept/{new_uid_tmp}"),
                            data=json.dumps(numeric_extras),
                            timeout=30,
                        )
                        if r_num.status_code >= 400:
                            log_fn(f"  WARNING setting numeric properties on '{nm}': HTTP {r_num.status_code}")
                    except Exception as num_exc:
                        log_fn(f"  WARNING setting numeric properties on '{nm}': {error_detail(num_exc)}")
                else:
                    raise first_exc

            new_uid = str(created["uuid"])
            live_uuids[nm] = new_uid
            confirmed_uuids[_norm(nm)] = new_uid
            stats["create"] += 1
            stats["created"] += 1
            plan_rows.append(["concept", nm, dtype, ccls, "CREATED", new_uid, "Created on OpenMRS 3"])
        except Exception as exc:
            stats["failed"] += 1
            err = error_detail(exc)
            plan_rows.append(["concept", nm, dtype, ccls, "ERROR", pkg_uid, err])
            log_fn(f"  ERROR creating concept '{nm}': {err}")

    for c in non_coded:
        _handle_concept(c, False)
    for c in coded:
        _handle_concept(c, True)

    # Link coded answers on confirmed live coded concepts (only using confirmed server answer UUIDs)
    if client is not None and apply and not config_only:
        for c in coded:
            if cancel_fn and cancel_fn():
                break
            nm = str(c.get("fully_specified_name") or c.get("name") or "").strip()
            cuid = confirmed_uuids.get(_norm(nm))
            raw_answers = c.get("answers") or []
            if not cuid or not raw_answers:
                continue
            ans_uuids: List[str] = []
            for a in raw_answers:
                anm = str(a.get("fully_specified_name") or a.get("name") or "") if isinstance(a, dict) else str(a)
                auid = confirmed_uuids.get(_norm(anm))
                if auid and auid not in ans_uuids:
                    ans_uuids.append(str(auid))
            if ans_uuids:
                try:
                    existing_full = client.get_concept(cuid)
                    existing_ans = [a.get("uuid") for a in (existing_full.get("answers") or []) if isinstance(a, dict) and a.get("uuid")]
                    merged_ans = list(dict.fromkeys(existing_ans + ans_uuids))
                    if len(merged_ans) > len(existing_ans):
                        client.set_answers(cuid, merged_ans)
                except Exception as exc:
                    log_fn(f"  WARNING linking answers for '{nm}': {error_detail(exc)}")

    # Create or reuse ConvSets bottom-up
    live_norm = {_norm(k): v for k, v in live_uuids.items()}
    for s in ordered_sets:
        if cancel_fn and cancel_fn():
            break
        nm = str(s.get("fully_specified_name") or s.get("name") or "").strip()
        pkg_uid = str(s.get("uuid") or "").strip()
        ccls = str(s.get("concept_class") or s.get("conceptClass") or "ConvSet")
        raw_members = s.get("set_members") or []
        member_lookup = confirmed_uuids if (client is not None and apply and not config_only) else live_norm
        member_uuids = [member_lookup[_norm(m)] for m in raw_members if _norm(m) in member_lookup]

        existing_uid = _find_existing_concept_uuid(client, nm, pkg_uid) if client is not None else None
        if existing_uid:
            live_uuids[nm] = existing_uid
            live_norm[_norm(nm)] = existing_uid
            confirmed_uuids[_norm(nm)] = existing_uid
            stats["reuse"] += 1
            stats["reused"] += 1
            if client is not None and apply and not config_only and member_uuids:
                try:
                    existing_full = client.get_concept(existing_uid)
                    existing_mems = [
                        m.get("uuid")
                        for m in (existing_full.get("setMembers") or [])
                        if isinstance(m, dict) and m.get("uuid")
                    ]
                    merged_mems = list(dict.fromkeys(existing_mems + member_uuids))
                    if len(merged_mems) > len(existing_mems):
                        client.set_members(existing_uid, merged_mems)
                except Exception as exc:
                    log_fn(f"  WARNING linking set members for existing '{nm}': {error_detail(exc)}")
            plan_rows.append(["set", nm, "N/A", ccls, "REUSE", existing_uid, f"Reused ConvSet ({len(member_uuids)} members)"])
            continue

        if config_only or not apply or client is None:
            stats["create"] += 1
            plan_rows.append(["set", nm, "N/A", ccls, "CREATE" if not config_only else "MISSING", pkg_uid, f"{len(raw_members)} members"])
            continue

        try:
            s_entry = dict(s)
            s_entry["datatype"] = _resolve_datatype("N/A")
            created = client.create_concept(s_entry, _resolve_class(ccls))
            new_uid = str(created["uuid"])
            if member_uuids:
                try:
                    client.set_members(new_uid, member_uuids)
                except Exception as mem_exc:
                    log_fn(f"  WARNING linking set members for '{nm}': {error_detail(mem_exc)}")
            live_uuids[nm] = new_uid
            live_norm[_norm(nm)] = new_uid
            confirmed_uuids[_norm(nm)] = new_uid
            stats["create"] += 1
            stats["created"] += 1
            plan_rows.append(["set", nm, "N/A", ccls, "CREATED", new_uid, f"Created ConvSet ({len(member_uuids)} members)"])
        except Exception as exc:
            stats["failed"] += 1
            err = error_detail(exc)
            plan_rows.append(["set", nm, "N/A", ccls, "ERROR", pkg_uid, err])
            log_fn(f"  ERROR creating concept set '{nm}': {err}")

    return live_uuids, plan_rows, stats


def import_and_publish_o3_form(
    client: OpenMRSClient,
    schema: Dict[str, Any],
    *,
    publish: bool = True,
    log_fn: Callable[[str], None],
) -> Dict[str, Any]:
    """Create or update an OpenMRS 3 form + clobdata JSON schema resource, and optionally publish."""
    form_name = str(schema.get("name") or "Tabular Form").strip()
    form_uuid = str(schema.get("uuid") or "").strip()
    form_version = str(schema.get("version") or "1.0")
    form_desc = str(schema.get("description") or form_name)

    # Resolve existing form by UUID OR exact name to avoid duplicate form name errors
    existing = get_form(client, form_uuid) if form_uuid else None
    if existing is None:
        try:
            r = client.session.get(
                client._url("/ws/rest/v1/form"),
                params={"q": form_name, "v": "full"},
                timeout=30,
            )
            if r.status_code == 200:
                for cand in (r.json().get("results") or []):
                    if isinstance(cand, dict) and _norm(cand.get("name")) == _norm(form_name) and not cand.get("retired"):
                        existing = cand
                        form_uuid = str(cand["uuid"])
                        schema["uuid"] = form_uuid
                        break
        except Exception:
            pass

    payload: Dict[str, Any] = {
        "name": form_name,
        "description": form_desc,
        "version": form_version,
        "published": bool(publish),
    }
    if schema.get("encounterType"):
        payload["encounterType"] = schema["encounterType"]

    if existing:
        log_fn(f"  Updating existing O3 form '{form_name}' ({form_uuid})...")
        save_form(client, form_uuid, payload)
    else:
        if form_uuid:
            payload["uuid"] = form_uuid
        created = create_form(client, payload)
        form_uuid = str(created.get("uuid") or form_uuid)
        schema["uuid"] = form_uuid
        log_fn(f"  Created O3 form '{form_name}' ({form_uuid}).")

    schema_str = json.dumps(schema, indent=2, ensure_ascii=False)
    clob_uuid = ""
    try:
        clob = upload_clobdata(client, schema_str)
        clob_uuid = str(clob["uuid"])
        value_ref = clob_uuid
    except Exception as clob_exc:
        log_fn(f"  WARNING uploading clobdata for '{form_name}' ({error_detail(clob_exc)}); using inline schema payload.")
        value_ref = schema_str

    try:
        existing_resources = get_form_resources(client, form_uuid)
        for res_item in existing_resources:
            r_name = str(res_item.get("name") or "")
            r_dtype = str(res_item.get("dataType") or "")
            if (
                r_name in (RESOURCE_NAME, "jsonSchema", "JSON Schema")
                or r_dtype == "AmpathJsonSchema"
            ) and res_item.get("uuid"):
                try:
                    delete_form_resource(client, form_uuid, str(res_item["uuid"]))
                except Exception as del_exc:
                    log_fn(f"  WARNING removing old schema resource '{r_name}': {error_detail(del_exc)}")
    except Exception as res_exc:
        log_fn(f"  WARNING reading existing form resources for '{form_name}': {error_detail(res_exc)}")

    create_form_resource(
        client,
        form_uuid,
        {
            "name": RESOURCE_NAME,
            "dataType": "AmpathJsonSchema",
            "valueReference": value_ref,
        },
    )
    if publish:
        try:
            save_form(client, form_uuid, {"published": True})
        except Exception:
            pass
    log_fn(f"  Uploaded JSON schema (clob={clob_uuid}) and {'published' if publish else 'saved as draft'} '{form_name}'.")
    return {
        "name": form_name,
        "uuid": form_uuid,
        "clob_uuid": clob_uuid,
        "published": bool(publish),
    }


# ---------------------------------------------------------------------------
# OpenMRS 3 SPA Live Table SSH / Docker Auto-Discovery & Deployer
# ---------------------------------------------------------------------------
_LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1", "host.docker.internal"}


def _looks_like_o3_index_html(html: Optional[str]) -> bool:
    low = (html or "").lower()
    return any(tok in low for tok in ("initializespa", "/openmrs/spa", "systemjs-importmap", "omrs-workspaces-container", "openmrs-routes"))


def _rank_o3_containers(containers: Sequence[str], preferred_container: Optional[str]) -> List[str]:
    pref = (preferred_container or "").strip()

    def _score(name: str) -> Tuple[int, str]:
        low = name.lower()
        if pref and name == pref:
            return (0, low)
        has_o3 = ("openmrs" in low) or ("o3" in low)
        has_fe = ("frontend" in low) or ("spa" in low)
        if has_o3 and has_fe:
            return (1, low)
        if has_fe:
            return (2, low)
        if has_o3 and "db" not in low and "backend" not in low:
            return (3, low)
        if any(h in low for h in ("gateway", "proxy", "nginx")):
            return (4, low)
        if has_o3:
            return (5, low)
        return (6, low)

    return sorted(list(containers), key=_score)


def is_local_docker_target(host: Optional[str], deployment_type: Optional[str] = "docker") -> bool:
    """Return True when targeting OpenMRS 3 Docker on the SAME machine (Linux or Windows) and `docker ps` works locally."""
    from backend.modules.concepts.bahmni_ssh_deployer import normalize_deployment_type, parse_ssh_host

    mode = normalize_deployment_type(deployment_type)
    if mode not in ("docker", "windows_docker"):
        return False
    clean_host = parse_ssh_host(host or "").lower().strip("[]")
    if clean_host not in _LOCAL_HOSTS:
        return False
    try:
        chk = subprocess.run(["docker", "ps", "-q"], capture_output=True, text=True, timeout=8)
        return chk.returncode == 0
    except Exception:
        return False


def _ssh_exec(cli: Any, cmd: str, *, use_sudo: bool = False) -> Tuple[int, str, str]:
    if use_sudo and hasattr(cli, "exec_privileged"):
        return cli.exec_privileged(cmd, use_sudo=True)
    return cli.exec(cmd)


def _detect_o3_spa_in_docker(
    cli: Any,
    preferred_container: Optional[str],
    preferred_dir: Optional[str],
) -> Tuple[Optional[str], Optional[str], bool]:
    """Locate `(container_name, spa_dir_with_index_html, use_sudo_docker)` inside a Docker host running OpenMRS 3."""
    use_sudo = False
    rc, out, _ = cli.exec("docker ps --format '{{.Names}}' 2>/dev/null || sudo -n docker ps --format '{{.Names}}' 2>/dev/null")
    if (rc != 0 or not out.strip()) and hasattr(cli, "exec_privileged"):
        rc_s, out_s, _ = cli.exec_privileged("docker ps --format '{{.Names}}' 2>/dev/null", use_sudo=True)
        if rc_s == 0 and out_s.strip():
            rc, out, use_sudo = rc_s, out_s, True
    if rc != 0 or not out.strip():
        return None, None, False
    containers = [ln.strip() for ln in out.splitlines() if ln.strip()]
    ordered = _rank_o3_containers(containers, preferred_container)
    cand_dirs = ([preferred_dir.rstrip("/")] if preferred_dir and preferred_dir not in ("/auto", "auto") else []) + list(O3_SPA_CANDIDATE_DIRS)
    fallback_hit: Optional[Tuple[str, str]] = None
    for cname in ordered:
        q_c = shlex.quote(cname)
        for d in cand_dirs:
            q_d = shlex.quote(f"{d}/index.html")
            rc2, _, _ = _ssh_exec(cli, f"docker exec {q_c} test -f {q_d} 2>/dev/null", use_sudo=use_sudo)
            if rc2 == 0:
                if preferred_container and cname == preferred_container:
                    return cname, d, use_sudo
                rc_h, html_txt, _ = _ssh_exec(cli, f"docker exec {q_c} cat {q_d} 2>/dev/null", use_sudo=use_sudo)
                if rc_h == 0 and _looks_like_o3_index_html(html_txt):
                    return cname, d, use_sudo
                if fallback_hit is None:
                    fallback_hit = (cname, d)
        # Fallback fast find inside likely O3 frontend container
        if any(h in cname.lower() for h in ("frontend", "spa", "nginx", "gateway")):
            rc3, fout, _ = _ssh_exec(
                cli,
                f"docker exec {q_c} sh -c 'find /usr/share/nginx /var/www /opt /app -maxdepth 4 -name index.html 2>/dev/null | head -n 5'",
                use_sudo=use_sudo,
            )
            if rc3 == 0 and fout.strip():
                for line in fout.splitlines():
                    p = line.strip()
                    if p.endswith("/index.html"):
                        d_found = p[:-len("/index.html")]
                        rc_h, html_txt, _ = _ssh_exec(cli, f"docker exec {q_c} cat {shlex.quote(p)} 2>/dev/null", use_sudo=use_sudo)
                        if rc_h == 0 and _looks_like_o3_index_html(html_txt):
                            return cname, d_found, use_sudo
                        if fallback_hit is None:
                            fallback_hit = (cname, d_found)
    if fallback_hit is not None:
        return fallback_hit[0], fallback_hit[1], use_sudo
    return None, None, use_sudo


def _detect_o3_spa_bare_metal(cli: Any, preferred_dir: Optional[str]) -> Optional[str]:
    cand_dirs = ([preferred_dir.rstrip("/")] if preferred_dir and preferred_dir not in ("/auto", "auto") else []) + list(O3_SPA_CANDIDATE_DIRS)
    for d in cand_dirs:
        rc, _, _ = cli.exec(f"test -f {shlex.quote(d + '/index.html')}")
        if rc == 0:
            return d
    return None


def fetch_o3_spa_files_via_ssh(
    *,
    host: str,
    username: str,
    password: str,
    port: int = 22,
    deployment_type: str = "docker",
    docker_container: Optional[str] = None,
    spa_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Read existing `index.html` and optional `imnid-tabular-o3.js` from an OpenMRS 3 SPA host/Docker."""
    from backend.modules.concepts.bahmni_ssh_deployer import (
        _SSHClient,
        is_local_windows_docker,
        normalize_deployment_type,
    )

    mode = normalize_deployment_type(deployment_type)
    if is_local_windows_docker(host, mode) or is_local_docker_target(host, mode):
        return _fetch_o3_spa_local_docker(docker_container, spa_dir, mode=mode)

    with _SSHClient(host, username, password, port=port) as cli:
        container: Optional[str] = None
        resolved_dir: Optional[str] = None
        use_sudo_docker = False
        if mode in ("docker", "windows_docker"):
            container, resolved_dir, use_sudo_docker = _detect_o3_spa_in_docker(cli, docker_container, spa_dir)
        if not resolved_dir:
            resolved_dir = _detect_o3_spa_bare_metal(cli, spa_dir)
        if not resolved_dir:
            raise RuntimeError(
                "Could not locate OpenMRS 3 SPA index.html on the server. "
                "Specify the SPA directory or Docker container name in Advanced Overrides."
            )

        def _read(rel: str) -> Optional[str]:
            fp = f"{resolved_dir}/{rel}"
            cmd = (
                f"docker exec {shlex.quote(container)} cat {shlex.quote(fp)} 2>/dev/null"
                if container
                else f"cat {shlex.quote(fp)} 2>/dev/null"
            )
            rc, out, _ = _ssh_exec(cli, cmd, use_sudo=use_sudo_docker if container else False)
            return out if rc == 0 and out else None

        return {
            "host": host,
            "deployment_type": mode,
            "docker_container": container,
            "use_sudo_docker": use_sudo_docker,
            "local_docker": False,
            "spa_dir": resolved_dir,
            "index_html": _read("index.html"),
            "live_table_js": _read("imnid-tabular-o3.js"),
        }


def _fetch_o3_spa_local_docker(
    docker_container: Optional[str],
    spa_dir: Optional[str],
    *,
    mode: str = "docker",
) -> Dict[str, Any]:
    """Discover and read OpenMRS 3 SPA `index.html` directly via local `docker exec` (Linux & Windows)."""
    proc = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=15)
    containers = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    ordered = _rank_o3_containers(containers, docker_container)
    cand_dirs = ([spa_dir.rstrip("/")] if spa_dir and spa_dir not in ("/auto", "auto") else []) + list(O3_SPA_CANDIDATE_DIRS)
    fallback_res: Optional[Dict[str, Any]] = None
    for cname in ordered:
        for d in cand_dirs:
            chk = subprocess.run(["docker", "exec", cname, "test", "-f", f"{d}/index.html"], capture_output=True, timeout=10)
            if chk.returncode == 0:
                idx = subprocess.run(["docker", "exec", cname, "cat", f"{d}/index.html"], capture_output=True, text=True, timeout=15)
                html_txt = idx.stdout if idx.returncode == 0 else None
                js = subprocess.run(["docker", "exec", cname, "cat", f"{d}/imnid-tabular-o3.js"], capture_output=True, text=True, timeout=15)
                res_obj = {
                    "host": "localhost",
                    "deployment_type": mode,
                    "docker_container": cname,
                    "local_docker": True,
                    "spa_dir": d,
                    "index_html": html_txt,
                    "live_table_js": js.stdout if js.returncode == 0 else None,
                }
                if (docker_container and cname == docker_container) or _looks_like_o3_index_html(html_txt):
                    return res_obj
                if fallback_res is None:
                    fallback_res = res_obj
    if fallback_res is not None:
        return fallback_res
    raise RuntimeError("Could not locate OpenMRS 3 SPA index.html in local Docker containers.")


def _fetch_o3_spa_local_windows_docker(docker_container: Optional[str], spa_dir: Optional[str]) -> Dict[str, Any]:
    return _fetch_o3_spa_local_docker(docker_container, spa_dir, mode="windows_docker")


def deploy_o3_spa_live_table_via_ssh(
    *,
    host: str,
    username: str,
    password: str,
    live_table_js_text: str,
    port: int = 22,
    deployment_type: str = "docker",
    docker_container: Optional[str] = None,
    spa_dir: Optional[str] = None,
    template_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Back up `index.html`, deploy `imnid-tabular-o3.js`, and inject `<script>` tag into O3 SPA."""
    from backend.modules.concepts.bahmni_ssh_deployer import (
        _SSHClient,
        is_local_windows_docker,
        normalize_deployment_type,
    )

    mode = normalize_deployment_type(deployment_type)
    ver = template_version or datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    fetched = fetch_o3_spa_files_via_ssh(
        host=host,
        username=username,
        password=password,
        port=port,
        deployment_type=mode,
        docker_container=docker_container,
        spa_dir=spa_dir,
    )
    existing_html = fetched.get("index_html") or ""
    if "<html" not in existing_html.lower():
        raise RuntimeError(f"Fetched {fetched['spa_dir']}/index.html does not look like valid HTML.")

    updated_html, html_action = inject_o3_index_html_script(existing_html, version=ver)
    if O3_INDEX_HTML_START not in updated_html or "</html>" not in updated_html.lower():
        raise RuntimeError("Updated O3 index.html failed post-injection sanity check.")

    r_container = fetched.get("docker_container")
    r_use_sudo = bool(fetched.get("use_sudo_docker"))
    r_local_docker = bool(fetched.get("local_docker")) or is_local_windows_docker(host, mode)
    r_dir = fetched["spa_dir"]
    js_b64 = base64.b64encode(live_table_js_text.encode("utf-8")).decode("ascii")
    html_b64 = base64.b64encode(updated_html.encode("utf-8")).decode("ascii")
    backup_note = f"{r_dir}/index.html.imnid_bak_{ts}"

    if r_local_docker:
        assert r_container
        subprocess.run(["docker", "exec", r_container, "cp", f"{r_dir}/index.html", backup_note], check=True, timeout=15)
        try:
            subprocess.run(
                ["docker", "exec", "-i", r_container, "sh", "-c", f"cat > {shlex.quote(r_dir + '/imnid-tabular-o3.js')} && chmod 644 {shlex.quote(r_dir + '/imnid-tabular-o3.js')}"],
                input=live_table_js_text.encode("utf-8"),
                check=True,
                timeout=20,
            )
            subprocess.run(
                ["docker", "exec", "-i", r_container, "sh", "-c", f"cat > {shlex.quote(r_dir + '/index.html')} && chmod 644 {shlex.quote(r_dir + '/index.html')}"],
                input=updated_html.encode("utf-8"),
                check=True,
                timeout=20,
            )
            chk_m = subprocess.run(
                ["docker", "exec", r_container, "grep", "-q", "IMNID_O3_TABULAR_START", f"{r_dir}/index.html"],
                capture_output=True,
                timeout=10,
            )
            if chk_m.returncode != 0:
                raise RuntimeError("Post-deploy verification failed: IMNID script marker missing from index.html")
        except Exception:
            subprocess.run(["docker", "exec", r_container, "cp", backup_note, f"{r_dir}/index.html"], timeout=15)
            raise
    else:
        with _SSHClient(host, username, password, port=port) as cli:
            def _run_target(inner_cmd: str) -> Tuple[int, str, str]:
                if r_container:
                    return _ssh_exec(
                        cli,
                        f"docker exec {shlex.quote(r_container)} sh -c {shlex.quote(inner_cmd)}",
                        use_sudo=r_use_sudo,
                    )
                rc_direct, out_d, err_d = cli.exec(inner_cmd)
                if rc_direct != 0 and hasattr(cli, "exec_privileged"):
                    return cli.exec_privileged(inner_cmd, use_sudo=True)
                return rc_direct, out_d, err_d

            # Backup original index.html
            rc_b, _, err_b = _run_target(f"cp -p {shlex.quote(r_dir + '/index.html')} {shlex.quote(backup_note)}")
            if rc_b != 0:
                raise RuntimeError(f"Could not back up {r_dir}/index.html: {err_b}")

            try:
                rc1, _, err1 = _run_target(
                    f"printf '%s' {shlex.quote(js_b64)} | base64 -d > {shlex.quote(r_dir + '/imnid-tabular-o3.js')} && chmod 644 {shlex.quote(r_dir + '/imnid-tabular-o3.js')}"
                )
                if rc1 != 0:
                    raise RuntimeError(f"Failed writing imnid-tabular-o3.js: {err1}")
                rc2, _, err2 = _run_target(
                    f"printf '%s' {shlex.quote(html_b64)} | base64 -d > {shlex.quote(r_dir + '/index.html')} && chmod 644 {shlex.quote(r_dir + '/index.html')}"
                )
                if rc2 != 0:
                    raise RuntimeError(f"Failed updating index.html: {err2}")
                # Verify marker is present
                rc3, _, _ = _run_target(f"grep -q 'IMNID_O3_TABULAR_START' {shlex.quote(r_dir + '/index.html')}")
                if rc3 != 0:
                    raise RuntimeError("Post-deploy verification failed: IMNID script marker missing from index.html")
            except Exception:
                # Auto-rollback original index.html
                _run_target(f"cp -p {shlex.quote(backup_note)} {shlex.quote(r_dir + '/index.html')}")
                raise

    return {
        "host": host,
        "deployment_type": mode,
        "docker_container": r_container,
        "spa_dir": r_dir,
        "backup_path": backup_note,
        "html_action": html_action,
        "deployed_files": ["imnid-tabular-o3.js", "index.html"],
    }


def _is_delivery_encounter_package(pkg: O3PackageData) -> bool:
    """Return True when a tabular package is a maternal labour/delivery/oxytocin chart."""
    if pkg.is_lcg:
        return True
    hints = ("oxytocin", "labour", "labor", "delivery", "induction", "partograph")
    for bf in pkg.bundled_forms:
        nm = str(bf.get("name") or "").lower()
        if any(h in nm for h in hints):
            return True
    return False


_UUID_TOKEN_RE = re.compile(
    r"\b([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\b"
)


def _rewrite_uuids_in_obj(obj: Any, uuid_map: Dict[str, str]) -> Any:
    """Recursively remap package concept UUIDs to live server UUIDs across dicts, lists, and strings."""
    if not uuid_map:
        return obj
    if isinstance(obj, dict):
        return {k: _rewrite_uuids_in_obj(v, uuid_map) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_rewrite_uuids_in_obj(item, uuid_map) for item in obj]
    if isinstance(obj, str):
        low = obj.lower()
        if low in uuid_map:
            return uuid_map[low]
        if "-" in obj and len(obj) > 36:
            return _UUID_TOKEN_RE.sub(lambda m: uuid_map.get(m.group(1).lower(), m.group(1)), obj)
        return obj
    return obj


# ---------------------------------------------------------------------------
# End-to-End CM-18 Orchestrator
# ---------------------------------------------------------------------------
def run_o3_tabular_import(
    folder: str,
    out_dir: str,
    *,
    url: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
    apply: bool = False,
    config_only: bool = False,
    publish_form: bool = True,
    auto_allow_decimal: bool = True,
    encounter_type: Optional[str] = None,
    existing_live_table_js: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
    cancel_fn: Optional[Callable[[], bool]] = None,
) -> O3TabularImportResult:
    """Execute the end-to-end OpenMRS 3 Tabular Form & Live In-Form Table Import (CM-18)."""

    def _log(msg: str) -> None:
        if log_fn:
            log_fn(msg)

    res = O3TabularImportResult()
    os.makedirs(out_dir, exist_ok=True)
    forms_dir = os.path.join(out_dir, "forms")
    live_dir = os.path.join(out_dir, "o3_live_table")
    os.makedirs(forms_dir, exist_ok=True)
    os.makedirs(live_dir, exist_ok=True)

    pkg_path = Path(folder)
    _log(f"Scanning OpenMRS 3 tabular package: {pkg_path} ...")
    pkg = load_o3_tabular_package(pkg_path, auto_allow_decimal=auto_allow_decimal)
    res.is_lcg = pkg.is_lcg
    res.source_format = pkg.source_format
    res.decimal_inferred = list(pkg.decimal_inferred)
    _log(
        f"  Detected format={pkg.source_format} | type={'WHO Labour Care Guide' if pkg.is_lcg else 'Generic Tabular Chart'} | "
        f"concepts={len(pkg.concepts)}, sets={len(pkg.concept_sets)}, bundled_forms={len(pkg.bundled_forms)}"
    )
    if res.decimal_inferred:
        _log(f"  Auto-enabled allowDecimal on {len(res.decimal_inferred)} numeric concept(s): {', '.join(res.decimal_inferred[:8])}")

    # Connect to OpenMRS 3 REST if URL provided
    client: Optional[OpenMRSClient] = None
    norm_url = _normalize_o3_base_url(url or "")
    if norm_url:
        client = OpenMRSClient(norm_url, user or "", password or "")
        try:
            _log(f"Testing OpenMRS 3 REST connection ({norm_url}) ...")
            client.test_connection()
            _log("  OpenMRS 3 REST authenticated successfully.")
        except Exception as exc:
            res.stop_msg = f"OpenMRS 3 connection failed: {error_detail(exc)}"
            res.exit_code = 2
            _log(f"ERROR: {res.stop_msg}")
            return res

    # 1. Resolve encounterType on OpenMRS 3 (WHO LCG & delivery/oxytocin charts prefer "Delivery Encounter")
    is_delivery_pkg = _is_delivery_encounter_package(pkg)
    if client is not None:
        et_uid, et_nm = resolve_o3_encounter_type(
            client,
            preferred=encounter_type,
            is_lcg=is_delivery_pkg,
            auto_create=bool(apply and pkg.is_lcg),
        )
        res.encounter_type_uuid = et_uid
        res.encounter_type_name = et_nm
        if et_uid:
            _log(f"  Resolved encounterType: {et_nm or et_uid} ({et_uid})")
        else:
            res.warnings.append("No encounterType found on server; forms may need encounterType assigned in Form Builder.")
    elif encounter_type:
        res.encounter_type_uuid = encounter_type.strip()

    # 2. Import / resolve concepts & ConvSets non-destructively
    live_uuid_map, plan_rows, stats = _import_or_resolve_o3_concepts(
        pkg,
        client,
        apply=apply,
        config_only=config_only,
        log_fn=_log,
        cancel_fn=cancel_fn,
    )
    res.counts = {"CREATE": stats["create"], "REUSE": stats["reuse"], "ERROR": stats["failed"]}
    res.created = stats["created"]
    res.reused = stats["reused"]
    res.failed = stats["failed"]

    # Write import_plan.csv & uuid_map.csv
    plan_csv = os.path.join(out_dir, "import_plan.csv")
    with open(plan_csv, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["kind", "name", "datatype", "class", "action", "uuid", "detail"])
        w.writerows(plan_rows)
    res.plan_csv_path = plan_csv

    umap_csv = os.path.join(out_dir, "uuid_map.csv")
    with open(umap_csv, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "uuid"])
        for nm, uid in sorted(live_uuid_map.items()):
            w.writerow([nm, uid])
    res.uuid_map_path = umap_csv

    # Save normalized O3 JSON concepts/sets inside output bundle for reuse
    if pkg.concepts:
        _atomic_write_text(
            os.path.join(out_dir, "concepts_import.json"),
            json.dumps(pkg.concepts, indent=2, ensure_ascii=False) + "\n",
        )
    if pkg.concept_sets:
        _atomic_write_text(
            os.path.join(out_dir, "concept_sets_import.json"),
            json.dumps(pkg.concept_sets, indent=2, ensure_ascii=False) + "\n",
        )

    # 3. Build O3 React Form Engine schema(s) + Live Auto-Updating `imnid-tabular-o3.js`
    forms_to_import: List[Dict[str, Any]] = []
    lcg_cmap: Optional[Dict[str, Dict[str, str]]] = None
    generic_schemas: List[Dict[str, Any]] = []
    extra_schema_entries: Dict[str, Dict[str, Any]] = {}

    # Build package-UUID -> live-server-UUID map for rewriting bundled forms & live-table schemas
    live_by_norm = {_norm(k): v for k, v in live_uuid_map.items() if k and v}
    pkg_to_live_uuids: Dict[str, str] = {}
    for item in list(pkg.concepts) + list(pkg.concept_sets):
        nm = str(item.get("fully_specified_name") or item.get("name") or "").strip()
        pkg_uid = str(item.get("uuid") or "").strip()
        live_uid = live_by_norm.get(_norm(nm), "")
        if pkg_uid and live_uid and pkg_uid.lower() != live_uid.lower():
            pkg_to_live_uuids[pkg_uid.lower()] = live_uid

    if pkg.is_lcg:
        lcg_cmap = resolve_o3_lcg_concept_map(pkg=pkg, live_uuid_map=live_uuid_map)
        lcg_form = build_o3_lcg_form_schema(
            lcg_cmap,
            encounter_type_uuid=res.encounter_type_uuid,
            published=publish_form,
        )
        fpath = os.path.join(forms_dir, "WHO_Labour_Care_Guide.form.json")
        _atomic_write_text(fpath, json.dumps(lcg_form, indent=2, ensure_ascii=False) + "\n")
        res.forms_generated.append(fpath)
        forms_to_import.append(lcg_form)
        _log("Generated OpenMRS 3 WHO Labour Care Guide form schema (forms/WHO_Labour_Care_Guide.form.json).")
    elif pkg.bundled_forms:
        bundled_form_names_norm: set[str] = set()
        for idx, bf in enumerate(pkg.bundled_forms):
            bf_copy = _rewrite_uuids_in_obj(copy.deepcopy(bf), pkg_to_live_uuids)
            if res.encounter_type_uuid and (encounter_type or not bf_copy.get("encounterType")):
                bf_copy["encounterType"] = res.encounter_type_uuid
            bf_copy["published"] = bool(publish_form)
            nm = str(bf_copy.get("name") or f"Form_{idx + 1}").strip()
            bundled_form_names_norm.add(_norm(nm))
            safe = re.sub(r"[^A-Za-z0-9]+", "_", nm).strip("_") or f"Form_{idx + 1}"
            fpath = os.path.join(forms_dir, f"{safe}.form.json")
            _atomic_write_text(fpath, json.dumps(bf_copy, indent=2, ensure_ascii=False) + "\n")
            res.forms_generated.append(fpath)
            forms_to_import.append(bf_copy)
            _log(f"Loaded bundled OpenMRS 3 form schema (forms/{safe}.form.json).")

        # Preserve matching bundled live-table entries (e.g. oxytocin_multip / oxytocin_primi)
        # without clobbering unrelated already-deployed server forms (e.g. LCG).
        for ek, entry in (pkg.bundled_live_table_schemas or {}).items():
            fn = _norm(entry.get("formName") or entry.get("title"))
            if fn and fn in bundled_form_names_norm:
                extra_schema_entries[ek] = _rewrite_uuids_in_obj(copy.deepcopy(entry), pkg_to_live_uuids)
    else:
        pairs = build_o3_generic_tabular_forms_and_schemas(
            pkg,
            live_uuid_map=live_uuid_map,
            encounter_type_uuid=res.encounter_type_uuid,
            published=publish_form,
        )
        for idx, (o3_form, live_sc) in enumerate(pairs):
            safe = re.sub(r"[^A-Za-z0-9]+", "_", str(o3_form.get("name") or f"Tabular_{idx + 1}")).strip("_") or f"Tabular_{idx + 1}"
            fpath = os.path.join(forms_dir, f"{safe}.form.json")
            _atomic_write_text(fpath, json.dumps(o3_form, indent=2, ensure_ascii=False) + "\n")
            res.forms_generated.append(fpath)
            forms_to_import.append(o3_form)
            generic_schemas.append(live_sc)
            _log(f"Generated OpenMRS 3 tabular form schema (forms/{safe}.form.json).")

    # 4. Generate & validate `imnid-tabular-o3.js`
    merged_js, js_action = merge_o3_live_table_js(
        existing_live_table_js,
        lcg_concept_map=lcg_cmap,
        generic_schemas=generic_schemas,
        extra_schema_entries=extra_schema_entries or None,
    )
    js_path = os.path.join(live_dir, "imnid-tabular-o3.js")
    _atomic_write_text(js_path, merged_js)
    js_err = validate_js_syntax(js_path)
    if js_err:
        raise ValueError(f"Generated imnid-tabular-o3.js failed JS syntax validation: {js_err}")
    res.live_table_js_path = js_path
    _log(f"Prepared OpenMRS 3 live in-form table engine (o3_live_table/imnid-tabular-o3.js [{js_action}]).")

    install_txt = os.path.join(out_dir, "INSTALL_O3_LIVE_TABLE.txt")
    _atomic_write_text(
        install_txt,
        "OpenMRS 3 Live Auto-Updating In-Form Table Installation\n"
        "=======================================================\n\n"
        "If you enabled SSH/Docker Auto-Deploy in CM-18, this is already deployed automatically.\n"
        "For manual installation on an OpenMRS 3 server:\n\n"
        "  1. Copy `o3_live_table/imnid-tabular-o3.js` into your O3 SPA directory next to `index.html`\n"
        "     (e.g. `/usr/share/nginx/html/imnid-tabular-o3.js` inside your O3 frontend container).\n"
        "  2. Add these 3 lines directly before `</body>` in `index.html`:\n"
        "       <!-- IMNID_O3_TABULAR_START -->\n"
        '       <script src="/openmrs/spa/imnid-tabular-o3.js" defer></script>\n'
        "       <!-- IMNID_O3_TABULAR_END -->\n"
        "  3. Hard-refresh OpenMRS 3 (Ctrl+Shift+R) and open the form in Patient Chart -> Forms.\n",
    )
    res.install_guide_path = install_txt

    # 5. Upload & publish O3 form(s) to OpenMRS 3 REST on Live Apply
    if apply and client is not None and not (cancel_fn and cancel_fn()):
        for form_obj in forms_to_import:
            try:
                imp = import_and_publish_o3_form(client, form_obj, publish=publish_form, log_fn=_log)
                res.forms_imported.append(imp)
            except Exception as f_exc:
                err = error_detail(f_exc)
                res.failed += 1
                res.warnings.append(f"Failed importing O3 form '{form_obj.get('name')}': {err}")
                _log(f"  ERROR importing O3 form '{form_obj.get('name')}': {err}")

    # 6. Write summary.txt
    summary_lines = [
        "OpenMRS 3 Tabular Form & Live In-Form Table Importer (CM-18) - Summary",
        "======================================================================",
        f"Generated: {datetime.datetime.now().isoformat(timespec='seconds')}",
        f"Mode: {'APPLY (writes enabled)' if apply else 'DRY RUN (no server writes)'} | "
        f"Scope: {'Form & Live Table Only' if config_only else 'Full Import (Concepts + Form + Live Table)'}",
        f"Package: {pkg_path} (format={pkg.source_format}, type={'WHO LCG' if pkg.is_lcg else 'Generic Tabular'})",
        f"Server: {url or '(offline)'}",
        f"Encounter Type: {res.encounter_type_name or '(none)'} ({res.encounter_type_uuid or 'n/a'})",
        "",
        f"Concepts & Sets: CREATE={res.counts.get('CREATE', 0)}  REUSE={res.counts.get('REUSE', 0)}  "
        f"CREATED={res.created}  FAILED={res.failed}",
        f"O3 Form Schemas Generated ({len(res.forms_generated)}): {', '.join(os.path.basename(p) for p in res.forms_generated)}",
    ]
    if res.forms_imported:
        for fi in res.forms_imported:
            summary_lines.append(
                f"  Imported O3 Form: {fi['name']} (uuid={fi['uuid']}, clob={fi['clob_uuid']}, published={fi['published']})"
            )
    summary_lines.append("Live In-Form Table Script: o3_live_table/imnid-tabular-o3.js")
    if res.warnings:
        summary_lines.append("")
        summary_lines.append("Warnings:")
        for w in res.warnings:
            summary_lines.append(f"  - {w}")
    if not apply:
        summary_lines.extend(["", "DRY RUN: no concepts or forms were written to OpenMRS 3."])

    summary_path = os.path.join(out_dir, "summary.txt")
    _atomic_write_text(summary_path, "\n".join(summary_lines) + "\n")
    res.summary_path = summary_path
    res.exit_code = 1 if res.failed > 0 else 0
    return res
