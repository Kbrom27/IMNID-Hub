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

import ast
import csv
import dataclasses
import datetime
import difflib
import json
import operator
import os
import re
import shutil
import tempfile
import urllib.parse
import zipfile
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
    for n in (member.get("names") or []):
        if isinstance(n, dict) and n.get("conceptNameType") == "FULLY_SPECIFIED" and n.get("name"):
            return str(n["name"]).strip()
    if member.get("display"):
        return str(member["display"]).strip()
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
# Generic Suspected Similar-Name Form Detection (non-hardcoded clinical matcher)
# ---------------------------------------------------------------------------
_GENERIC_DOC_TOKENS: Set[str] = {
    "form", "forms", "chart", "charts", "sheet", "sheets", "followup", "follow", "up",
    "folloup", "follwup", "fup", "note", "notes", "record", "records", "template",
    "templates", "careform", "care", "summary", "evaluation", "assessment", "management",
    "monitoring", "report", "log", "register", "checklist", "screening", "tool", "card",
    "flowsheet", "table", "page", "version", "ver", "v1", "v2", "v3", "v4", "new", "old",
    "imnid", "moh", "who", "eth", "bahmni", "draft", "final", "updated", "copy", "and",
    "of", "the", "for", "in", "to", "with", "on", "at", "by", "from",
}
_BROAD_CONTEXT_TOKENS: Set[str] = {
    "maternal", "neonatal", "labour", "labor", "delivery", "baby", "newborn", "infant",
    "patient", "clinical", "ward", "hospital", "facility", "referral", "progress",
    "admission", "discharge", "history", "physical", "examination", "exam", "medication",
    "pain", "intervention", "nurse", "nursing", "midwife", "doctor", "vital", "vitals",
    "fluid", "fluids", "unit", "stage", "phase", "information", "info", "administration",
    "adminstration", "health", "obs", "observation", "observations", "data", "status",
    "visit", "daily", "hourly", "intake", "output", "plan",
}


def _tokenize_form_name(name: Any) -> List[str]:
    normed = _norm(name)
    cleaned = re.sub(r"[^a-z0-9]+", " ", normed)
    return [t for t in cleaned.split() if t and len(t) >= 2]


def _core_tokens(name: Any) -> List[str]:
    toks = _tokenize_form_name(name)
    return [t for t in toks if t not in _GENERIC_DOC_TOKENS]


def _is_likely_replacement_name(imnid_name: str, existing_name: str) -> bool:
    inorm = _norm(imnid_name)
    enorm = _norm(existing_name)
    if not inorm or not enorm:
        return False
    if enorm == f"{inorm} form":
        return True
    return bool(re.match(rf"^{re.escape(inorm)}\s+form\s+\d+$", enorm))


def _tokens_match_fuzzy(a: str, b: str) -> Tuple[bool, bool]:
    """Return ``(matched, is_exact)`` for two normalized clinical tokens."""
    if a == b:
        return True, True
    la, lb = len(a), len(b)
    if min(la, lb) >= 5 and (a in b or b in a):
        return True, False
    if min(la, lb) >= 6 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.74:
        return True, False
    if min(la, lb) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.80:
        return True, False
    return False, False


def compute_form_similarity(imnid_name: str, existing_name: str) -> Tuple[str, float, str]:
    """Compare an incoming IMNID form name to an existing EMR form name generically.

    Returns ``(tier, score, reason)`` where ``tier`` is one of:
      - ``'exact'``: exact normalized match (score ``1.0``)
      - ``'replacement'``: likely new IMNID replacement (``<Name> form`` / ``<Name> form N``)
      - ``'suspected'``: strong core-token or fuzzy spelling match for human review
      - ``'none'``: unrelated
    """
    inorm = _norm(imnid_name)
    enorm = _norm(existing_name)
    if not inorm or not enorm:
        return "none", 0.0, ""
    if inorm == enorm:
        return "exact", 1.0, "Exact name match"
    if _is_likely_replacement_name(imnid_name, existing_name):
        return "replacement", 0.0, "Likely IMNID replacement form"

    icore = _core_tokens(imnid_name)
    ecore = _core_tokens(existing_name)
    if not icore or not ecore:
        ratio = difflib.SequenceMatcher(None, inorm, enorm).ratio()
        if ratio >= 0.82:
            return "suspected", round(ratio, 3), f"High name similarity ({int(ratio * 100)}%)"
        return "none", 0.0, ""

    matched_i: List[Tuple[str, str, bool]] = []
    used_e: Set[int] = set()
    for it in icore:
        best_j = -1
        best_exact = False
        for j, et in enumerate(ecore):
            if j in used_e:
                continue
            ok, is_ex = _tokens_match_fuzzy(it, et)
            if ok and (best_j < 0 or (is_ex and not best_exact)):
                best_j = j
                best_exact = is_ex
        if best_j >= 0:
            used_e.add(best_j)
            matched_i.append((it, ecore[best_j], best_exact))

    # Deduplicate core term sets for set-based equality / coverage
    iset = set(icore)
    eset = set(ecore)
    distinctive_matches = [
        m for m in matched_i
        if m[0] not in _BROAD_CONTEXT_TOKENS or m[1] not in _BROAD_CONTEXT_TOKENS
    ]
    core_i_str = " ".join(icore)
    core_e_str = " ".join(ecore)
    core_ratio = difflib.SequenceMatcher(None, core_i_str, core_e_str).ratio()
    full_ratio = difflib.SequenceMatcher(None, inorm, enorm).ratio()

    if iset == eset:
        return "suspected", 0.94, f"Same core term(s): {', '.join(sorted(iset))}"

    if matched_i:
        cov_i = len(matched_i) / float(len(icore))
        cov_e = len(matched_i) / float(len(ecore))
        if distinctive_matches:
            # e.g. 'APH chart' <-> 'APH folloup sheet', 'PROM chart' <-> 'PROM followup',
            # 'Preeclampsia chart' <-> 'Eclampsia and Preeclampsia'
            score = min(
                0.92,
                0.56
                + 0.20 * cov_i
                + 0.12 * cov_e
                + (0.04 if any(ex for _, _, ex in distinctive_matches) else 0.0),
            )
            labels = []
            for it, et, is_ex in matched_i[:4]:
                labels.append(it if is_ex else f"{it}~{et}")
            return "suspected", round(score, 3), f"Shared clinical term(s): {', '.join(labels)}"
        # Only broad context words matched (e.g. 'maternal', 'discharge'): require >=2 matches or high ratio
        if len(matched_i) >= 2 or core_ratio >= 0.72:
            score = min(0.86, 0.50 + 0.22 * cov_i + 0.14 * cov_e)
            labels = [it if is_ex else f"{it}~{et}" for it, et, is_ex in matched_i[:4]]
            return "suspected", round(score, 3), f"Multiple shared terms: {', '.join(labels)}"

    if core_ratio >= 0.74 or full_ratio >= 0.78:
        best_r = max(core_ratio, full_ratio)
        return "suspected", round(min(0.88, best_r), 3), f"Fuzzy spelling similarity ({int(best_r * 100)}%)"

    return "none", 0.0, ""


def extract_top_level_form_names_from_folder(folder_path: str) -> List[str]:
    """Scan a CM-13 concept folder or ZIP archive and return unique top-level form names."""
    p = Path(folder_path)
    if not p.exists():
        raise FileNotFoundError(f"Concept folder or archive not found: {folder_path}")

    temp_dir: Optional[str] = None
    scan_root = str(p)
    try:
        if p.is_file() and p.suffix.lower() == ".zip":
            temp_dir = tempfile.mkdtemp(prefix="imnid_simscan_")
            with zipfile.ZipFile(p, "r") as zf:
                zf.extractall(temp_dir)
            scan_root = temp_dir

        try:
            from backend.modules.concepts import bahmni_concept_importer as bci
        except ImportError:
            import bahmni_concept_importer as bci  # type: ignore[no-redef]

        rows = bci.scan_folder(scan_root)
        by_file: Dict[str, List[Any]] = {}
        by_folder: Dict[str, List[Any]] = {}
        refsets: Dict[int, Set[str]] = {}
        for rw in rows:
            by_file.setdefault(rw.file, []).append(rw)
            by_folder.setdefault(rw.folder, []).append(rw)
            refsets[rw.order] = {bci.norm(x) for x in (getattr(rw, "refs", None) or ())}

        names: List[str] = []
        seen: Set[str] = set()
        for rw in rows:
            if getattr(rw, "kind", "") != "set" or getattr(rw, "is_repeatable_wrapper", False):
                continue
            sn = bci.norm(rw.name)
            rset = refsets[rw.order]
            is_child = False
            for o in by_file.get(rw.file, ()):
                if o is rw:
                    continue
                if getattr(o, "is_repeatable_wrapper", False) and bci.norm(o.name) in rset:
                    continue
                if sn in refsets[o.order]:
                    if bci.norm(o.name) != sn or sn not in rset:
                        is_child = True
                        break
            if not is_child:
                cur = rw.folder
                while cur:
                    parent = os.path.dirname(cur)
                    if parent == cur:
                        break
                    for anc in by_folder.get(parent, ()):
                        if sn in refsets[anc.order]:
                            is_child = True
                            break
                    if is_child:
                        break
                    cur = parent
            if not is_child and sn and sn not in seen:
                seen.add(sn)
                names.append(str(rw.name).strip())
        return names
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)


