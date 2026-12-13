"""Shared DHIS2 helper to fetch only Organisation Units accessible to the connected DHIS2 user.

Combines DHIS2 server-side hierarchy filtering (`withinUserHierarchy=true` plus
`filter=path:like:<root_id>` for extra `dataViewOrganisationUnits` /
`teiSearchOrganisationUnits` roots) with client-side root-path verification so
facility- and region-level users only see the organisation units (and
descendants) granted to their DHIS2 account, while superusers with `ALL`
authority and no explicit org-unit restriction still see the full hierarchy.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple


ME_ORG_UNIT_FIELDS = (
    "id,username,displayName,"
    "organisationUnits[id,path],"
    "dataViewOrganisationUnits[id,path],"
    "teiSearchOrganisationUnits[id,path],"
    "authorities"
)


def _extract_root_entries(me_data: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return (capture_ous, extra_view_or_search_ous) from a DHIS2 /api/me payload."""
    capture = [o for o in (me_data.get("organisationUnits") or []) if isinstance(o, dict) and o.get("id")]
    data_view = [o for o in (me_data.get("dataViewOrganisationUnits") or []) if isinstance(o, dict) and o.get("id")]
    search = [o for o in (me_data.get("teiSearchOrganisationUnits") or []) if isinstance(o, dict) and o.get("id")]

    capture_ids = {str(o["id"]).strip() for o in capture}
    extras: List[Dict[str, Any]] = []
    seen_extra: Set[str] = set()
    for ou in data_view + search:
        oid = str(ou["id"]).strip()
        if oid and oid not in capture_ids and oid not in seen_extra:
            seen_extra.add(oid)
            extras.append(ou)
    return capture, extras


def _prune_redundant_roots(entries: Sequence[Dict[str, Any]]) -> List[str]:
    """Return top-most root UIDs, dropping any OU whose path already lies under another root."""
    by_id: Dict[str, str] = {}
    order: List[str] = []
    for entry in entries:
        oid = str(entry.get("id") or "").strip()
        if not oid:
            continue
        if oid not in by_id:
            order.append(oid)
        path = str(entry.get("path") or "").strip()
        if path or oid not in by_id:
            by_id[oid] = path

    all_ids = set(by_id.keys())
    pruned: List[str] = []
    for oid in order:
        path = by_id.get(oid, "")
        ancestors = [seg for seg in path.split("/") if seg and seg != oid] if path else []
        if any(anc in all_ids for anc in ancestors):
            continue
        pruned.append(oid)
    return pruned


def is_org_unit_in_roots(ou: Dict[str, Any], root_ids: Set[str]) -> bool:
    """Return True if `ou` is one of `root_ids` or a descendant of any UID in `root_ids`."""
    if not isinstance(ou, dict):
        return False
    oid = str(ou.get("id") or "").strip()
    if oid and oid in root_ids:
        return True
    path = str(ou.get("path") or "").strip()
    if path:
        if any(seg in root_ids for seg in path.split("/") if seg):
            return True
    for anc in ou.get("ancestors") or []:
        if isinstance(anc, dict) and str(anc.get("id") or "").strip() in root_ids:
            return True
    return False


def _ensure_path_in_fields(fields: str) -> str:
    tokens = [t.strip() for t in fields.split(",") if t.strip()]
    if "id" not in tokens:
        tokens.insert(0, "id")
    if "path" not in tokens:
        tokens.append("path")
    return ",".join(tokens)


def _merge_ous(target: Dict[str, Dict[str, Any]], incoming: Iterable[Dict[str, Any]]) -> None:
    for ou in incoming:
        if isinstance(ou, dict) and ou.get("id"):
            oid = str(ou["id"]).strip()
            if oid and oid not in target:
                target[oid] = ou


