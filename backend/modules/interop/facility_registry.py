from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union

import requests

from backend.core.config import settings
from backend.core.database import get_db_connection
from backend.core.tls import request_with_tls_fallback, resolve_tls_verify

try:
    from backend.modules.interop.config import (
        FACILITIES as BUILTIN_FACILITIES,
        is_learning_site_facility,
    )
except ImportError:
    from config import (
        FACILITIES as BUILTIN_FACILITIES,
        is_learning_site_facility,
    )

logger = logging.getLogger("imnid.interop.facilities")


def _slug_code(name: str, fallback_uid: str = "") -> str:
    words = [w for w in re.split(r"[^A-Za-z0-9]+", (name or "").strip()) if w]
    if len(words) >= 2:
        code = "".join(w[0].upper() for w in words[:4])
    elif words:
        code = words[0][:4].upper()
    else:
        code = (fallback_uid or "FAC")[:6].upper()
    if len(code) < 3 and fallback_uid:
        code = (code + fallback_uid[:4].upper())[:6]
    return code


def ensure_builtin_facilities_seeded() -> None:
    """Seed built-in IMNID facilities once into interop_facilities without overwriting admin edits."""
    try:
        conn = get_db_connection()
        row = conn.execute("SELECT COUNT(*) FROM interop_facilities").fetchone()
        count = row[0] if row else 0
        if count == 0:
            now = datetime.now(timezone.utc).isoformat()
            for name, code in BUILTIN_FACILITIES:
                conn.execute(
                    """
                    INSERT INTO interop_facilities (code, name, dhis2_org_unit_id, mfr_code, source, active, updated_at)
                    VALUES (?, ?, '', '', 'builtin', 1, ?)
                    ON CONFLICT(code) DO NOTHING
                    """,
                    (code, name, now),
                )
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning("Could not seed built-in facilities: %s", exc)


def list_facilities(*, include_inactive: bool = False) -> List[Dict[str, Any]]:
    ensure_builtin_facilities_seeded()
    try:
        conn = get_db_connection()
        sql = "SELECT * FROM interop_facilities"
        if not include_inactive:
            sql += " WHERE active = 1"
        sql += " ORDER BY name ASC"
        rows = conn.execute(sql).fetchall()
        conn.close()
        out = []
        for r in rows:
            d = dict(r)
            d["active"] = bool(d.get("active", 1))
            d["is_learning_site"] = is_learning_site_facility(d.get("code", ""), d.get("name", ""))
            out.append(d)
        if out:
            return out
    except Exception as exc:
        logger.warning("Facility registry query failed, using built-in defaults: %s", exc)
    return [
        {
            "name": name,
            "code": code,
            "dhis2_org_unit_id": "",
            "mfr_code": "",
            "source": "builtin",
            "active": True,
            "is_learning_site": is_learning_site_facility(code, name),
        }
        for name, code in BUILTIN_FACILITIES
    ]