def list_all_existing_forms(
    obs_templates_obj: Optional[dict],
    form_builder_forms: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Return compact sorted list of active existing forms from ``All Observation Templates`` and Form Builder."""
    out: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()
    if obs_templates_obj and isinstance(obs_templates_obj.get("setMembers"), list):
        for m in obs_templates_obj["setMembers"]:
            if not isinstance(m, dict):
                continue
            uid = str(m.get("uuid") or "").strip()
            nm = _extract_member_display_name(m)
            if not uid or not nm:
                continue
            sk = ("obs_templates", uid.lower())
            if sk in seen:
                continue
            seen.add(sk)
            out.append({
                "source": "obs_templates",
                "name": nm,
                "uuid": uid,
                "version": "",
                "published": True,
            })
    for fm in form_builder_forms:
        if fm.get("retired"):
            continue
        uid = str(fm.get("uuid") or "").strip()
        nm = str(fm.get("name") or "").strip()
        if not uid or not nm:
            continue
        sk = ("form_builder", uid.lower())
        if sk in seen:
            continue
        seen.add(sk)
        out.append({
            "source": "form_builder",
            "name": nm,
            "uuid": uid,
            "version": str(fm.get("version") or ""),
            "published": fm.get("published") if isinstance(fm.get("published"), bool) else None,
        })
    out.sort(key=lambda x: (x["source"], _norm(x["name"]), x["uuid"]))
    return out


def find_similar_existing_forms(
    incoming_forms: Sequence[str],
    obs_templates_obj: Optional[dict],
    form_builder_forms: Sequence[Dict[str, Any]],
    max_suspected_per_form: int = 5,
) -> Dict[str, Any]:
    """Classify existing server forms into ``exact_matches`` and ``suspected_matches``
    relative to incoming IMNID top-level form names (never suggesting likely replacements)."""
    all_existing = list_all_existing_forms(obs_templates_obj, form_builder_forms)
    exact_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    suspected_by_imnid: Dict[str, List[Dict[str, Any]]] = {}

    for inc in incoming_forms:
        inc_clean = str(inc or "").strip()
        if not inc_clean:
            continue
        per_form: List[Dict[str, Any]] = []
        for ex in all_existing:
            tier, score, reason = compute_form_similarity(inc_clean, ex["name"])
            if tier == "exact":
                sk = (ex["source"], ex["uuid"].lower())
                exact_by_key[sk] = {
                    **ex,
                    "existing_name": ex["name"],
                    "existing_uuid": ex["uuid"],
                    "imnid_form": inc_clean,
                    "match_type": "exact",
                    "score": score,
                    "reason": reason,
                }
            elif tier == "suspected":
                per_form.append({
                    **ex,
                    "existing_name": ex["name"],
                    "existing_uuid": ex["uuid"],
                    "imnid_form": inc_clean,
                    "match_type": "suspected",
                    "score": score,
                    "reason": reason,
                })
        per_form.sort(key=lambda x: (-x["score"], _norm(x["name"]), x["source"]))
        suspected_by_imnid[inc_clean] = per_form[:max(1, max_suspected_per_form)]

    # Deduplicate suspected items across incoming forms (keep highest-scoring IMNID pairing)
    suspected_best: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for _, items in suspected_by_imnid.items():
        for it in items:
            sk = (it["source"], it["uuid"].lower())
            if sk in exact_by_key:
                continue
            prev = suspected_best.get(sk)
            if prev is None or it["score"] > prev["score"]:
                suspected_best[sk] = it

    exact_matches = sorted(exact_by_key.values(), key=lambda x: (_norm(x["imnid_form"]), x["source"], _norm(x["name"])))
    suspected_matches = sorted(suspected_best.values(), key=lambda x: (-x["score"], _norm(x["imnid_form"]), _norm(x["name"])))
    return {
        "exact_matches": exact_matches,
        "suspected_matches": suspected_matches,
        "all_existing_forms": all_existing,
    }


def parse_extra_existing_form_matches(
    raw_items: Optional[Sequence[Dict[str, Any]]],
    default_targets: Optional[Dict[str, Tuple[str, str, str]]] = None,
) -> List[ExistingFormMatch]:
    """Parse user-ticked extra/suspected existing form mappings safely."""
    out: List[ExistingFormMatch] = []
    seen: Set[Tuple[str, str]] = set()
    targets = default_targets or {}
    for item in (raw_items or []):
        if not isinstance(item, dict):
            continue
        source = str(item.get("source") or "obs_templates").strip().lower()
        if source not in ("obs_templates", "form_builder"):
            continue
        name = str(item.get("name") or item.get("existing_name") or "").strip()
        uid = str(item.get("uuid") or item.get("existing_uuid") or "").strip()
        if not name or not uid:
            continue
        imnid_orig = str(item.get("imnid_form") or "").strip()
        repl_name = str(item.get("replacement_name") or item.get("replacement") or "").strip()
        repl_uuid = str(item.get("replacement_uuid") or "").strip()
        if imnid_orig and _norm(imnid_orig) in targets:
            _, t_repl_name, t_repl_uuid = targets[_norm(imnid_orig)]
            if not repl_name:
                repl_name = t_repl_name
            if not repl_uuid:
                repl_uuid = t_repl_uuid
        elif not repl_name and imnid_orig:
            repl_name = imnid_orig
        if not repl_name:
            repl_name = "updated IMNID form"
        if repl_uuid and uid.lower() == repl_uuid.lower():
            continue
        sk = (source, uid.lower())
        if sk in seen:
            continue
        seen.add(sk)
        out.append(
            ExistingFormMatch(
                source=source,
                name=name,
                uuid=uid,
                replacement_name=repl_name,
                replacement_uuid=repl_uuid,
                version=str(item.get("version") or ""),
                published=item.get("published") if isinstance(item.get("published"), bool) else None,
            )
        )
    out.sort(key=lambda x: (x.source, _norm(x.name), x.uuid))
    return out


def merge_existing_form_matches(
    primary: Sequence[ExistingFormMatch],
    extras: Sequence[ExistingFormMatch],
) -> List[ExistingFormMatch]:
    """Merge exact matches with user-ticked suspected matches without duplicates."""
    merged: List[ExistingFormMatch] = []
    seen: Set[Tuple[str, str]] = set()
    for m in list(primary) + list(extras):
        sk = (m.source, m.uuid.lower())
        if sk in seen:
            continue
        seen.add(sk)
        merged.append(m)
    merged.sort(key=lambda x: (x.source, _norm(x.name), x.uuid))
    return merged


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
    Bahmni AngularJS). Instead:
      1. Locks template picker items in Consultation -> Observations so new entries cannot be added.
      2. Locks already-open Consultation form containers (including Bahmni 0.93 sibling ``<form>``
         layouts, coded answer buttons, Add Section/Add More, Remove/trash, and contenteditable)
         so existing saved forms cannot be edited in Consultation while values remain intact.
      3. Locks Edit triggers (pencil icon / Edit button / ``ng-click*="edit"``) on Patient Dashboard,
         Visit Summary, and Forms tables for exact-matched locked forms while preserving View,
         Expand, Collapse, Print, and Details controls.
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
        "// preventing new data entry or editing across Consultation and Dashboard Edit triggers.",
        ";(function () {",
        "  if (typeof window === 'undefined' || typeof document === 'undefined') return;",
        "  var IMNID_LOCKED_FORMS = " + entries_json + ";",
        "  function _norm(s) {",
        "    return String(s || '').replace(/\\s*\\(Read-only\\)\\s*$/i, '').replace(/\\s+/g, ' ').trim().toLowerCase();",
        "  }",
        "  function _mergeLockedLists(a, b) {",
        "    var out = [], seen = {};",
        "    var all = (a || []).concat(b || []);",
        "    for (var i = 0; i < all.length; i++) {",
        "      var it = all[i];",
        "      if (!it || !it.name) continue;",
        "      var k = _norm(it.name) + '|' + String(it.uuid || '').toLowerCase();",
        "      if (seen[k]) continue;",
        "      seen[k] = true;",
        "      out.push(it);",
        "    }",
        "    return out;",
        "  }",
        "  window.__imnidLockedForms = _mergeLockedLists(window.__imnidLockedForms, IMNID_LOCKED_FORMS);",
        "  if (window.__imnidReadonlyGuardInstalled) return;",
        "  window.__imnidReadonlyGuardInstalled = true;",
        "",
        "  var PICKER_SEL = '.template-control button, .template-control a, .concept-set-list button, .concept-set-list a, .templates-list button, .templates-list a, .obs-templates button, .obs-templates a, .left-panel-list li, .add-form-list button, .form-list button, .obs-form-list button, [ng-click*=\"selectTemplate\"], [ng-click*=\"addTemplate\"], [ng-click*=\"showTemplate\"]';",
        "  var HEADER_SEL = 'h1, h2, h3, h4, legend, .concept-set-title, .form-title, .obs-template-heading, .template-name, .form-name, [data-form-name], [data-concept-name], [data-form-uuid], [data-concept-uuid]';",
        "  var EDIT_SEL = 'button, a, [role=\"button\"], i.fa-pencil, i.fa-edit, span.fa-pencil, span.fa-edit, .icon-pencil, .edit-btn, .edit-button, .btn-edit, [ng-click*=\"edit\"], [ng-click*=\"Edit\"], [ng-click*=\"modify\"], [title*=\"Edit\" i], [aria-label*=\"Edit\" i]';",
        "  var DASH_CARD_SEL = '.dashboard-section, .obs-display-control, .forms-display-control, .visit-summary';",
        "  var PAGE_BOUNDARY_SEL = 'body, html, main, .patient-dashboard, #dashboard, .consultation-page, .obs-tab, .concept-set-group-container, .opd-wrapper';",
        "  var ROW_BOUNDARY_SEL = 'tr, li, .form-entry, .form-item, .form-record, .form-row, .obs-item, .observation-item, .visit-form';",
        "  var MULTI_ROW_STOP_SEL = 'table, tbody, thead, ul, ol, .dashboard-section, .forms-display-control, .obs-display-control, .visit-summary, body, html';",
        "  var LOCKABLE_CTRL_SEL = 'input, select, textarea, button, [contenteditable=\"true\"], [contenteditable=\"\"], [role=\"button\"], [role=\"radio\"], [role=\"checkbox\"], [role=\"combobox\"], [role=\"spinbutton\"], a.add-more, a.remove-btn, .grid-row-element';",
        "",
        "  function _findLocked(label, uuid) {",
        "    var list = window.__imnidLockedForms || [];",
        "    var uid = String(uuid || '').trim().toLowerCase();",
        "    if (uid) {",
        "      for (var u = 0; u < list.length; u++) {",
        "        if (list[u].uuid && String(list[u].uuid).toLowerCase() === uid) return list[u];",
        "      }",
        "    }",
        "    var key = _norm(label);",
        "    if (!key) return null;",
        "    for (var i = 0; i < list.length; i++) {",
        "      if (_norm(list[i].name) === key) return list[i];",
        "    }",
        "    return null;",
        "  }",
        "  function _extractUuidFromUrlOrEl(el) {",
        "    if (el && el.getAttribute) {",
        "      var du = el.getAttribute('data-form-uuid') || el.getAttribute('data-concept-uuid') || '';",
        "      if (du) return du;",
        "      var href = el.getAttribute('href') || '';",
        "      var mh = href.match(/[?&#](?:formUuid|conceptUuid)=([a-f0-9-]{8,})/i);",
        "      if (mh) return mh[1];",
        "    }",
        "    return '';",
        "  }",
        "  function _extractHeaderLabel(el) {",
        "    if (!el) return '';",
        "    return el.getAttribute && (el.getAttribute('data-form-name') || el.getAttribute('data-concept-name')) || el.textContent || (el.getAttribute && el.getAttribute('aria-label')) || '';",
        "  }",
        "  function _isConsultationRoute() {",
        "    var h = String((window.location && window.location.hash) || '').toLowerCase();",
        "    var p = String((window.location && window.location.pathname) || '').toLowerCase();",
        "    return h.indexOf('/concept-set-group/observations') !== -1 ||",
        "           h.indexOf('/consultation') !== -1 ||",
        "           h.indexOf('formuuid=') !== -1 ||",
        "           (p.indexOf('/clinical/') !== -1 && h.indexOf('/dashboard') === -1);",
        "  }",
        "  function _isClinicalRoute() {",
        "    var h = String((window.location && window.location.hash) || '').toLowerCase();",
        "    var p = String((window.location && window.location.pathname) || '').toLowerCase();",
        "    return p.indexOf('/clinical/') !== -1 || h.indexOf('/patient/') !== -1;",
        "  }",
        "  function _isInDashboardCard(el) {",
        "    if (!el || !el.closest) return false;",
        "    return Boolean(el.closest(DASH_CARD_SEL));",
        "  }",
        "  function _lockTooltip(entry) {",
        "    return 'Read-only (replaced by ' + (entry.replacement || 'newer form') + '). History remains visible in Patient Chart.';",
        "  }",
        "  function _isSafeReadOnlyButton(f) {",
        "    if (!f) return false;",
        "    var tag = f.tagName;",
        "    var role = f.getAttribute ? String(f.getAttribute('role') || '').toLowerCase() : '';",
        "    if (tag !== 'BUTTON' && tag !== 'A' && role !== 'button') return false;",
        "    var rawMeta = ((f.getAttribute && f.getAttribute('title')) || '') + ' ' + ((f.getAttribute && f.getAttribute('aria-label')) || '') + ' ' + ((f.getAttribute && f.getAttribute('description')) || '');",
        "    var meta = _norm(rawMeta);",
        "    var txt = _norm(f.textContent || f.value || '');",
        "    var cls = String(f.className || '').toLowerCase();",
        "    if (/remove|delete|trash|add more|add section|edit|modify|save/.test(txt + ' ' + meta + ' ' + cls)) return false;",
        "    if (txt === 'cancel' || txt === 'close' || txt === 'back' || txt === 'expand' || txt === 'collapse' ||",
        "        txt === 'expand all' || txt === 'collapse all' || txt === 'print' || txt === 'view' || txt === 'details') return true;",
        "    if (/(^|\\s)(expand|collapse|print|close|cancel|back)(\\s|$)/.test(meta)) return true;",
        "    if (f.classList && (f.classList.contains('toggle-btn') || f.classList.contains('accordion-toggle') || f.classList.contains('expand-all') || f.classList.contains('collapse-all'))) return true;",
        "    return false;",
        "  }",
        "  function _isEditTrigger(el) {",
        "    if (!el || !el.getAttribute) return false;",
        "    if (el.getAttribute('data-imnid-locked-edit') === 'true') return true;",
        "    var ngClick = String(el.getAttribute('ng-click') || '');",
        "    var cls = String(el.className || '');",
        "    var title = String(el.getAttribute('title') || '');",
        "    var aria = String(el.getAttribute('aria-label') || '');",
        "    var txt = _norm(el.textContent || '');",
        "    if (/\\b(edit|modify)\\b/i.test(ngClick) || /editForm|openForEdit|onEdit/i.test(ngClick)) return true;",
        "    if (/\\b(edit-btn|edit-button|btn-edit|fa-pencil|fa-edit|icon-pencil)\\b/i.test(cls)) return true;",
        "    if (/\\b(edit|modify)\\b/i.test(title) || /\\b(edit|modify)\\b/i.test(aria)) return true;",
        "    if ((el.tagName === 'BUTTON' || el.tagName === 'A' || el.getAttribute('role') === 'button') &&",
        "        (txt === 'edit' || txt === 'edit form' || txt === 'modify')) return true;",
        "    return false;",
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
        "  function _decorateLockedEditButton(el, entry) {",
        "    if (!el) return;",
        "    var target = (el.closest && el.closest('button, a, [role=\"button\"]')) || el;",
        "    if (target.getAttribute('data-imnid-locked-edit') === 'true') {",
        "      if (target.tagName === 'BUTTON' || target.tagName === 'INPUT') target.disabled = true;",
        "      return;",
        "    }",
        "    target.setAttribute('data-imnid-locked-edit', 'true');",
        "    target.setAttribute('aria-disabled', 'true');",
        "    target.setAttribute('title', _lockTooltip(entry));",
        "    if (target.tagName === 'BUTTON' || target.tagName === 'INPUT') target.disabled = true;",
        "    target.style.opacity = '0.45';",
        "    target.style.cursor = 'not-allowed';",
        "    el.setAttribute('data-imnid-locked-edit', 'true');",
        "  }",
        "  function _countTopFormHeaders(container) {",
        "    if (!container || !container.querySelectorAll) return { distinct: [], count: 0 };",
        "    var nodes = container.querySelectorAll('h2, legend, .form-title, .obs-template-heading');",
        "    var seen = {}, list = [];",
        "    for (var i = 0; i < nodes.length; i++) {",
        "      var n = nodes[i];",
        "      if (n.closest && n.closest('form')) continue;",
        "      if (n.closest && n.closest('.imnid-readonly-banner')) continue;",
        "      var lbl = _norm(_extractHeaderLabel(n));",
        "      if (!lbl || seen[lbl]) continue;",
        "      seen[lbl] = true;",
        "      list.push(lbl);",
        "    }",
        "    return { distinct: list, count: list.length };",
        "  }",
        "  function _hasUnlockedOuterFormHeader(headerEl, entry) {",
        "    var targetKey = _norm(entry.name);",
        "    var tag = headerEl.tagName;",
        "    var isSubHeading = (tag === 'H3' || tag === 'H4');",
        "    var p = headerEl.parentElement;",
        "    for (var d = 0; p && d < 6; d++, p = p.parentElement) {",
        "      if (p.matches && p.matches(PAGE_BOUNDARY_SEL)) break;",
        "      var isFormWrap = p.matches && p.matches('.concept-set-container, .form-builder-form, .form-renderer, .obs-template-container');",
        "      if (isFormWrap || (isSubHeading && p.querySelector && p.querySelector('form'))) {",
        "        var top = p.querySelectorAll('h2, legend, .form-title, .obs-template-heading, [data-form-name]');",
        "        for (var i = 0; i < top.length; i++) {",
        "          var t = top[i];",
        "          if (t === headerEl || (t.closest && t.closest('form'))) continue;",
        "          var tlbl = _norm(_extractHeaderLabel(t));",
        "          if (tlbl && tlbl !== targetKey && !_findLocked(tlbl, _extractUuidFromUrlOrEl(t))) {",
        "            return true;",
        "          }",
        "        }",
        "      }",
        "    }",
        "    return false;",
        "  }",
        "  function _findFormContainer(headerEl, entry) {",
        "    if (!headerEl || !headerEl.parentElement) return null;",
        "    if (_hasUnlockedOuterFormHeader(headerEl, entry)) return null;",
        "    // Fast path: Bahmni 0.93 renders <h2>Form Name</h2> with sibling <form>.",
        "    var cur = headerEl;",
        "    var best = null;",
        "    for (var depth = 0; cur && depth < 6; depth++, cur = cur.parentElement) {",
        "      if (cur.matches && cur.matches(PAGE_BOUNDARY_SEL)) break;",
        "      if (cur === headerEl) continue;",
        "      if (cur.querySelector && cur.querySelector(PICKER_SEL)) break;",
        "      var topInfo = _countTopFormHeaders(cur);",
        "      if (topInfo.count > 1) break;",
        "      var hasForm = Boolean(cur.querySelector && cur.querySelector('form'));",
        "      var hasInputs = Boolean(cur.querySelector && cur.querySelector('input, select, textarea, [contenteditable=\"true\"], [contenteditable=\"\"]'));",
        "      if (hasForm || hasInputs) {",
        "        best = cur;",
        "        if (cur.matches && cur.matches('.concept-set-container, .concept-set-group, .form-builder-form, .form-renderer, .obs-template-container, .obs-section, section, fieldset, li')) {",
        "          return cur;",
        "        }",
        "        if (hasForm) return cur;",
        "      }",
        "    }",
        "    return best;",
        "  }",
        "  function _lockContainerInputs(container, entry) {",
        "    if (!container || (container.matches && container.matches(PAGE_BOUNDARY_SEL))) return;",
        "    if (container.getAttribute('data-imnid-locked-container') !== 'true') {",
        "      container.setAttribute('data-imnid-locked-container', 'true');",
        "      container.setAttribute('data-imnid-locked-name', String(entry.name || ''));",
        "      container.setAttribute('data-imnid-locked-replacement', String(entry.replacement || 'newer form'));",
        "    }",
        "    if (!container.querySelector('.imnid-readonly-banner')) {",
        "      var banner = document.createElement('div');",
        "      banner.className = 'imnid-readonly-banner';",
        "      banner.setAttribute('role', 'status');",
        "      banner.textContent = 'Archived / Read-only: ' + entry.name + ' (replaced by ' + (entry.replacement || 'newer version') + '). New entries and edits are disabled; history remains viewable.';",
        "      banner.style.cssText = 'margin:6px 0;padding:8px 10px;border:1px solid #f59e0b;background:#fffbeb;color:#78350f;border-radius:4px;font-size:12px;font-weight:600;';",
        "      container.insertBefore(banner, container.firstChild);",
        "    }",
        "    var fields = container.querySelectorAll(LOCKABLE_CTRL_SEL);",
        "    for (var i = 0; i < fields.length; i++) {",
        "      var f = fields[i];",
        "      if (_isSafeReadOnlyButton(f)) continue;",
        "      if (f.getAttribute('data-imnid-locked-field') !== 'true') {",
        "        f.setAttribute('data-imnid-locked-field', 'true');",
        "        f.setAttribute('aria-disabled', 'true');",
        "      }",
        "      if (f.tagName === 'INPUT' || f.tagName === 'TEXTAREA') {",
        "        if (!f.readOnly) f.readOnly = true;",
        "        if (!f.disabled) f.disabled = true;",
        "      } else if (f.tagName === 'SELECT' || f.tagName === 'BUTTON') {",
        "        if (!f.disabled) f.disabled = true;",
        "      } else if (f.getAttribute && (f.getAttribute('contenteditable') === 'true' || f.getAttribute('contenteditable') === '')) {",
        "        f.setAttribute('contenteditable', 'false');",
        "      }",
        "    }",
        "  }",
        "  function _matchLockedFromRowOrCard(scopeEl) {",
        "    if (!scopeEl) return null;",
        "    var uid = _extractUuidFromUrlOrEl(scopeEl);",
        "    if (uid) {",
        "      var byUid = _findLocked('', uid);",
        "      if (byUid) return byUid;",
        "    }",
        "    var cands = scopeEl.querySelectorAll ? scopeEl.querySelectorAll('[data-form-name], [data-concept-name], [data-form-uuid], [data-concept-uuid], .form-name, .concept-name, .template-name, .obs-name, .form-title, .concept-set-title, h1, h2, h3, h4, legend, td, strong, a') : [];",
        "    for (var i = 0; i < cands.length; i++) {",
        "      var c = cands[i];",
        "      if (c.closest && c.closest('.imnid-readonly-banner')) continue;",
        "      var entry = _findLocked(_extractHeaderLabel(c), _extractUuidFromUrlOrEl(c));",
        "      if (entry) return entry;",
        "    }",
        "    return null;",
        "  }",
        "  function _countEditTriggers(scopeEl) {",
        "    if (!scopeEl || !scopeEl.querySelectorAll) return 0;",
        "    var nodes = scopeEl.querySelectorAll(EDIT_SEL);",
        "    var count = 0;",
        "    for (var i = 0; i < nodes.length; i++) {",
        "      var n = nodes[i];",
        "      if (!_isEditTrigger(n)) continue;",
        "      // Count <button><i class=\"fa-pencil\"/></button> as a single trigger.",
        "      var wrap = n.parentElement && n.parentElement.closest && n.parentElement.closest('button, a, [role=\"button\"]');",
        "      if (wrap && _isEditTrigger(wrap) && wrap !== n) continue;",
        "      count++;",
        "      if (count > 1) return count;",
        "    }",
        "    return count;",
        "  }",
        "  function _lockEditTriggers() {",
        "    var edits = document.querySelectorAll(EDIT_SEL);",
        "    for (var i = 0; i < edits.length; i++) {",
        "      var btn = edits[i];",
        "      if (!_isEditTrigger(btn)) continue;",
        "      var lParent = btn.closest && btn.closest('[data-imnid-locked-container=\"true\"]');",
        "      if (lParent) {",
        "        _decorateLockedEditButton(btn, {",
        "          name: lParent.getAttribute('data-imnid-locked-name') || 'Archived form',",
        "          replacement: lParent.getAttribute('data-imnid-locked-replacement') || 'newer form'",
        "        });",
        "        continue;",
        "      }",
        "      var row = btn.closest ? btn.closest(ROW_BOUNDARY_SEL) : null;",
        "      var matched = null;",
        "      if (row) {",
        "        matched = _matchLockedFromRowOrCard(row);",
        "      } else {",
        "        var p = btn.parentElement;",
        "        for (var d = 0; p && d < 4; d++, p = p.parentElement) {",
        "          if (p.matches && p.matches(MULTI_ROW_STOP_SEL)) {",
        "            // Allow single-form dashboard cards with exactly 1 form header and 1 edit trigger.",
        "            var hi = _countTopFormHeaders(p);",
        "            if (hi.count === 1 && _countEditTriggers(p) <= 1) matched = _matchLockedFromRowOrCard(p);",
        "            break;",
        "          }",
        "          // Never walk up into a sibling list wrapper containing multiple edit triggers or headers.",
        "          if (_countEditTriggers(p) > 1 || _countTopFormHeaders(p).count > 1) break;",
        "          matched = _matchLockedFromRowOrCard(p);",
        "          if (matched) break;",
        "        }",
        "      }",
        "      if (matched) _decorateLockedEditButton(btn, matched);",
        "    }",
        "  }",
        "  function _applyLocks() {",
        "    if (!_isClinicalRoute()) return;",
        "    if (_isConsultationRoute()) {",
        "      // 1. Lock template picker items in Consultation -> Observations (blocks new entries)",
        "      var pickers = document.querySelectorAll(PICKER_SEL);",
        "      for (var i = 0; i < pickers.length; i++) {",
        "        var p = pickers[i];",
        "        if (_isInDashboardCard(p)) continue;",
        "        var entry = _findLocked(_extractHeaderLabel(p), _extractUuidFromUrlOrEl(p));",
        "        if (entry) _decorateLockedItem(p, entry);",
        "      }",
        "      // 2. Lock already-opened form containers inside Consultation (blocks editing saved data)",
        "      var headers = document.querySelectorAll(HEADER_SEL);",
        "      for (var j = 0; j < headers.length; j++) {",
        "        var h = headers[j];",
        "        if (h.closest && (h.closest('.imnid-readonly-banner') || h.closest(PICKER_SEL))) continue;",
        "        if (h.closest && h.closest('form')) continue;",
        "        if (_isInDashboardCard(h)) continue;",
        "        var hentry = _findLocked(_extractHeaderLabel(h), _extractUuidFromUrlOrEl(h));",
        "        if (!hentry) continue;",
        "        var container = _findFormContainer(h, hentry);",
        "        if (container) _lockContainerInputs(container, hentry);",
        "      }",
        "      // 3. URL-based edit mode (?formUuid=<locked-uuid>)",
        "      var urlMatch = String((window.location && window.location.hash) || '').match(/[?&#](?:formUuid|conceptUuid)=([a-f0-9-]{8,})/i);",
        "      if (urlMatch) {",
        "        var uEntry = _findLocked('', urlMatch[1]);",
        "        if (uEntry) {",
        "          var forms = document.querySelectorAll('form, .form-builder-form, .form-renderer, .concept-set-container');",
        "          if (forms.length === 1) _lockContainerInputs(forms[0], uEntry);",
        "        }",
        "      }",
        "    }",
        "    // 4. Lock Edit buttons/icons on Dashboard, Visit Summary, Forms tables, and Consultation",
        "    _lockEditTriggers();",
        "  }",
        "  var _lastApplyTs = 0;",
        "  function _runApplyNow() {",
        "    _lastApplyTs = Date.now();",
        "    _applyLocks();",
        "  }",
        "  function _isAllowedReadonlyKey(ev) {",
        "    var k = String(ev.key || '');",
        "    if (k === 'Tab' || k === 'Escape' || k === 'Home' || k === 'End' || k === 'PageUp' || k === 'PageDown' || k.indexOf('Arrow') === 0) return true;",
        "    if ((ev.ctrlKey || ev.metaKey) && /^[cafp]$/i.test(k)) return true;",
        "    return false;",
        "  }",
        "  function _blockIfLocked(ev) {",
        "    if (!ev || !ev.target) return;",
        "    if ((ev.type === 'keydown' || ev.type === 'keypress') && _isAllowedReadonlyKey(ev)) return;",
        "    var el = ev.target.nodeType === 1 ? ev.target : ev.target.parentElement;",
        "    if (!el || !el.closest) return;",
        "    // Run sync check on clicks/mousedowns (or stale key/input events) to eliminate race window.",
        "    if (_isClinicalRoute() && (ev.type === 'click' || ev.type === 'mousedown' || ev.type === 'pointerdown' || Date.now() - _lastApplyTs > 250)) {",
        "      _runApplyNow();",
        "    }",
        "    var locked = el.closest('[data-imnid-locked=\"true\"], [data-imnid-locked-edit=\"true\"], [data-imnid-locked-field=\"true\"]');",
        "    if (locked && !_isSafeReadOnlyButton(locked)) {",
        "      ev.preventDefault();",
        "      ev.stopImmediatePropagation();",
        "    }",
        "  }",
        "  var BLOCK_EVENTS = ['click', 'mousedown', 'pointerdown', 'keydown', 'keypress', 'input', 'change', 'paste', 'drop'];",
        "  for (var eIdx = 0; eIdx < BLOCK_EVENTS.length; eIdx++) {",
        "    document.addEventListener(BLOCK_EVENTS[eIdx], _blockIfLocked, true);",
        "  }",
        "  document.addEventListener('submit', function (ev) {",
        "    if (ev.target && ev.target.closest && ev.target.closest('[data-imnid-locked-container=\"true\"]')) {",
        "      ev.preventDefault();",
        "      ev.stopImmediatePropagation();",
        "    }",
        "  }, true);",
        "  var _timer = null;",
        "  function _schedule() {",
        "    if (_timer) clearTimeout(_timer);",
        "    _timer = setTimeout(_runApplyNow, 25);",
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


def merge_readonly_forms_into_custom_control_js(
    cc_text: Optional[str],
    entries: Sequence[Dict[str, str]],
) -> Tuple[str, List[Dict[str, str]]]:
    """Idempotently append/update a safe AngularJS ``formsTableDirective`` edit guard inside
    ``customDisplayControl/js/customControl.js`` (Option A defense-in-depth).

    Uses ``$injector.has('formsTableDirective')`` inside ``.run()`` so it is a harmless no-op
    on Bahmni builds without ``formsTableDirective``, while natively returning ``false`` for
    ``action === 'edit'`` on locked forms (preserving the hospital's own rules via chaining).
    """
    existing_entries = extract_readonly_forms_entries(cc_text)
    merged_entries = _merge_readonly_entries(existing_entries, entries)
    base = strip_readonly_forms_block(cc_text)
    if not merged_entries:
        return base + ("\n" if base else ""), []

    entries_json = json.dumps(merged_entries, ensure_ascii=False, indent=2)
    lines = [
        IMNID_READONLY_START,
        "// Generated by IMNID-Hub CM-13 (Option A: disable edit in Bahmni formsTableDirective).",
        ";(function () {",
        "  if (typeof window === 'undefined') return;",
        "  var IMNID_LOCKED_FORMS = " + entries_json + ";",
        "  function _norm(s) {",
        "    return String(s || '').replace(/\\s*\\(Read-only\\)\\s*$/i, '').replace(/\\s+/g, ' ').trim().toLowerCase();",
        "  }",
        "  function _mergeLockedLists(a, b) {",
        "    var out = [], seen = {};",
        "    var all = (a || []).concat(b || []);",
        "    for (var i = 0; i < all.length; i++) {",
        "      var it = all[i];",
        "      if (!it || !it.name) continue;",
        "      var k = _norm(it.name) + '|' + String(it.uuid || '').toLowerCase();",
        "      if (seen[k]) continue;",
        "      seen[k] = true;",
        "      out.push(it);",
        "    }",
        "    return out;",
        "  }",
        "  window.__imnidLockedForms = _mergeLockedLists(window.__imnidLockedForms, IMNID_LOCKED_FORMS);",
        "  function _isLockedFormData(data) {",
        "    if (!data || typeof data !== 'object') return false;",
        "    var names = [], uuids = [];",
        "    if (data.concept) {",
        "      if (data.concept.name && data.concept.name.name) names.push(data.concept.name.name);",
        "      if (data.concept.displayString) names.push(data.concept.displayString);",
        "      if (data.concept.display) names.push(data.concept.display);",
        "      if (data.concept.uuid) uuids.push(data.concept.uuid);",
        "    }",
        "    if (data.form) {",
        "      if (data.form.name) names.push(data.form.name);",
        "      if (data.form.uuid) uuids.push(data.form.uuid);",
        "    }",
        "    if (data.formName) names.push(data.formName);",
        "    if (data.name) names.push(data.name);",
        "    if (data.formUuid) uuids.push(data.formUuid);",
        "    var list = window.__imnidLockedForms || [];",
        "    for (var i = 0; i < list.length; i++) {",
        "      var lu = String(list[i].uuid || '').toLowerCase();",
        "      if (lu) {",
        "        for (var u = 0; u < uuids.length; u++) {",
        "          if (String(uuids[u] || '').toLowerCase() === lu) return true;",
        "        }",
        "      }",
        "      var ln = _norm(list[i].name);",
        "      if (ln) {",
        "        for (var n = 0; n < names.length; n++) {",
        "          if (_norm(names[n]) === ln) return true;",
        "        }",
        "      }",
        "    }",
        "    return false;",
        "  }",
        "  if (window.__imnidFormsTableLockInstalled) return;",
        "  window.__imnidFormsTableLockInstalled = true;",
        "  try {",
        "    if (typeof window.angular === 'undefined') return;",
        "    var mod = window.angular.module('consultation');",
        "    mod.run(['$injector', function ($injector) {",
        "      if (!$injector.has('formsTableDirective')) return;",
        "      var directives = $injector.get('formsTableDirective');",
        "      var directive = directives && directives[0];",
        "      if (!directive || directive.__imnidLockedWrapped) return;",
        "      var originalController = directive.controller;",
        "      if (typeof originalController === 'string') return;",
        "      directive.__imnidLockedWrapped = true;",
        "      directive.controller = ['$scope', '$element', '$attrs', function ($scope, $element, $attrs) {",
        "        if (originalController) {",
        "          $injector.invoke(originalController, this, { $scope: $scope, $element: $element, $attrs: $attrs });",
        "        }",
        "        var originalCheck = $scope.doesUserHaveAccessToTheForm;",
        "        $scope.doesUserHaveAccessToTheForm = function (data, action) {",
        "          if (String(action || '').toLowerCase() === 'edit' && _isLockedFormData(data)) {",
        "            return false;",
        "          }",
        "          return originalCheck ? originalCheck(data, action) : true;",
        "        };",
        "      }];",
        "    }]);",
        "  } catch (_e) {}",
        "})();",
        IMNID_READONLY_END,
    ]
    block = "\n".join(lines) + "\n"
    out = (base + "\n\n" + block) if base else block
    return out, merged_entries


# ---------------------------------------------------------------------------
# Unlock / Restore Read-Only Forms (CM-21: reverse of Option A 'readonly_ui')
# ---------------------------------------------------------------------------
_LOCK_AFTER_HOURS_RE = re.compile(r"var\s+LOCK_AFTER_HOURS\s*=\s*\{([^}]*)\}", re.S)
_LOCK_AFTER_HOURS_KEY_RE = re.compile(r"""['"]([^'"]+)['"]\s*:""")


def detect_lock_after_hours_forms(cc_text: Optional[str]) -> List[str]:
    """Read-only detector for custom hospital ``LOCK_AFTER_HOURS`` rules in ``customControl.js``.

    Never mutates those hospital rules — returns form names solely for informational notice.
    """
    m = _LOCK_AFTER_HOURS_RE.search(cc_text or "")
    if not m:
        return []
    out: List[str] = []
    seen: Set[str] = set()
    for km in _LOCK_AFTER_HOURS_KEY_RE.finditer(m.group(1)):
        nm = km.group(1).strip()
        k = _norm(nm)
        if nm and k not in seen:
            seen.add(k)
            out.append(nm)
    return out


def collect_readonly_forms_from_texts(
    fc_text: Optional[str],
    cc_text: Optional[str],
) -> List[Dict[str, Any]]:
    """Union locked IMNID read-only forms across ``formConditions.js`` and ``customControl.js``.

    Records ``found_in`` so operators can verify which live files enforce each lock.
    """
    fc_entries = extract_readonly_forms_entries(fc_text)
    cc_entries = extract_readonly_forms_entries(cc_text)
    by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    order: List[Tuple[str, str]] = []

    def _add(entry: Dict[str, str], origin: str) -> None:
        name = str(entry.get("name") or "").strip()
        uid = str(entry.get("uuid") or "").strip()
        if not name:
            return
        key = (_norm(name), uid.lower())
        if key not in by_key:
            order.append(key)
            by_key[key] = {
                "name": name,
                "uuid": uid,
                "source": str(entry.get("source") or "obs_templates").strip(),
                "replacement": str(entry.get("replacement") or "").strip(),
                "found_in": [origin],
            }
        else:
            rec = by_key[key]
            if origin not in rec["found_in"]:
                rec["found_in"].append(origin)
            if not rec["replacement"] and entry.get("replacement"):
                rec["replacement"] = str(entry["replacement"]).strip()

    for e in fc_entries:
        _add(e, "formConditions.js")
    for e in cc_entries:
        _add(e, "customControl.js")

    out = [by_key[k] for k in order]
    out.sort(key=lambda x: (x["source"], _norm(x["name"]), x["uuid"].lower()))
    return out


def remove_readonly_forms_entries(
    existing_entries: Sequence[Dict[str, str]],
    to_unlock: Sequence[Dict[str, Any]],
    *,
    match_by_name: bool = False,
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Remove user-selected forms from an ``IMNID_LOCKED_FORMS`` list.

    Returns ``(remaining, removed)``. Matches by exact ``(norm(name), uuid)`` first,
    then by exact UUID (when both sides have one), or by exact ``norm(name)`` when the
    unlock request omits a UUID (or when ``match_by_name=True`` is explicitly passed, as
    in Form Designer where a Form Builder form and Obs Template can share a name).
    Never removes unrelated forms.
    """
    unlock_pairs: Set[Tuple[str, str]] = set()
    unlock_uuids: Set[str] = set()
    unlock_names: Set[str] = set()
    for item in (to_unlock or []):
        if not isinstance(item, dict):
            continue
        nm = _norm(item.get("name") or item.get("existing_name") or "")
        uid = str(item.get("uuid") or item.get("existing_uuid") or "").strip().lower()
        if nm and uid:
            unlock_pairs.add((nm, uid))
            unlock_uuids.add(uid)
            if match_by_name:
                unlock_names.add(nm)
        elif uid:
            unlock_uuids.add(uid)
        elif nm:
            unlock_names.add(nm)

    remaining: List[Dict[str, str]] = []
    removed: List[Dict[str, str]] = []
    for entry in (existing_entries or []):
        enm = _norm(entry.get("name") or "")
        euid = str(entry.get("uuid") or "").strip().lower()
        matched = False
        if (enm, euid) in unlock_pairs:
            matched = True
        elif euid and euid in unlock_uuids:
            matched = True
        elif enm and enm in unlock_names:
            matched = True
        if matched:
            removed.append({
                "name": str(entry.get("name") or "").strip(),
                "uuid": str(entry.get("uuid") or "").strip(),
                "source": str(entry.get("source") or "obs_templates").strip(),
                "replacement": str(entry.get("replacement") or "").strip(),
            })
        else:
            remaining.append({
                "name": str(entry.get("name") or "").strip(),
                "uuid": str(entry.get("uuid") or "").strip(),
                "source": str(entry.get("source") or "obs_templates").strip(),
                "replacement": str(entry.get("replacement") or "").strip(),
            })
    return remaining, removed


def replace_readonly_forms_in_fc(
    fc_text: Optional[str],
    remaining_entries: Sequence[Dict[str, str]],
) -> str:
    """Replace the ``IMNID_READONLY_FORMS`` block in ``formConditions.js`` with ``remaining_entries``.

    When ``remaining_entries`` is empty, cleanly removes the block while keeping all hospital
    and IMNID skip-logic rules intact (emitting an empty rules stub if the file would be 0 bytes).
    """
    base = strip_readonly_forms_block(fc_text)
    if not remaining_entries:
        if not base.strip():
            return "Bahmni.ConceptSet.FormConditions.rules = {};\n"
        return base + "\n"
    updated, _ = merge_readonly_forms_into_fc(base, remaining_entries)
    return updated


def replace_readonly_forms_in_custom_control_js(
    cc_text: Optional[str],
    remaining_entries: Sequence[Dict[str, str]],
) -> str:
    """Replace the ``IMNID_READONLY_FORMS`` block in ``customControl.js`` with ``remaining_entries``.

    When ``remaining_entries`` is empty, cleanly removes the block while keeping all hospital
    custom display controls intact (emitting a non-empty JS comment if the file would be 0 bytes).
    """
    base = strip_readonly_forms_block(cc_text)
    if not remaining_entries:
        if not base.strip():
            return "// IMNID read-only forms removed (no locked forms remain).\n"
        return base + "\n"
    updated, _ = merge_readonly_forms_into_custom_control_js(base, remaining_entries)
    return updated


# ---------------------------------------------------------------------------
# Time-Based Edit Locking (IMNID_TIME_LOCK_FORMS + Hospital LOCK_AFTER_HOURS)
# ---------------------------------------------------------------------------
IMNID_TIME_LOCK_START = "// === IMNID_TIME_LOCK_FORMS_START ==="
IMNID_TIME_LOCK_END = "// === IMNID_TIME_LOCK_FORMS_END ==="
_TIME_LOCK_BLOCK_RE = re.compile(
    re.escape(IMNID_TIME_LOCK_START) + r".*?" + re.escape(IMNID_TIME_LOCK_END),
    re.S,
)
_TIME_LOCK_DATA_RE = re.compile(r"var\s+IMNID_TIME_LOCK_FORMS\s*=\s*(\[.*?\])\s*;", re.S)
_HOSP_LOCK_BLOCK_RE = re.compile(r"(var\s+LOCK_AFTER_HOURS\s*=\s*\{)([^}]*)(\})", re.S)
_HOSP_LOCK_ENTRY_RE = re.compile(
    r"""(?P<quote>['"])(?P<key>(?:\\.|[^'"\\])+)(?P=quote)\s*:\s*(?P<expr>[^,/\r\n}]+(?:/(?![/*])[^,/\r\n}]+)*)""",
)
_SAFE_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_SAFE_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _safe_eval_hours_expr(raw: str) -> Optional[float]:
    """Safely evaluate simple arithmetic numeric expressions like ``24``, ``0.5``, or ``1/60``."""
    expr = str(raw or "").strip()
    if not expr:
        return None
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARY_OPS:
            return _SAFE_UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BIN_OPS:
            right = _eval(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise ZeroDivisionError
            return _SAFE_BIN_OPS[type(node.op)](_eval(node.left), right)
        raise ValueError("Unsupported expression")

    try:
        val = _eval(tree.body)
        if val <= 0 or val != val:  # NaN / non-positive
            return None
        return round(val, 6)
    except (ValueError, ZeroDivisionError, TypeError):
        return None


def _format_hours_number(hours: float) -> str:
    h = float(hours)
    if h.is_integer():
        return str(int(h))
    return f"{h:.6f}".rstrip("0").rstrip(".")


def parse_hospital_lock_after_hours(cc_text: Optional[str]) -> List[Dict[str, Any]]:
    """Parse entries from a pre-existing hospital ``var LOCK_AFTER_HOURS = { ... }`` block."""
    m = _HOSP_LOCK_BLOCK_RE.search(cc_text or "")
    if not m:
        return []
    out: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    body = re.sub(r"//[^\r\n]*", "", m.group(2))
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    for em in _HOSP_LOCK_ENTRY_RE.finditer(body):
        key = em.group("key").replace("\\'", "'").replace('\\"', '"').strip()
        raw_expr = em.group("expr").strip()
        k = _norm(key)
        if not key or k in seen:
            continue
        seen.add(k)
        out.append({
            "name": key,
            "raw": raw_expr,
            "hours": _safe_eval_hours_expr(raw_expr),
        })
    return out


def update_hospital_lock_after_hours_in_custom_control_js(
    cc_text: str,
    form_name: str,
    hours: Optional[float],
    match_key: str = "",
) -> Tuple[str, bool]:
    """Update or remove a single form entry inside hospital ``var LOCK_AFTER_HOURS = { ... }``.

    Pass ``hours=None`` to undo/remove that form entry while preserving all other entries.
    Returns ``(updated_cc_text, changed)``.
    """
    m = _HOSP_LOCK_BLOCK_RE.search(cc_text or "")
    if not m:
        return cc_text, False
    target_norm = _norm(match_key or form_name)
    alt_norm = _norm(form_name)
    body = m.group(2)

    # Parse existing lines/entries preserving non-target entries verbatim
    entries: List[Tuple[str, str, str, str]] = []  # (key, quote, raw_expr, comment)
    changed = False
    has_match = False
    for line in body.splitlines():
        comment = ""
        code = line
        cidx = line.find("//")
        if cidx != -1:
            code = line[:cidx]
            comment = line[cidx:]
        line_matches = list(_HOSP_LOCK_ENTRY_RE.finditer(code))
        if not line_matches:
            continue
        for em in line_matches:
            k_raw = em.group("key")
            k_unesc = k_raw.replace("\\'", "'").replace('\\"', '"').strip()
            quote = em.group("quote")
            expr = em.group("expr").strip()
            if _norm(k_unesc) in (target_norm, alt_norm):
                has_match = True
                if hours is None:
                    changed = True
                    continue
                new_expr = _format_hours_number(hours)
                if expr != new_expr:
                    changed = True
                entries.append((k_raw, quote, new_expr, comment if len(line_matches) == 1 else ""))
            else:
                entries.append((k_raw, quote, expr, comment if len(line_matches) == 1 else ""))

    if not has_match or not changed:
        return cc_text, False

    if not entries:
        new_block = m.group(1) + m.group(3)
    else:
        formatted_lines: List[str] = []
        for idx, (k_raw, quote, expr, comment) in enumerate(entries):
            comma = "," if idx < len(entries) - 1 else ""
            cmt = f" {comment}" if comment else ""
            formatted_lines.append(f"  {quote}{k_raw}{quote}: {expr}{comma}{cmt}")
        new_block = m.group(1) + "\n" + "\n".join(formatted_lines) + "\n" + m.group(3)

    updated = cc_text[: m.start()] + new_block + cc_text[m.end() :]
    return updated, True


def extract_time_lock_forms_entries(cc_text: Optional[str]) -> List[Dict[str, Any]]:
    text = (cc_text or "").lstrip("\ufeff")
    if IMNID_TIME_LOCK_START not in text or IMNID_TIME_LOCK_END not in text:
        return []
    m_blk = _TIME_LOCK_BLOCK_RE.search(text)
    if not m_blk:
        return []
    m_arr = _TIME_LOCK_DATA_RE.search(m_blk.group(0))
    if not m_arr:
        return []
    try:
        parsed = json.loads(m_arr.group(1))
    except ValueError:
        return []
    out: List[Dict[str, Any]] = []
    if isinstance(parsed, list):
        for item in parsed:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            try:
                hrs = float(item.get("hours"))
            except (TypeError, ValueError):
                continue
            if hrs <= 0:
                continue
            out.append({
                "name": str(item["name"]).strip(),
                "uuid": str(item.get("uuid") or "").strip(),
                "source": str(item.get("source") or "obs_templates").strip(),
                "hours": round(hrs, 6),
            })
    return out


def strip_time_lock_forms_block(cc_text: Optional[str]) -> str:
    text = (cc_text or "").lstrip("\ufeff")
    if IMNID_TIME_LOCK_START in text and IMNID_TIME_LOCK_END in text:
        text = _TIME_LOCK_BLOCK_RE.sub("\n", text)
    return text.rstrip()


def _merge_time_lock_entries(
    existing: Sequence[Dict[str, Any]],
    incoming: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    merged: List[Dict[str, Any]] = []
    idx_by_key: Dict[Tuple[str, str], int] = {}
    for item in list(existing) + list(incoming):
        name = str(item.get("name") or "").strip()
        uid = str(item.get("uuid") or "").strip()
        try:
            hrs = float(item.get("hours"))
        except (TypeError, ValueError):
            continue
        if not name or hrs <= 0:
            continue
        key = (_norm(name), uid.lower())
        rec = {
            "name": name,
            "uuid": uid,
            "source": str(item.get("source") or "obs_templates").strip(),
            "hours": round(hrs, 6),
        }
        if key in idx_by_key:
            merged[idx_by_key[key]] = rec
        else:
            idx_by_key[key] = len(merged)
            merged.append(rec)
    return merged


def remove_time_lock_forms_entries(
    existing_entries: Sequence[Dict[str, Any]],
    to_remove: Sequence[Dict[str, Any]],
    *,
    match_by_name: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Remove matching forms from an ``IMNID_TIME_LOCK_FORMS`` list."""
    rm_pairs: Set[Tuple[str, str]] = set()
    rm_uuids: Set[str] = set()
    rm_names: Set[str] = set()
    for item in to_remove or []:
        if not isinstance(item, dict):
            continue
        nm = _norm(item.get("name") or "")
        uid = str(item.get("uuid") or "").strip().lower()
        if nm and uid:
            rm_pairs.add((nm, uid))
            rm_uuids.add(uid)
            if match_by_name:
                rm_names.add(nm)
        elif uid:
            rm_uuids.add(uid)
        elif nm:
            rm_names.add(nm)
    remaining: List[Dict[str, Any]] = []
    removed: List[Dict[str, Any]] = []
    for entry in existing_entries or []:
        enm = _norm(entry.get("name") or "")
        euid = str(entry.get("uuid") or "").strip().lower()
        matched = (
            (enm, euid) in rm_pairs
            or (bool(euid) and euid in rm_uuids)
            or (bool(enm) and enm in rm_names)
        )
        (removed if matched else remaining).append(dict(entry))
    return remaining, removed


def merge_time_lock_forms_into_custom_control_js(
    cc_text: Optional[str],
    entries: Sequence[Dict[str, Any]],
) -> Tuple[str, List[Dict[str, Any]]]:
    """Idempotently emit/update an ES5 time-based edit-lock guard inside ``customControl.js``.

    Wraps ``formsTableDirective`` independently of ``IMNID_READONLY_FORMS`` and fails open
    whenever a record carries no parseable encounter/obs timestamp (so unsaved or metadata-free
    rows are never erroneously locked).
    """
    existing_entries = extract_time_lock_forms_entries(cc_text)
    merged_entries = _merge_time_lock_entries(existing_entries, entries)
    base = strip_time_lock_forms_block(cc_text)
    if not merged_entries:
        return base + ("\n" if base else ""), []

    entries_json = json.dumps(merged_entries, ensure_ascii=False, indent=2)
    lines = [
        IMNID_TIME_LOCK_START,
        "// Generated by IMNID-Hub Form Designer (lock form editing after N hours).",
        ";(function () {",
        "  if (typeof window === 'undefined') return;",
        "  var IMNID_TIME_LOCK_FORMS = " + entries_json + ";",
        "  function _norm(s) {",
        "    return String(s || '').replace(/\\s*\\(Read-only\\)\\s*$/i, '').replace(/\\s+/g, ' ').trim().toLowerCase();",
        "  }",
        "  function _mergeTimeLocks(a, b) {",
        "    var out = [], byKey = {};",
        "    var all = (a || []).concat(b || []);",
        "    for (var i = 0; i < all.length; i++) {",
        "      var it = all[i];",
        "      if (!it || !it.name || !(Number(it.hours) > 0)) continue;",
        "      var k = _norm(it.name) + '|' + String(it.uuid || '').toLowerCase();",
        "      byKey[k] = it;",
        "    }",
        "    for (var key in byKey) {",
        "      if (byKey.hasOwnProperty(key)) out.push(byKey[key]);",
        "    }",
        "    return out;",
        "  }",
        "  window.__imnidTimeLockedForms = _mergeTimeLocks(window.__imnidTimeLockedForms, IMNID_TIME_LOCK_FORMS);",
        "  function _findRule(data) {",
        "    if (!data || typeof data !== 'object') return null;",
        "    var names = [], uuids = [];",
        "    if (data.concept) {",
        "      if (data.concept.name && data.concept.name.name) names.push(data.concept.name.name);",
        "      if (data.concept.displayString) names.push(data.concept.displayString);",
        "      if (data.concept.display) names.push(data.concept.display);",
        "      if (data.concept.uuid) uuids.push(data.concept.uuid);",
        "    }",
        "    if (data.form) {",
        "      if (data.form.name) names.push(data.form.name);",
        "      if (data.form.uuid) uuids.push(data.form.uuid);",
        "    }",
        "    if (data.formName) names.push(data.formName);",
        "    if (data.name) names.push(data.name);",
        "    if (data.formUuid) uuids.push(data.formUuid);",
        "    var list = window.__imnidTimeLockedForms || [];",
        "    for (var i = 0; i < list.length; i++) {",
        "      var lu = String(list[i].uuid || '').toLowerCase();",
        "      if (lu) {",
        "        for (var u = 0; u < uuids.length; u++) {",
        "          if (String(uuids[u] || '').toLowerCase() === lu) return list[i];",
        "        }",
        "      }",
        "      var ln = _norm(list[i].name);",
        "      if (ln) {",
        "        for (var n = 0; n < names.length; n++) {",
        "          if (_norm(names[n]) === ln) return list[i];",
        "        }",
        "      }",
        "    }",
        "    return null;",
        "  }",
        "  function _parseTs(raw) {",
        "    if (raw == null || raw === '') return 0;",
        "    if (typeof raw === 'number') return raw > 100000000000 ? raw : 0;",
        "    var s = String(raw).trim();",
        "    if (/^\\d+$/.test(s)) {",
        "      var num = Number(s);",
        "      return num > 100000000000 ? num : 0;",
        "    }",
        "    s = s.replace(/([+-]\\d{2})(\\d{2})$/, '$1:$2');",
        "    var parsed = Date.parse(s);",
        "    return isNaN(parsed) ? 0 : parsed;",
        "  }",
        "  function _extractTs(data) {",
        "    if (!data || typeof data !== 'object') return 0;",
        "    var cands = [",
        "      data.encounterDateTime,",
        "      data.encounterDatetime,",
        "      data.encounter && data.encounter.encounterDatetime,",
        "      data.obsDatetime,",
        "      data.formDatetime,",
        "      data.dateCreated,",
        "      data.auditInfo && data.auditInfo.dateCreated,",
        "      data.value && data.value.obsDatetime,",
        "      data.obs && data.obs.obsDatetime",
        "    ];",
        "    for (var i = 0; i < cands.length; i++) {",
        "      var ts = _parseTs(cands[i]);",
        "      if (ts > 0) return ts;",
        "    }",
        "    return 0;",
        "  }",
        "  function _isTimeLocked(data) {",
        "    var rule = _findRule(data);",
        "    if (!rule || !(Number(rule.hours) > 0)) return false;",
        "    var ts = _extractTs(data);",
        "    if (!(ts > 0)) return false;",
        "    return (Date.now() - ts) > (Number(rule.hours) * 3600000);",
        "  }",
        "  function _getLockedRule(data) {",
        "    return _isTimeLocked(data) ? _findRule(data) : null;",
        "  }",
        "  if (window.__imnidTimeLockInstalled) return;",
        "  window.__imnidTimeLockInstalled = true;",
        "  try {",
        "    if (typeof window.angular === 'undefined') return;",
        "    var mod = window.angular.module('consultation');",
        "    mod.run(['$injector', function ($injector) {",
        "      if (!$injector.has('formsTableDirective')) return;",
        "      var directives = $injector.get('formsTableDirective');",
        "      var directive = directives && directives[0];",
        "      if (!directive || directive.__imnidTimeLockWrapped) return;",
        "      var originalController = directive.controller;",
        "      if (typeof originalController === 'string') return;",
        "      directive.__imnidTimeLockWrapped = true;",
        "      directive.controller = ['$scope', '$element', '$attrs', function ($scope, $element, $attrs) {",
        "        if (originalController) {",
        "          $injector.invoke(originalController, this, { $scope: $scope, $element: $element, $attrs: $attrs });",
        "        }",
        "        var originalCheck = $scope.doesUserHaveAccessToTheForm;",
        "        $scope.doesUserHaveAccessToTheForm = function (data, action) {",
        "          if (String(action || '').toLowerCase() === 'edit' && _isTimeLocked(data)) {",
        "            return false;",
        "          }",
        "          return originalCheck ? originalCheck(data, action) : true;",
        "        };",
        "      }];",
        "    }]);",
        "  } catch (_e) {}",
        "  function _scanExpiredDashboardEdits() {",
        "    if (typeof document === 'undefined' || typeof window.angular === 'undefined') return;",
        "    var sel = '.dashboard-section [ng-click*=\"edit\"], .forms-display-control [ng-click*=\"edit\"], .visit-summary [ng-click*=\"edit\"], .obs-display-control [ng-click*=\"edit\"], .dashboard-section [title*=\"Edit\" i], .forms-display-control [title*=\"Edit\" i]';",
        "    var nodes = document.querySelectorAll(sel);",
        "    for (var i = 0; i < nodes.length; i++) {",
        "      var el = nodes[i];",
        "      if (el.getAttribute('data-imnid-timelock') === '1') continue;",
        "      try {",
        "        var sc = window.angular.element(el).scope();",
        "        var cand = sc && (sc.form || sc.row || sc.data || sc.obsGroup || sc.obs);",
        "        var rule = _getLockedRule(cand);",
        "        if (!rule) continue;",
        "        el.setAttribute('data-imnid-timelock', '1');",
        "        el.setAttribute('aria-disabled', 'true');",
        "        el.setAttribute('title', 'Editing locked after ' + rule.hours + ' hour(s)');",
        "        if ('disabled' in el) el.disabled = true;",
        "        el.style.opacity = '0.45';",
        "        el.style.pointerEvents = 'none';",
        "      } catch (_se) {}",
        "    }",
        "  }",
        "  if (typeof document !== 'undefined') {",
        "    var _tlTimer = null;",
        "    var _schedule = function () {",
        "      if (_tlTimer) return;",
        "      _tlTimer = window.setTimeout(function () { _tlTimer = null; _scanExpiredDashboardEdits(); }, 250);",
        "    };",
        "    if (typeof MutationObserver !== 'undefined' && document.body) {",
        "      new MutationObserver(_schedule).observe(document.body, { childList: true, subtree: true });",
        "    }",
        "    _schedule();",
        "  }",
        "})();",
        IMNID_TIME_LOCK_END,
    ]
    block = "\n".join(lines) + "\n"
    out = (base + "\n\n" + block) if base else block
    return out, merged_entries


def replace_time_lock_forms_in_custom_control_js(
    cc_text: Optional[str],
    remaining_entries: Sequence[Dict[str, Any]],
) -> str:
    """Replace ``IMNID_TIME_LOCK_FORMS`` in ``customControl.js`` with ``remaining_entries``."""
    base = strip_time_lock_forms_block(cc_text)
    if not remaining_entries:
        if not base.strip():
            return "// IMNID time-lock rules removed (no time-locked forms remain).\n"
        return base + "\n"
    updated, _ = merge_time_lock_forms_into_custom_control_js(base, remaining_entries)
    return updated


def inspect_bahmni_form_locks(
    form_name: str,
    form_uuid: str,
    fc_text: Optional[str],
    cc_text: Optional[str],
) -> Dict[str, Any]:
    """Inspect whether ``form_name`` / ``form_uuid`` currently has a read-only or time-based edit lock."""
    target_norm = _norm(form_name)
    target_uuid = str(form_uuid or "").strip().lower()

    def _matches(entry_name: str, entry_uuid: str = "") -> bool:
        eu = str(entry_uuid or "").strip().lower()
        if target_uuid and eu and target_uuid == eu:
            return True
        if target_norm and _norm(entry_name) == target_norm:
            return True
        return False

    ro_match: Optional[Dict[str, Any]] = None
    for item in collect_readonly_forms_from_texts(fc_text, cc_text):
        if _matches(item.get("name", ""), item.get("uuid", "")):
            ro_match = item
            break

    tl_imnid_match: Optional[Dict[str, Any]] = None
    for item in extract_time_lock_forms_entries(cc_text):
        if _matches(item.get("name", ""), item.get("uuid", "")):
            tl_imnid_match = item
            break

    tl_hosp_match: Optional[Dict[str, Any]] = None
    for item in parse_hospital_lock_after_hours(cc_text):
        if _matches(item.get("name", "")):
            tl_hosp_match = item
            break

    tl_source: Optional[str] = None
    tl_enabled = False
    tl_hours: float = 24
    tl_key = ""
    tl_raw = ""
    if tl_imnid_match is not None:
        tl_source = "imnid"
        tl_enabled = True
        tl_hours = float(tl_imnid_match["hours"])
        tl_key = str(tl_imnid_match["name"])
        tl_raw = _format_hours_number(tl_hours)
    elif tl_hosp_match is not None:
        tl_source = "hospital"
        tl_enabled = True
        tl_hours = float(tl_hosp_match["hours"]) if tl_hosp_match.get("hours") else 24
        tl_key = str(tl_hosp_match["name"])
        tl_raw = str(tl_hosp_match["raw"])

    return {
        "readonly": ro_match is not None,
        "readonlyInitial": ro_match is not None,
        "readonlyFoundIn": list(ro_match["found_in"]) if ro_match else [],
        "readonlySource": "imnid" if ro_match else None,
        "lockAfterHoursEnabled": tl_enabled,
        "lockAfterHours": tl_hours,
        "lockAfterHoursInitial": tl_enabled,
        "lockAfterHoursSource": tl_source,
        "lockAfterHoursKey": tl_key,
        "lockAfterHoursRaw": tl_raw,
    }


# ---------------------------------------------------------------------------
# Option B ('archive_dashboard'): Dashboard sections + safe archive & backup
# ---------------------------------------------------------------------------
def _safe_section_key(prefix: str, name: str, uid: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", str(name or "")).strip("_").lower()[:40] or "form"
    short_id = re.sub(r"[^a-fA-F0-9]", "", str(uid or ""))[:6].lower() or "hist"
    return f"{prefix}_{slug}_{short_id}"


def detect_form_builder_display_type(existing_dashboard_text: Optional[str]) -> str:
    """Detect whether the target server's ``dashboard.json`` uses ``formsV2``, ``formsV2React``,
    or ``forms`` for Form Builder forms. Defaults to ``formsV2`` when unspecified."""
    if not existing_dashboard_text:
        return "formsV2"
    try:
        parsed = json.loads(existing_dashboard_text.lstrip("\ufeff"))
    except ValueError:
        return "formsV2"
    if not isinstance(parsed, dict):
        return "formsV2"
    found: Set[str] = set()
    for tab in parsed.values():
        if not isinstance(tab, dict):
            continue
        sections = tab.get("sections")
        if not isinstance(sections, dict):
            continue
        for sec in sections.values():
            if isinstance(sec, dict) and isinstance(sec.get("type"), str):
                found.add(sec["type"])
    if "formsV2" in found:
        return "formsV2"
    if "formsV2React" in found:
        return "formsV2React"
    if "forms" in found:
        return "forms"
    return "formsV2"


def normalize_archived_dashboard_sections(
    sections: Dict[str, Dict[str, Any]],
    existing_dashboard_text: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """Ensure archived dashboard sections conform strictly to Bahmni 0.93 ``dashboard.json`` schema.

    Upgrades any legacy ``v2.8.5`` ``observation`` section that mistakenly placed
    ``conceptNames`` under ``config`` instead of ``dashboardConfig`` / ``expandedViewConfig``
    with ``isObservation: true`` and top-level ``hideEmptyDisplayControl: true``, and aligns
    Form Builder sections to the server's ``formsV2`` / ``formsV2React`` / ``forms`` control.
    """
    fb_type = detect_form_builder_display_type(existing_dashboard_text)
    out: Dict[str, Dict[str, Any]] = {}
    for key, raw in (sections or {}).items():
        if not isinstance(raw, dict):
            continue
        sec_type = str(raw.get("type") or "").strip()
        title = str(raw.get("title") or raw.get("translationKey") or key).strip()
        order = raw.get("displayOrder", 900)
        if sec_type == "observation":
            legacy_cfg = raw.get("config") if isinstance(raw.get("config"), dict) else {}
            dash_cfg = dict(raw.get("dashboardConfig")) if isinstance(raw.get("dashboardConfig"), dict) else {}
            concept_names = list(dash_cfg.get("conceptNames") or legacy_cfg.get("conceptNames") or [])
            num_visits = int(dash_cfg.get("numberOfVisits") or legacy_cfg.get("numberOfVisits") or 10)
            show_details = dash_cfg.get("showDetailsButton", legacy_cfg.get("showDetailsButton", True))
            exp_cfg = dict(raw.get("expandedViewConfig")) if isinstance(raw.get("expandedViewConfig"), dict) else {}
            out[key] = {
                "type": "observation",
                "isObservation": True,
                "displayOrder": order,
                "title": title,
                "translationKey": title,
                "hideEmptyDisplayControl": True,
                "dashboardConfig": {
                    "conceptNames": concept_names,
                    "showDetailsButton": bool(show_details),
                    "numberOfVisits": num_visits,
                },
                "expandedViewConfig": {
                    "conceptNames": list(exp_cfg.get("conceptNames") or concept_names),
                    "numberOfVisits": int(exp_cfg.get("numberOfVisits") or num_visits),
                    "showDetailsButton": bool(exp_cfg.get("showDetailsButton", show_details)),
                    "pivotTable": dict(exp_cfg.get("pivotTable") or {}),
                },
            }
        elif sec_type in ("forms", "formsV2", "formsV2React"):
            dash_cfg = dict(raw.get("dashboardConfig")) if isinstance(raw.get("dashboardConfig"), dict) else {}
            out[key] = {
                "type": fb_type,
                "displayOrder": order,
                "title": title,
                "translationKey": title,
                "hideEmptyDisplayControl": True,
                "dashboardConfig": {
                    "title": dash_cfg.get("title", None),
                    "maximumNoOfVisits": int(dash_cfg.get("maximumNoOfVisits") or 10),
                },
                "formGroup": list(raw.get("formGroup") or []),
            }
        else:
            out[key] = dict(raw)
    return out


def build_archived_dashboard_sections(
    matches: Sequence[ExistingFormMatch],
    existing_dashboard_text: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """Build valid Bahmni 0.93 read-only ``dashboard.json`` sections for archived forms so
    historical data remains visible on Patient Dashboard whenever a patient has prior entries."""
    fb_type = detect_form_builder_display_type(existing_dashboard_text)
    sections: Dict[str, Dict[str, Any]] = {}
    order = 900
    for m in matches:
        title = f"{m.name} (Archived History)"
        if m.source == "obs_templates":
            key = _safe_section_key("imnid_archived_obs", m.name, m.uuid)
            sections[key] = {
                "type": "observation",
                "isObservation": True,
                "displayOrder": order,
                "title": title,
                "translationKey": title,
                "hideEmptyDisplayControl": True,
                "dashboardConfig": {
                    "conceptNames": [m.name],
                    "showDetailsButton": True,
                    "numberOfVisits": 10,
                },
                "expandedViewConfig": {
                    "conceptNames": [m.name],
                    "numberOfVisits": 10,
                    "showDetailsButton": True,
                    "pivotTable": {},
                },
            }
        else:
            key = _safe_section_key("imnid_archived_form", m.name, m.uuid)
            sections[key] = {
                "type": fb_type,
                "displayOrder": order,
                "title": title,
                "translationKey": title,
                "hideEmptyDisplayControl": True,
                "dashboardConfig": {
                    "title": None,
                    "maximumNoOfVisits": 10,
                },
                "formGroup": [m.name],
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
