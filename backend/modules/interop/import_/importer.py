from __future__ import annotations

import csv
import json
import random
import re
import string
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, TYPE_CHECKING, Union

if TYPE_CHECKING:
    from backend.modules.interop.core.context import PipelineContext

try:
    from backend.modules.interop.clients.dhis2_client import (
        Dhis2Client,
        Dhis2RequestError,
        add_import_value_issue,
        format_dhis2_error,
        looks_like_uid,
        reference_id,
        today_date,
    )
    from backend.modules.interop.config import (
        FACILITY_CODES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        SPECIAL_COLUMNS,
        normalize_program_value,
    )
    from backend.modules.interop.import_.payload_builder import (
        build_attribute_payload,
        build_program_configs,
        build_stage_payloads,
        extract_row_value,
        infer_enrollment_date,
        resolve_enrollment_completion_status,
    )
    from backend.modules.interop.models import ImportValueIssue, ProgramConfig
    from backend.modules.interop.utils import raise_csv_field_limit
except ImportError:
    from clients.dhis2_client import (
        Dhis2Client,
        Dhis2RequestError,
        add_import_value_issue,
        format_dhis2_error,
        looks_like_uid,
        reference_id,
        today_date,
    )
    from config import (
        FACILITY_CODES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        SPECIAL_COLUMNS,
        normalize_program_value,
    )
    from import_.payload_builder import (
        build_attribute_payload,
        build_program_configs,
        build_stage_payloads,
        extract_row_value,
        infer_enrollment_date,
        resolve_enrollment_completion_status,
    )
    from models import ImportValueIssue, ProgramConfig
    from utils import raise_csv_field_limit


_UID_FIRST = string.ascii_letters
_UID_REST = string.ascii_letters + string.digits


def generate_dhis2_uid() -> str:
    """Generate a valid DHIS2 11-character UID (starts with ASCII letter, followed by 10 alphanumerics)."""
    return random.choice(_UID_FIRST) + "".join(random.choices(_UID_REST, k=10))


def default_import_log_path(input_path: Optional[Path] = None) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if input_path is not None:
        return input_path.with_name(f"{input_path.stem}_dhis2_import_log_{timestamp}.csv")
    return Path(__file__).resolve().with_name(f"dhis2_import_log_{timestamp}.csv")