def fetch_user_accessible_org_units(
    get_json: Callable[[str, Any], Optional[Dict[str, Any]]],
    *,
    fields: str = "id,displayName,level,path",
    me_data: Optional[Dict[str, Any]] = None,
    extra_params: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Fetch only the DHIS2 organisation units the authenticated user can access.

    Parameters
    ----------
    get_json:
        Callable accepting `(endpoint_relative_to_api, params)` where `params` may be a
        dict or list of `(key, value)` tuples (standard `requests` format), and returning
        parsed JSON dict (or `None` on failure).
    fields:
        DHIS2 `fields` projection (ensures `id` and `path` are always included).
    me_data:
        Optional pre-fetched `/api/me.json` payload (with `organisationUnits`,
        `dataViewOrganisationUnits`, `teiSearchOrganisationUnits`, `authorities`).
    extra_params:
        Optional extra query parameters forwarded to `organisationUnits.json`.

    Returns
    -------
    (org_units, me_payload)
        List of accessible organisation unit dicts sorted by `path`, plus the `/api/me`
        payload (if fetched/provided).
    """
    eff_fields = _ensure_path_in_fields(fields)
    base_extra = dict(extra_params or {})

    # 1. Resolve current DHIS2 user's org-unit scope from /api/me.json
    me = me_data
    me_recognized = False
    if me is None:
        try:
            me = get_json("me.json", {"fields": ME_ORG_UNIT_FIELDS})
        except Exception:
            me = None

    if isinstance(me, dict) and any(
        k in me
        for k in (
            "organisationUnits",
            "dataViewOrganisationUnits",
            "teiSearchOrganisationUnits",
            "authorities",
            "username",
            "id",
        )
    ):
        me_recognized = True
    else:
        me = None

    def _query_ous(params: Any) -> List[Dict[str, Any]]:
        data = get_json("organisationUnits.json", params)
        if isinstance(data, dict):
            return [o for o in (data.get("organisationUnits") or []) if isinstance(o, dict)]
        return []

    # Fallback when /api/me is unavailable (e.g., restricted proxy or minimal mock):
    # ask DHIS2 directly for withinUserHierarchy=true.
    if not me_recognized or me is None:
        params = {"fields": eff_fields, "paging": "false", "withinUserHierarchy": "true", **base_extra}
        ous = _query_ous(params)
        ous.sort(key=lambda x: (str(x.get("path") or ""), str(x.get("displayName") or x.get("name") or "")))
        return ous, None

    capture_ous, extra_ous = _extract_root_entries(me)
    all_assigned = capture_ous + extra_ous
    pruned_all_roots = _prune_redundant_roots(all_assigned)
    all_root_set = set(pruned_all_roots)
    authorities = {str(a).strip() for a in (me.get("authorities") or []) if a}

    # 2. Superuser with ALL authority and zero explicit OU assignments -> full hierarchy
    if not all_root_set:
        if "ALL" in authorities:
            params = {"fields": eff_fields, "paging": "false", **base_extra}
            ous = _query_ous(params)
            ous.sort(key=lambda x: (str(x.get("path") or ""), str(x.get("displayName") or x.get("name") or "")))
            return ous, me
        # Non-superuser with no assigned org units has access to zero org units
        return [], me

    merged: Dict[str, Dict[str, Any]] = {}

    # 3a. Fetch user's capture hierarchy via native DHIS2 withinUserHierarchy=true
    if capture_ous:
        cap_params = {"fields": eff_fields, "paging": "false", "withinUserHierarchy": "true", **base_extra}
        _merge_ous(merged, _query_ous(cap_params))

    # 3b. Also fetch any extra dataView / teiSearch root subtrees not already covered by capture roots
    capture_pruned = set(_prune_redundant_roots(capture_ous))
    extra_roots_to_fetch = [rid for rid in pruned_all_roots if rid not in capture_pruned]

    # If withinUserHierarchy returned nothing despite capture roots (some older DHIS2 setups),
    # fall back to querying capture roots explicitly by path filter too.
    if capture_ous and not merged:
        extra_roots_to_fetch = list(pruned_all_roots)

    batch_size = 25
    for idx in range(0, len(extra_roots_to_fetch), batch_size):
        batch = extra_roots_to_fetch[idx : idx + batch_size]
        query_pairs: List[Tuple[str, Any]] = [
            ("fields", eff_fields),
            ("paging", "false"),
        ]
        if len(batch) > 1:
            query_pairs.append(("rootJunction", "OR"))
        for rid in batch:
            query_pairs.append(("filter", f"path:like:{rid}"))
        for k, v in base_extra.items():
            query_pairs.append((k, v))
        _merge_ous(merged, _query_ous(query_pairs))

    # 4. Defensive client-side verification against user's accessible root set
    filtered = [ou for ou in merged.values() if is_org_unit_in_roots(ou, all_root_set)]
    filtered.sort(key=lambda x: (str(x.get("path") or ""), str(x.get("displayName") or x.get("name") or "")))
    return filtered, me
