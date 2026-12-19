"""Export All Concepts from OpenMRS 3.x.

Fetches all concepts from an OpenMRS 3.x server using REST pagination and writes
them to CSV or JSON format.
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Callable, Optional
import requests

from backend.core.jobs.resume import get_active_checkpoint
from backend.modules.concepts.openmrs_importer import OpenMRSClient, error_detail

# Minimal representation covering every field needed for CM-07 CSV/JSON & CM-19 ConvSet checks.
# Avoids Hibernate hydration & serialization of descriptions, mappings, setMembers, and audit info.
CONCEPT_EXPORT_CUSTOM_REP = (
    "custom:(uuid,conceptId,display,set,"
    "datatype:(display,name),"
    "conceptClass:(display,name),"
    "names:(name,display,conceptNameType,locale),"
    "answers:(uuid,display,name))"
)
DEFAULT_PAGE_LIMIT = 250
FALLBACK_PAGE_LIMIT = 100
DEFAULT_PAGE_DELAY_SEC = 0.05
_TRANSIENT_RETRY_STATUSES = frozenset({429, 502, 503, 504})
_TRANSIENT_RETRY_DELAY_SEC = 1.5


def _compact_concept_record(concept: dict) -> dict:
    """Keep only export-relevant fields so checkpoints and RAM stay small even on `v=full` fallback."""
    if not isinstance(concept, dict):
        return {}
    names = []
    for n in concept.get("names") or []:
        if isinstance(n, dict):
            names.append({
                "name": n.get("name") or n.get("display", ""),
                "conceptNameType": n.get("conceptNameType") or n.get("type", ""),
                "locale": n.get("locale", ""),
            })
    answers = []
    for a in concept.get("answers") or []:
        if isinstance(a, dict):
            answers.append({
                "uuid": a.get("uuid", ""),
                "display": a.get("display") or a.get("name", ""),
            })
        elif isinstance(a, str) and a.strip():
            answers.append({"uuid": a.strip(), "display": a.strip()})
    dt = concept.get("datatype")
    if isinstance(dt, dict):
        dt = {"display": dt.get("display") or dt.get("name") or ""}
    elif dt is None:
        dt = {}
    else:
        dt = {"display": str(dt)}
    cc = concept.get("conceptClass")
    if isinstance(cc, dict):
        cc = {"display": cc.get("display") or cc.get("name") or ""}
    elif cc is None:
        cc = {}
    else:
        cc = {"display": str(cc)}
    out = {
        "uuid": concept.get("uuid", ""),
        "conceptId": concept.get("conceptId") or concept.get("id") or "",
        "display": concept.get("display", ""),
        "names": names,
        "datatype": dt,
        "conceptClass": cc,
        "answers": answers,
    }
    if "set" in concept:
        out["set"] = bool(concept.get("set"))
    return out


def _extract_name(names_list: list, name_type: str) -> str:
    for n in names_list or []:
        if isinstance(n, dict) and (n.get("conceptNameType") or "").upper() == name_type:
            return n.get("name") or n.get("display") or ""
    return ""


def _extract_answers(concept: dict) -> str:
    answers = []
    for a in concept.get("answers", []) or []:
        if isinstance(a, dict):
            display = (a.get("display") or a.get("name") or "").strip()
            if display:
                answers.append(display)
        elif isinstance(a, str) and a.strip():
            answers.append(a.strip())
    return "; ".join(answers)


def export_all_concepts(
    client: OpenMRSClient,
    out_dir: str | Path,
    export_format: str = "csv",
    output_filename: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, int, str], None]] = None,
    is_canceled_fn: Optional[Callable[[], bool]] = None,
    page_limit: int = DEFAULT_PAGE_LIMIT,
    page_delay_sec: float = DEFAULT_PAGE_DELAY_SEC,
) -> dict:
    log = log_fn or (lambda msg: None)
    prog = progress_fn or (lambda cur, tot, msg: None)
    is_canceled = is_canceled_fn or (lambda: False)

    fmt = (export_format or "csv").strip().lower()
    if fmt not in ("csv", "json"):
        fmt = "csv"

    eff_limit = max(1, int(page_limit or DEFAULT_PAGE_LIMIT))
    eff_delay = max(0.0, float(page_delay_sec if page_delay_sec is not None else DEFAULT_PAGE_DELAY_SEC))
    active_rep = CONCEPT_EXPORT_CUSTOM_REP
    results: list[dict] = []
    url: Optional[str] = client._url("/ws/rest/v1/concept")
    params: Optional[dict] = {"v": active_rep, "limit": eff_limit}
    page = 1

    ckpt = get_active_checkpoint()
    if ckpt:
        saved = ckpt.get_cursor("o3_concepts")
        if saved:
            results = ckpt.load_records("o3_concepts")
            if saved.get("fetch_done"):
                url = None
                params = None
                page = int(saved.get("page", 1))
                log(
                    f"Resuming from checkpoint: all {len(results)} concepts already fetched; "
                    f"writing {fmt.upper()} output..."
                )
            elif saved.get("next_url"):
                url = saved.get("next_url")
                params = None
                page = int(saved.get("page", 1))
                log(
                    f"Resuming concept export from checkpoint: {len(results)} concepts already saved; "
                    f"continuing from page {page}..."
                )
            elif len(results) > 0:
                page = int(saved.get("page", 1))

    if not (ckpt and ckpt.get_cursor("o3_concepts")):
        log(
            f"Starting export of all concepts from OpenMRS 3.x in {fmt.upper()} format "
            f"(gentle mode: compact custom fields, limit={eff_limit}, single-threaded)..."
        )

    def _fetch_page(req_url: str, req_params: Optional[dict]):
        """Fetch one page with a single polite backoff retry on transient busy HTTP statuses."""
        resp = client.session.get(req_url, params=req_params, timeout=60)
        if resp.status_code in _TRANSIENT_RETRY_STATUSES:
            log(f"OpenMRS 3 returned HTTP {resp.status_code} (busy); pausing briefly and retrying once...")
            if _TRANSIENT_RETRY_DELAY_SEC > 0:
                time.sleep(_TRANSIENT_RETRY_DELAY_SEC)
            resp = client.session.get(req_url, params=req_params, timeout=60)
        return resp

    fallback_attempts = (
        [(CONCEPT_EXPORT_CUSTOM_REP, FALLBACK_PAGE_LIMIT), ("full", FALLBACK_PAGE_LIMIT)]
        if eff_limit > FALLBACK_PAGE_LIMIT
        else [("full", eff_limit)]
    )

    while url:
        if is_canceled():
            log("Concept export stopped by user cancellation (checkpoint saved for resume).")
            return {
                "status": "canceled",
                "total_concepts": len(results),
                "export_format": fmt,
                "output_file": "",
            }

        log(f"Fetching page {page}...")
        r = _fetch_page(url, params)

        # On page 1 only, gracefully fall back if an older/custom OpenMRS server rejects `custom:` or larger `limit`.
        if page == 1 and params is not None and r.status_code in (400, 500):
            err_txt = r.text or ""
            is_end_sentinel = r.status_code == 500 and "fromIndex" in err_txt and "toIndex" in err_txt
            if not is_end_sentinel:
                for fb_rep, fb_limit in fallback_attempts:
                    if fb_rep == active_rep and fb_limit == eff_limit:
                        continue
                    log(
                        f"Server rejected v={'custom' if active_rep != 'full' else 'full'}/limit={eff_limit} "
                        f"(HTTP {r.status_code}); retrying with v={'custom' if fb_rep != 'full' else 'full'}, limit={fb_limit}..."
                    )
                    fb_params = {"v": fb_rep, "limit": fb_limit}
                    fb_resp = _fetch_page(url, fb_params)
                    if fb_resp.status_code == 200:
                        r = fb_resp
                        active_rep = fb_rep
                        eff_limit = fb_limit
                        break
                    r = fb_resp

        if r.status_code == 500:
            err = r.text
            if "fromIndex" in err and "toIndex" in err:
                log("Reached end of concept list.")
                if ckpt:
                    ckpt.save_state(
                        stage="export_all_concepts",
                        namespace="o3_concepts",
                        cursor={"next_url": None, "page": page, "fetch_done": True},
                        items_done=len(results),
                    )
                break
            raise RuntimeError(f"Server error: {err[:300]}")
        r.raise_for_status()
        data = r.json()
        raw_batch = data.get("results", [])
        batch = [_compact_concept_record(item) for item in raw_batch if isinstance(item, dict)]
        results.extend(batch)
        log(f"Got {len(batch)} concepts (total so far: {len(results)})")
        prog(len(results), len(results) + eff_limit, f"Fetched {len(results)} concepts")

        next_url = None
        for link in data.get("links", []):
            if link.get("rel") == "next":
                next_url = link.get("uri")
                break
        url = next_url
        params = None
        page += 1

        if ckpt:
            ckpt.append_records("o3_concepts", batch)
            ckpt.save_state(
                stage="export_all_concepts",
                namespace="o3_concepts",
                cursor={
                    "next_url": next_url,
                    "page": page,
                    "fetch_done": not bool(next_url),
                },
                items_done=len(results),
            )

        # Polite pause between pages so clinical requests keep responsive CPU/DB headroom.
        if url and eff_delay > 0 and not is_canceled():
            time.sleep(eff_delay)

    out_path = Path(out_dir)
    if out_path.suffix.lower() in (".csv", ".json"):
        out_file = out_path
        out_file.parent.mkdir(parents=True, exist_ok=True)
    else:
        out_path.mkdir(parents=True, exist_ok=True)
        fname = (output_filename or "").strip() or f"openmrs_all_concepts.{fmt}"
        if not fname.lower().endswith(f".{fmt}"):
            fname = f"{Path(fname).stem}.{fmt}"
        out_file = out_path / fname

    if fmt == "json":
        clean_output = []
        for c in results:
            if is_canceled():
                break
            names = []
            for n in c.get("names") or []:
                if isinstance(n, dict):
                    names.append({
                        "name": n.get("name") or n.get("display", ""),
                        "type": n.get("conceptNameType") or n.get("type", ""),
                        "locale": n.get("locale", ""),
                    })
            answers = []
            for a in c.get("answers") or []:
                if isinstance(a, dict):
                    answers.append({
                        "uuid": a.get("uuid", ""),
                        "display": a.get("display") or a.get("name", ""),
                    })
                elif isinstance(a, str):
                    answers.append({"uuid": a, "display": a})
            dt = c.get("datatype", {})
            if isinstance(dt, dict):
                dt = dt.get("display") or dt.get("name") or ""
            cc = c.get("conceptClass", {})
            if isinstance(cc, dict):
                cc = cc.get("display") or cc.get("name") or ""
            item_json = {
                "uuid": c.get("uuid", ""),
                "conceptId": c.get("conceptId") or c.get("id") or "",
                "fullySpecifiedName": _extract_name(c.get("names", []), "FULLY_SPECIFIED") or c.get("display", ""),
                "shortName": _extract_name(c.get("names", []), "SHORT"),
                "datatype": dt,
                "conceptClass": cc,
                "names": names,
                "answers": answers,
            }
            if "set" in c:
                item_json["set"] = bool(c.get("set"))
            clean_output.append(item_json)
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(clean_output, f, indent=2, ensure_ascii=False)
    else:
        with open(out_file, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, quoting=csv.QUOTE_ALL)
            writer.writerow([
                "Fully Specified Name",
                "Short Name",
                "UUID",
                "Concept ID",
                "Datatype",
                "Concept Class",
                "Answers",
            ])
            for c in results:
                if is_canceled():
                    break
                names = c.get("names") or []
                full_name = _extract_name(names, "FULLY_SPECIFIED") or c.get("display", "")
                short_name = _extract_name(names, "SHORT")
                uuid = c.get("uuid", "")
                concept_id = c.get("conceptId") or c.get("id") or ""
                dt = c.get("datatype", {})
                if isinstance(dt, dict):
                    dt = dt.get("display") or dt.get("name") or ""
                cc = c.get("conceptClass", {})
                if isinstance(cc, dict):
                    cc = cc.get("display") or cc.get("name") or ""
                answers = _extract_answers(c)
                writer.writerow([full_name, short_name, uuid, concept_id, dt, cc, answers])

    log(f"Export complete. Saved {len(results)} concepts to {out_file} ({fmt.upper()})")

    return {
        "status": "completed",
        "total_concepts": len(results),
        "export_format": fmt,
        "output_file": str(out_file),
    }