def upsert_facility(
    *,
    name: str,
    code: str,
    dhis2_org_unit_id: str = "",
    mfr_code: str = "",
    source: str = "manual",
    active: bool = True,
) -> Dict[str, Any]:
    ensure_builtin_facilities_seeded()
    clean_name = (name or "").strip()
    clean_code = (code or "").strip().upper() or _slug_code(clean_name, dhis2_org_unit_id)
    if not clean_name:
        raise ValueError("Facility name is required.")
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO interop_facilities (code, name, dhis2_org_unit_id, mfr_code, source, active, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(code) DO UPDATE SET
            name = excluded.name,
            dhis2_org_unit_id = CASE WHEN excluded.dhis2_org_unit_id != '' THEN excluded.dhis2_org_unit_id ELSE interop_facilities.dhis2_org_unit_id END,
            mfr_code = CASE WHEN excluded.mfr_code != '' THEN excluded.mfr_code ELSE interop_facilities.mfr_code END,
            source = excluded.source,
            active = excluded.active,
            updated_at = excluded.updated_at
        """,
        (clean_code, clean_name, (dhis2_org_unit_id or "").strip(), (mfr_code or "").strip(), source, 1 if active else 0, now),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM interop_facilities WHERE code = ?", (clean_code,)).fetchone()
    conn.close()
    res = dict(row) if row else {"code": clean_code, "name": clean_name}
    res["active"] = bool(res.get("active", 1))
    res["is_learning_site"] = is_learning_site_facility(res.get("code", clean_code), res.get("name", clean_name))
    return res


def delete_facility(code: str) -> bool:
    conn = get_db_connection()
    cur = conn.execute("DELETE FROM interop_facilities WHERE UPPER(code) = UPPER(?)", (code.strip(),))
    conn.commit()
    ok = cur.rowcount > 0
    conn.close()
    return ok


def resolve_facility_code(facility_name: str) -> str:
    needle = (facility_name or "").strip().lower()
    if not needle:
        return ""
    for f in list_facilities(include_inactive=True):
        if f["name"].strip().lower() == needle or f["code"].strip().lower() == needle:
            return f["code"]
        if f.get("mfr_code") and f["mfr_code"].strip().lower() == needle:
            return f["code"]
    return _slug_code(facility_name)


def resolve_facility_org_unit_id(facility_name_or_code: str) -> str:
    needle = (facility_name_or_code or "").strip().lower()
    if not needle:
        return ""
    for f in list_facilities(include_inactive=True):
        if f["name"].strip().lower() == needle or f["code"].strip().lower() == needle:
            return str(f.get("dhis2_org_unit_id") or "")
    return ""


def _disambiguate_code(candidate: str, name: str, uid: str, used_codes_to_name: Dict[str, str]) -> str:
    """Ensure auto-generated slug codes do not collide with a different existing facility."""
    norm = (candidate or "").strip().upper() or _slug_code(name, uid)
    owner = used_codes_to_name.get(norm)
    if owner is None or owner == name.strip().lower():
        return norm
    suffix = re.sub(r"[^A-Za-z0-9]", "", uid or "")[:4].upper()
    if suffix:
        alt = f"{norm[:6]}_{suffix}"
        if used_codes_to_name.get(alt) in (None, name.strip().lower()):
            return alt
    idx = 2
    while True:
        alt = f"{norm[:8]}_{idx}"
        if used_codes_to_name.get(alt) in (None, name.strip().lower()):
            return alt
        idx += 1


def sync_facilities_from_dhis2(
    *,
    base_url: str,
    username: str,
    password: str,
    level: Optional[int] = None,
    name_filter: Optional[str] = None,
    leaf_only: bool = False,
    tls_verify: Optional[Union[bool, str]] = None,
    ca_cert_pem: Optional[str] = None,
) -> Dict[str, Any]:
    """Pull facilities dynamically from DHIS2 /api/organisationUnits (paginated) and upsert into registry."""
    clean_base = base_url.strip().rstrip("/")
    api_root = clean_base if clean_base.lower().endswith("/api") else f"{clean_base}/api"
    url = f"{api_root}/organisationUnits.json"
    filters: List[str] = []
    if level is not None:
        filters.append(f"level:eq:{int(level)}")
    if name_filter and name_filter.strip():
        filters.append(f"displayName:ilike:{name_filter.strip()}")
    if leaf_only:
        filters.append("leaf:eq:true")

    verify_arg = tls_verify if isinstance(tls_verify, str) else resolve_tls_verify(
        verify_tls=tls_verify, ca_cert_pem=ca_cert_pem, system="dhis2"
    )

    page_size = 500
    max_pages = 200
    ous: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        params: Dict[str, Any] = {
            "fields": "id,code,displayName,level,leaf",
            "paging": "true",
            "page": page,
            "pageSize": page_size,
        }
        if filters:
            params["filter"] = filters

        resp, _ = request_with_tls_fallback(
            lambda v, _p=params: requests.get(
                url,
                auth=(username, password) if username else None,
                params=_p,
                headers={"Accept": "application/json"},
                timeout=(15, 60),
                verify=v,
            ),
            url,
            verify_arg=verify_arg,
            ca_cert_pem=ca_cert_pem,
        )
        resp.raise_for_status()
        payload = resp.json()
        batch = payload.get("organisationUnits") or []
        if not isinstance(batch, list) or not batch:
            break
        ous.extend(batch)
        pager = payload.get("pager") if isinstance(payload, dict) else None
        if isinstance(pager, dict):
            page_count = int(pager.get("pageCount") or 1)
            if page >= page_count:
                break
        elif len(batch) < page_size:
            break

    if leaf_only:
        ous = [o for o in ous if o.get("leaf") is not False]

    # Preload existing facilities ONCE to avoid O(N^2) DB round-trips and prevent slug collisions
    existing_all = list_facilities(include_inactive=True)
    by_name_lower: Dict[str, str] = {f["name"].strip().lower(): f["code"] for f in existing_all if f.get("name")}
    by_uid: Dict[str, str] = {
        str(f.get("dhis2_org_unit_id") or "").strip(): f["code"]
        for f in existing_all
        if str(f.get("dhis2_org_unit_id") or "").strip()
    }
    used_codes_to_name: Dict[str, str] = {
        f["code"].strip().upper(): f["name"].strip().lower()
        for f in existing_all
        if f.get("code")
    }

    now = datetime.now(timezone.utc).isoformat()
    ensure_builtin_facilities_seeded()
    conn = get_db_connection()
    synced = 0
    try:
        for ou in ous:
            name = str(ou.get("displayName") or "").strip()
            uid = str(ou.get("id") or "").strip()
            if not name or not uid:
                continue
            raw_code = str(ou.get("code") or "").strip()
            name_low = name.lower()
            existing_code = by_uid.get(uid) or by_name_lower.get(name_low) or ""
            if existing_code:
                code = existing_code.upper()
            else:
                code = _disambiguate_code(raw_code or _slug_code(name, uid), name, uid, used_codes_to_name)
            used_codes_to_name[code] = name_low
            by_name_lower[name_low] = code
            by_uid[uid] = code
            mfr_val = raw_code if raw_code and raw_code.upper() != code else ""
            conn.execute(
                """
                INSERT INTO interop_facilities (code, name, dhis2_org_unit_id, mfr_code, source, active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    name = excluded.name,
                    dhis2_org_unit_id = CASE WHEN excluded.dhis2_org_unit_id != '' THEN excluded.dhis2_org_unit_id ELSE interop_facilities.dhis2_org_unit_id END,
                    mfr_code = CASE WHEN excluded.mfr_code != '' THEN excluded.mfr_code ELSE interop_facilities.mfr_code END,
                    source = excluded.source,
                    active = excluded.active,
                    updated_at = excluded.updated_at
                """,
                (code, name, uid, mfr_val, "dhis2", 1, now),
            )
            synced += 1
        conn.commit()
    finally:
        conn.close()

    return {
        "source": "dhis2",
        "synced": synced,
        "total_facilities": len(list_facilities()),
    }


def sync_facilities_from_mfr(
    *,
    mfr_url: Optional[str] = None,
    api_key: Optional[str] = None,
    tls_verify: Optional[Union[bool, str]] = None,
) -> Dict[str, Any]:
    """
    Sync facilities from Ethiopia Master Facility Registry (MFR).
    Supports paginated HL7 FHIR R4 Location/Organization Bundles (`/Location`) and MFR REST JSON arrays.
    """
    url = (mfr_url or settings.MFR_BASE_URL or "").strip()
    if not url:
        raise ValueError("MFR URL is required (configure MFR_BASE_URL or provide mfr_url).")
    headers = {"Accept": "application/fhir+json, application/json"}
    key = (api_key or settings.MFR_API_KEY or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
        headers["X-API-Key"] = key

    verify_arg = tls_verify if isinstance(tls_verify, str) else resolve_tls_verify(verify_tls=tls_verify, system="mfr")

    entries: List[Dict[str, Any]] = []
    next_url: Optional[str] = url
    seen_urls: set = set()
    max_pages = 200
    pages = 0

    while next_url and pages < max_pages:
        if next_url in seen_urls:
            break
        seen_urls.add(next_url)
        pages += 1
        cur_url = next_url
        resp, _ = request_with_tls_fallback(
            lambda v, _u=cur_url: requests.get(_u, headers=headers, timeout=(15, 60), verify=v),
            cur_url,
            verify_arg=verify_arg,
        )
        resp.raise_for_status()
        data = resp.json()
        next_url = None

        if isinstance(data, dict) and data.get("resourceType") == "Bundle":
            for e in data.get("entry") or []:
                res = (e.get("resource") or {}) if isinstance(e, dict) else {}
                rtype = res.get("resourceType")
                if rtype in ("Location", "Organization"):
                    # Skip inactive FHIR Locations/Organizations
                    if rtype == "Location" and str(res.get("status") or "").strip().lower() == "inactive":
                        continue
                    if rtype == "Organization" and res.get("active") is False:
                        continue
                    name = str(res.get("name") or "").strip()
                    mfr_code = ""
                    for ident in res.get("identifier") or []:
                        if isinstance(ident, dict) and ident.get("value"):
                            mfr_code = str(ident["value"]).strip()
                            break
                    uid = str(res.get("id") or "").strip()
                    if name:
                        entries.append({"name": name, "mfr_code": mfr_code or uid, "code": mfr_code or _slug_code(name, uid), "uid": uid})
            for lnk in data.get("link") or []:
                if isinstance(lnk, dict) and str(lnk.get("relation") or "").lower() == "next" and lnk.get("url"):
                    next_url = str(lnk["url"]).strip()
                    break
        else:
            raw_list = (
                data if isinstance(data, list)
                else data.get("facilities") or data.get("data") or data.get("items") or data.get("results") or []
            )
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                if item.get("active") is False or str(item.get("status") or "").strip().lower() == "inactive":
                    continue
                name = str(item.get("name") or item.get("facilityName") or item.get("displayName") or "").strip()
                mfr_code = str(item.get("mfrCode") or item.get("code") or item.get("facilityCode") or item.get("id") or "").strip()
                dhis2_uid = str(item.get("dhis2OrgUnitId") or item.get("orgUnitId") or "").strip()
                if name:
                    entries.append(
                        {
                            "name": name,
                            "mfr_code": mfr_code,
                            "code": mfr_code or _slug_code(name),
                            "dhis2_org_unit_id": dhis2_uid,
                            "uid": mfr_code,
                        }
                    )
            if isinstance(data, dict) and data.get("next"):
                next_url = str(data["next"]).strip()

    existing_all = list_facilities(include_inactive=True)
    by_mfr_lower: Dict[str, str] = {
        str(f.get("mfr_code") or "").strip().lower(): f["code"]
        for f in existing_all
        if str(f.get("mfr_code") or "").strip()
    }
    by_name_lower: Dict[str, str] = {f["name"].strip().lower(): f["code"] for f in existing_all if f.get("name")}
    used_codes_to_name: Dict[str, str] = {
        f["code"].strip().upper(): f["name"].strip().lower()
        for f in existing_all
        if f.get("code")
    }

    now = datetime.now(timezone.utc).isoformat()
    ensure_builtin_facilities_seeded()
    conn = get_db_connection()
    synced = 0
    try:
        for entry in entries:
            name = entry["name"]
            mfr_code = entry.get("mfr_code", "")
            name_low = name.lower()
            existing_code = (by_mfr_lower.get(mfr_code.lower()) if mfr_code else None) or by_name_lower.get(name_low) or ""
            if existing_code:
                code = existing_code.upper()
            else:
                code = _disambiguate_code(entry["code"], name, entry.get("uid", ""), used_codes_to_name)
            used_codes_to_name[code] = name_low
            by_name_lower[name_low] = code
            if mfr_code:
                by_mfr_lower[mfr_code.lower()] = code
            conn.execute(
                """
                INSERT INTO interop_facilities (code, name, dhis2_org_unit_id, mfr_code, source, active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    name = excluded.name,
                    dhis2_org_unit_id = CASE WHEN excluded.dhis2_org_unit_id != '' THEN excluded.dhis2_org_unit_id ELSE interop_facilities.dhis2_org_unit_id END,
                    mfr_code = CASE WHEN excluded.mfr_code != '' THEN excluded.mfr_code ELSE interop_facilities.mfr_code END,
                    source = excluded.source,
                    active = excluded.active,
                    updated_at = excluded.updated_at
                """,
                (code, name, entry.get("dhis2_org_unit_id", ""), mfr_code, "mfr", 1, now),
            )
            synced += 1
        conn.commit()
    finally:
        conn.close()

    return {
        "source": "mfr",
        "synced": synced,
        "total_facilities": len(list_facilities()),
    }