def write_import_value_log(path: Path, issues: Sequence[ImportValueIssue]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "record_id",
        "patient",
        "program",
        "stage",
        "column",
        "field_name",
        "field_id",
        "value",
        "reason",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for issue in issues:
            writer.writerow(
                {
                    "record_id": issue.record_id,
                    "patient": issue.patient,
                    "program": issue.program,
                    "stage": issue.stage,
                    "column": issue.column,
                    "field_name": issue.field_name,
                    "field_id": issue.field_id,
                    "value": issue.value,
                    "reason": issue.reason,
                }
            )


def _row_cursor_key(row: Dict[str, str], record_id: str) -> str:
    visit_date = extract_row_value(row, "visit_date")
    return f"{record_id}|{visit_date}" if visit_date else record_id


def _persist_cursor_checkpoint(
    *,
    checkpoint_file: Optional[Path],
    checkpoint_key: Optional[str],
    job_id: str,
    status: str,
    input_path: Path,
    log_path: Path,
    last_row_index: int,
    total_rows: int,
    processed_keys: Set[str],
    failed_keys: Set[str],
    counts: Dict[str, Any],
) -> None:
    now_iso = datetime.now().isoformat()
    existing: Dict[str, Any] = {}
    if checkpoint_file and checkpoint_file.is_file():
        try:
            existing = json.loads(checkpoint_file.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    artifacts = dict(existing.get("artifacts") or {})
    artifacts["transformed_csv"] = str(input_path)
    artifacts["import_log_csv"] = str(log_path)

    payload = {
        **existing,
        "job_id": job_id or existing.get("job_id") or "",
        "status": status,
        "cursor": {
            "last_row_index": last_row_index,
            "total_rows": total_rows,
            "processed_count": len(processed_keys),
            "failed_count": len(failed_keys),
            "processed_keys": sorted(processed_keys),
            "failed_keys": sorted(failed_keys),
        },
        "dhis2_import_stats": dict(counts),
        "artifacts": artifacts,
        "can_resume": (len(processed_keys) < total_rows) or (len(failed_keys) > 0),
        "updated_at": now_iso,
    }

    if checkpoint_file:
        try:
            import os
            import tempfile
            checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_fd, tmp_name = tempfile.mkstemp(
                prefix=f".{checkpoint_file.stem}_",
                suffix=".tmp",
                dir=str(checkpoint_file.parent),
            )
            try:
                with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, indent=2)
                os.chmod(tmp_name, 0o644)
                os.replace(tmp_name, checkpoint_file)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except Exception:
            pass

    if checkpoint_key:
        try:
            from backend.core.database import save_checkpoint
            save_checkpoint("interop", checkpoint_key, payload)
        except Exception:
            pass


def _build_tracker_tei_entry(
    *,
    config: ProgramConfig,
    row: Dict[str, str],
    org_unit_id: str,
    record_id: str,
    attributes: List[Dict[str, str]],
    enrollment_date: str,
    stage_payloads: List[Dict[str, object]],
    existing_tei: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Assemble a DHIS2 2.41 /api/tracker trackedEntity bundle entry with nested enrollment & events."""
    is_update = existing_tei is not None
    tei_uid = (
        str(existing_tei.get("trackedEntity") or existing_tei.get("trackedEntityInstance") or "").strip()
        if existing_tei
        else ""
    ) or generate_dhis2_uid()

    existing_enrollment = None
    if existing_tei:
        for enr in existing_tei.get("enrollments") or []:
            if reference_id(enr.get("program")) == config.program_uid:
                existing_enrollment = enr
                break

    enr_uid = (
        str(existing_enrollment.get("enrollment") or "").strip() if existing_enrollment else ""
    ) or generate_dhis2_uid()
    existing_events = (existing_enrollment.get("events") or []) if existing_enrollment else []
    target_status = resolve_enrollment_completion_status(config, stage_payloads, existing_tei)

    tracker_events: List[Dict[str, Any]] = []
    event_meta_by_uid: Dict[str, Dict[str, Any]] = {}
    claimed_event_uids: Set[str] = set()
    for stage_payload in stage_payloads:
        stage_id = str(stage_payload["programStage"])
        ev_date = str(stage_payload["eventDate"])
        is_rep = bool(stage_payload.get("repeatable", False))
        matched_event = Dhis2Client.match_existing_event(
            existing_events,
            stage_id,
            ev_date,
            repeatable=is_rep,
            match_keys=stage_payload.get("match_keys"),  # type: ignore[arg-type]
            claimed_event_uids=claimed_event_uids,
        )
        ev_uid = (
            str(matched_event.get("event") or "").strip() if matched_event else ""
        ) or generate_dhis2_uid()
        if matched_event and matched_event.get("event"):
            claimed_event_uids.add(str(matched_event["event"]).strip())
        existing_ev_status = str((matched_event or {}).get("status") or "").strip().upper()
        ev_status = "COMPLETED" if (target_status == "COMPLETED" or existing_ev_status == "COMPLETED") else "ACTIVE"

        ev_obj: Dict[str, Any] = {
            "event": ev_uid,
            "program": config.program_uid,
            "programStage": stage_id,
            "trackedEntity": tei_uid,
            "enrollment": enr_uid,
            "orgUnit": org_unit_id,
            "occurredAt": ev_date,
            "status": ev_status,
            "dataValues": [dict(dv) for dv in stage_payload["dataValues"]],
        }
        tracker_events.append(ev_obj)
        event_meta_by_uid[ev_uid] = {
            "stage_name": str(stage_payload.get("stage_name") or ""),
            "data_value_fields": stage_payload.get("data_value_fields") or {},
            "existing_status": existing_ev_status,
        }

    tei_obj: Dict[str, Any] = {
        "trackedEntity": tei_uid,
        "trackedEntityType": config.tracked_entity_type,
        "orgUnit": org_unit_id,
        "attributes": [dict(a) for a in attributes],
        "enrollments": [
            {
                "enrollment": enr_uid,
                "trackedEntity": tei_uid,
                "program": config.program_uid,
                "orgUnit": org_unit_id,
                "enrolledAt": enrollment_date,
                "occurredAt": enrollment_date,
                "status": target_status,
                "events": tracker_events,
            }
        ],
    }

    return {
        "tei_uid": tei_uid,
        "enrollment_uid": enr_uid,
        "is_update": is_update,
        "had_enrollment": existing_enrollment is not None,
        "existing_tei": existing_tei,
        "record_id": record_id,
        "row": row,
        "config": config,
        "org_unit_id": org_unit_id,
        "enrollment_date": enrollment_date,
        "stage_payloads": stage_payloads,
        "attributes": attributes,
        "payload": tei_obj,
        "event_meta_by_uid": event_meta_by_uid,
    }


def _extract_bad_uids_from_report(report: Dict[str, Any]) -> Set[str]:
    bad: Set[str] = set()
    for k in ("dataElement", "attribute", "object"):
        val = str(report.get(k) or "").strip()
        if looks_like_uid(val):
            bad.add(val)
    msg = str(report.get("message") or report.get("errorMessage") or "")
    for candidate in re.findall(r"\b[A-Za-z][A-Za-z0-9]{10}\b", msg):
        if looks_like_uid(candidate):
            bad.add(candidate)
    args = report.get("args")
    if isinstance(args, list):
        for item in args:
            s = str(item or "").strip()
            if looks_like_uid(s):
                bad.add(s)
    return bad


_TET_MANDATORY_RE = re.compile(r"is mandatory in tracked entity type", re.IGNORECASE)
_CASCADE_PERSIST_RE = re.compile(r"cannot be persisted because", re.IGNORECASE)
_FACILITY_CODE_CF_SET = {str(c).strip().casefold() for c in FACILITY_CODES.values() if str(c).strip()}


def _is_tet_mandatory_only_rejection(reports: Sequence[Dict[str, Any]]) -> bool:
    """
    True when DHIS2 2.41 /api/tracker rejected an entity ONLY because TrackedEntityType-level
    mandatory attributes were absent (plus the cascading enrollment/event "cannot be persisted"
    messages). The legacy /api/trackedEntityInstances endpoint historically accepted these rows,
    so such rows are eligible for a transparent legacy fallback.
    """
    saw_mandatory = False
    for rep in reports or []:
        err_code = str(rep.get("errorCode") or "").strip().upper()
        msg = str(rep.get("message") or rep.get("errorMessage") or "").strip()
        if not msg and not err_code:
            continue
        if err_code == "E1090" or _TET_MANDATORY_RE.search(msg):
            saw_mandatory = True
            continue
        if err_code == "E5000" or _CASCADE_PERSIST_RE.search(msg):
            continue
        return False
    return saw_mandatory


def _record_id_lacks_patient_identifier(record_id: str, org_unit_code: str) -> bool:
    """A blank Record ID, or one equal to a bare facility code without an MRN, would collide across patients."""
    rid = str(record_id or "").strip()
    if not rid:
        return True
    ou = str(org_unit_code or "").strip()
    if ou and rid.casefold() == ou.casefold():
        return True
    if not re.search(r"\d", rid) and rid.casefold() in _FACILITY_CODE_CF_SET:
        return True
    return False


def _healed_stage_payloads_for_legacy(fb_entry: Dict[str, Any]) -> List[Dict[str, object]]:
    """Return stage_payloads filtered to the surviving dataValues kept after Tracker self-healing."""
    orig_stages = list(fb_entry.get("stage_payloads") or [])
    enrs = (fb_entry.get("payload") or {}).get("enrollments") or []
    if not enrs:
        return orig_stages
    surviving_events = enrs[0].get("events") or []
    by_key: Dict[Tuple[str, str], List[List[Dict[str, str]]]] = {}
    for ev in surviving_events:
        st_id = str(ev.get("programStage") or "").strip()
        occ = str(ev.get("occurredAt") or "").strip()
        dvs = [dict(dv) for dv in (ev.get("dataValues") or []) if dv.get("dataElement")]
        if st_id and dvs:
            by_key.setdefault((st_id, occ), []).append(dvs)
    healed: List[Dict[str, object]] = []
    for sp in orig_stages:
        key = (str(sp.get("programStage") or "").strip(), str(sp.get("eventDate") or "").strip())
        queue = by_key.get(key)
        if not queue:
            continue
        dvs = queue.pop(0)
        sp_copy = dict(sp)
        sp_copy["dataValues"] = dvs
        healed.append(sp_copy)
    return healed


def _submit_tracker_batch_with_self_healing(
    *,
    client: Dhis2Client,
    batch_entries: List[Dict[str, Any]],
    atomic_mode: str,
    value_issues: List[ImportValueIssue],
    counts: Dict[str, Any],
    processed_keys: Set[str],
    failed_keys: Set[str],
    legacy_fallback: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """
    Submit a chunk of tracked entities to DHIS2 2.41 POST /api/tracker?async=false&importStrategy=CREATE_AND_UPDATE&atomicMode=OBJECT.
    On partial validation failures, isolate ONLY failed entities/events, log & strip offending
    attribute/dataElement UIDs (never stripping Record ID), and iteratively retry the healed subset.
    """
    active = list(batch_entries)
    max_heal_rounds = 6

    for _round in range(max_heal_rounds):
        if not active:
            break

        payloads = [entry["payload"] for entry in active]
        tei_by_uid = {entry["tei_uid"]: entry for entry in active}
        enr_to_entry = {entry["enrollment_uid"]: entry for entry in active}
        ev_to_entry: Dict[str, Dict[str, Any]] = {}
        for entry in active:
            for ev_uid in entry["event_meta_by_uid"]:
                ev_to_entry[ev_uid] = entry

        # Verify-before-retry guard for uncertain network drops during batch POST.
        # For pure-CREATE batches, TEI existence proves commit; for UPDATE batches, verify that
        # every newly submitted event UID is actually present on the server so dropped updates are never skipped!
        sample_entry = active[0]
        def _batch_applied() -> Optional[Dict[str, Any]]:
            expected_rids = list(dict.fromkeys(e["record_id"] for e in active))
            found = client.search_tracked_entities_batch(
                record_attribute_id=sample_entry["config"].record_id_attribute_id,
                record_ids=expected_rids,
                tracked_entity_type=sample_entry["config"].tracked_entity_type,
                program_uid=sample_entry["config"].program_uid,
            )
            if len(found) < len(expected_rids):
                return None
            # For updates, also verify that all newly generated event UIDs exist in DHIS2
            for entry in active:
                if not entry["is_update"]:
                    continue
                server_tei = found.get(entry["record_id"]) or {}
                server_ev_uids: Set[str] = set()
                for enr in server_tei.get("enrollments") or []:
                    for ev in enr.get("events") or []:
                        ev_id = str(ev.get("event") or "").strip()
                        if ev_id:
                            server_ev_uids.add(ev_id)
                submitted_ev_uids = list(entry["event_meta_by_uid"].keys())
                if not submitted_ev_uids:
                    # Attribute-only update cannot be proven solely from TEI existence -> retry safely
                    return None
                if any(ev_id not in server_ev_uids for ev_id in submitted_ev_uids):
                    return None
            return {"status": "OK", "verified_after_reconnect": True}

        response_payload: Dict[str, Any] = {}
        try:
            response_payload = client.post_tracker_bundle(
                payloads,
                import_strategy="CREATE_AND_UPDATE",
                atomic_mode=atomic_mode,
                verify=_batch_applied,
            )
        except Dhis2RequestError as exc:
            if exc.status_code in (404, 405):
                raise  # Propagate so caller can fall back to legacy API
            response_payload = exc.payload if isinstance(exc.payload, dict) else {}
            if not Dhis2Client.extract_tracker_error_reports(response_payload):
                # Unstructured 4xx error — mark active entries failed with full diagnostics
                for entry in active:
                    counts["row_errors"] += 1
                    failed_keys.add(_row_cursor_key(entry["row"], entry["record_id"]))
                    add_import_value_issue(
                        value_issues,
                        entry["row"],
                        entry["config"],
                        "Row",
                        "Record ID",
                        "Record ID",
                        entry["config"].record_id_attribute_id,
                        entry["record_id"],
                        f"DHIS2 Tracker batch rejected: {format_dhis2_error(exc)}",
                    )
                return

        error_reports = Dhis2Client.extract_tracker_error_reports(response_payload)
        resp_status = str(response_payload.get("status") or "").upper() if isinstance(response_payload, dict) else ""
        if resp_status == "ERROR" and not error_reports:
            for entry in active:
                counts["row_errors"] += 1
                failed_keys.add(_row_cursor_key(entry["row"], entry["record_id"]))
                add_import_value_issue(
                    value_issues,
                    entry["row"],
                    entry["config"],
                    "Row",
                    "Record ID",
                    "Record ID",
                    entry["config"].record_id_attribute_id,
                    entry["record_id"],
                    f"DHIS2 Tracker returned status=ERROR without detailed errorReports: {json.dumps(response_payload)[:300]}",
                )
            return
        if not error_reports:
            # Entire active batch committed cleanly
            for entry in active:
                if entry["is_update"]:
                    counts["updated_entities"] += 1
                else:
                    counts["created_entities"] += 1
                if not entry["had_enrollment"]:
                    counts["created_enrollments"] += 1
                counts["upserted_events"] += len(entry["payload"]["enrollments"][0]["events"])
                counts["processed"] += 1
                rk = _row_cursor_key(entry["row"], entry["record_id"])
                processed_keys.add(rk)
                failed_keys.discard(rk)
            return

        # Partition error reports by entry; never attach unmatched UIDs to healthy entries for stripping
        errors_by_tei: Dict[str, List[Dict[str, Any]]] = {}
        unmatched_reports: List[Dict[str, Any]] = []
        for rep in error_reports:
            uid = str(rep.get("uid") or "").strip()
            target_entry = tei_by_uid.get(uid) or enr_to_entry.get(uid) or ev_to_entry.get(uid)
            if target_entry is not None:
                errors_by_tei.setdefault(target_entry["tei_uid"], []).append(rep)
            else:
                unmatched_reports.append(rep)
        if unmatched_reports:
            for rep in unmatched_reports:
                msg = str(rep.get("message") or rep.get("errorMessage") or rep.get("errorCode") or "").strip()
                value_issues.append(
                    ImportValueIssue(
                        record_id="BATCH",
                        program=active[0]["config"].name if active else "",
                        stage_name="Tracker Batch",
                        field_name=str(rep.get("uid") or "unknown"),
                        target_uid=str(rep.get("uid") or ""),
                        source_value="",
                        reason=msg or "Unattributed DHIS2 Tracker validation error.",
                    )
                )
            counts["unsynced_values"] += len(unmatched_reports)

        # In atomicMode=OBJECT, entries with ZERO errors already succeeded in DHIS2!
        if atomic_mode == "OBJECT":
            for entry in active:
                if entry["tei_uid"] not in errors_by_tei:
                    if entry["is_update"]:
                        counts["updated_entities"] += 1
                    else:
                        counts["created_entities"] += 1
                    if not entry["had_enrollment"]:
                        counts["created_enrollments"] += 1
                    counts["upserted_events"] += len(entry["payload"]["enrollments"][0]["events"])
                    counts["processed"] += 1
                    rk = _row_cursor_key(entry["row"], entry["record_id"])
                    processed_keys.add(rk)
                    failed_keys.discard(rk)

        # Heal only the failed subset by stripping offending attribute/dataElement UIDs
        next_active: List[Dict[str, Any]] = []
        for entry in active:
            reps = errors_by_tei.get(entry["tei_uid"])
            if not reps:
                if atomic_mode != "OBJECT":
                    next_active.append(entry)
                continue

            bad_uids: Set[str] = set()
            reason_parts: List[str] = []
            for rep in reps:
                bad_uids.update(_extract_bad_uids_from_report(rep))
                msg = str(rep.get("message") or rep.get("errorMessage") or rep.get("errorCode") or "").strip()
                if msg and msg not in reason_parts:
                    reason_parts.append(msg)
            reason_detail = "; ".join(reason_parts) or "DHIS2 Tracker validation rejected field."
            bad_uids_cf = {u.casefold() for u in bad_uids}
            bad_uids_cf.discard(entry["config"].record_id_attribute_id.casefold())

            stripped_any = False
            # Strip bad TEI attributes
            attr_fields = {f.attribute_id: f for f in entry["config"].attributes.values()}
            new_attrs: List[Dict[str, str]] = []
            for attr in entry["payload"]["attributes"]:
                aid = str(attr.get("attribute") or "")
                if aid.casefold() in bad_uids_cf:
                    stripped_any = True
                    f = attr_fields.get(aid)
                    add_import_value_issue(
                        value_issues,
                        entry["row"],
                        entry["config"],
                        "Tracked Entity Attributes",
                        f.header if f else aid,
                        f.attribute_name if f else aid,
                        aid,
                        str(attr.get("value") or ""),
                        f"DHIS2 rejected this attribute value during batched Tracker import; stripped and retried. ({reason_detail})",
                    )
                else:
                    new_attrs.append(attr)
            entry["payload"]["attributes"] = new_attrs

            # Strip bad event dataValues
            new_events: List[Dict[str, Any]] = []
            for ev in entry["payload"]["enrollments"][0]["events"]:
                ev_meta = entry["event_meta_by_uid"].get(ev["event"], {})
                dv_fields = ev_meta.get("data_value_fields") or {}
                new_dvs: List[Dict[str, str]] = []
                for dv in ev.get("dataValues") or []:
                    de_id = str(dv.get("dataElement") or "")
                    if de_id.casefold() in bad_uids_cf:
                        stripped_any = True
                        fi = dv_fields.get(de_id) or {}
                        add_import_value_issue(
                            value_issues,
                            entry["row"],
                            entry["config"],
                            str(ev_meta.get("stage_name") or ""),
                            str(fi.get("column") or de_id),
                            str(fi.get("field_name") or de_id),
                            de_id,
                            str(dv.get("value") or ""),
                            f"DHIS2 rejected this data value during batched Tracker import; stripped and retried. ({reason_detail})",
                        )
                    else:
                        new_dvs.append(dv)
                if new_dvs:
                    ev["dataValues"] = new_dvs
                    new_events.append(ev)
                elif ev.get("dataValues"):
                    stripped_any = True
            entry["payload"]["enrollments"][0]["events"] = new_events

            if stripped_any:
                healed_status = resolve_enrollment_completion_status(
                    entry["config"],
                    new_events,
                    existing_tei=entry.get("existing_tei"),
                )
                entry["payload"]["enrollments"][0]["status"] = healed_status
                for ev in entry["payload"]["enrollments"][0]["events"]:
                    prev_st = str((entry["event_meta_by_uid"].get(ev.get("event"), {})).get("existing_status") or "").upper()
                    ev["status"] = "COMPLETED" if (healed_status == "COMPLETED" or prev_st == "COMPLETED") else "ACTIVE"
                next_active.append(entry)
            elif legacy_fallback is not None and _is_tet_mandatory_only_rejection(reps):
                # Defer to legacy per-record endpoint (same behaviour as pre-2.41 manual syncs)
                legacy_fallback.append(entry)
            else:
                counts["row_errors"] += 1
                failed_keys.add(_row_cursor_key(entry["row"], entry["record_id"]))
                add_import_value_issue(
                    value_issues,
                    entry["row"],
                    entry["config"],
                    "Row",
                    "Record ID",
                    "Record ID",
                    entry["config"].record_id_attribute_id,
                    entry["record_id"],
                    f"Row could not be imported via DHIS2 Tracker API: {reason_detail}",
                )

        active = next_active

    # Any entries still unhealed after max rounds are recorded as row errors
    for entry in active:
        counts["row_errors"] += 1
        failed_keys.add(_row_cursor_key(entry["row"], entry["record_id"]))
        add_import_value_issue(
            value_issues,
            entry["row"],
            entry["config"],
            "Row",
            "Record ID",
            "Record ID",
            entry["config"].record_id_attribute_id,
            entry["record_id"],
            "Row exceeded maximum self-healing retry rounds in DHIS2 Tracker API.",
        )


def _import_single_legacy(
    *,
    client: Dhis2Client,
    config: ProgramConfig,
    row: Dict[str, str],
    org_unit_id: str,
    record_id: str,
    attributes: List[Dict[str, str]],
    enrollment_date: str,
    stage_payloads: List[Dict[str, object]],
    existing: Optional[Dict[str, Any]],
    value_issues: List[ImportValueIssue],
    counts: Dict[str, Any],
) -> None:
    if existing:
        tei_id = str(existing.get("trackedEntityInstance") or existing.get("trackedEntity") or "").strip()
        client.update_tracked_entity(
            tei_id,
            config,
            org_unit_id,
            attributes,
            row=row,
            issues=value_issues,
        )
        tei = client.get_tracked_entity(tei_id)
        counts["updated_entities"] += 1
    else:
        tei_id = client.create_tracked_entity(
            config,
            org_unit_id,
            attributes,
            row=row,
            issues=value_issues,
        )
        tei = client.get_tracked_entity(tei_id)
        counts["created_entities"] += 1

    had_enrollment = any(
        reference_id(enrollment.get("program")) == config.program_uid
        for enrollment in (tei.get("enrollments") or [])
    )
    target_status = resolve_enrollment_completion_status(config, stage_payloads, tei)
    enrollment = client.ensure_enrollment(tei, config, org_unit_id, enrollment_date, status="ACTIVE")
    if not had_enrollment:
        counts["created_enrollments"] += 1

    failed_events = 0
    claimed_event_uids: Set[str] = set()
    for event_payload in stage_payloads:
        event_upserted = client.upsert_event(
            tei_id=tei_id,
            enrollment_id=reference_id(enrollment.get("enrollment")),
            org_unit_id=org_unit_id,
            event_payload=event_payload,
            existing_enrollment=enrollment,
            program_uid=config.program_uid,
            config=config,
            row=row,
            issues=value_issues,
            status=target_status,
            claimed_event_uids=claimed_event_uids,
        )
        if event_upserted:
            counts["upserted_events"] += 1
        else:
            failed_events += 1
    if failed_events > 0:
        raise RuntimeError(f"{failed_events} stage event(s) were rejected by DHIS2 during legacy import.")
    if target_status == "COMPLETED" and str(enrollment.get("status") or "").strip().upper() != "COMPLETED":
        client.ensure_enrollment(tei, config, org_unit_id, enrollment_date, status="COMPLETED")


def import_rows(
    base_url: str,
    username: str,
    password: str,
    input_path: Path,
    log_path: Optional[Path] = None,
    dry_run: bool = False,
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[..., None]] = None,
    *,
    pipeline_ctx: Optional["PipelineContext"] = None,
    use_tracker_api: Optional[bool] = None,
    batch_size: Optional[int] = None,
    atomic_mode: Optional[str] = None,
    tls_verify: Optional[Union[bool, str]] = None,
    checkpoint_file: Optional[Path] = None,
    checkpoint_key: Optional[str] = None,
    resume_processed_keys: Optional[Sequence[str]] = None,
    cancel_event=None,
) -> Dict[str, object]:
    raise_csv_field_limit()
    configs = build_program_configs(pipeline_ctx=pipeline_ctx)
    effective_tls = tls_verify if tls_verify is not None else (pipeline_ctx.tls_verify if pipeline_ctx else None)
    effective_tracker = use_tracker_api if use_tracker_api is not None else (pipeline_ctx.use_tracker_api if pipeline_ctx else True)
    effective_batch_size = max(1, int(batch_size or (pipeline_ctx.batch_size if pipeline_ctx else 50)))
    effective_atomic = (atomic_mode or (pipeline_ctx.atomic_mode if pipeline_ctx else "OBJECT")).upper()
    effective_cancel = cancel_event or (pipeline_ctx.cancel_event if pipeline_ctx else None)
    job_id = pipeline_ctx.job_id if pipeline_ctx else ""

    client = Dhis2Client(
        base_url=base_url,
        username=username,
        password=password,
        tls_verify=effective_tls,
    )
    client.validate_credentials()
    import_date = today_date()
    resolved_log_path = log_path or default_import_log_path(input_path)

    processed_keys: Set[str] = set(resume_processed_keys or ())
    failed_keys: Set[str] = set()

    try:
        from backend.core.jobs.resume import get_active_checkpoint
        job_ckpt = get_active_checkpoint() if not dry_run else None
    except Exception:
        job_ckpt = None

    counts: Dict[str, Any] = {
        "processed": 0,
        "created_entities": 0,
        "updated_entities": 0,
        "created_enrollments": 0,
        "upserted_events": 0,
        "unsynced_values": 0,
        "row_errors": 0,
        "skipped": 0,
        "resumed_skipped": 0,
        "batches_submitted": 0,
        "relationships_linked": 0,
        "relationships_existing": 0,
        "tracker_api_used": bool(effective_tracker and not dry_run),
        "dry_run": dry_run,
    }
    if job_ckpt:
        ckpt_done = job_ckpt.get_done_keys("interop_import_rows")
        if ckpt_done:
            processed_keys.update(ckpt_done)
            prev_c = job_ckpt.get_cursor("interop_import")
            for k in (
                "processed",
                "created_entities",
                "updated_entities",
                "created_enrollments",
                "upserted_events",
                "relationships_linked",
                "relationships_existing",
            ):
                if k in prev_c:
                    counts[k] = int(prev_c.get(k) or 0)
            if log_callback:
                log_callback(
                    f"Resuming DHIS2 import from checkpoint: {len(ckpt_done)} patient row(s) already imported."
                )
    value_issues: List[ImportValueIssue] = []

    readable_input = input_path
    decrypted_temp: Optional[Path] = None
    try:
        from backend.modules.interop.phi_protection import (
            decrypt_file_to_temp,
            is_encrypted_artifact,
            secure_delete_file,
        )
    except ImportError:
        decrypt_file_to_temp = None  # type: ignore
        is_encrypted_artifact = None  # type: ignore
        secure_delete_file = None  # type: ignore

    if is_encrypted_artifact and decrypt_file_to_temp and is_encrypted_artifact(input_path):
        decrypted_temp = decrypt_file_to_temp(input_path)
        readable_input = decrypted_temp

    try:
        with readable_input.open("r", newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise RuntimeError("The selected transformed CSV does not have a header row.")

            required_columns = [column for column in SPECIAL_COLUMNS if column not in reader.fieldnames]
            if required_columns:
                raise RuntimeError(
                    "The transformed CSV is missing required column(s): "
                    + ", ".join(required_columns)
                )

            all_rows = list(reader)
    finally:
        if decrypted_temp and decrypted_temp.is_file():
            try:
                if secure_delete_file:
                    secure_delete_file(decrypted_temp)
                else:
                    decrypted_temp.unlink(missing_ok=True)
            except Exception:
                pass

    try:
        total_rows = len(all_rows)
        if progress_callback:
            init_done = len(processed_keys)
            progress_callback(
                init_done,
                max(total_rows, 1),
                (
                    f"{'[DRY RUN] ' if dry_run else ''}Resuming DHIS2 import ({init_done}/{total_rows} already done)..."
                    if init_done > 0
                    else f"{'[DRY RUN] ' if dry_run else ''}Starting DHIS2 import for {total_rows} patient(s)..."
                ),
                init_done,
                counts.get("row_errors", 0),
            )

        def _check_cancel(last_idx: int) -> None:
            if effective_cancel is not None and effective_cancel.is_set():
                if job_ckpt and not dry_run:
                    job_ckpt.mark_done_many("interop_import_rows", processed_keys)
                    job_ckpt.save_state(
                        stage="interop_import",
                        namespace="interop_import",
                        cursor={
                            "processed": counts["processed"],
                            "created_entities": counts["created_entities"],
                            "updated_entities": counts["updated_entities"],
                            "created_enrollments": counts["created_enrollments"],
                            "upserted_events": counts["upserted_events"],
                            "relationships_linked": counts["relationships_linked"],
                            "relationships_existing": counts["relationships_existing"],
                        },
                        items_done=len(processed_keys),
                        total=total_rows,
                    )
                write_import_value_log(resolved_log_path, value_issues)
                counts["unsynced_values"] = len(value_issues)
                counts["log_file"] = str(resolved_log_path)
                _persist_cursor_checkpoint(
                    checkpoint_file=checkpoint_file,
                    checkpoint_key=checkpoint_key,
                    job_id=job_id,
                    status="cancelled",
                    input_path=input_path,
                    log_path=resolved_log_path,
                    last_row_index=last_idx,
                    total_rows=total_rows,
                    processed_keys=processed_keys,
                    failed_keys=failed_keys,
                    counts=counts,
                )
                try:
                    from backend.modules.interop.core.context import PipelineCancelledError
                except ImportError:
                    from core.context import PipelineCancelledError
                raise PipelineCancelledError("DHIS2 import cancelled by operator.")

        # Process in chunks for batched Tracker API loading + durable per-batch cursor checkpoints
        tracker_api_supported = bool(effective_tracker)
        for chunk_start in range(0, total_rows, effective_batch_size):
            _check_cancel(chunk_start)
            chunk = all_rows[chunk_start : chunk_start + effective_batch_size]

            # Stage 1: prepare valid rows in this chunk
            prepared_by_program: Dict[str, List[Dict[str, Any]]] = {}
            for offset, row in enumerate(chunk, start=1):
                row_idx = chunk_start + offset
                program_value = normalize_program_value(row.get("program", ""))
                config = configs.get(program_value)
                record_id = extract_row_value(row, "Record ID")
                if not config or not record_id:
                    counts["skipped"] += 1
                    continue
                if _record_id_lacks_patient_identifier(record_id, extract_row_value(row, "org_unit")):
                    counts["row_errors"] += 1
                    failed_keys.add(_row_cursor_key(row, record_id))
                    add_import_value_issue(
                        value_issues,
                        row,
                        config,
                        "Row",
                        "Record ID",
                        "Record ID",
                        config.record_id_attribute_id,
                        record_id,
                        "Patient has no MRN in the EMR, so a unique Record ID could not be built "
                        "(only the facility code). Assign an MRN in the EMR and re-run the sync.",
                    )
                    continue

                rk = _row_cursor_key(row, record_id)
                if rk in processed_keys:
                    counts["resumed_skipped"] += 1
                    continue

                try:
                    org_unit_id = client.resolve_org_unit(extract_row_value(row, "org_unit"))
                    attributes = build_attribute_payload(config, row, issues=value_issues)
                    enrollment_date = infer_enrollment_date(config, row)
                    stage_payloads = build_stage_payloads(
                        config,
                        row,
                        enrollment_date or import_date,
                        issues=value_issues,
                    )
                    prepared_by_program.setdefault(program_value, []).append(
                        {
                            "row_idx": row_idx,
                            "row": row,
                            "config": config,
                            "record_id": record_id,
                            "org_unit_id": org_unit_id,
                            "attributes": attributes,
                            "enrollment_date": enrollment_date or import_date,
                            "stage_payloads": stage_payloads,
                        }
                    )
                except Exception as exc:
                    counts["row_errors"] += 1
                    failed_keys.add(rk)
                    add_import_value_issue(
                        value_issues,
                        row,
                        config,
                        "Row",
                        "Record ID",
                        "Record ID",
                        config.record_id_attribute_id,
                        record_id,
                        f"Row could not be prepared for DHIS2 import: {format_dhis2_error(exc)}",
                    )

            # Stage 2: batch lookup + submit per program
            for prog_key, items in prepared_by_program.items():
                if not items:
                    continue
                cfg = items[0]["config"]
                existing_map = client.search_tracked_entities_batch(
                    record_attribute_id=cfg.record_id_attribute_id,
                    record_ids=[it["record_id"] for it in items],
                    tracked_entity_type=cfg.tracked_entity_type,
                    program_uid=cfg.program_uid,
                )

                if dry_run:
                    for it in items:
                        existing_tei = existing_map.get(it["record_id"])
                        if existing_tei:
                            counts["updated_entities"] += 1
                            had_enr = any(
                                reference_id(e.get("program")) == it["config"].program_uid
                                for e in (existing_tei.get("enrollments") or [])
                            )
                            if not had_enr:
                                counts["created_enrollments"] += 1
                        else:
                            counts["created_entities"] += 1
                            counts["created_enrollments"] += 1
                        counts["upserted_events"] += len(it["stage_payloads"])
                        counts["processed"] += 1
                    continue

                def _resolve_maternal_link_cfg() -> Optional[Tuple[str, str]]:
                    """Return (maternal_program_uid, maternal_record_id_attr_uid) even under a Neonatal PipelineContext."""
                    m_cfg = configs.get(MATERNAL_PROGRAM)
                    if m_cfg and m_cfg.program_uid and m_cfg.record_id_attribute_id:
                        return m_cfg.program_uid, m_cfg.record_id_attribute_id
                    try:
                        all_cfgs = build_program_configs(pipeline_ctx=None)
                        m2 = all_cfgs.get(MATERNAL_PROGRAM)
                        if m2 and m2.program_uid and m2.record_id_attribute_id:
                            return m2.program_uid, m2.record_id_attribute_id
                    except Exception:
                        pass
                    return None

                def _link_neonatal_mothers(batch_items: List[Dict[str, Any]]) -> None:
                    if dry_run:
                        return
                    neo_with_mom = [
                        it
                        for it in batch_items
                        if it["config"].program_label == NEONATAL_PROGRAM
                        and str(it["row"].get("Mother Record ID") or "").strip()
                    ]
                    if not neo_with_mom:
                        return
                    mat_info = _resolve_maternal_link_cfg()
                    if not mat_info:
                        return
                    mat_prog_uid, mat_rec_attr = mat_info
                    try:
                        neo_cfg = neo_with_mom[0]["config"]
                        neo_map = client.search_tracked_entities_batch(
                            record_attribute_id=neo_cfg.record_id_attribute_id,
                            record_ids=[it["record_id"] for it in neo_with_mom],
                            tracked_entity_type=neo_cfg.tracked_entity_type,
                            program_uid=neo_cfg.program_uid,
                        )
                        mom_map = client.search_tracked_entities_batch(
                            record_attribute_id=mat_rec_attr,
                            record_ids=[str(it["row"].get("Mother Record ID") or "").strip() for it in neo_with_mom],
                            program_uid=mat_prog_uid,
                        )
                        for it in neo_with_mom:
                            mother_rec = str(it["row"].get("Mother Record ID") or "").strip()
                            neo_found = neo_map.get(it["record_id"])
                            mom_found = mom_map.get(mother_rec)
                            neo_tei = (neo_found or {}).get("trackedEntity") or (neo_found or {}).get("trackedEntityInstance")
                            mom_tei = (mom_found or {}).get("trackedEntity") or (mom_found or {}).get("trackedEntityInstance")
                            if neo_tei and mom_tei:
                                rel_res = client.link_mother_neonate_relationship(
                                    mother_tei=str(mom_tei),
                                    neonate_tei=str(neo_tei),
                                )
                                if rel_res == "created":
                                    counts["relationships_linked"] += 1
                                elif rel_res == "existing":
                                    counts["relationships_existing"] += 1
                    except Exception as rel_exc:
                        if log_callback:
                            log_callback(f"Warning: mother-neonate relationship linking skipped for batch: {rel_exc}")

                if tracker_api_supported:
                    # Partition into sub-batches where each record_id appears at most once per bundle
                    # (prevents duplicate trackedEntity UID collisions for multi-visit patients).
                    sub_batches: List[List[Dict[str, Any]]] = []
                    for it in items:
                        placed = False
                        for sb in sub_batches:
                            if all(x["record_id"] != it["record_id"] for x in sb):
                                sb.append(it)
                                placed = True
                                break
                        if not placed:
                            sub_batches.append([it])

                    try:
                        for sb_idx, sub_items in enumerate(sub_batches):
                            sub_existing_map = existing_map
                            if sb_idx > 0:
                                sub_existing_map = client.search_tracked_entities_batch(
                                    record_attribute_id=cfg.record_id_attribute_id,
                                    record_ids=[it["record_id"] for it in sub_items],
                                    tracked_entity_type=cfg.tracked_entity_type,
                                    program_uid=cfg.program_uid,
                                )
                            bundle_entries = [
                                _build_tracker_tei_entry(
                                    config=it["config"],
                                    row=it["row"],
                                    org_unit_id=it["org_unit_id"],
                                    record_id=it["record_id"],
                                    attributes=it["attributes"],
                                    enrollment_date=it["enrollment_date"],
                                    stage_payloads=it["stage_payloads"],
                                    existing_tei=sub_existing_map.get(it["record_id"]),
                                )
                                for it in sub_items
                            ]
                            fallback_entries: List[Dict[str, Any]] = []
                            _submit_tracker_batch_with_self_healing(
                                client=client,
                                batch_entries=bundle_entries,
                                atomic_mode=effective_atomic,
                                value_issues=value_issues,
                                counts=counts,
                                processed_keys=processed_keys,
                                failed_keys=failed_keys,
                                legacy_fallback=fallback_entries,
                            )
                            counts["batches_submitted"] += 1
                            if fallback_entries:
                                if log_callback:
                                    log_callback(
                                        f"Notice: {len(fallback_entries)} record(s) were rejected by /api/tracker only because "
                                        "TrackedEntityType-level mandatory attributes are missing; retrying them via the "
                                        "legacy per-record Tracker endpoints."
                                    )
                                counts["legacy_fallback_rows"] = int(counts.get("legacy_fallback_rows", 0) or 0) + len(fallback_entries)
                                for fb in fallback_entries:
                                    _check_cancel(chunk_start)
                                    rk = _row_cursor_key(fb["row"], fb["record_id"])
                                    try:
                                        _import_single_legacy(
                                            client=client,
                                            config=fb["config"],
                                            row=fb["row"],
                                            org_unit_id=fb["org_unit_id"],
                                            record_id=fb["record_id"],
                                            attributes=list(fb["payload"].get("attributes") or fb["attributes"]),
                                            enrollment_date=fb["enrollment_date"],
                                            stage_payloads=_healed_stage_payloads_for_legacy(fb),
                                            existing=sub_existing_map.get(fb["record_id"]),
                                            value_issues=value_issues,
                                            counts=counts,
                                        )
                                        counts["processed"] += 1
                                        processed_keys.add(rk)
                                        failed_keys.discard(rk)
                                    except Exception as fb_exc:
                                        counts["row_errors"] += 1
                                        failed_keys.add(rk)
                                        add_import_value_issue(
                                            value_issues,
                                            fb["row"],
                                            fb["config"],
                                            "Row",
                                            "Record ID",
                                            "Record ID",
                                            fb["config"].record_id_attribute_id,
                                            fb["record_id"],
                                            "Row rejected by DHIS2 Tracker API (TrackedEntityType mandatory attributes missing) "
                                            f"and legacy fallback also failed: {format_dhis2_error(fb_exc)}",
                                        )
                        _link_neonatal_mothers(items)
                        continue
                    except Dhis2RequestError as exc:
                        if exc.status_code in (404, 405):
                            tracker_api_supported = False
                            counts["tracker_api_used"] = False
                            if log_callback:
                                log_callback(
                                    "Notice: DHIS2 server does not expose /api/tracker (HTTP "
                                    f"{exc.status_code}); falling back to legacy per-record Tracker endpoints."
                                )
                        else:
                            raise

                # Legacy per-record fallback path (also supports repeatable-stage matching)
                for it in items:
                    _check_cancel(it["row_idx"])
                    rk = _row_cursor_key(it["row"], it["record_id"])
                    try:
                        _import_single_legacy(
                            client=client,
                            config=it["config"],
                            row=it["row"],
                            org_unit_id=it["org_unit_id"],
                            record_id=it["record_id"],
                            attributes=it["attributes"],
                            enrollment_date=it["enrollment_date"],
                            stage_payloads=it["stage_payloads"],
                            existing=existing_map.get(it["record_id"]),
                            value_issues=value_issues,
                            counts=counts,
                        )
                        counts["processed"] += 1
                        processed_keys.add(rk)
                        failed_keys.discard(rk)
                    except Exception as exc:
                        counts["row_errors"] += 1
                        failed_keys.add(rk)
                        add_import_value_issue(
                            value_issues,
                            it["row"],
                            it["config"],
                            "Row",
                            "Record ID",
                            "Record ID",
                            it["config"].record_id_attribute_id,
                            it["record_id"],
                            f"Row could not be fully imported: {format_dhis2_error(exc)}",
                        )
                _link_neonatal_mothers(items)

            chunk_end = min(chunk_start + effective_batch_size, total_rows)
            if job_ckpt and not dry_run:
                job_ckpt.mark_done_many("interop_import_rows", processed_keys)
                job_ckpt.save_state(
                    stage="interop_import",
                    namespace="interop_import",
                    cursor={
                        "processed": counts["processed"],
                        "created_entities": counts["created_entities"],
                        "updated_entities": counts["updated_entities"],
                        "created_enrollments": counts["created_enrollments"],
                        "upserted_events": counts["upserted_events"],
                        "relationships_linked": counts["relationships_linked"],
                        "relationships_existing": counts["relationships_existing"],
                    },
                    items_done=len(processed_keys),
                    total=total_rows,
                )
            if not dry_run and (checkpoint_file or checkpoint_key):
                _persist_cursor_checkpoint(
                    checkpoint_file=checkpoint_file,
                    checkpoint_key=checkpoint_key,
                    job_id=job_id,
                    status="in_progress",
                    input_path=input_path,
                    log_path=resolved_log_path,
                    last_row_index=chunk_end,
                    total_rows=total_rows,
                    processed_keys=processed_keys,
                    failed_keys=failed_keys,
                    counts=counts,
                )

            if progress_callback:
                progress_callback(
                    chunk_end,
                    max(total_rows, 1),
                    f"{'[DRY RUN] ' if dry_run else ''}Processed {chunk_end}/{total_rows} patient(s)...",
                    counts["processed"],
                    counts["row_errors"],
                )
            if log_callback:
                log_callback(
                    f"{'[DRY RUN] ' if dry_run else ''}Committed batch through row {chunk_end}/{total_rows} "
                    f"(processed={counts['processed']}, errors={counts['row_errors']})"
                )

    finally:
        write_import_value_log(resolved_log_path, value_issues)
    counts["unsynced_values"] = len(value_issues)
    counts["log_file"] = str(resolved_log_path)
    counts["cursor_processed_keys"] = sorted(processed_keys)
    counts["cursor_failed_keys"] = sorted(failed_keys)

    if not dry_run and (checkpoint_file or checkpoint_key):
        _persist_cursor_checkpoint(
            checkpoint_file=checkpoint_file,
            checkpoint_key=checkpoint_key,
            job_id=job_id,
            status="completed" if counts["row_errors"] == 0 else "completed_with_errors",
            input_path=input_path,
            log_path=resolved_log_path,
            last_row_index=total_rows,
            total_rows=total_rows,
            processed_keys=processed_keys,
            failed_keys=failed_keys,
            counts=counts,
        )

    return counts
