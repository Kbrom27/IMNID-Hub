"""Concept and Form Management Service Layer.

Orchestrates asynchronous jobs and worker functions for:
- Bahmni Concept Conversion
- OpenMRS 3.x Import & Export
- DHIS2 Metadata Conversion & Bulk Folder Import
- Form Schema Generation (Basic & Enhanced with rules)
- Form Schema Merging
- Form Concept Export & Schema Import
- OpenMRS 2.1 Legacy Tools
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.core.config import settings
from backend.core.database import get_server_connection
from backend.core.connections import normalize_container_url
from backend.core.jobs.engine import JobContext
from backend.core.storage import resolve_output_dir

from backend.modules.concepts.bahmni_converter import run_bahmni_conversion
from backend.modules.concepts.openmrs_importer import (
    OpenMRSClient,
    run_concept_import,
    check_concept_classes,
)
from backend.modules.concepts.openmrs_set_exporter import (
    search_concept_sets,
    export_concept_set,
)
from backend.modules.concepts.dhis2_metadata_converter import (
    run_metadata_conversion,
    extract_programs_from_file,
)
from backend.modules.concepts.bulk_folder_importer import run_bulk_folder_import
from backend.modules.concepts.form_schema_generator import (
    generate_forms_for_program,
    generate_form_for_stage,
    read_concepts,
    read_xlsx_rows,
    safe_program_name,
)
from backend.modules.concepts.openmrs_concept_exporter import export_all_concepts
from backend.modules.concepts.enhanced_form_generator import (
    run_enhanced_form_generation,
)
from backend.modules.concepts.merge_form_schemas import run_merge_forms
from backend.modules.concepts.export_form_concepts import export_form_concepts
from backend.modules.concepts.import_form_schemas import import_form_schemas
from backend.modules.concepts.concept_drug_importer import (
    run_concept_drug_import,
    scan_drug_files,
    resolve_drug_input_files,
)
from backend.modules.concepts.legacy21_exporter import export_legacy21_concepts
from backend.modules.concepts.legacy21_converter import convert_dhis2_to_legacy21
from backend.modules.concepts.legacy21_dd_diff_converter import (
    convert_dd_differences_to_legacy21,
)

logger = logging.getLogger("imnid.concepts")


def get_openmrs_client(
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> OpenMRSClient:
    if not base_url or not username or not password:
        conn = get_server_connection("openmrs")
        if conn:
            base_url = base_url or conn.get("base_url")
            username = username or conn.get("username")
            password = password or conn.get("secret")

    base_url = base_url or settings.OPENMRS_URL
    username = username or settings.OPENMRS_USERNAME
    password = password or settings.OPENMRS_PASSWORD

    return OpenMRSClient(base_url=base_url, username=username, password=password)


def zip_directory(source_dir: Path, zip_file_path: Path):
    with zipfile.ZipFile(zip_file_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for root, _, files in os.walk(source_dir):
            for file in files:
                abs_path = Path(root) / file
                rel_path = abs_path.relative_to(source_dir)
                zipf.write(abs_path, rel_path)


# ==============================================================================
def _make_log_progress_fn(
    ctx: JobContext,
    start_pct: int,
    end_pct: int,
    step_scale: float = 8.0,
):
    """Wrap ctx.log so progress advances smoothly as log milestones arrive without altering tool logic."""
    state = {"count": 0, "pct": start_pct}

    def _log(msg: str) -> None:
        ctx.log(msg)
        state["count"] += 1
        ratio = state["count"] / (state["count"] + step_scale)
        pct = start_pct + int(round(ratio * max(end_pct - start_pct, 1)))
        if pct > state["pct"] or state["count"] <= 3:
            state["pct"] = max(state["pct"], min(pct, end_pct))
            first_line = str(msg).strip().splitlines()[0][:140] if msg else ""
            ctx.update_progress(
                progress=state["pct"],
                total=100,
                message=first_line or ctx.message,
                log_update=False,
            )

    return _log


# Worker: Bahmni Concept Conversion
# ==============================================================================
def run_bahmni_convert_worker(
    ctx: JobContext,
    concepts_csv: str,
    sets_csv: Optional[str] = None,
    output_dir: Optional[str] = None,
):
    ctx.log(f"Starting Bahmni (CSV) to OpenMRS 3 (JSON) Conversion...")
    ctx.update_progress(10, 100, "Reading Bahmni CSV files...", log_update=False)
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    target_out_dir = resolve_output_dir(output_dir, job_export_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)

    try:
        res = run_bahmni_conversion(
            concepts_csv=concepts_csv,
            sets_csv=sets_csv,
            out_dir=target_out_dir,
            log_fn=_make_log_progress_fn(ctx, 15, 85, step_scale=6.0),
        )
        ctx.update_progress(90, 100, "Packaging converted concept JSON files...", log_update=False)
        zip_path = settings.exports_dir / f"bahmni_concepts_{ctx.job_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            if res.get("concepts_file") and Path(res["concepts_file"]).is_file():
                p = Path(res["concepts_file"])
                zipf.write(p, arcname=p.name)
            if res.get("concept_sets_file") and Path(res["concept_sets_file"]).is_file():
                p = Path(res["concept_sets_file"])
                zipf.write(p, arcname=p.name)

        ctx.set_result_file(str(zip_path))
        ctx.artifacts["concepts_count"] = res["concepts_count"]
        ctx.artifacts["concept_sets_count"] = res["concept_sets_count"]
        ctx.artifacts["output_directory"] = str(target_out_dir)
        ctx.artifacts["concepts_file"] = res.get("concepts_file")
        ctx.artifacts["concept_sets_file"] = res.get("concept_sets_file")
        ctx.log(f"Conversion complete. JSON files written to {target_out_dir}")
        ctx.update_progress(
            progress=100,
            message=f"Converted {res['concepts_count']} concepts and {res['concept_sets_count']} sets.",
        )
    except Exception as e:
        ctx.add_error(f"Bahmni conversion failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Bahmni conversion failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Concept Importer
# ==============================================================================
def run_concept_import_worker(
    ctx: JobContext,
    concepts_file: str,
    sets_file: Optional[str] = None,
    dry_run: bool = True,
    output_dir: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
):
    ctx.log(f"Starting OpenMRS Concept Importer (dry_run={dry_run})...")
    client = get_openmrs_client(base_url, username, password)

    with open(concepts_file, encoding="utf-8") as f:
        concepts = json.load(f)
    concept_sets = []
    if sets_file and Path(sets_file).is_file():
        with open(sets_file, encoding="utf-8") as f:
            concept_sets = json.load(f)

    target_out_dir = resolve_output_dir(output_dir, settings.exports_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)
    report_path = target_out_dir / f"import_report_{ctx.job_id}.csv"

    def progress_callback(cur, tot, msg):
        pct = min(98, int((cur / max(1, tot)) * 98))
        ctx.update_progress(progress=pct, total=tot, message=msg, log_update=False)

    try:
        res = run_concept_import(
            client=client,
            concepts=concepts,
            concept_sets=concept_sets,
            dry_run=dry_run,
            log_fn=lambda msg: ctx.log(msg),
            progress_fn=progress_callback,
            is_canceled_fn=lambda: ctx.is_canceled(),
            out_report_path=report_path,
        )
        ctx.set_result_file(str(report_path))
        ctx.artifacts["created"] = res["created"]
        ctx.artifacts["reused"] = res["reused"]
        ctx.artifacts["failed"] = res["failed"]
        ctx.artifacts["output_report"] = str(report_path)
        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = f"Import canceled ({res['created']} created, {res['reused']} reused — checkpoint saved for resume)."
        elif not dry_run and int(res.get("failed") or 0) > 0:
            ctx.status = "failed"
            ctx.message = f"Import finished with {res['failed']} failed item(s) ({res['created']} created, {res['reused']} reused — click Resume to retry failed items)."
        else:
            ctx.update_progress(
                progress=100,
                message=f"Import completed: {res['created']} created, {res['reused']} reused, {res['failed']} failed.",
            )
    except Exception as e:
        ctx.add_error(f"Import failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Import failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Export Concept Set
# ==============================================================================
def run_export_set_worker(
    ctx: JobContext,
    root_uuid: str,
    output_dir: Optional[str] = None,
    dry_run: bool = False,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
):
    raw_target = (root_uuid or "").strip()
    ctx.log(f"Resolving concept set: '{raw_target}'...")
    client = get_openmrs_client(base_url, username, password)

    is_probable_uuid = len(raw_target) in (32, 36) and (" " not in raw_target)
    resolved_uuid = None
    root_display = raw_target

    if is_probable_uuid:
        try:
            r = client.session.get(
                client._url(f"/ws/rest/v1/concept/{raw_target}"),
                params={"v": "custom:(uuid,display,set,setMembers:(uuid,display))"},
                timeout=20,
            )
            if r.status_code == 200:
                cdata = r.json()
                resolved_uuid = cdata.get("uuid")
                root_display = cdata.get("display") or resolved_uuid
                ctx.log(f"Found concept set by UUID: '{root_display}' ({resolved_uuid})")
        except Exception:
            pass

    if not resolved_uuid:
        ctx.log(f"Searching OpenMRS for concept set by name: '{raw_target}'...")
        try:
            matches = search_concept_sets(client, raw_target)
        except Exception as e:
            matches = []
            ctx.log(f"Search warning: {str(e)}", level="WARNING")

        if matches:
            exact = next((m for m in matches if (m.get("display") or "").strip().lower() == raw_target.lower()), None)
            matched = exact or matches[0]
            resolved_uuid = matched.get("uuid")
            root_display = matched.get("display") or raw_target
            ctx.log(f"Found concept set: '{root_display}' (UUID: {resolved_uuid})")
        elif not is_probable_uuid:
            raise ValueError(
                f"No concept set found on OpenMRS matching name '{raw_target}'. Please check the name or search for concept sets."
            )
        else:
            resolved_uuid = raw_target

    if dry_run:
        ctx.log(f"[SIMULATION] Dry-run simulation for exporting concept set: '{root_display}' ({resolved_uuid})")
        try:
            r = client.session.get(
                client._url(f"/ws/rest/v1/concept/{resolved_uuid}"),
                params={"v": "full"},
                timeout=30,
            )
            r.raise_for_status()
            root_data = r.json()
            members = root_data.get("setMembers", [])
            concept_class = (root_data.get("conceptClass") or {}).get("display", "Set")
            ctx.log(f"[SIMULATION] Validated Concept Set: '{root_display}'")
            ctx.log(f"[SIMULATION] UUID: {resolved_uuid}")
            ctx.log(f"[SIMULATION] Concept Class: {concept_class}")
            ctx.log(f"[SIMULATION] Direct Members Count: {len(members)}")
            for idx, m in enumerate(members[:10], 1):
                ctx.log(f"  [{idx}] {m.get('display')} ({m.get('uuid')})")
            if len(members) > 10:
                ctx.log(f"  ... and {len(members) - 10} more members.")
            ctx.artifacts["dry_run"] = True
            ctx.artifacts["resolved_set_name"] = root_display
            ctx.artifacts["resolved_set_uuid"] = resolved_uuid
            ctx.artifacts["direct_members_count"] = len(members)
            ctx.update_progress(
                progress=100,
                message=f"[SIMULATION] Verified set '{root_display}' with {len(members)} member concepts. Simulation complete.",
            )
            return
        except Exception as e:
            raise ValueError(f"Simulation check failed for concept set '{root_display}' ({resolved_uuid}): {str(e)}")

    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    target_out_dir = resolve_output_dir(output_dir, job_export_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)

    try:
        ctx.update_progress(10, 100, f"Exporting concept set '{root_display}'...", log_update=False)
        last_pct = {"v": 10}

        def _set_progress(cur, tot, msg):
            pct = 10 + int(round((cur / max(1, tot)) * 80))
            last_pct["v"] = max(last_pct["v"], min(90, pct))
            ctx.update_progress(progress=last_pct["v"], total=tot, message=msg, log_update=False)

        res = export_concept_set(
            client=client,
            root_uuid=resolved_uuid,
            out_dir=target_out_dir,
            log_fn=lambda msg: ctx.log(msg),
            progress_fn=_set_progress,
            is_canceled_fn=lambda: ctx.is_canceled(),
        )
        ctx.update_progress(92, 100, "Packaging concept set ZIP archive...", log_update=False)

        # Name exported zip file directly after the concept set name
        import re
        clean_name = re.sub(r'[^\w\- ]', '_', root_display.strip()).strip()
        safe_name = re.sub(r'\s+', '_', clean_name)
        if not safe_name:
            safe_name = f"concept_set_{ctx.job_id}"
        zip_filename = f"{safe_name}.zip"
        zip_path = settings.exports_dir / zip_filename

        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            if res.get("concepts_file") and Path(res["concepts_file"]).is_file():
                p = Path(res["concepts_file"])
                zipf.write(p, arcname=p.name)
            if res.get("concept_sets_file") and Path(res["concept_sets_file"]).is_file():
                p = Path(res["concept_sets_file"])
                zipf.write(p, arcname=p.name)

        if target_out_dir != settings.exports_dir:
            dest_zip = target_out_dir / zip_filename
            try:
                shutil.copy2(zip_path, dest_zip)
            except Exception as copy_err:
                ctx.log(f"Notice: could not copy zip to {dest_zip}: {copy_err}", level="WARNING")

        ctx.set_result_file(str(zip_path))
        ctx.artifacts["zip_name"] = zip_filename
        ctx.artifacts["concepts_count"] = res["concepts_count"]
        ctx.artifacts["concept_sets_count"] = res["concept_sets_count"]
        ctx.artifacts["output_directory"] = str(target_out_dir)
        ctx.update_progress(
            progress=100,
            message=f"Exported {res['concepts_count']} concepts and {res['concept_sets_count']} sets into '{zip_filename}'.",
        )
    except Exception as e:
        ctx.add_error(f"Export set failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Export set failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: DHIS2 Metadata Conversion
# ==============================================================================
def run_dhis2_metadata_convert_worker(
    ctx: JobContext,
    excel_paths: Optional[List[str]] = None,
    json_path: Optional[str] = None,
    selected_program_ids: Optional[List[str]] = None,
    output_dir: Optional[str] = None,
    dry_run: bool = False,
):
    ctx.log("Starting DHIS2 Metadata Conversion...")
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    target_out_dir = resolve_output_dir(output_dir, job_export_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)

    if dry_run:
        ctx.log("[SIMULATION] Dry-run simulation for DHIS2 conversion...")
        programs_found = []
        if json_path and Path(json_path).is_file():
            try:
                progs = extract_programs_from_file(json_path)
                if selected_program_ids:
                    progs = [p for p in progs if p["id"] in selected_program_ids or p["name"] in selected_program_ids]
                programs_found.extend(progs)
            except Exception as e:
                ctx.log(f"[SIMULATION] Error inspecting JSON: {e}", level="WARNING")
        if excel_paths:
            for ep in excel_paths:
                if Path(ep).is_file():
                    try:
                        progs = extract_programs_from_file(ep)
                        if selected_program_ids:
                            progs = [p for p in progs if p["id"] in selected_program_ids or p["name"] in selected_program_ids]
                        programs_found.extend(progs)
                    except Exception as e:
                        ctx.log(f"[SIMULATION] Error inspecting dictionary {ep}: {e}", level="WARNING")

        ctx.log(f"[SIMULATION] Validated {len(programs_found)} program(s) for conversion:")
        for idx, p in enumerate(programs_found, 1):
            ctx.log(f"  [{idx}] Program: {p['name']} (ID: {p['id']}, Stages: {p.get('stages_count', 'N/A')}, Elements: {p.get('elements_count', 'N/A')})")

        ctx.artifacts["dry_run"] = True
        ctx.artifacts["programs_count"] = len(programs_found)
        ctx.artifacts["programs"] = [p["name"] for p in programs_found]
        ctx.update_progress(
            progress=100,
            message=f"[SIMULATION] Verified {len(programs_found)} programs. Ready for conversion.",
        )
        return

    try:
        ctx.update_progress(10, 100, "Converting DHIS2 metadata to concept folders...", log_update=False)
        res = run_metadata_conversion(
            excel_paths=excel_paths,
            json_path=json_path,
            selected_program_ids=selected_program_ids,
            out_dir=target_out_dir,
            log_fn=_make_log_progress_fn(ctx, 15, 88, step_scale=8.0),
        )
        ctx.update_progress(92, 100, "Packaging converted concept folders into ZIP...", log_update=False)

        import re
        zip_filename = f"dhis2_concept_folders_{ctx.job_id}.zip"
        if res.get("reports") and len(res["reports"]) == 1:
            pdir_str = res["reports"][0].get("program_dir", "")
            pname = Path(pdir_str).name if pdir_str else ""
            if pname:
                safe_name = re.sub(r'[^\w\- ]', '_', pname).strip()
                zip_filename = f"{safe_name}_concepts.zip"

        zip_path = settings.exports_dir / zip_filename
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for rep in res.get("reports", []):
                pdir_str = rep.get("program_dir")
                if pdir_str and Path(pdir_str).is_dir():
                    pdir = Path(pdir_str)
                    for root, _, files in os.walk(pdir):
                        for f in files:
                            abs_p = Path(root) / f
                            rel_p = abs_p.relative_to(target_out_dir)
                            zipf.write(abs_p, arcname=str(rel_p))

        if target_out_dir != settings.exports_dir:
            dest_zip = target_out_dir / zip_filename
            try:
                shutil.copy2(zip_path, dest_zip)
            except Exception:
                pass

        ctx.set_result_file(str(zip_path))
        ctx.artifacts["zip_name"] = zip_filename
        ctx.artifacts["programs_converted"] = res["programs_converted"]
        ctx.artifacts["output_directory"] = str(target_out_dir)
        ctx.update_progress(
            progress=100,
            message=f"Converted {res['programs_converted']} programs into '{zip_filename}'.",
        )
    except Exception as e:
        ctx.add_error(f"DHIS2 metadata conversion failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"DHIS2 metadata conversion failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Bulk Folder Import
# ==============================================================================
def run_bulk_folder_import_worker(
    ctx: JobContext,
    program_dir: str,
    dry_run: bool = True,
    output_dir: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
):
    ctx.log(f"Starting Bulk Folder Import from {program_dir} (dry_run={dry_run})...")
    client = get_openmrs_client(base_url, username, password)
    target_out_dir = resolve_output_dir(output_dir, settings.exports_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)
    report_path = target_out_dir / f"bulk_import_report_{ctx.job_id}.csv"

    def progress_callback(cur, tot, msg):
        pct = min(98, int((cur / max(1, tot)) * 98))
        ctx.update_progress(progress=pct, total=tot, message=msg, log_update=False)

    try:
        res = run_bulk_folder_import(
            client=client,
            program_dir=program_dir,
            dry_run=dry_run,
            log_fn=lambda msg: ctx.log(msg),
            progress_fn=progress_callback,
            is_canceled_fn=lambda: ctx.is_canceled(),
            out_report_path=report_path,
        )
        ctx.set_result_file(str(report_path))
        ctx.artifacts.update(res)
        ctx.artifacts["output_report"] = str(report_path)
        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = f"Bulk import canceled ({res.get('created', 0)} created, {res.get('reused', 0)} reused — checkpoint saved for resume)."
        elif not dry_run and int(res.get("failed") or 0) > 0:
            ctx.status = "failed"
            ctx.message = f"Bulk import finished with {res.get('failed', 0)} failed item(s) (click Resume to retry remaining items)."
        else:
            ctx.update_progress(
                progress=100,
                message=f"Bulk import finished: {res.get('created', 0)} created, {res.get('reused', 0)} reused, {res.get('failed', 0)} failed.",
            )
    except Exception as e:
        ctx.add_error(f"Bulk folder import failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Bulk folder import failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Form Schema Generator (Basic)
# ==============================================================================
def run_generate_schemas_worker(
    ctx: JobContext,
    program_name: str,
    metadata_path: str,
    concepts_path: str,
    output_dir: Optional[str] = None,
    encounter_type: str = "",
    data_dictionary_path: Optional[str] = None,
    dry_run: bool = False,
):
    if dry_run:
        ctx.log(f"[DRY RUN] Simulating O3 Form Schema Generation for program: '{program_name}'")
        try:
            metadata = json.loads(Path(metadata_path).read_text(encoding="utf-8"))
            concepts = read_concepts(Path(concepts_path))
            ctx.log(f"[DRY RUN] Loaded metadata JSON and {len(concepts)} concepts from CSV.")

            program = next(
                (p for p in metadata.get("programs", []) if p.get("name") == program_name),
                None,
            )
            if not program:
                raise ValueError(f"Program not found in metadata: '{program_name}'")

            program_id = program["id"]
            stages = [
                s
                for s in metadata.get("programStages", [])
                if s.get("program", {}).get("id") == program_id
            ]
            if not stages:
                raise ValueError(f"No stages found for program: '{program_name}'")

            ctx.log(f"[DRY RUN] Found {len(stages)} stage(s) for program '{program_name}'.")

            excel_rows_by_stage = None
            if data_dictionary_path and Path(data_dictionary_path).is_file():
                ctx.log(f"[DRY RUN] Reading data dictionary: {Path(data_dictionary_path).name}")
                excel_rows = read_xlsx_rows(Path(data_dictionary_path))
                excel_rows_by_stage = {}
                current_stage = ""
                for row in excel_rows:
                    current_stage = row.get("Stage Name", "").strip() or current_stage
                    if current_stage:
                        excel_rows_by_stage.setdefault(current_stage, []).append(row)

            results = []
            for idx, stage in enumerate(stages, start=1):
                s_name = stage["name"]
                ctx.set_step_progress(idx - 1, max(len(stages), 1), 20, 95, f"[DRY RUN] Simulating stage {idx}/{len(stages)}: {s_name}")
                ctx.log(f"[DRY RUN] Simulating stage: {s_name}")
                res = generate_form_for_stage(
                    stage_name=s_name,
                    metadata=metadata,
                    concepts=concepts,
                    encounter_type=encounter_type,
                    excel_rows_by_stage=excel_rows_by_stage,
                )
                unresolved = [
                    row for row in res["report"] if row.get("review_required") == "yes"
                ]
                q_count = res.get("questions_count", 0)
                u_count = len(unresolved)
                results.append({
                    "stage_name": s_name,
                    "questions_count": q_count,
                    "unresolved_count": u_count,
                    "form_uuid": res["form_uuid"],
                })
                ctx.set_step_progress(idx, max(len(stages), 1), 20, 95, f"[DRY RUN] Simulated {idx}/{len(stages)}: {s_name}")

            ctx.log(f"[DRY RUN] Simulation complete for {len(results)} form(s):")
            for r in results:
                ctx.log(
                    f"  {r['stage_name']}: {r['questions_count']} questions, "
                    f"{r['unresolved_count']} review-required"
                )

            ctx.artifacts["dry_run"] = True
            ctx.artifacts["forms_count"] = len(results)
            ctx.artifacts["stages_summary"] = results
            ctx.update_progress(
                progress=100,
                message=f"[DRY RUN] Verified {len(results)} form(s) for '{program_name}'. No files written.",
            )
        except Exception as e:
            ctx.add_error(f"[DRY RUN] Validation failed: {str(e)}")
            ctx.status = "failed"
            ctx.log(f"[DRY RUN] Validation failed: {str(e)}", level="ERROR")
        return

    ctx.log(f"Generating O3 Form Schemas for {program_name}...")
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    target_out_dir = resolve_output_dir(output_dir, job_export_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)

    try:
        ctx.update_progress(10, 100, f"Generating O3 form schemas for '{program_name}'...", log_update=False)
        results = generate_forms_for_program(
            program_name=program_name,
            metadata_path=Path(metadata_path),
            concepts_path=Path(concepts_path),
            output_dir=target_out_dir,
            encounter_type=encounter_type,
            data_dictionary_path=Path(data_dictionary_path)
            if data_dictionary_path
            else None,
            log_fn=_make_log_progress_fn(ctx, 15, 88, step_scale=8.0),
        )
        ctx.update_progress(92, 100, "Packaging generated form schemas into ZIP...", log_update=False)
        prog_safe = safe_program_name(program_name)
        stage_dir = target_out_dir / prog_safe

        zip_path = settings.exports_dir / f"{prog_safe}_schemas_{ctx.job_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            if stage_dir.is_dir():
                for root, _, files in os.walk(stage_dir):
                    for f in files:
                        abs_p = Path(root) / f
                        rel_p = abs_p.relative_to(target_out_dir)
                        zipf.write(abs_p, arcname=str(rel_p))

        ctx.set_result_file(str(zip_path))
        ctx.artifacts["forms_count"] = len(results)
        ctx.artifacts["output_directory"] = str(stage_dir)
        ctx.artifacts["download_url"] = f"/api/concepts/download/{zip_path.name}"
        ctx.artifacts["stages_summary"] = results

        ctx.log(f"Generated {len(results)} form(s) in: {stage_dir}")
        for r in results:
            ctx.log(
                f"  {r['stage_name']}: {r['questions_count']} questions, "
                f"{r['unresolved_count']} review-required"
            )

        ctx.update_progress(
            progress=100, message=f"Generated {len(results)} form schemas."
        )
    except Exception as e:
        ctx.add_error(f"Form schema generation failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Form schema generation failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Export All Concepts from 3.x
# ==============================================================================
def run_export_all_worker(
    ctx: JobContext,
    export_format: str = "csv",
    output_dir: Optional[str] = None,
    output_filename: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
):
    fmt = (export_format or "csv").strip().lower()
    ctx.log(f"Exporting all concepts in {fmt.upper()} format...")
    client = get_openmrs_client(base_url, username, password)
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    target_out_dir = resolve_output_dir(output_dir, job_export_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)

    ctx.update_progress(5, 100, "Connecting to OpenMRS 3.x concept API...", log_update=False)
    last_pct = {"v": 5}

    def progress_callback(cur, tot, msg):
        pct = 8 + int(round((cur / max(1, tot)) * 87))
        last_pct["v"] = max(last_pct["v"], min(95, pct))
        ctx.update_progress(progress=last_pct["v"], total=tot, message=msg, log_update=False)

    try:
        res = export_all_concepts(
            client=client,
            out_dir=target_out_dir,
            export_format=fmt,
            output_filename=output_filename,
            log_fn=lambda msg: ctx.log(msg),
            progress_fn=progress_callback,
            is_canceled_fn=lambda: ctx.is_canceled(),
        )
        if res.get("status") == "canceled" or ctx.is_canceled():
            ctx.artifacts["total_concepts"] = res.get("total_concepts", 0)
            return
        ctx.set_result_file(res["output_file"])
        ctx.artifacts["total_concepts"] = res["total_concepts"]
        ctx.artifacts["output_file"] = res["output_file"]
        ctx.artifacts["output_directory"] = str(target_out_dir)
        ctx.artifacts["export_format"] = res["export_format"]
        ctx.update_progress(
            progress=100,
            message=f"Exported {res['total_concepts']} concepts to {Path(res['output_file']).name} ({res['export_format'].upper()}).",
        )
    except Exception as e:
        ctx.add_error(f"Export all concepts failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Export all concepts failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Enhanced Form Schema Generator (With Rules)
# ==============================================================================
def run_generate_enhanced_schemas_worker(
    ctx: JobContext,
    program_name: str,
    metadata_path: str,
    concepts_path: str,
    output_dir: Optional[str] = None,
    encounter_type: str = "",
    data_dictionary_path: Optional[str] = None,
):
    ctx.log(f"Generating Enhanced Schemas with rules for {program_name}...")
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    target_out_dir = resolve_output_dir(output_dir, job_export_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)

    try:
        ctx.update_progress(10, 100, f"Generating enhanced schemas for '{program_name}'...", log_update=False)
        res = run_enhanced_form_generation(
            metadata_path=metadata_path,
            concepts_path=concepts_path,
            output_dir=target_out_dir,
            program_name=program_name,
            encounter_type=encounter_type,
            data_dictionary_path=data_dictionary_path,
            log_fn=_make_log_progress_fn(ctx, 15, 88, step_scale=8.0),
        )
        ctx.update_progress(92, 100, "Packaging enhanced form schemas into ZIP...", log_update=False)
        stage_dir = Path(res["output_dir"])
        zip_path = settings.exports_dir / f"enhanced_schemas_{ctx.job_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            if stage_dir.is_dir():
                for root, _, files in os.walk(stage_dir):
                    for f in files:
                        abs_p = Path(root) / f
                        rel_p = abs_p.relative_to(target_out_dir)
                        zipf.write(abs_p, arcname=str(rel_p))

        ctx.set_result_file(str(zip_path))
        ctx.artifacts.update(res["summary"])
        ctx.artifacts["output_directory"] = str(stage_dir)
        ctx.update_progress(
            progress=100,
            message=f"Generated {res['summary']['stages']} enhanced form schemas with {res['summary']['total_rules']} rules.",
        )
    except Exception as e:
        ctx.add_error(f"Enhanced form schema generation failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Enhanced form schema generation failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Merge Form Schemas
# ==============================================================================
def run_merge_schemas_worker(
    ctx: JobContext,
    base_dir: str,
    fix_dir: str,
    output_dir: Optional[str] = None,
):
    ctx.log(f"Merging form schemas: {base_dir} + {fix_dir}...")
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    target_out_dir = resolve_output_dir(output_dir, job_export_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)

    try:
        ctx.update_progress(10, 100, "Merging form schemas...", log_update=False)
        res = run_merge_forms(
            base_dir=base_dir,
            fix_dir=fix_dir,
            out_dir=target_out_dir,
            log_fn=_make_log_progress_fn(ctx, 15, 88, step_scale=8.0),
        )
        ctx.update_progress(92, 100, "Packaging merged form schemas into ZIP...", log_update=False)
        zip_path = settings.exports_dir / f"merged_schemas_{ctx.job_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for root, _, files in os.walk(target_out_dir):
                for f in files:
                    if f.endswith(".json"):
                        abs_p = Path(root) / f
                        rel_p = abs_p.relative_to(target_out_dir)
                        zipf.write(abs_p, arcname=str(rel_p))

        ctx.set_result_file(str(zip_path))
        ctx.artifacts.update(res)
        ctx.artifacts["output_directory"] = str(target_out_dir)
        ctx.update_progress(
            progress=100,
            message=f"Merged {res['matched_forms']} forms: added {res['added_questions']} questions and {res['added_answers']} answers.",
        )
    except Exception as e:
        ctx.add_error(f"Merge schemas failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Merge schemas failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Export Form Concepts
# ==============================================================================
def run_export_form_concepts_worker(
    ctx: JobContext,
    forms_dir: str,
    output_dir: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
):
    ctx.log(f"Extracting and exporting concepts referenced in forms: {forms_dir}...")
    client = get_openmrs_client(base_url, username, password)
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    target_out_dir = resolve_output_dir(output_dir, job_export_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)

    try:
        ctx.update_progress(5, 100, "Scanning form schemas and connecting to OpenMRS...", log_update=False)
        res = export_form_concepts(
            client=client,
            forms_dir=forms_dir,
            out_dir=target_out_dir,
            log_fn=lambda msg: ctx.log(msg),
            progress_fn=lambda cur, tot, msg: ctx.set_step_progress(cur, max(tot, 1), 10, 90, msg),
            is_canceled_fn=lambda: ctx.is_canceled(),
        )
        ctx.update_progress(92, 100, "Packaging exported form concepts into ZIP...", log_update=False)
        zip_path = settings.exports_dir / f"form_concepts_{ctx.job_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            for fr in res.get("results", []):
                for key in ("concepts_file", "convsets_file"):
                    fp_str = fr.get(key)
                    if fp_str:
                        fp = Path(fp_str)
                        if fp.is_file():
                            try:
                                arcname = fp.relative_to(target_out_dir)
                            except ValueError:
                                arcname = Path(fp.parent.name) / fp.name
                            zipf.write(fp, arcname=str(arcname))

        ctx.set_result_file(str(zip_path))
        ctx.artifacts["total_concepts"] = res.get("total_concepts", 0)
        ctx.artifacts["total_convsets"] = res.get("total_convsets", 0)
        ctx.artifacts["output_directory"] = str(target_out_dir)
        ctx.update_progress(
            progress=100,
            message=(
                f"Exported {res.get('total_concepts', 0)} concepts and "
                f"{res.get('total_convsets', 0)} ConvSets from {res.get('total_forms', 0)} forms."
            ),
        )
    except Exception as e:
        ctx.add_error(f"Export form concepts failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Export form concepts failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Import Form Schemas
# ==============================================================================
def run_import_form_schemas_worker(
    ctx: JobContext,
    forms_dir: str,
    dry_run: bool = False,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
):
    ctx.log(f"Importing form schemas into OpenMRS 3.x (dry_run={dry_run})...")
    client = get_openmrs_client(base_url, username, password)

    try:
        ctx.update_progress(5, 100, "Preparing form schemas for import...", log_update=False)
        res = import_form_schemas(
            client=client,
            forms_dir=forms_dir,
            dry_run=dry_run,
            log_fn=lambda msg: ctx.log(msg),
            progress_fn=lambda cur, tot, msg: ctx.set_step_progress(cur, max(tot, 1), 10, 95, msg),
            is_canceled_fn=lambda: ctx.is_canceled(),
        )
        ctx.artifacts.update(res)
        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = f"Form schema import canceled ({res['imported']} imported — checkpoint saved for resume)."
        elif not dry_run and int(res.get("failed") or 0) > 0:
            ctx.status = "failed"
            ctx.message = f"Imported {res['imported']} schemas, {res['failed']} failed (click Resume to retry failed schemas)."
        else:
            ctx.update_progress(
                progress=100,
                message=f"Imported {res['imported']} schemas, {res['failed']} failed.",
            )
    except Exception as e:
        ctx.add_error(f"Import form schemas failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Import form schemas failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: Import Concept Drug Formulations to OpenMRS 3.x
# ==============================================================================
def run_concept_drug_import_worker(
    ctx: JobContext,
    path: str,
    file_format: str = "auto",
    dry_run: bool = True,
    output_dir: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
):
    ctx.log(f"Starting OpenMRS Drug Formulation Importer (format={file_format}, dry_run={dry_run})...")
    client = get_openmrs_client(base_url, username, password)

    target_out_dir = resolve_output_dir(output_dir, settings.exports_dir)
    target_out_dir.mkdir(parents=True, exist_ok=True)
    report_path = target_out_dir / f"drug_import_report_{ctx.job_id}.csv"

    def progress_callback(cur, tot, msg):
        pct = min(98, int((cur / max(1, tot)) * 98))
        ctx.update_progress(progress=pct, total=tot, message=msg, log_update=False)

    try:
        res = run_concept_drug_import(
            client=client,
            path=path,
            file_format=file_format,
            dry_run=dry_run,
            log_fn=lambda msg: ctx.log(msg),
            progress_fn=progress_callback,
            is_canceled_fn=lambda: ctx.is_canceled(),
            out_report_path=report_path,
        )
        ctx.set_result_file(str(report_path))
        ctx.artifacts["created"] = res["created"]
        ctx.artifacts["dry_run_ok"] = res["dry_run_ok"]
        ctx.artifacts["skipped"] = res["skipped"]
        ctx.artifacts["failed"] = res["failed"]
        ctx.artifacts["output_report"] = str(report_path)
        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = f"Drug import canceled ({res['created']} created — checkpoint saved for resume)."
        elif not dry_run and int(res.get("failed") or 0) > 0:
            ctx.status = "failed"
            ctx.message = f"Drug import finished with {res['failed']} failed item(s) (click Resume to retry failed items)."
        else:
            ctx.update_progress(
                progress=100,
                message=(
                    f"Completed: {res['created']} created, {res['dry_run_ok']} dry-run ok, "
                    f"{res['skipped']} skipped, {res['failed']} failed."
                ),
            )
    except Exception as e:
        ctx.add_error(f"Drug import failed: {str(e)}")
        ctx.status = "failed"
        ctx.log(f"Drug import failed: {str(e)}", level="ERROR")


# ==============================================================================
# Worker: OpenMRS 2.1 Legacy Exporter
# ==============================================================================
def run_legacy21_export_worker(
    ctx: JobContext,
    output_dir: Optional[str] = None,
    filename: Optional[str] = "concepts.csv",
    server_type: Optional[str] = "bahmni",
    deployment_type: Optional[str] = "centos",
    export_mode: Optional[str] = "auto",
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    page_limit: Optional[int] = 250,
    delay_ms: Optional[int] = 500,
    adaptive_throttle: Optional[bool] = True,
    db_container: Optional[str] = None,
    db_name: Optional[str] = None,
    db_user: Optional[str] = None,
    db_password: Optional[str] = None,
    ssh_host: Optional[str] = None,
    ssh_port: Optional[int] = None,
    ssh_user: Optional[str] = None,
    ssh_password: Optional[str] = None,
):
    from backend.modules.concepts.bahmni_ssh_deployer import (
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_target,
    )
    from backend.modules.concepts.legacy21_db_exporter import export_legacy21_concepts_via_db

    saved_ssh_exp = get_server_connection("bahmni_ssh")
    deploy_mode = normalize_deployment_type(
        deployment_type,
        ssh_url=(saved_ssh_exp.get("base_url") if saved_ssh_exp else ""),
    )
    platform_label = (
        "Windows (Docker)"
        if deploy_mode == "windows_docker"
        else ("Ubuntu (Docker)" if deploy_mode == "docker" else "CentOS (Bare-Metal)")
    )

    raw_export_mode = (export_mode or "auto").strip().lower()
    if raw_export_mode not in ("auto", "db", "rest"):
        raw_export_mode = "auto"

    if not base_url or not username or not password:
        target_sys = server_type or "bahmni"
        conn = (
            get_server_connection(target_sys)
            or get_server_connection("bahmni")
            or get_server_connection("openmrs")
        )
        if conn:
            base_url = base_url or conn.get("base_url")
            username = username or conn.get("username")
            password = password or conn.get("secret")

    base_url = normalize_container_url(base_url or "https://172.16.75.128/openmrs")
    username = username or settings.BAHMNI_USERNAME or "superman"
    password = password or settings.BAHMNI_PASSWORD or "Admin123"

    # Resolve SSH / Local Windows Docker transport for Fast Read-Only MySQL Export
    saved_ssh_url = (saved_ssh_exp.get("base_url") if saved_ssh_exp else "") or ""
    parsed_host, parsed_port, _ = parse_ssh_target(
        ssh_host or saved_ssh_url,
        fallback_url=base_url if (ssh_password or (saved_ssh_exp and saved_ssh_exp.get("secret"))) else None,
    )
    resolved_ssh_host = (parsed_host or "").strip()
    resolved_ssh_port = int(ssh_port or parsed_port or 22)
    resolved_ssh_user = (
        (ssh_user or "").strip()
        or ((saved_ssh_exp.get("username") if saved_ssh_exp else "") or "").strip()
    )
    resolved_ssh_password = ssh_password or (saved_ssh_exp.get("secret") if saved_ssh_exp else "") or ""
    is_local_win_db = is_local_windows_docker(
        resolved_ssh_host,
        deploy_mode,
        ssh_url=ssh_host or saved_ssh_url,
    )
    has_db_transport = bool(
        resolved_ssh_host and (is_local_win_db or (resolved_ssh_user and resolved_ssh_password))
    )

    ctx.log(
        f"Exporting legacy concepts from OpenMRS 2.1 ({platform_label}, mode={raw_export_mode}): {base_url}..."
    )
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    dest_dir = job_export_dir
    user_out_path = None
    if output_dir and not str(output_dir).strip().startswith("[Local"):
        try:
            p = Path(output_dir)
            p.mkdir(parents=True, exist_ok=True)
            user_out_path = p
        except Exception:
            pass

    fn = filename or "concepts.csv"
    try:
        ctx.update_progress(5, 100, "Preparing OpenMRS 2.1 concept export...", log_update=False)
        exp_state = {"concept_batches": 0, "form_batches": 0, "pct": 5}

        def _legacy_export_log(msg: str) -> None:
            ctx.log(msg)
            text = str(msg or "")
            if "Fetching concepts batch:" in text:
                exp_state["concept_batches"] += 1
                b = exp_state["concept_batches"]
                pct = 10 + int(round((b / (b + 12.0)) * 68))
                exp_state["pct"] = max(exp_state["pct"], min(78, pct))
                ctx.update_progress(exp_state["pct"], 100, text, log_update=False)
            elif "Total concepts fetched:" in text:
                exp_state["pct"] = max(exp_state["pct"], 80)
                ctx.update_progress(exp_state["pct"], 100, text, log_update=False)
            elif "Fetching forms batch:" in text:
                exp_state["form_batches"] += 1
                b = exp_state["form_batches"]
                pct = 82 + int(round((b / (b + 4.0)) * 11))
                exp_state["pct"] = max(exp_state["pct"], min(93, pct))
                ctx.update_progress(exp_state["pct"], 100, text, log_update=False)
            elif "Total forms fetched:" in text:
                exp_state["pct"] = max(exp_state["pct"], 95)
                ctx.update_progress(exp_state["pct"], 100, text, log_update=False)

        def _db_progress(cur: int, tot: int, msg: str) -> None:
            pct = max(exp_state["pct"], min(96, int(cur)))
            exp_state["pct"] = pct
            ctx.update_progress(pct, 100, msg, log_update=False)

        res = None
        is_bahmni_target = (server_type or "bahmni").strip().lower() == "bahmni"

        if raw_export_mode == "db":
            if not has_db_transport:
                raise RuntimeError(
                    "Fast Read-Only DB Export requires 'Bahmni Server (SSH)' saved in Settings & Connections "
                    "(or Local Windows Docker on localhost). Configure SSH in Settings, or switch Export Mode "
                    "to 'Clinician-Safe REST API'."
                )
            res = export_legacy21_concepts_via_db(
                ssh_host=resolved_ssh_host,
                ssh_username=resolved_ssh_user,
                ssh_password=resolved_ssh_password,
                ssh_port=resolved_ssh_port,
                deployment_type=deploy_mode,
                out_dir=dest_dir,
                filename=fn,
                db_container=(db_container or "").strip() or None,
                db_name=(db_name or "").strip() or None,
                db_user=(db_user or "").strip() or None,
                db_password=db_password or None,
                log_fn=_legacy_export_log,
                progress_fn=_db_progress,
                is_canceled_fn=lambda: ctx.is_canceled(),
            )
        elif raw_export_mode == "auto" and is_bahmni_target and has_db_transport:
            try:
                res = export_legacy21_concepts_via_db(
                    ssh_host=resolved_ssh_host,
                    ssh_username=resolved_ssh_user,
                    ssh_password=resolved_ssh_password,
                    ssh_port=resolved_ssh_port,
                    deployment_type=deploy_mode,
                    out_dir=dest_dir,
                    filename=fn,
                    db_container=(db_container or "").strip() or None,
                    db_name=(db_name or "").strip() or None,
                    db_user=(db_user or "").strip() or None,
                    db_password=db_password or None,
                    log_fn=_legacy_export_log,
                    progress_fn=_db_progress,
                    is_canceled_fn=lambda: ctx.is_canceled(),
                )
            except Exception as db_err:
                if ctx.is_canceled():
                    return
                ctx.log(
                    f"[WARN] Fast Read-Only DB export unavailable ({db_err}); "
                    "falling back automatically to Clinician-Safe Throttled REST Mode..."
                )
                res = None
        elif raw_export_mode == "auto" and is_bahmni_target and not has_db_transport:
            ctx.log(
                "[INFO] Bahmni SSH is not configured — running Clinician-Safe Throttled REST Mode. "
                "Tip: Save 'Bahmni Server (SSH)' in Settings & Connections for 2–4s Zero-Impact Read-Only DB exports on 60,000+ concept servers."
            )

        if res is None:
            if ctx.is_canceled():
                return
            res = export_legacy21_concepts(
                base_url=base_url,
                username=username,
                password=password,
                out_dir=dest_dir,
                filename=fn,
                log_fn=_legacy_export_log,
                is_canceled_fn=lambda: ctx.is_canceled(),
                deployment_type=deploy_mode,
                page_limit=int(page_limit or 250),
                delay_ms=int(delay_ms if delay_ms is not None else 500),
                adaptive_throttle=True if adaptive_throttle is None else bool(adaptive_throttle),
            )
        if res.get("status") == "canceled" or ctx.is_canceled():
            return
        ctx.update_progress(97, 100, "Finalizing exported CSV...", log_update=False)
        if user_out_path:
            import shutil
            shutil.copy2(res["output_file"], user_out_path / res["filename"])
            ctx.log(f"Saved copy to target directory: {user_out_path / res['filename']}")

        ctx.set_result_file(res["output_file"])
        ctx.artifacts["total_concepts"] = res["total_concepts"]
        ctx.artifacts["total_forms"] = res.get("total_forms", 0)
        ctx.artifacts["export_method"] = res.get("export_method", "rest_safe")
        method_label = (
            "Read-Only MySQL (Zero EMR Load)"
            if res.get("export_method") == "db_readonly"
            else "Clinician-Safe REST"
        )
        ctx.update_progress(
            progress=100,
            message=f"Exported {res['total_concepts']:,} concepts from OpenMRS 2.1 via {method_label}.",
        )
    except Exception as e:
        err_msg = f"Legacy 2.1 export failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"


# ==============================================================================
# Worker: OpenMRS 2.1 DHIS2 Concept Converter
# ==============================================================================
def run_legacy21_convert_worker(
    ctx: JobContext,
    input_file: str,
    parent_folder: str = "MID",
    output_dir: Optional[str] = None,
):
    ctx.log(f"Converting DHIS2 mapping file to OpenMRS 2.1 CSVs...")
    job_export_dir = settings.exports_dir / ctx.job_id
    job_export_dir.mkdir(parents=True, exist_ok=True)

    dest_dir = job_export_dir
    user_out_path = None
    if output_dir and not str(output_dir).strip().startswith("[Local"):
        try:
            p = Path(output_dir)
            p.mkdir(parents=True, exist_ok=True)
            user_out_path = p
        except Exception:
            pass

    try:
        ctx.update_progress(10, 100, "Converting DHIS2 mapping to OpenMRS 2.1 CSVs...", log_update=False)
        res = convert_dhis2_to_legacy21(
            input_file=input_file,
            output_root=dest_dir,
            parent_folder_name=parent_folder or "MID",
            log_fn=_make_log_progress_fn(ctx, 15, 88, step_scale=8.0),
            is_canceled_fn=lambda: ctx.is_canceled(),
        )
        ctx.update_progress(92, 100, "Packaging OpenMRS 2.1 CSV folders into ZIP...", log_update=False)

        parent_name = res.get("parent_folder", parent_folder or "MID")

        if user_out_path:
            import shutil
            target_parent = user_out_path / parent_name
            if target_parent.exists():
                shutil.rmtree(target_parent)
            shutil.copytree(dest_dir / parent_name, target_parent)
            ctx.log(f"Saved copy to target directory: {target_parent}")

        zip_path = settings.exports_dir / f"{parent_name}_legacy21_concepts_{ctx.job_id}.zip"
        zip_directory(dest_dir / parent_name, zip_path)
        ctx.set_result_file(str(zip_path))
        ctx.artifacts.update(res)
        ctx.update_progress(
            progress=100,
            message=f"Converted {res['stages_count']} stages and {res['sections_count']} sections into {res['concepts_count']} concepts.",
        )
    except Exception as e:
        err_msg = f"Legacy 2.1 conversion failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"


def _resolve_user_output_dir(output_dir: Optional[str], ctx: JobContext) -> Optional[Path]:
    from backend.modules.concepts.bahmni_config_merger import resolve_user_output_dir

    path, err = resolve_user_output_dir(output_dir, settings.exports_dir)
    if err:
        ctx.log(f"WARNING: {err}")
    return path


def _append_summary_line(summary_path: Path, line: str) -> None:
    try:
        if summary_path.is_file():
            with open(summary_path, "a", encoding="utf-8") as fh:
                fh.write("\n" + line.strip() + "\n")
    except Exception:
        pass


def _resolve_docker_rest_url(
    base_url: str,
    username: str,
    password: str,
    log_fn=None,
) -> str:
    """Normalize a Bahmni/OpenMRS URL for Ubuntu Docker and probe HTTP<->HTTPS fallback."""
    cleaned = (base_url or "").strip().rstrip("/")
    for ui_suffix in ("/bahmni/home", "/bahmni/clinical", "/bahmni", "/home"):
        if cleaned.lower().endswith(ui_suffix):
            cleaned = cleaned[: -len(ui_suffix)].rstrip("/")
            break
    if cleaned and not cleaned.lower().endswith("/openmrs") and "/ws/rest/v1" not in cleaned.lower():
        cleaned = f"{cleaned}/openmrs"
    if cleaned.startswith(("https://", "http://")):
        import requests as _req

        sess_path = cleaned if cleaned.endswith("/ws/rest/v1") else f"{cleaned}/ws/rest/v1"
        try:
            _req.get(f"{sess_path}/session", auth=(username, password), verify=False, timeout=8)
        except _req.exceptions.RequestException:
            alt_url = (
                "http://" + cleaned[len("https://") :]
                if cleaned.startswith("https://")
                else "https://" + cleaned[len("http://") :]
            )
            alt_sess = alt_url if alt_url.endswith("/ws/rest/v1") else f"{alt_url}/ws/rest/v1"
            try:
                alt_r = _req.get(f"{alt_sess}/session", auth=(username, password), verify=False, timeout=8)
                if alt_r.status_code == 200:
                    if log_fn:
                        log_fn(f"Docker fallback: switched REST API URL to alternate scheme ({alt_url})")
                    return alt_url
            except Exception:
                pass
    return cleaned


# ==============================================================================
# Worker: OpenMRS 2.1 / Bahmni Bulk Concept Importer (CM-13)
# ==============================================================================
def run_legacy21_bulk_import_worker(
    ctx: JobContext,
    export_file: str,
    folder: str,
    mode: str = "api",
    apply: bool = False,
    server_type: Optional[str] = "bahmni",
    deployment_type: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    output_dir: Optional[str] = None,
    strict_set_check: bool = False,
    check_only: bool = False,
    delay_ms: int = 200,
    batch_size: int = 100,
    max_latency_ms: Optional[int] = None,
    add_to_obs_templates: bool = True,
    existing_form_policy: str = "keep",
    extra_existing_form_matches: Optional[List[Dict[str, Any]]] = None,
    deploy_configs_ssh: bool = True,
    ssh_host: Optional[str] = None,
    ssh_port: Optional[int] = None,
    ssh_user: Optional[str] = None,
    ssh_password: Optional[str] = None,
    ssh_remote_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
):
    from backend.modules.concepts import bahmni_concept_importer as bci
    from backend.modules.concepts.bahmni_ssh_deployer import normalize_deployment_type

    saved_ssh_preview = get_server_connection("bahmni_ssh")
    deploy_mode = normalize_deployment_type(
        deployment_type,
        ssh_url=(ssh_host or (saved_ssh_preview.get("base_url") if saved_ssh_preview else "")),
        remote_dir=ssh_remote_dir,
    )
    is_docker_mode = deploy_mode in ("docker", "windows_docker")
    platform_label = (
        "Windows Docker"
        if deploy_mode == "windows_docker"
        else ("Ubuntu Docker" if deploy_mode == "docker" else "CentOS Bare-Metal")
    )

    action_label = "Apply Execution" if apply else "Dry-Run Plan"
    ctx.log(f"Starting Legacy 2.1 Bulk Concept Importer ({mode.upper()} mode, {action_label}, {platform_label})...")

    # Resolve output directory
    job_dest_dir = settings.exports_dir / f"legacy21_import_{ctx.job_id}"
    job_dest_dir.mkdir(parents=True, exist_ok=True)

    user_out_path = _resolve_user_output_dir(output_dir, ctx)

    # Resolve export_file
    export_candidate = Path(export_file)
    if not export_candidate.exists():
        for cand in [
            settings.uploads_dir / export_file,
            settings.exports_dir / export_file,
            Path(export_file).resolve(),
        ]:
            if cand.exists() and cand.is_file():
                export_candidate = cand
                break

    if not export_candidate.exists() or not export_candidate.is_file():
        recent_exports = sorted(
            settings.exports_dir.glob("**/concepts*.csv"),
            key=os.path.getmtime,
            reverse=True,
        )
        if recent_exports:
            export_candidate = recent_exports[0]
            ctx.log(f"Auto-selected recent server export: {export_candidate.name}")
        else:
            raise ValueError(f"Server export CSV file not found: {export_file}")

    # Resolve folder (supports directory or zipped directory)
    raw_folder = str(folder or "").strip()
    if raw_folder.startswith("[Local Folder]"):
        clean_name = raw_folder[len("[Local Folder]"):].strip()
    else:
        clean_name = raw_folder

    folder_candidate = Path(clean_name)
    if not folder_candidate.exists():
        for cand in [
            settings.uploads_dir / clean_name,
            settings.exports_dir / clean_name,
            Path(clean_name).resolve(),
        ]:
            if cand.exists():
                folder_candidate = cand
                break

    if not folder_candidate.exists():
        raise ValueError(f"Import folder or archive not found: {folder}")

    if folder_candidate.is_file() and folder_candidate.suffix.lower() == ".zip":
        extract_dir = job_dest_dir / "unpacked_folder"
        extract_dir.mkdir(parents=True, exist_ok=True)
        ctx.log(f"Unpacking concept folder zip archive: {folder_candidate.name}...")
        with zipfile.ZipFile(folder_candidate, "r") as zf:
            zf.extractall(extract_dir)
        folder_candidate = extract_dir

    ctx.log(f"Target folder for import: {folder_candidate}")
    ctx.log(f"Server snapshot export: {export_candidate}")

    # Resolve server credentials if in API mode or if base_url is supplied
    explicit_base_url = (base_url or "").strip()
    saved_rest_url_cm13 = ""
    if mode == "api" or base_url:
        target_sys = server_type or "bahmni"
        conn = (
            get_server_connection(target_sys)
            or get_server_connection("bahmni")
            or get_server_connection("openmrs")
        )
        if conn:
            saved_rest_url_cm13 = (conn.get("base_url") or "").strip()
            base_url = base_url or conn.get("base_url")
            username = username or conn.get("username")
            password = password or conn.get("secret")

        base_url = normalize_container_url(base_url or "https://172.16.75.128/openmrs")
        username = username or settings.BAHMNI_USERNAME or "superman"
        password = password or settings.BAHMNI_PASSWORD or "Admin123"
        if is_docker_mode:
            base_url = _resolve_docker_rest_url(base_url, username, password, log_fn=ctx.log)

    # Persist CM-13 JSONL state file inside the job checkpoint directory so resuming
    # skips every concept already created on the server without altering CM-13 logic.
    ctx.checkpoint.dir_path.mkdir(parents=True, exist_ok=True)
    cm13_state_path = ctx.checkpoint.dir_path / "cm13_import_state.jsonl"
    prior_state_count = 0
    if cm13_state_path.is_file() and cm13_state_path.stat().st_size > 0:
        try:
            prior_state_count = sum(1 for ln in cm13_state_path.read_text(encoding="utf-8").splitlines() if ln.strip())
        except Exception:
            prior_state_count = 0
        ctx.log(
            f"Resuming CM-13 bulk import using saved state checkpoint ({prior_state_count} concept(s) already created) — "
            "keeping the original server snapshot so the deterministic plan matches and all completed concepts are skipped."
        )

    # Build command arguments for importer
    argv = [
        "--export", str(export_candidate),
        "--folder", str(folder_candidate),
        "--mode", mode,
        "--out-dir", str(job_dest_dir),
        "--state-file", str(cm13_state_path),
        "--delay-ms", str(delay_ms),
        "--batch-size", str(batch_size),
    ]
    if max_latency_ms is not None and int(max_latency_ms) > 0:
        argv.extend(["--max-latency-ms", str(int(max_latency_ms))])

    if apply:
        argv.append("--apply")
    if strict_set_check:
        argv.append("--strict-set-check")
    if check_only:
        argv.append("--check-only")
    if not add_to_obs_templates:
        argv.append("--no-obs-templates")
    from backend.modules.concepts.bahmni_existing_forms import (
        merge_readonly_forms_into_custom_control_js,
        merge_readonly_forms_into_fc,
        normalize_archived_dashboard_sections,
        normalize_existing_form_policy,
    )
    eff_existing_form_policy = normalize_existing_form_policy(existing_form_policy)
    if eff_existing_form_policy != "keep":
        argv.extend(["--existing-form-policy", eff_existing_form_policy])
        if extra_existing_form_matches:
            extras_file = job_dest_dir / "extra_existing_forms_selected.json"
            extras_file.write_text(
                json.dumps(extra_existing_form_matches, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            argv.extend(["--extra-existing-forms-file", str(extras_file)])

    if base_url:
        argv.extend(["--url", base_url])
    if username:
        argv.extend(["--user", username])
    if password:
        argv.extend(["--password", password])
    argv.append("--insecure")

    # Attach live hooks with real progress tracking across phases and concept creation
    bci_state = {"pct": 10, "done": prior_state_count}
    _created_re = re.compile(r"created\s+(\d+)\s*/\s*(\d+)", re.IGNORECASE)

    def _bci_say_hook(msg: str) -> None:
        ctx.log(msg)
        text = str(msg or "").strip()
        if not text:
            return
        m = _created_re.search(text)
        if m:
            done_c, total_c = max(bci_state["done"], int(m.group(1))), int(m.group(2))
            bci_state["done"] = done_c
            pct = 35 + int(round((done_c / max(total_c, 1)) * 43))
            bci_state["pct"] = max(bci_state["pct"], min(78, pct))
            ctx.checkpoint.save_state(
                stage="cm13_bulk_import",
                items_done=done_c,
                total=total_c,
            )
            ctx.update_progress(
                progress=bci_state["pct"],
                total=total_c,
                success_count=done_c,
                message=f"Creating concepts on server ({done_c}/{total_c})...",
                log_update=False,
            )
            return
        if text.startswith("Reading export "):
            bci_state["pct"] = max(bci_state["pct"], 12)
            ctx.update_progress(bci_state["pct"], 100, "Reading server concept export snapshot...", log_update=False)
        elif text.startswith("Scanning "):
            bci_state["pct"] = max(bci_state["pct"], 18)
            ctx.update_progress(bci_state["pct"], 100, "Scanning concept CSV folder...", log_update=False)
        elif text.startswith("Pre-flight check"):
            bci_state["pct"] = max(bci_state["pct"], 24)
            ctx.update_progress(bci_state["pct"], 100, "Running Bahmni pre-flight server check...", log_update=False)
        elif text.startswith("Planning "):
            bci_state["pct"] = max(bci_state["pct"], 30)
            ctx.update_progress(bci_state["pct"], 100, "Building concept dependency and conflict plan...", log_update=False)
        elif text.startswith("Creating ") and "concept(s) through the API" in text:
            bci_state["pct"] = max(bci_state["pct"], 35)
            ctx.update_progress(bci_state["pct"], 100, text, log_update=False)
        elif text.startswith("Updating '"):
            bci_state["pct"] = max(bci_state["pct"], 80)
            ctx.update_progress(bci_state["pct"], 100, text, log_update=False)
        elif text.startswith("Wrote "):
            bci_state["pct"] = max(bci_state["pct"], 82)
            ctx.update_progress(bci_state["pct"], 100, text, log_update=False)

    bci.SAY_HOOK = _bci_say_hook
    bci.CANCEL_HOOK = lambda: ctx.is_canceled()

    try:
        ctx.update_progress(progress=10, message="Starting Legacy 2.1 Bulk Concept Importer...")
        exit_code = bci.main(argv)

        config_dir = job_dest_dir / "config"
        gen_ro_json = config_dir / "existing_forms_readonly.json"
        gen_dash_json = config_dir / "existing_forms_dashboard_sections.json"

        # If Option A ('readonly_ui') produced locked form entries, always merge the idempotent
        # read-only UI guard into config/merged/formConditions.js (even when SSH deploy is off)
        # so the output ZIP always contains the ready-to-deploy file.
        def _apply_readonly_guard_to_fc(target_fc_path: Path) -> Optional[str]:
            if not gen_ro_json.is_file():
                return None
            try:
                ro_entries = json.loads(gen_ro_json.read_text(encoding="utf-8-sig"))
                if not isinstance(ro_entries, list) or not ro_entries:
                    return None
                base_txt = (
                    target_fc_path.read_text(encoding="utf-8-sig")
                    if target_fc_path.is_file()
                    else "Bahmni.ConceptSet.FormConditions.rules = {};\n"
                )
                updated_fc, merged_list = merge_readonly_forms_into_fc(base_txt, ro_entries)
                target_fc_path.parent.mkdir(parents=True, exist_ok=True)
                target_fc_path.write_text(updated_fc, encoding="utf-8")
                ctx.log(
                    f"Injected read-only UI guard for {len(merged_list)} replaced form(s) into {target_fc_path.name} "
                    "(Option A — forms stay published & viewable in Patient Chart)."
                )
                return str(target_fc_path)
            except Exception as ro_exc:  # noqa: BLE001
                ctx.log(f"WARNING: Could not inject read-only UI guard into formConditions.js: {ro_exc}")
                return None

        if eff_existing_form_policy == "readonly_ui" and gen_ro_json.is_file() and not (apply and mode == "api" and deploy_configs_ssh):
            cand_local_fc = config_dir / "merged" / "formConditions.js"
            if not cand_local_fc.is_file() and (config_dir / "formConditions.js").is_file():
                cand_local_fc.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(config_dir / "formConditions.js", cand_local_fc)
            _apply_readonly_guard_to_fc(cand_local_fc)
            try:
                ro_entries_off = json.loads(gen_ro_json.read_text(encoding="utf-8-sig"))
                if isinstance(ro_entries_off, list) and ro_entries_off:
                    cc_snip, _ = merge_readonly_forms_into_custom_control_js("", ro_entries_off)
                    (config_dir / "readonly_customControl_snippet.js").write_text(cc_snip, encoding="utf-8")
            except Exception:
                pass

        # Optional live SSH clinical config merge & deploy (runs on Live Apply + API mode when enabled)
        if apply and mode == "api" and deploy_configs_ssh and exit_code != 2 and not ctx.is_canceled():
            gen_ui = config_dir / "conceptSetUI.json"
            gen_fc = config_dir / "formConditions.js"
            if gen_ui.is_file() or gen_fc.is_file() or gen_ro_json.is_file() or gen_dash_json.is_file():
                from backend.modules.concepts.bahmni_config_merger import write_merged_configs
                from backend.modules.concepts.bahmni_ssh_deployer import (
                    DEFAULT_CLINICAL_DIR,
                    DEFAULT_DOCKER_DIR,
                    deploy_clinical_files_via_ssh,
                    deploy_configs_via_ssh,
                    deploy_custom_display_control_via_ssh,
                    fetch_clinical_files_via_ssh,
                    fetch_configs_via_ssh,
                    fetch_custom_display_control_via_ssh,
                    is_local_windows_docker,
                    parse_ssh_host,
                    parse_ssh_target,
                    pop_fetched_skip_logics,
                    sanitize_remote_dir_for_mode,
                )

                saved_ssh = get_server_connection("bahmni_ssh")
                eff_default_dir = DEFAULT_DOCKER_DIR if is_docker_mode else DEFAULT_CLINICAL_DIR
                saved_ssh_host, saved_ssh_port, saved_ssh_rdir = parse_ssh_target(
                    saved_ssh.get("base_url") if saved_ssh else "",
                    fallback_url=base_url,
                    default_dir=eff_default_dir,
                )
                saved_ssh_rdir = sanitize_remote_dir_for_mode(saved_ssh_rdir, deploy_mode, default_dir=eff_default_dir)
                if (ssh_host or "").strip():
                    eff_ssh_host, parsed_port, parsed_rdir = parse_ssh_target(
                        ssh_host, default_dir=saved_ssh_rdir or eff_default_dir
                    )
                    eff_ssh_port = int(ssh_port or parsed_port or saved_ssh_port or 22)
                    eff_ssh_remote_dir = sanitize_remote_dir_for_mode(
                        (ssh_remote_dir or "").strip() or parsed_rdir or saved_ssh_rdir or eff_default_dir,
                        deploy_mode,
                        default_dir=eff_default_dir,
                    )
                else:
                    # If the user explicitly overrode base_url to a DIFFERENT host than saved Settings,
                    # align SSH host to that override so configs never deploy to the wrong server.
                    override_host = parse_ssh_host(explicit_base_url) if explicit_base_url else ""
                    saved_rest_host = parse_ssh_host(saved_rest_url_cm13) if saved_rest_url_cm13 else ""
                    if override_host and override_host.lower() != saved_rest_host.lower():
                        eff_ssh_host = override_host
                    else:
                        eff_ssh_host = saved_ssh_host
                    eff_ssh_port = int(ssh_port or saved_ssh_port or 22)
                    eff_ssh_remote_dir = sanitize_remote_dir_for_mode(
                        (ssh_remote_dir or "").strip() or saved_ssh_rdir or eff_default_dir,
                        deploy_mode,
                        default_dir=eff_default_dir,
                    )

                default_ssh_user = "Administrator" if deploy_mode == "windows_docker" else "root"
                eff_ssh_user = (ssh_user or "").strip() or (saved_ssh.get("username") if saved_ssh else "") or default_ssh_user
                eff_ssh_password = ssh_password or (saved_ssh.get("secret") if saved_ssh else "") or ""
                local_win_ssh = is_local_windows_docker(
                    eff_ssh_host,
                    deploy_mode,
                    ssh_url=ssh_host or (saved_ssh.get("base_url") if saved_ssh else ""),
                    remote_dir=eff_ssh_remote_dir,
                )

                if not eff_ssh_host or (not eff_ssh_password and not local_win_ssh):
                    warn_msg = (
                        "WARNING: Bahmni Server (SSH) credentials are not configured in Settings & Connections — "
                        "merged clinical configs were saved locally in config/merged/ but NOT deployed to the server. "
                        "Configure 'Bahmni Server (SSH)' in Settings & Connections or deploy using CM-16."
                    )
                    ctx.log(warn_msg)
                    _append_summary_line(job_dest_dir / "summary.txt", warn_msg)
                else:
                    try:
                        ctx.update_progress(
                            progress=85,
                            message=f"Fetching & merging clinical configs via SSH on {eff_ssh_host} ({platform_label})...",
                        )
                        ctx.log(
                            f"Connecting via SSH [{platform_label}] to {eff_ssh_user}@{eff_ssh_host}:{eff_ssh_port} "
                            f"({eff_ssh_remote_dir}{f', container={docker_container}' if docker_container else ''}) "
                            "to merge and deploy Bahmni clinical configs..."
                        )
                        pop_fetched_skip_logics()
                        ex_app_text, ex_fc_text, ssh_warns = fetch_configs_via_ssh(
                            host=eff_ssh_host,
                            username=eff_ssh_user,
                            password=eff_ssh_password,
                            port=eff_ssh_port,
                            remote_clinical_dir=eff_ssh_remote_dir,
                            deployment_type=deploy_mode,
                            docker_container=docker_container,
                        )
                        ex_skip_text = pop_fetched_skip_logics()
                        for w_msg in ssh_warns:
                            ctx.log(f"WARNING (SSH fetch): {w_msg}")

                        new_ui_text = gen_ui.read_text(encoding="utf-8-sig") if gen_ui.is_file() else None
                        new_fc_text = gen_fc.read_text(encoding="utf-8-sig") if gen_fc.is_file() else None

                        if not new_fc_text:
                            ex_skip_text = None
                        if ex_skip_text is not None:
                            ctx.log(
                                "Detected Ethiopia MoH logicsAndConditions/skipLogics.json on server — "
                                "translating and merging IMNID skip rules natively."
                            )

                        merged_skip_p: Optional[str] = None
                        if ex_app_text is not None or ex_fc_text is not None:
                            eff_existing_fc = ex_fc_text
                            # Works across ALL platforms (CentOS, Ubuntu Docker, Windows Docker):
                            # if SSH confirmed the clinical dir has app.json but no formConditions.js yet,
                            # initialize a clean empty rules stub so skip patterns are deployed safely.
                            if ex_app_text is not None and eff_existing_fc is None and (new_fc_text or gen_ro_json.is_file()):
                                eff_existing_fc = "Bahmni.ConceptSet.FormConditions.rules = {};\n"
                                ctx.log(
                                    f"No existing formConditions.js on {platform_label} server — "
                                    "creating an IMNID-managed formConditions.js with all skip rules."
                                )
                            merge_kwargs: Dict[str, Any] = {}
                            if ex_skip_text is not None:
                                merge_kwargs["existing_skip_logics_text"] = ex_skip_text
                            m_res = write_merged_configs(
                                out_dir=str(config_dir),
                                new_ui_text=new_ui_text,
                                new_fc_text=new_fc_text,
                                existing_app_text=ex_app_text,
                                existing_fc_text=eff_existing_fc,
                                base_url=None,
                                insecure=True,
                                deployment_type=deploy_mode,
                                **merge_kwargs,
                            )
                            m_res.source_description = (
                                f"Fetched via SSH [{platform_label}] from {eff_ssh_user}@{eff_ssh_host}:{eff_ssh_remote_dir}"
                            )
                            for w_msg in m_res.warnings:
                                ctx.log(f"WARNING (config merge): {w_msg}")
                            ctx.log(m_res.summary_line())
                            merged_app_p = m_res.merged_app_path
                            merged_fc_p = m_res.merged_fc_path
                            merged_skip_p = getattr(m_res, "merged_skip_logics_path", None)
                        else:
                            # SAFETY: Never deploy raw unmerged standalone config/formConditions.js over
                            # a live hospital server when SSH fetch failed (could overwrite hospital rules).
                            # Only deploy files that were already safely merged via live HTTP(S) fetch.
                            cand_app = config_dir / "merged" / "app.json"
                            cand_fc = config_dir / "merged" / "formConditions.js"
                            cand_skip = config_dir / "merged" / "skipLogics.json"
                            merged_app_p = str(cand_app) if cand_app.is_file() else None
                            merged_fc_p = str(cand_fc) if cand_fc.is_file() else None
                            merged_skip_p = str(cand_skip) if cand_skip.is_file() else None
                            if not merged_app_p and not merged_fc_p and not merged_skip_p and not gen_dash_json.is_file():
                                ctx.log(
                                    "WARNING: Skipping SSH deploy because existing hospital configs could not be "
                                    "read (refusing to overwrite live server with unmerged files)."
                                )

                        # Option A ('readonly_ui'): append/update idempotent read-only UI guard in merged formConditions.js
                        # and safe formsTableDirective edit guard in customDisplayControl/js/customControl.js.
                        merged_cc_p: Optional[str] = None
                        if eff_existing_form_policy == "readonly_ui" and gen_ro_json.is_file():
                            ro_target_fc = (
                                Path(merged_fc_p)
                                if merged_fc_p
                                else (config_dir / "merged" / "formConditions.js")
                            )
                            if not ro_target_fc.is_file() and ex_fc_text is not None:
                                ro_target_fc.parent.mkdir(parents=True, exist_ok=True)
                                ro_target_fc.write_text(ex_fc_text, encoding="utf-8")
                            if ro_target_fc.is_file() or ex_app_text is not None:
                                updated_ro_fc = _apply_readonly_guard_to_fc(ro_target_fc)
                                if updated_ro_fc:
                                    merged_fc_p = updated_ro_fc
                            else:
                                ctx.log(
                                    "WARNING: Skipping read-only UI guard deploy because existing formConditions.js "
                                    "could not be fetched from the server (saved locally in config/existing_forms_readonly.json)."
                                )
                            try:
                                ro_entries_cc = json.loads(gen_ro_json.read_text(encoding="utf-8-sig"))
                                if isinstance(ro_entries_cc, list) and ro_entries_cc:
                                    cdc_fetched, cdc_warns = fetch_custom_display_control_via_ssh(
                                        host=eff_ssh_host,
                                        username=eff_ssh_user,
                                        password=eff_ssh_password,
                                        relpaths=("js/customControl.js",),
                                        port=eff_ssh_port,
                                        remote_clinical_dir=eff_ssh_remote_dir,
                                        deployment_type=deploy_mode,
                                        docker_container=docker_container,
                                    )
                                    for cw in cdc_warns:
                                        ctx.log(f"WARNING (customControl fetch): {cw}")
                                    ex_cc_text = cdc_fetched.get("js/customControl.js")
                                    safe_to_write_cc = ex_cc_text is not None
                                    if not safe_to_write_cc and base_url:
                                        # SAFETY: Never overwrite an existing hospital customControl.js if SSH fetch
                                        # returned None due to permissions/sudo; only allow creating a new file when
                                        # HTTP explicitly confirms 404 (absent).
                                        try:
                                            import ssl
                                            import urllib.error
                                            import urllib.parse
                                            import urllib.request

                                            p_u = urllib.parse.urlparse(base_url)
                                            probe_url = (
                                                f"{p_u.scheme or 'https'}://{p_u.netloc}/bahmni_config/"
                                                "openmrs/apps/customDisplayControl/js/customControl.js"
                                            )
                                            req = urllib.request.Request(probe_url, method="GET")
                                            ssl_ctx = ssl._create_unverified_context()
                                            with urllib.request.urlopen(req, timeout=6, context=ssl_ctx) as resp:
                                                body_txt = resp.read().decode("utf-8-sig", errors="replace")
                                                if body_txt.strip():
                                                    ctx.log(
                                                        "WARNING: Skipping customControl.js deploy because an existing "
                                                        "customControl.js is live on the server but could not be read over SSH "
                                                        "(refusing to overwrite hospital custom display controls). "
                                                        "formConditions.js read-only guard remains active; snippet saved locally."
                                                    )
                                                else:
                                                    safe_to_write_cc = True
                                        except urllib.error.HTTPError as he:
                                            if he.code == 404:
                                                safe_to_write_cc = True
                                            else:
                                                ctx.log(
                                                    f"WARNING: Skipping customControl.js deploy (SSH read empty and HTTP probe returned {he.code}); "
                                                    "snippet saved locally in config/readonly_customControl_snippet.js."
                                                )
                                        except Exception as pe:  # noqa: BLE001
                                            ctx.log(
                                                f"WARNING: Skipping customControl.js deploy (SSH read empty and HTTP probe failed: {pe}); "
                                                "snippet saved locally in config/readonly_customControl_snippet.js."
                                            )
                                    elif not safe_to_write_cc:
                                        ctx.log(
                                            "WARNING: Skipping customControl.js deploy because existing file could not be "
                                            "read over SSH and no server URL is available to verify absence; snippet saved locally."
                                        )
                                    if safe_to_write_cc:
                                        if ex_cc_text is not None:
                                            bak_cc = config_dir / "backup" / "customControl.js"
                                            bak_cc.parent.mkdir(parents=True, exist_ok=True)
                                            bak_cc.write_text(ex_cc_text, encoding="utf-8")
                                        m_cc_txt, m_cc_list = merge_readonly_forms_into_custom_control_js(
                                            ex_cc_text,
                                            ro_entries_cc,
                                        )
                                        m_cc_file = config_dir / "merged" / "customControl.js"
                                        m_cc_file.parent.mkdir(parents=True, exist_ok=True)
                                        m_cc_file.write_text(m_cc_txt, encoding="utf-8")
                                        merged_cc_p = str(m_cc_file)
                                        ctx.log(
                                            f"Prepared formsTableDirective edit-lock guard for {len(m_cc_list)} replaced form(s) "
                                            f"in customControl.js ({'merged existing' if ex_cc_text is not None else 'new file'})."
                                        )
                                    else:
                                        cc_snip, _ = merge_readonly_forms_into_custom_control_js("", ro_entries_cc)
                                        (config_dir / "readonly_customControl_snippet.js").write_text(cc_snip, encoding="utf-8")
                            except Exception as cc_exc:  # noqa: BLE001
                                ctx.log(f"WARNING: Could not prepare customControl.js edit-lock guard: {cc_exc}")

                        # Option B ('archive_dashboard'): fetch & merge read-only archived sections into dashboard.json
                        merged_dash_p: Optional[str] = None
                        if eff_existing_form_policy == "archive_dashboard" and gen_dash_json.is_file():
                            try:
                                from backend.modules.concepts.bahmni_tabular_importer import merge_dashboard_json

                                dash_sections = json.loads(gen_dash_json.read_text(encoding="utf-8-sig"))
                                if isinstance(dash_sections, dict) and dash_sections:
                                    fetched_dash, dash_warns = fetch_clinical_files_via_ssh(
                                        host=eff_ssh_host,
                                        username=eff_ssh_user,
                                        password=eff_ssh_password,
                                        filenames=("dashboard.json",),
                                        port=eff_ssh_port,
                                        remote_clinical_dir=eff_ssh_remote_dir,
                                        deployment_type=deploy_mode,
                                        docker_container=docker_container,
                                    )
                                    for dw in dash_warns:
                                        ctx.log(f"WARNING (dashboard fetch): {dw}")
                                    ex_dash_text = fetched_dash.get("dashboard.json")
                                    if ex_dash_text is not None:
                                        dash_sections = normalize_archived_dashboard_sections(
                                            dash_sections,
                                            existing_dashboard_text=ex_dash_text,
                                        )
                                        bak_dash = config_dir / "backup" / "dashboard.json"
                                        bak_dash.parent.mkdir(parents=True, exist_ok=True)
                                        bak_dash.write_text(ex_dash_text, encoding="utf-8")
                                        m_dash_txt, _, d_stats = merge_dashboard_json(
                                            ex_dash_text,
                                            dash_sections,
                                            tab_placement="general",
                                        )
                                        m_dash_file = config_dir / "merged" / "dashboard.json"
                                        m_dash_file.parent.mkdir(parents=True, exist_ok=True)
                                        m_dash_file.write_text(m_dash_txt, encoding="utf-8")
                                        merged_dash_p = str(m_dash_file)
                                        ctx.log(
                                            f"Merged {len(dash_sections)} archived read-only history section(s) into dashboard.json "
                                            f"(added={d_stats.get('added', 0)}, updated={d_stats.get('updated', 0)}, unchanged={d_stats.get('unchanged', 0)})."
                                        )
                                    else:
                                        ctx.log(
                                            "WARNING: Could not read existing dashboard.json from server; "
                                            "archived section definitions were saved in config/existing_forms_dashboard_sections.json."
                                        )
                            except Exception as dash_exc:  # noqa: BLE001
                                ctx.log(f"WARNING: Could not merge archived forms into dashboard.json: {dash_exc}")

                        if merged_app_p or merged_fc_p or merged_skip_p:
                            # On Ethiopia MoH servers using skipLogics.json, idempotently align cross-section
                            # triggers (e.g. `Number of Newborns` on Delivery summary form, `Instrumental delivery?`
                            # on Instrumental Delivery form) directly onto the top-level IMNID form before flushing
                            # Apache proxy cache so sibling sections (`Newborn 2/3/4 Information`, `Instrument Used`)
                            # show/hide natively inside skipLogicProcessor.js.
                            if merged_skip_p and new_fc_text:
                                from backend.modules.concepts.bahmni_config_merger import (
                                    extract_cross_section_parents,
                                    generate_skip_logics_from_form_conditions,
                                )
                                from backend.modules.concepts.bahmni_concept_importer import (
                                    ensure_cross_section_triggers_aligned_on_server,
                                )

                                cm13_cross = extract_cross_section_parents(new_fc_text)
                                if cm13_cross and base_url and username and password:
                                    try:
                                        ctx.log(
                                            f"Aligning {len(cm13_cross)} cross-section IMNID trigger(s) on OpenMRS ({base_url}) "
                                            "so sibling sections (e.g. Newborn 2/3/4 Information) toggle natively in skipLogicProcessor.js..."
                                        )
                                        cs_res = ensure_cross_section_triggers_aligned_on_server(
                                            base_url=base_url,
                                            username=username,
                                            password=password,
                                            cross_section_parents=cm13_cross,
                                            skip_rules=generate_skip_logics_from_form_conditions(new_fc_text),
                                            insecure=True,
                                            log_fn=ctx.log,
                                        )
                                        ctx.artifacts["cross_section_alignment"] = cs_res
                                        ctx.log(
                                            f"Cross-section form alignment on OpenMRS: aligned={len(cs_res['aligned'])}, "
                                            f"already_aligned={len(cs_res['already_aligned'])}, "
                                            f"not_found={len(cs_res['not_found'])}, errors={len(cs_res['errors'])}"
                                        )
                                        for cerr in cs_res["errors"]:
                                            ctx.log(f"WARNING (cross-section align): {cerr}")
                                    except Exception as cs_exc:  # noqa: BLE001
                                        ctx.log(
                                            f"WARNING: Could not align cross-section forms via OpenMRS REST ({cs_exc}); "
                                            "continuing with clinical config SSH deploy."
                                        )

                            ctx.update_progress(
                                progress=92,
                                message=f"Deploying merged clinical configs to {eff_ssh_host} via SSH ({platform_label})...",
                            )
                            dep_kwargs: Dict[str, Any] = {}
                            if merged_skip_p:
                                dep_kwargs["merged_skip_logics_path"] = merged_skip_p
                            dep = deploy_configs_via_ssh(
                                host=eff_ssh_host,
                                username=eff_ssh_user,
                                password=eff_ssh_password,
                                merged_app_path=merged_app_p,
                                merged_fc_path=merged_fc_p,
                                port=eff_ssh_port,
                                remote_clinical_dir=eff_ssh_remote_dir,
                                deployment_type=deploy_mode,
                                docker_container=docker_container,
                                verify_base_url=base_url,
                                **dep_kwargs,
                            )
                            ctx.artifacts["ssh_deployment"] = dep
                            cache_note = (
                                f" | proxy cache flushed ({', '.join(dep['proxy_cache_flushed'])})"
                                if dep.get("proxy_cache_flushed")
                                else ""
                            )
                            imnid_live_note = (
                                f" | IMNID rules live={dep['http_fc_imnid_verified']}"
                                if dep.get("http_fc_imnid_verified") is not None
                                else ""
                            )
                            skip_live_note = (
                                f" | skipLogics.json={dep['http_skip_status'] or 'n/a'} "
                                f"(IMNID live={dep.get('http_skip_imnid_verified')})"
                                if dep.get("http_skip_status") or dep.get("http_skip_imnid_verified") is not None
                                else ""
                            )
                            sync_note = (
                                f" | synced web container(s): {', '.join(dep['synced_web_containers'])}"
                                if dep.get("synced_web_containers")
                                else ""
                            )
                            dep_line = (
                                f"SSH clinical config deploy [{platform_label}] succeeded on {dep['host']}:{dep['remote_clinical_dir']} "
                                f"({', '.join(dep['deployed_files'])}) | remote backup: {dep['remote_backup_dir']} | "
                                f"JSON valid={dep['json_valid']} | HTTP app.json={dep['http_app_status'] or 'n/a'}, "
                                f"formConditions.js={dep['http_fc_status'] or 'n/a'}{imnid_live_note}{skip_live_note}{cache_note}{sync_note}"
                            )
                            ctx.log(dep_line)
                            _append_summary_line(job_dest_dir / "summary.txt", dep_line)
                            if dep.get("persistence_warning"):
                                ctx.log(f"NOTE (Docker): {dep['persistence_warning']}")
                                _append_summary_line(job_dest_dir / "summary.txt", f"NOTE (Docker): {dep['persistence_warning']}")
                            if dep.get("fc_verification_warning"):
                                ctx.log(f"WARNING (Skip Patterns): {dep['fc_verification_warning']}")
                                _append_summary_line(job_dest_dir / "summary.txt", f"WARNING (Skip Patterns): {dep['fc_verification_warning']}")
                        elif not merged_dash_p and not merged_cc_p:
                            warn_msg = "WARNING: No merged app.json or formConditions.js available to deploy via SSH."
                            ctx.log(warn_msg)
                            _append_summary_line(job_dest_dir / "summary.txt", warn_msg)

                        if merged_cc_p:
                            try:
                                cc_dep = deploy_custom_display_control_via_ssh(
                                    host=eff_ssh_host,
                                    username=eff_ssh_user,
                                    password=eff_ssh_password,
                                    files={"js/customControl.js": merged_cc_p},
                                    port=eff_ssh_port,
                                    remote_clinical_dir=eff_ssh_remote_dir,
                                    deployment_type=deploy_mode,
                                    docker_container=docker_container,
                                    verify_base_url=base_url,
                                )
                                ctx.artifacts["custom_control_ssh_deployment"] = cc_dep
                                cc_line = (
                                    f"SSH customControl.js edit-lock deploy [{platform_label}] succeeded on "
                                    f"{cc_dep['host']}:{cc_dep['remote_custom_dir']} | remote backup: {cc_dep['remote_backup_dir']}"
                                )
                                ctx.log(cc_line)
                                _append_summary_line(job_dest_dir / "summary.txt", cc_line)
                            except Exception as cc_d_exc:  # noqa: BLE001
                                cc_warn = f"WARNING: Failed deploying customControl.js edit-lock guard via SSH: {cc_d_exc}"
                                ctx.log(cc_warn)
                                _append_summary_line(job_dest_dir / "summary.txt", cc_warn)

                        if merged_dash_p:
                            try:
                                d_dep = deploy_clinical_files_via_ssh(
                                    host=eff_ssh_host,
                                    username=eff_ssh_user,
                                    password=eff_ssh_password,
                                    files={"dashboard.json": merged_dash_p},
                                    port=eff_ssh_port,
                                    remote_clinical_dir=eff_ssh_remote_dir,
                                    deployment_type=deploy_mode,
                                    docker_container=docker_container,
                                    verify_base_url=base_url,
                                )
                                ctx.artifacts["dashboard_ssh_deployment"] = d_dep
                                d_line = (
                                    f"SSH dashboard.json deploy [{platform_label}] succeeded on {d_dep['host']}:{d_dep['remote_clinical_dir']} "
                                    f"| remote backup: {d_dep['remote_backup_dir']}"
                                )
                                ctx.log(d_line)
                                _append_summary_line(job_dest_dir / "summary.txt", d_line)
                            except Exception as d_exc:  # noqa: BLE001
                                d_warn = f"WARNING: Failed deploying archived history dashboard.json via SSH: {d_exc}"
                                ctx.log(d_warn)
                                _append_summary_line(job_dest_dir / "summary.txt", d_warn)
                    except Exception as ssh_exc:
                        warn_msg = (
                            f"WARNING: Concepts were imported, but SSH clinical config deploy failed: {ssh_exc}. "
                            "Merged files are still saved locally in config/merged/ (retry via CM-16)."
                        )
                        ctx.log(warn_msg)
                        _append_summary_line(job_dest_dir / "summary.txt", warn_msg)

        # Artifacts discovery (reports + adapted & merged Bahmni clinical config files)
        produced_files = sorted(
            list(job_dest_dir.glob("*.csv"))
            + list(job_dest_dir.glob("*.txt"))
            + ([job_dest_dir / "existing_forms_backup.json"] if (job_dest_dir / "existing_forms_backup.json").is_file() else []),
            key=lambda p: p.name,
        )
        config_files = (
            sorted([f for f in config_dir.iterdir() if f.is_file()], key=lambda p: p.name)
            if config_dir.is_dir()
            else []
        )
        merged_dir = config_dir / "merged"
        merged_files = (
            sorted([f for f in merged_dir.iterdir() if f.is_file()], key=lambda p: p.name)
            if merged_dir.is_dir()
            else []
        )
        backup_dir = config_dir / "backup"
        backup_files = (
            sorted([f for f in backup_dir.iterdir() if f.is_file()], key=lambda p: p.name)
            if backup_dir.is_dir()
            else []
        )
        ctx.artifacts["files"] = (
            [f.name for f in produced_files]
            + [f"config/{f.name}" for f in config_files]
            + [f"config/merged/{f.name}" for f in merged_files]
            + [f"config/backup/{f.name}" for f in backup_files]
        )
        if config_files:
            ctx.artifacts["config_files"] = [
                {
                    "name": f.name,
                    "path": f"legacy21_import_{ctx.job_id}/config/{f.name}",
                }
                for f in config_files
            ]
        if merged_files:
            ctx.artifacts["merged_config_files"] = [
                {
                    "name": f.name,
                    "path": f"legacy21_import_{ctx.job_id}/config/merged/{f.name}",
                }
                for f in merged_files
            ]
        if backup_files:
            ctx.artifacts["backup_config_files"] = [
                {
                    "name": f.name,
                    "path": f"legacy21_import_{ctx.job_id}/config/backup/{f.name}",
                }
                for f in backup_files
            ]

        # Full list of generated files with relative paths (so client local-folder save writes all of them)
        all_output_files = []
        for f in produced_files:
            all_output_files.append({"rel": f.name, "path": f"legacy21_import_{ctx.job_id}/{f.name}"})
        for f in config_files:
            all_output_files.append({"rel": f"config/{f.name}", "path": f"legacy21_import_{ctx.job_id}/config/{f.name}"})
        for f in merged_files:
            all_output_files.append({"rel": f"config/merged/{f.name}", "path": f"legacy21_import_{ctx.job_id}/config/merged/{f.name}"})
        for f in backup_files:
            all_output_files.append({"rel": f"config/backup/{f.name}", "path": f"legacy21_import_{ctx.job_id}/config/backup/{f.name}"})
        ctx.artifacts["output_files"] = all_output_files

        # Package artifacts into a zip file for simple download
        zip_path = settings.exports_dir / f"legacy21_import_result_{ctx.job_id}.zip"
        zip_directory(job_dest_dir, zip_path)

        if user_out_path:
            for f in produced_files:
                shutil.copy2(f, user_out_path / f.name)
            if config_dir.is_dir():
                shutil.copytree(config_dir, user_out_path / "config", dirs_exist_ok=True)
            try:
                shutil.copy2(zip_path, user_out_path / zip_path.name)
            except Exception:
                pass
            total_saved = len(produced_files) + len(config_files) + len(merged_files) + len(backup_files)
            ctx.log(f"Saved {total_saved} artifact(s) + ZIP to destination directory: {user_out_path}")

        ctx.set_result_file(str(zip_path))

        summary_path = job_dest_dir / "summary.txt"
        if summary_path.exists():
            try:
                ctx.artifacts["summary"] = summary_path.read_text(encoding="utf-8")
            except Exception:
                pass

        last_error = ""
        log_file = settings.logs_dir / f"{ctx.job_id}.log"
        if log_file.exists():
            try:
                for line in reversed(log_file.read_text(encoding="utf-8").splitlines()):
                    if "ERROR:" in line or "STOPPED:" in line:
                        last_error = line
                        break
            except Exception:
                pass

        # Keep checkpoint items_done synced with exact durable state file count
        if cm13_state_path.is_file():
            try:
                exact_done = sum(1 for ln in cm13_state_path.read_text(encoding="utf-8").splitlines() if ln.strip())
                if exact_done > bci_state["done"]:
                    bci_state["done"] = exact_done
                    cur_st = ctx.checkpoint.get_state()
                    ctx.checkpoint.save_state(
                        stage="cm13_bulk_import",
                        items_done=exact_done,
                        total=max(int(cur_st.get("total") or 0), int(ctx.total or 0)),
                    )
            except Exception:
                pass

        ssh_dep = ctx.artifacts.get("ssh_deployment")
        summary_txt = str(ctx.artifacts.get("summary") or "")
        exec_has_failures = bool(
            apply
            and re.search(r"Execution:.*?\bfailed=([1-9]\d*)|\bskipped\s*\(dependency failed\)=([1-9]\d*)", summary_txt)
        )
        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = f"Bulk import canceled ({bci_state['done']} concept(s) saved in checkpoint — click Resume to continue)."
        elif exit_code == 2:
            ctx.status = "failed"
            ctx.message = last_error or "Bulk import stopped due to error or cancellation."
        elif exit_code == 1 and exec_has_failures:
            ctx.status = "failed"
            ctx.message = "Import finished with failed/skipped concepts (checkpoint preserved — click Resume to retry remaining items)."
        elif exit_code == 1:
            msg = "Import finished with plan warnings or skipped items (see conflicts_and_errors.csv)."
            if ssh_dep and ssh_dep.get("ok"):
                msg += f" Merged clinical configs deployed via SSH to {ssh_dep['host']} (hard-refresh Bahmni with Ctrl+Shift+R)."
            ctx.update_progress(progress=100, message=msg)
            ctx.status = "completed"
        else:
            msg = "Bulk import process completed successfully."
            if ssh_dep and ssh_dep.get("ok"):
                msg = (
                    f"Bulk import completed and merged clinical configs deployed via SSH to {ssh_dep['host']} "
                    f"(backup: {ssh_dep['remote_backup_dir']}). Hard-refresh Bahmni (Ctrl+Shift+R)."
                )
            ctx.update_progress(progress=100, message=msg)
            ctx.status = "completed"
    except Exception as e:
        err_msg = f"Legacy 2.1 bulk importer failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"
    finally:
        bci.SAY_HOOK = None
        bci.CANCEL_HOOK = None


# ==============================================================================
# Worker: OpenMRS 2.1 / Bahmni DD Differences Concept Converter (CM-15)
# ==============================================================================
def _resolve_uploaded_file(raw_path: str, label: str) -> Path:
    raw = str(raw_path or "").strip()
    if not raw:
        raise ValueError(f"{label} is required.")
    candidate = Path(raw)
    if candidate.exists() and candidate.is_file():
        return candidate
    for cand in [
        settings.uploads_dir / raw,
        settings.exports_dir / raw,
        Path(raw).resolve(),
    ]:
        if cand.exists() and cand.is_file():
            return cand
    raise ValueError(f"{label} not found: {raw}")


def _resolve_uploaded_path(raw_path: str, label: str) -> Path:
    """Resolve an uploaded directory or file/ZIP path (handles ``[Local Folder]`` prefix)."""
    raw = str(raw_path or "").strip()
    if raw.startswith("[Local Folder]"):
        raw = raw[len("[Local Folder]"):].strip()
    if not raw:
        raise ValueError(f"{label} is required.")
    candidate = Path(raw)
    if candidate.exists():
        return candidate
    for cand in [
        settings.uploads_dir / raw,
        settings.exports_dir / raw,
        Path(raw).resolve(),
    ]:
        if cand.exists():
            return cand
    raise ValueError(f"{label} not found: {raw}")


def run_legacy21_dd_diff_convert_worker(
    ctx: JobContext,
    dd_file: str,
    existing_concepts_file: str,
    parent_folder: str = "NCF_Added",
    output_dir: Optional[str] = None,
):
    ctx.log("Starting Legacy 2.1 DD Differences Concept Converter (CM-15)...")

    job_export_dir = settings.exports_dir / f"legacy21_dd_diff_{ctx.job_id}"
    job_export_dir.mkdir(parents=True, exist_ok=True)

    user_out_path = _resolve_user_output_dir(output_dir, ctx)

    try:
        resolved_dd = _resolve_uploaded_file(dd_file, "DD Differences Excel file")
        resolved_existing = _resolve_uploaded_file(
            existing_concepts_file, "Existing Server Concepts CSV file"
        )

        ctx.log(f"DD Differences Excel: {resolved_dd.name}")
        ctx.log(f"Existing Server Concepts CSV: {resolved_existing.name}")
        ctx.update_progress(progress=15, message="Converting DD Differences to Legacy 2.1 CSVs...")

        res = convert_dd_differences_to_legacy21(
            dd_path=resolved_dd,
            existing_concepts_path=resolved_existing,
            output_root=job_export_dir,
            parent_folder_name=parent_folder or "NCF_Added",
            log_fn=_make_log_progress_fn(ctx, 18, 88, step_scale=8.0),
            is_canceled_fn=lambda: ctx.is_canceled(),
        )
        ctx.update_progress(progress=92, message="Packaging converted DD Differences ZIP...", log_update=False)

        parent_name = res.get("parent_folder", parent_folder or "NCF_Added")
        generated_dir = job_export_dir / parent_name

        if user_out_path and generated_dir.exists():
            target_parent = user_out_path / parent_name
            if target_parent.exists():
                shutil.rmtree(target_parent)
            shutil.copytree(generated_dir, target_parent)
            ctx.log(f"Saved copy to target directory: {target_parent}")

        zip_path = settings.exports_dir / f"{parent_name}_legacy21_dd_diff_{ctx.job_id}.zip"
        zip_directory(generated_dir, zip_path)
        ctx.set_result_file(str(zip_path))
        ctx.artifacts.update(res)
        ctx.update_progress(
            progress=100,
            message=(
                f"Converted {res['stages_count']} stages and {res['sections_count']} sections "
                f"into {res['concepts_count']} concept rows and {res['sets_count']} concept sets."
            ),
        )
    except Exception as e:
        err_msg = f"Legacy 2.1 DD Differences conversion failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"


# ==============================================================================
# Worker: Bahmni 0.93 Clinical Config Merger (CM-16)
# ==============================================================================
def _extract_readonly_forms_from_zip(zip_path: Path) -> List[Dict[str, str]]:
    """Extract Option A ``config/existing_forms_readonly.json`` entries from a CM-13 result ZIP if present."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        cands = [
            n for n in zf.namelist()
            if not n.endswith("/") and Path(n).name == "existing_forms_readonly.json"
        ]
        if not cands:
            return []
        cands.sort(key=lambda s: (0 if s == "config/existing_forms_readonly.json" else 1, len(s)))
        try:
            parsed = json.loads(zf.read(cands[0]).decode("utf-8-sig", errors="replace"))
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []


def _prepare_safe_custom_control_js(
    *,
    ro_entries: List[Dict[str, str]],
    config_dir: Path,
    eff_ssh_host: str,
    eff_ssh_user: str,
    eff_ssh_password: str,
    eff_ssh_port: int,
    eff_ssh_remote_dir: str,
    deploy_mode: str,
    docker_container: Optional[str],
    base_url: Optional[str],
    log_fn: Any,
) -> Optional[str]:
    """Fetch existing ``js/customControl.js`` and safely merge Option A ``formsTableDirective`` lock.

    Refuses to overwrite a live hospital ``customControl.js`` if SSH read returns ``None`` unless
    an HTTP probe explicitly confirms ``404`` (absent). Saves ``readonly_customControl_snippet.js``
    locally whenever live overwrite is skipped.
    """
    from backend.modules.concepts.bahmni_existing_forms import merge_readonly_forms_into_custom_control_js
    from backend.modules.concepts.bahmni_ssh_deployer import fetch_custom_display_control_via_ssh

    if not ro_entries:
        return None
    cdc_fetched, cdc_warns = fetch_custom_display_control_via_ssh(
        host=eff_ssh_host,
        username=eff_ssh_user,
        password=eff_ssh_password,
        relpaths=("js/customControl.js",),
        port=eff_ssh_port,
        remote_clinical_dir=eff_ssh_remote_dir,
        deployment_type=deploy_mode,
        docker_container=docker_container,
    )
    for cw in cdc_warns:
        log_fn(f"WARNING (customControl fetch): {cw}")
    ex_cc_text = cdc_fetched.get("js/customControl.js")
    safe_to_write_cc = ex_cc_text is not None
    if not safe_to_write_cc and base_url:
        try:
            import ssl
            import urllib.error
            import urllib.parse
            import urllib.request

            p_u = urllib.parse.urlparse(base_url)
            probe_url = (
                f"{p_u.scheme or 'https'}://{p_u.netloc}/bahmni_config/"
                "openmrs/apps/customDisplayControl/js/customControl.js"
            )
            req = urllib.request.Request(probe_url, method="GET")
            ssl_ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=6, context=ssl_ctx) as resp:
                body_txt = resp.read().decode("utf-8-sig", errors="replace")
                if body_txt.strip():
                    log_fn(
                        "WARNING: Skipping customControl.js deploy because an existing "
                        "customControl.js is live on the server but could not be read over SSH "
                        "(refusing to overwrite hospital custom display controls). "
                        "formConditions.js read-only guard remains active; snippet saved locally."
                    )
                else:
                    safe_to_write_cc = True
        except urllib.error.HTTPError as he:
            if he.code == 404:
                safe_to_write_cc = True
            else:
                log_fn(
                    f"WARNING: Skipping customControl.js deploy (SSH read empty and HTTP probe returned {he.code}); "
                    "snippet saved locally in config/readonly_customControl_snippet.js."
                )
        except Exception as pe:  # noqa: BLE001
            log_fn(
                f"WARNING: Skipping customControl.js deploy (SSH read empty and HTTP probe failed: {pe}); "
                "snippet saved locally in config/readonly_customControl_snippet.js."
            )
    elif not safe_to_write_cc:
        log_fn(
            "WARNING: Skipping customControl.js deploy because existing file could not be "
            "read over SSH and no server URL is available to verify absence; snippet saved locally."
        )

    if safe_to_write_cc:
        if ex_cc_text is not None:
            bak_cc = config_dir / "backup" / "customControl.js"
            bak_cc.parent.mkdir(parents=True, exist_ok=True)
            bak_cc.write_text(ex_cc_text, encoding="utf-8")
        m_cc_txt, m_cc_list = merge_readonly_forms_into_custom_control_js(ex_cc_text, ro_entries)
        m_cc_file = config_dir / "merged" / "customControl.js"
        m_cc_file.parent.mkdir(parents=True, exist_ok=True)
        m_cc_file.write_text(m_cc_txt, encoding="utf-8")
        log_fn(
            f"Prepared formsTableDirective edit-lock guard for {len(m_cc_list)} form(s) "
            f"in customControl.js ({'merged existing' if ex_cc_text is not None else 'new file'})."
        )
        return str(m_cc_file)

    cc_snip, _ = merge_readonly_forms_into_custom_control_js("", ro_entries)
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "readonly_customControl_snippet.js").write_text(cc_snip, encoding="utf-8")
    return None


def _extract_imnid_configs_from_zip(zip_path: Path) -> tuple[Optional[str], Optional[str]]:
    """Extract adapted `conceptSetUI.json` and `formConditions.js` from a CM-13 result ZIP."""
    ui_text: Optional[str] = None
    fc_text: Optional[str] = None
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        # Prefer exact config/conceptSetUI.json and config/formConditions.js (skip merged/ & backup/)
        ui_cands = [
            n for n in names
            if Path(n).name == "conceptSetUI.json"
            and "/merged/" not in f"/{n}" and "/backup/" not in f"/{n}"
        ]
        fc_cands = [
            n for n in names
            if Path(n).name == "formConditions.js"
            and "/merged/" not in f"/{n}" and "/backup/" not in f"/{n}"
        ]
        ui_cands.sort(key=lambda s: (0 if s == "config/conceptSetUI.json" else 1, len(s)))
        fc_cands.sort(key=lambda s: (0 if s == "config/formConditions.js" else 1, len(s)))
        if ui_cands:
            ui_text = zf.read(ui_cands[0]).decode("utf-8-sig", errors="replace")
        if fc_cands:
            fc_text = zf.read(fc_cands[0]).decode("utf-8-sig", errors="replace")
    return ui_text, fc_text


def run_legacy21_config_merge_worker(
    ctx: JobContext,
    source_mode: str = "live",
    server_type: Optional[str] = "bahmni",
    deployment_type: Optional[str] = None,
    base_url: Optional[str] = None,
    existing_app_file: Optional[str] = None,
    existing_fc_file: Optional[str] = None,
    generated_zip_file: Optional[str] = None,
    generated_ui_file: Optional[str] = None,
    generated_fc_file: Optional[str] = None,
    output_dir: Optional[str] = None,
    ssh_host: Optional[str] = None,
    ssh_port: Optional[int] = None,
    ssh_user: Optional[str] = None,
    ssh_password: Optional[str] = None,
    ssh_remote_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
    ssh_deploy: bool = False,
):
    from backend.modules.concepts.bahmni_config_merger import write_merged_configs
    from backend.modules.concepts.bahmni_ssh_deployer import (
        DEFAULT_CLINICAL_DIR,
        DEFAULT_DOCKER_DIR,
        deploy_configs_via_ssh,
        fetch_configs_via_ssh,
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_target,
        pop_fetched_skip_logics,
        sanitize_remote_dir_for_mode,
    )

    saved_ssh_initial = get_server_connection("bahmni_ssh")
    deploy_mode = normalize_deployment_type(
        deployment_type,
        ssh_url=(ssh_host or (saved_ssh_initial.get("base_url") if saved_ssh_initial else "")),
        remote_dir=ssh_remote_dir,
    )
    is_docker_mode = deploy_mode in ("docker", "windows_docker")
    platform_label = (
        "Windows Docker"
        if deploy_mode == "windows_docker"
        else ("Ubuntu Docker" if deploy_mode == "docker" else "CentOS Bare-Metal")
    )
    eff_default_dir = DEFAULT_DOCKER_DIR if is_docker_mode else DEFAULT_CLINICAL_DIR
    default_ssh_user = "Administrator" if deploy_mode == "windows_docker" else "root"

    mode_label = (
        f"SSH ({'DEPLOY' if ssh_deploy else 'DRY-RUN'}, {platform_label})"
        if source_mode == "ssh"
        else f"{source_mode.upper()} ({platform_label})"
    )
    ctx.log(f"Starting Bahmni 0.93 Clinical Config Merger (CM-16, {mode_label} mode)...")
    job_dest_dir = settings.exports_dir / f"legacy21_config_merge_{ctx.job_id}"
    job_dest_dir.mkdir(parents=True, exist_ok=True)

    user_out_path = _resolve_user_output_dir(output_dir, ctx)

    try:
        ctx.update_progress(progress=15, message="Reading generated IMNID config files...")
        new_ui_text: Optional[str] = None
        new_fc_text: Optional[str] = None
        carried_readonly_entries: List[Dict[str, str]] = []

        if generated_zip_file and str(generated_zip_file).strip():
            resolved_zip = _resolve_uploaded_file(generated_zip_file, "CM-13 Result ZIP")
            ctx.log(f"Extracting generated configs from archive: {resolved_zip.name}")
            new_ui_text, new_fc_text = _extract_imnid_configs_from_zip(resolved_zip)
            carried_readonly_entries = _extract_readonly_forms_from_zip(resolved_zip)

        if generated_ui_file and str(generated_ui_file).strip():
            resolved_ui = _resolve_uploaded_file(generated_ui_file, "Generated conceptSetUI.json")
            ctx.log(f"Loaded generated conceptSetUI.json: {resolved_ui.name}")
            new_ui_text = resolved_ui.read_text(encoding="utf-8-sig")

        if generated_fc_file and str(generated_fc_file).strip():
            resolved_fc = _resolve_uploaded_file(generated_fc_file, "Generated formConditions.js")
            ctx.log(f"Loaded generated formConditions.js: {resolved_fc.name}")
            new_fc_text = resolved_fc.read_text(encoding="utf-8-sig")
            from backend.modules.concepts.bahmni_existing_forms import extract_readonly_forms_entries
            fc_ro = extract_readonly_forms_entries(new_fc_text)
            if fc_ro:
                carried_readonly_entries = carried_readonly_entries + fc_ro

        if not new_ui_text and not new_fc_text:
            raise ValueError(
                "Please upload a CM-13 result ZIP archive, or at least one generated "
                "conceptSetUI.json / formConditions.js file."
            )

        existing_app_text: Optional[str] = None
        existing_fc_text: Optional[str] = None
        existing_skip_text: Optional[str] = None
        resolved_base_url: Optional[str] = None
        resolved_ssh_host = ""
        resolved_ssh_port = 22
        resolved_ssh_user = "root"
        resolved_ssh_password = ""
        resolved_remote_dir = DEFAULT_CLINICAL_DIR

        if source_mode == "upload":
            if existing_app_file and str(existing_app_file).strip():
                p_app = _resolve_uploaded_file(existing_app_file, "Existing hospital app.json")
                ctx.log(f"Loaded existing hospital app.json: {p_app.name}")
                existing_app_text = p_app.read_text(encoding="utf-8-sig")
            if existing_fc_file and str(existing_fc_file).strip():
                p_fc = _resolve_uploaded_file(existing_fc_file, "Existing hospital formConditions.js")
                ctx.log(f"Loaded existing hospital formConditions.js: {p_fc.name}")
                existing_fc_text = p_fc.read_text(encoding="utf-8-sig")
            if not existing_app_text and not existing_fc_text:
                raise ValueError(
                    "In Upload mode, please provide at least one existing hospital file "
                    "(app.json and/or formConditions.js)."
                )
        elif source_mode == "ssh":
            saved_ssh = get_server_connection("bahmni_ssh")
            saved_host, saved_port, saved_rdir = parse_ssh_target(
                saved_ssh.get("base_url") if saved_ssh else "",
                default_dir=eff_default_dir,
            )
            saved_rdir = sanitize_remote_dir_for_mode(saved_rdir, deploy_mode, default_dir=eff_default_dir)
            fallback_url = (base_url or "").strip()
            if not fallback_url and not saved_host:
                conn = (
                    get_server_connection(server_type or "bahmni")
                    or get_server_connection("bahmni")
                )
                if conn:
                    fallback_url = (conn.get("base_url") or "").strip()

            if (ssh_host or "").strip():
                resolved_ssh_host, parsed_port, parsed_rdir = parse_ssh_target(
                    ssh_host, default_dir=saved_rdir or eff_default_dir
                )
                resolved_ssh_port = int(ssh_port or parsed_port or saved_port or 22)
                resolved_remote_dir = sanitize_remote_dir_for_mode(
                    (ssh_remote_dir or "").strip() or parsed_rdir or saved_rdir or eff_default_dir,
                    deploy_mode,
                    default_dir=eff_default_dir,
                )
            else:
                resolved_ssh_host = saved_host or parse_ssh_target("", fallback_url or "https://172.16.75.128")[0]
                resolved_ssh_port = int(ssh_port or saved_port or 22)
                resolved_remote_dir = sanitize_remote_dir_for_mode(
                    (ssh_remote_dir or "").strip() or saved_rdir or eff_default_dir,
                    deploy_mode,
                    default_dir=eff_default_dir,
                )

            resolved_ssh_user = (ssh_user or "").strip() or (saved_ssh.get("username") if saved_ssh else "") or default_ssh_user
            resolved_ssh_password = ssh_password or (saved_ssh.get("secret") if saved_ssh else "") or ""
            local_win_ssh = is_local_windows_docker(
                resolved_ssh_host,
                deploy_mode,
                ssh_url=ssh_host or (saved_ssh.get("base_url") if saved_ssh else ""),
                remote_dir=resolved_remote_dir,
            )

            if not resolved_ssh_host:
                raise ValueError("SSH host/IP is required (configure 'Bahmni Server (SSH)' in Settings & Connections).")
            if not resolved_ssh_password and not local_win_ssh:
                raise ValueError("SSH password is required (configure 'Bahmni Server (SSH)' in Settings & Connections or provide an override).")

            ctx.update_progress(progress=30, message=f"Fetching existing configs via SSH [{platform_label}] from {resolved_ssh_host}...")
            ctx.log(
                f"Connecting via SSH [{platform_label}] to {resolved_ssh_user}@{resolved_ssh_host}:{resolved_ssh_port} "
                f"({resolved_remote_dir}{f', container={docker_container}' if docker_container else ''})..."
            )
            pop_fetched_skip_logics()
            existing_app_text, existing_fc_text, ssh_warns = fetch_configs_via_ssh(
                host=resolved_ssh_host,
                username=resolved_ssh_user,
                password=resolved_ssh_password,
                port=resolved_ssh_port,
                remote_clinical_dir=resolved_remote_dir,
                deployment_type=deploy_mode,
                docker_container=docker_container,
            )
            existing_skip_text = pop_fetched_skip_logics() if new_fc_text else None
            for w_msg in ssh_warns:
                ctx.log(f"WARNING: {w_msg}")
            if existing_app_text is None and existing_fc_text is None:
                raise ValueError(
                    f"Could not read app.json or formConditions.js from {resolved_remote_dir} on {resolved_ssh_host} ({platform_label})."
                )
            if existing_app_text is not None and existing_fc_text is None and new_fc_text:
                existing_fc_text = "Bahmni.ConceptSet.FormConditions.rules = {};\n"
                ctx.log(
                    f"No existing formConditions.js on {platform_label} server — "
                    "creating an IMNID-managed formConditions.js with all skip rules."
                )
            if existing_skip_text is not None:
                ctx.log(
                    "Detected Ethiopia MoH logicsAndConditions/skipLogics.json on server — "
                    "translating and merging IMNID skip rules natively."
                )
        else:
            raw_url = (base_url or "").strip()
            if not raw_url:
                conn = (
                    get_server_connection(server_type or "bahmni")
                    or get_server_connection("bahmni")
                )
                if conn:
                    raw_url = (conn.get("base_url") or "").strip()
            resolved_base_url = normalize_container_url(raw_url or "https://172.16.75.128/openmrs")
            ctx.update_progress(progress=30, message=f"Fetching existing configs over HTTP(S) from {resolved_base_url}...", log_update=False)
            ctx.log(f"Fetching existing hospital configs over HTTP(S) from: {resolved_base_url}")

        ctx.update_progress(progress=55, message="Merging hospital and IMNID clinical configs...")
        cm16_merge_kwargs: Dict[str, Any] = {}
        if existing_skip_text is not None:
            cm16_merge_kwargs["existing_skip_logics_text"] = existing_skip_text
        m_res = write_merged_configs(
            out_dir=str(job_dest_dir),
            new_ui_text=new_ui_text,
            new_fc_text=new_fc_text,
            existing_app_text=existing_app_text,
            existing_fc_text=existing_fc_text,
            base_url=resolved_base_url,
            insecure=True,
            deployment_type=deploy_mode,
            **cm16_merge_kwargs,
        )
        # Live mode HTTP fallback if HTTPS failed (works for Docker & HTTP-only servers)
        if (
            source_mode == "live"
            and not m_res.merged_app_path
            and not m_res.merged_fc_path
            and resolved_base_url
            and resolved_base_url.startswith("https://")
        ):
            http_alt = "http://" + resolved_base_url[len("https://") :]
            ctx.log(f"Live fallback: retrying config fetch over HTTP ({http_alt})...")
            m_res = write_merged_configs(
                out_dir=str(job_dest_dir),
                new_ui_text=new_ui_text,
                new_fc_text=new_fc_text,
                existing_app_text=existing_app_text,
                existing_fc_text=existing_fc_text,
                base_url=http_alt,
                insecure=True,
                deployment_type=deploy_mode,
                **cm16_merge_kwargs,
            )
            if m_res.merged_app_path or m_res.merged_fc_path:
                resolved_base_url = http_alt
        # Live mode when ONLY formConditions.js was uploaded (no conceptSetUI.json) OR app.json succeeded
        # while formConditions.js was 404: preserve original source_description and initialize empty stub safely.
        if (
            source_mode == "live"
            and not m_res.merged_fc_path
            and new_fc_text
            and (
                m_res.merged_app_path
                or any("HTTP 404" in str(w) and "formConditions.js" in str(w) for w in m_res.warnings)
            )
        ):
            prev_source_desc = m_res.source_description
            ctx.log(
                f"No existing formConditions.js served on {platform_label} — "
                "creating an IMNID-managed formConditions.js with all skip rules."
            )
            ex_app_from_backup = (
                Path(m_res.backup_app_path).read_text(encoding="utf-8-sig")
                if m_res.backup_app_path and os.path.isfile(m_res.backup_app_path)
                else existing_app_text
            )
            ex_skip_from_backup = (
                Path(m_res.backup_skip_logics_path).read_text(encoding="utf-8-sig")
                if getattr(m_res, "backup_skip_logics_path", None) and os.path.isfile(m_res.backup_skip_logics_path)
                else existing_skip_text
            )
            retry_kwargs: Dict[str, Any] = {}
            if ex_skip_from_backup is not None:
                retry_kwargs["existing_skip_logics_text"] = ex_skip_from_backup
            m_res = write_merged_configs(
                out_dir=str(job_dest_dir),
                new_ui_text=new_ui_text,
                new_fc_text=new_fc_text,
                existing_app_text=ex_app_from_backup,
                existing_fc_text="Bahmni.ConceptSet.FormConditions.rules = {};\n",
                base_url=None,
                insecure=True,
                deployment_type=deploy_mode,
                **retry_kwargs,
            )
            if prev_source_desc:
                m_res.source_description = prev_source_desc
        if source_mode == "ssh":
            m_res.source_description = f"Fetched via SSH from {resolved_ssh_user}@{resolved_ssh_host}:{resolved_remote_dir}"

        for w_msg in m_res.warnings:
            ctx.log(f"WARNING: {w_msg}")

        if not m_res.merged_app_path and not m_res.merged_fc_path:
            detail = "; ".join(m_res.warnings) or "No hospital config files could be fetched or merged."
            raise ValueError(detail)

        ctx.log(m_res.summary_line())

        # Carry over Option A read-only UI guard entries from CM-13 ZIP / generated formConditions.js
        # (CM-16's _extract_imnid_rules_expr only extracts FormConditions.rules, so re-inject cleanly).
        if carried_readonly_entries:
            from backend.modules.concepts.bahmni_existing_forms import (
                merge_readonly_forms_into_custom_control_js,
                merge_readonly_forms_into_fc,
            )
            ro_target_p = Path(m_res.merged_fc_path) if m_res.merged_fc_path else (job_dest_dir / "merged" / "formConditions.js")
            base_ro_txt = (
                ro_target_p.read_text(encoding="utf-8-sig")
                if ro_target_p.is_file()
                else "Bahmni.ConceptSet.FormConditions.rules = {};\n"
            )
            updated_ro_fc, merged_ro_list = merge_readonly_forms_into_fc(base_ro_txt, carried_readonly_entries)
            ro_target_p.parent.mkdir(parents=True, exist_ok=True)
            ro_target_p.write_text(updated_ro_fc, encoding="utf-8")
            m_res.merged_fc_path = str(ro_target_p)
            carried_readonly_entries = merged_ro_list
            cc_snip_txt, _ = merge_readonly_forms_into_custom_control_js("", carried_readonly_entries)
            (job_dest_dir / "readonly_customControl_snippet.js").write_text(cc_snip_txt, encoding="utf-8")
            ctx.log(
                f"Carried over Option A read-only UI guard for {len(carried_readonly_entries)} form(s) "
                "into merged formConditions.js."
            )

        # Optional live SSH deployment (works in both SSH mode and HTTPS Live mode when enabled)
        if ssh_deploy and source_mode in ("ssh", "live"):
            if source_mode == "live":
                saved_ssh = get_server_connection("bahmni_ssh")
                saved_host, saved_port, saved_rdir = parse_ssh_target(
                    saved_ssh.get("base_url") if saved_ssh else "",
                    fallback_url=resolved_base_url,
                    default_dir=eff_default_dir,
                )
                saved_rdir = sanitize_remote_dir_for_mode(saved_rdir, deploy_mode, default_dir=eff_default_dir)
                # Prefer explicit custom base_url host override if user typed one in Live mode
                if (base_url or "").strip():
                    resolved_ssh_host, _, _ = parse_ssh_target(base_url, default_dir=saved_rdir)
                else:
                    resolved_ssh_host = saved_host
                resolved_ssh_port = int(ssh_port or saved_port or 22)
                resolved_remote_dir = sanitize_remote_dir_for_mode(
                    (ssh_remote_dir or "").strip() or saved_rdir or eff_default_dir,
                    deploy_mode,
                    default_dir=eff_default_dir,
                )
                resolved_ssh_user = (ssh_user or "").strip() or (saved_ssh.get("username") if saved_ssh else "") or default_ssh_user
                resolved_ssh_password = ssh_password or (saved_ssh.get("secret") if saved_ssh else "") or ""

            local_win_deploy = is_local_windows_docker(
                resolved_ssh_host,
                deploy_mode,
                ssh_url=ssh_host or (saved_ssh_initial.get("base_url") if saved_ssh_initial else ""),
                remote_dir=resolved_remote_dir,
            )
            if not resolved_ssh_host or (not resolved_ssh_password and not local_win_deploy):
                ctx.log(
                    "WARNING: Apache serves /bahmni_config/ read-only over HTTPS and Bahmni Server (SSH) credentials "
                    "are not configured in Settings & Connections — merged files were saved locally only."
                )
            else:
                # If the uploaded IMNID config specifies repeatable `<Form> Section` inner wrappers
                # (`// IMNID_REPEATABLE_SECTIONS: {...}`), idempotently wrap any already-imported
                # repeatable forms on OpenMRS via REST before deploying `app.json` so `[+ Add Section]`
                # appears on the top concept set inside each repeatable form.
                # And on Ethiopia MoH `skipLogics.json` servers, also idempotently align cross-section
                # triggers (`// IMNID_CROSS_SECTION_PARENTS: {...}`) onto their top-level IMNID form
                # so sibling sections (`Newborn 2/3/4 Information`, `Instrument Used`) toggle natively.
                from backend.modules.concepts.bahmni_config_merger import (
                    extract_cross_section_parents,
                    extract_repeatable_sections,
                    generate_skip_logics_from_form_conditions,
                )

                rep_sections = extract_repeatable_sections(new_fc_text)
                cross_sections = (
                    extract_cross_section_parents(new_fc_text)
                    if getattr(m_res, "merged_skip_logics_path", None)
                    else {}
                )
                rest_conn_for_verify = (
                    get_server_connection(server_type or "bahmni")
                    or get_server_connection("bahmni")
                )
                saved_rest_url = (rest_conn_for_verify.get("base_url") if rest_conn_for_verify else "") or ""

                if rep_sections or cross_sections:
                    from backend.modules.concepts.bahmni_concept_importer import (
                        ensure_cross_section_triggers_aligned_on_server,
                        ensure_repeatable_section_wrappers_on_server,
                    )

                    rest_conn = rest_conn_for_verify
                    rest_url = (base_url or "").strip() or saved_rest_url
                    rest_user = (rest_conn.get("username") if rest_conn else "") or ""
                    rest_pass = (rest_conn.get("secret") if rest_conn else "") or ""
                    rest_host = parse_ssh_target(rest_url)[0] if rest_url else ""
                    loopbacks = {"localhost", "127.0.0.1", "::1"}
                    hosts_match = (
                        not rest_host
                        or rest_host.lower() == resolved_ssh_host.lower()
                        or (rest_host.lower() in loopbacks and resolved_ssh_host.lower() in loopbacks)
                    )
                    if rest_url and rest_user and rest_pass and hosts_match:
                        eff_rest_url = normalize_container_url(rest_url)
                        if is_docker_mode:
                            eff_rest_url = _resolve_docker_rest_url(eff_rest_url, rest_user, rest_pass, log_fn=ctx.log)
                        if rep_sections:
                            ctx.update_progress(
                                progress=70,
                                message=f"Ensuring {len(rep_sections)} repeatable form section wrapper(s) on OpenMRS...",
                            )
                            ctx.log(
                                f"Checking/wrapping {len(rep_sections)} repeatable IMNID form(s) on OpenMRS ({eff_rest_url}) "
                                "so [+ Add Section] appears on the top concept set inside each form..."
                            )
                            try:
                                wrap_res = ensure_repeatable_section_wrappers_on_server(
                                    base_url=eff_rest_url,
                                    username=rest_user,
                                    password=rest_pass,
                                    section_to_form=rep_sections,
                                    insecure=True,
                                    log_fn=ctx.log,
                                )
                                ctx.artifacts["repeatable_wrappers"] = wrap_res
                                ctx.log(
                                    f"Repeatable form wrappers on OpenMRS: wrapped={len(wrap_res['wrapped'])}, "
                                    f"already_wrapped={len(wrap_res['already_wrapped'])}, "
                                    f"not_found={len(wrap_res['not_found'])}, errors={len(wrap_res['errors'])}"
                                )
                                for werr in wrap_res["errors"]:
                                    ctx.log(f"WARNING (repeatable wrapper): {werr}")
                            except Exception as wrap_exc:  # noqa: BLE001
                                ctx.log(
                                    f"WARNING: Could not wrap repeatable forms via OpenMRS REST ({wrap_exc}); "
                                    "continuing with clinical config SSH deploy."
                                )
                        if cross_sections:
                            ctx.update_progress(
                                progress=75,
                                message=f"Aligning {len(cross_sections)} cross-section IMNID trigger(s) on OpenMRS...",
                            )
                            ctx.log(
                                f"Aligning {len(cross_sections)} cross-section IMNID form(s) on OpenMRS ({eff_rest_url}) "
                                "so sibling sections (e.g. Newborn 2/3/4 Information, Instrumental Delivery sections) "
                                "show/hide natively in skipLogicProcessor.js..."
                            )
                            try:
                                cs_res = ensure_cross_section_triggers_aligned_on_server(
                                    base_url=eff_rest_url,
                                    username=rest_user,
                                    password=rest_pass,
                                    cross_section_parents=cross_sections,
                                    skip_rules=generate_skip_logics_from_form_conditions(new_fc_text or ""),
                                    insecure=True,
                                    log_fn=ctx.log,
                                )
                                ctx.artifacts["cross_section_alignment"] = cs_res
                                ctx.log(
                                    f"Cross-section form alignment on OpenMRS: aligned={len(cs_res['aligned'])}, "
                                    f"already_aligned={len(cs_res['already_aligned'])}, "
                                    f"not_found={len(cs_res['not_found'])}, errors={len(cs_res['errors'])}"
                                )
                                for cerr in cs_res["errors"]:
                                    ctx.log(f"WARNING (cross-section align): {cerr}")
                            except Exception as cs_exc:  # noqa: BLE001
                                ctx.log(
                                    f"WARNING: Could not align cross-section forms via OpenMRS REST ({cs_exc}); "
                                    "continuing with clinical config SSH deploy."
                                )
                    else:
                        ctx.log(
                            "NOTE: OpenMRS REST credentials matching this SSH host were not found in Settings & Connections; "
                            "skipped automatic repeatable-section / cross-section form alignment on OpenMRS."
                        )

                ctx.update_progress(progress=80, message=f"Backing up and deploying merged configs to {resolved_ssh_host} via SSH ({platform_label})...")
                ctx.log(
                    f"Deploying merged configs [{platform_label}] to {resolved_ssh_host}:{resolved_remote_dir} "
                    f"(with remote backup)..."
                )
                cm16_dep_kwargs: Dict[str, Any] = {}
                if getattr(m_res, "merged_skip_logics_path", None):
                    cm16_dep_kwargs["merged_skip_logics_path"] = m_res.merged_skip_logics_path
                dep = deploy_configs_via_ssh(
                    host=resolved_ssh_host,
                    username=resolved_ssh_user,
                    password=resolved_ssh_password,
                    merged_app_path=m_res.merged_app_path,
                    merged_fc_path=m_res.merged_fc_path,
                    port=resolved_ssh_port,
                    remote_clinical_dir=resolved_remote_dir,
                    deployment_type=deploy_mode,
                    docker_container=docker_container,
                    verify_base_url=resolved_base_url or base_url or saved_rest_url or None,
                    **cm16_dep_kwargs,
                )
                ctx.artifacts["ssh_deployment"] = dep
                cache_note = (
                    f" | proxy cache flushed ({', '.join(dep['proxy_cache_flushed'])})"
                    if dep.get("proxy_cache_flushed")
                    else ""
                )
                imnid_live_note = (
                    f" | IMNID rules live={dep['http_fc_imnid_verified']}"
                    if dep.get("http_fc_imnid_verified") is not None
                    else ""
                )
                skip_live_note = (
                    f" | skipLogics.json={dep['http_skip_status'] or 'n/a'} "
                    f"(IMNID live={dep.get('http_skip_imnid_verified')})"
                    if dep.get("http_skip_status") or dep.get("http_skip_imnid_verified") is not None
                    else ""
                )
                sync_note = (
                    f" | synced web container(s): {', '.join(dep['synced_web_containers'])}"
                    if dep.get("synced_web_containers")
                    else ""
                )
                ctx.log(
                    f"SSH deployment [{platform_label}] succeeded on {dep['host']} ({dep.get('display_target') or dep['remote_clinical_dir']}): "
                    f"deployed {', '.join(dep['deployed_files'])} | "
                    f"remote backup: {dep['remote_backup_dir']} | JSON valid={dep['json_valid']} | "
                    f"HTTP app.json={dep['http_app_status'] or 'n/a'}, formConditions.js={dep['http_fc_status'] or 'n/a'}"
                    f"{imnid_live_note}{skip_live_note}{cache_note}{sync_note}"
                )
                if dep.get("persistence_warning"):
                    ctx.log(f"NOTE (Docker): {dep['persistence_warning']}")
                if dep.get("fc_verification_warning"):
                    ctx.log(f"WARNING (Skip Patterns): {dep['fc_verification_warning']}")
                if carried_readonly_entries:
                    try:
                        from backend.modules.concepts.bahmni_ssh_deployer import deploy_custom_display_control_via_ssh
                        merged_cc_p = _prepare_safe_custom_control_js(
                            ro_entries=carried_readonly_entries,
                            config_dir=job_dest_dir,
                            eff_ssh_host=resolved_ssh_host,
                            eff_ssh_user=resolved_ssh_user,
                            eff_ssh_password=resolved_ssh_password,
                            eff_ssh_port=resolved_ssh_port,
                            eff_ssh_remote_dir=resolved_remote_dir,
                            deploy_mode=deploy_mode,
                            docker_container=docker_container,
                            base_url=resolved_base_url or base_url or saved_rest_url or None,
                            log_fn=ctx.log,
                        )
                        if merged_cc_p:
                            cc_dep = deploy_custom_display_control_via_ssh(
                                host=resolved_ssh_host,
                                username=resolved_ssh_user,
                                password=resolved_ssh_password,
                                files={"js/customControl.js": merged_cc_p},
                                port=resolved_ssh_port,
                                remote_clinical_dir=resolved_remote_dir,
                                deployment_type=deploy_mode,
                                docker_container=docker_container,
                                verify_base_url=resolved_base_url or base_url or saved_rest_url or None,
                            )
                            ctx.artifacts["custom_control_ssh_deployment"] = cc_dep
                            ctx.log(
                                f"SSH customControl.js edit-lock deploy [{platform_label}] succeeded on "
                                f"{cc_dep['host']}:{cc_dep['remote_custom_dir']}"
                            )
                    except Exception as cc_exc:  # noqa: BLE001
                        ctx.log(f"WARNING: Could not deploy carried-over customControl.js edit-lock guard: {cc_exc}")
        elif source_mode == "ssh":
            ctx.log("SSH Dry-Run complete: remote server was NOT modified. Enable 'Deploy via SSH' to apply.")

        merged_items = []
        output_files = []
        if m_res.merged_app_path:
            merged_items.append({
                "name": "app.json",
                "path": f"legacy21_config_merge_{ctx.job_id}/merged/app.json",
            })
            output_files.append({"rel": "merged/app.json", "path": f"legacy21_config_merge_{ctx.job_id}/merged/app.json"})
        if m_res.merged_fc_path:
            merged_items.append({
                "name": "formConditions.js",
                "path": f"legacy21_config_merge_{ctx.job_id}/merged/formConditions.js",
            })
            output_files.append({"rel": "merged/formConditions.js", "path": f"legacy21_config_merge_{ctx.job_id}/merged/formConditions.js"})
        if getattr(m_res, "merged_skip_logics_path", None):
            merged_items.append({
                "name": "skipLogics.json",
                "path": f"legacy21_config_merge_{ctx.job_id}/merged/skipLogics.json",
            })
            output_files.append({"rel": "merged/skipLogics.json", "path": f"legacy21_config_merge_{ctx.job_id}/merged/skipLogics.json"})
        if m_res.report_path:
            merged_items.append({
                "name": "merge_report.csv",
                "path": f"legacy21_config_merge_{ctx.job_id}/merge_report.csv",
            })
            output_files.append({"rel": "merge_report.csv", "path": f"legacy21_config_merge_{ctx.job_id}/merge_report.csv"})
        if m_res.summary_path:
            merged_items.append({
                "name": "merge_summary.txt",
                "path": f"legacy21_config_merge_{ctx.job_id}/merge_summary.txt",
            })
            output_files.append({"rel": "merge_summary.txt", "path": f"legacy21_config_merge_{ctx.job_id}/merge_summary.txt"})

        backup_items = []
        if m_res.backup_app_path:
            backup_items.append({
                "name": "app.json",
                "path": f"legacy21_config_merge_{ctx.job_id}/backup/app.json",
            })
            output_files.append({"rel": "backup/app.json", "path": f"legacy21_config_merge_{ctx.job_id}/backup/app.json"})
        if m_res.backup_fc_path:
            backup_items.append({
                "name": "formConditions.js",
                "path": f"legacy21_config_merge_{ctx.job_id}/backup/formConditions.js",
            })
            output_files.append({"rel": "backup/formConditions.js", "path": f"legacy21_config_merge_{ctx.job_id}/backup/formConditions.js"})
        if getattr(m_res, "backup_skip_logics_path", None):
            backup_items.append({
                "name": "skipLogics.json",
                "path": f"legacy21_config_merge_{ctx.job_id}/backup/skipLogics.json",
            })
            output_files.append({"rel": "backup/skipLogics.json", "path": f"legacy21_config_merge_{ctx.job_id}/backup/skipLogics.json"})

        ctx.artifacts["merged_config_files"] = merged_items
        ctx.artifacts["backup_config_files"] = backup_items
        ctx.artifacts["output_files"] = output_files
        ctx.artifacts["merge_stats"] = {
            "source": m_res.source_description,
            "ui_existing_total": m_res.ui_existing_total,
            "ui_final_total": m_res.ui_final_total,
            "ui_added": m_res.ui_added,
            "ui_merged": m_res.ui_merged,
            "ui_unchanged": m_res.ui_unchanged,
            "rules_existing_count": m_res.rules_existing_count,
            "rules_imnid_count": m_res.rules_imnid_count,
            "rules_chained_count": m_res.rules_chained_count,
            "previous_imnid_replaced": m_res.previous_imnid_replaced,
        }

        zip_path = settings.exports_dir / f"bahmni_merged_config_{ctx.job_id}.zip"
        zip_directory(job_dest_dir, zip_path)

        if user_out_path:
            shutil.copytree(job_dest_dir, user_out_path, dirs_exist_ok=True)
            try:
                shutil.copy2(zip_path, user_out_path / zip_path.name)
            except Exception:
                pass
            ctx.log(f"Saved merged config bundle + ZIP to destination directory: {user_out_path}")

        ctx.set_result_file(str(zip_path))

        ssh_dep = ctx.artifacts.get("ssh_deployment") or {}
        done_msg = (
            f"Merged & deployed [{platform_label}] to {resolved_ssh_host}:{ssh_dep.get('remote_clinical_dir') or resolved_remote_dir} via SSH "
            f"(backup: {ssh_dep['remote_backup_dir']}). Hard-refresh Bahmni (Ctrl+Shift+R)."
            if ssh_dep.get("ok")
            else f"Local merge only (NOT deployed to Bahmni server) — {m_res.summary_line()}"
        )
        ctx.update_progress(progress=100, message=done_msg)
    except Exception as e:
        err_msg = f"Bahmni clinical config merge failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"


# ==============================================================================
# Helpers: Suspected Similar Forms Scan & Standalone Apply (already-integrated EMRs)
# ==============================================================================
def scan_similar_existing_forms_sync(
    *,
    folder: Optional[str] = None,
    export_file: Optional[str] = None,
    server_type: Optional[str] = "bahmni",
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> Dict[str, Any]:
    """Read-only scan comparing incoming CM-13 form names to live ``All Observation Templates``
    and active Form Builder ``/form`` entries (exact + generic fuzzy/token suspected matches)."""
    from backend.modules.concepts import bahmni_concept_importer as bci
    from backend.modules.concepts import bahmni_existing_forms as bef

    warnings: List[str] = []
    incoming_forms: List[str] = []
    if folder and str(folder).strip():
        resolved_folder = str(_resolve_uploaded_path(folder, "Concept folder or archive"))
        incoming_forms = bef.extract_top_level_form_names_from_folder(resolved_folder)

    conn = get_server_connection(server_type or "bahmni") or get_server_connection("bahmni")
    eff_url = normalize_container_url((base_url or "").strip() or (conn.get("base_url") if conn else "") or "")
    eff_user = (username or "").strip() or (conn.get("username") if conn else "") or ""
    eff_pass = (password or "").strip() or (conn.get("secret") if conn else "") or ""
    if not eff_url or not eff_user or not eff_pass:
        raise ValueError(
            "Bahmni/OpenMRS server URL, username, and password are required to scan existing forms "
            "(configure in Settings & Connections)."
        )

    api = bci.ApiClient(eff_url, eff_user, eff_pass, insecure=True)
    try:
        api.resolve_https_redirect()
        export = bci.ServerExport()
        if export_file and str(export_file).strip():
            ep = Path(export_file)
            if not ep.is_file():
                ep = _resolve_uploaded_file(export_file, "Server concept export CSV")
            try:
                export = bci.ServerExport.load(str(ep))
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Could not read export CSV for fast UUID lookup: {exc}")

        aot_obj, aot_err = bci.find_obs_templates_concept(api, export, bci.ALL_OBS_TEMPLATES_NAME)
        if aot_err and aot_obj is None:
            warnings.append(f"Could not inspect '{bci.ALL_OBS_TEMPLATES_NAME}': {aot_err}")
        fb_forms, fb_err = bef.fetch_active_form_builder_forms(api)
        if fb_err:
            warnings.append(f"Could not inspect Form Builder /form: {fb_err}")
    finally:
        api.close()

    classified = bef.find_similar_existing_forms(incoming_forms, aot_obj, fb_forms)
    obs_count = len((aot_obj or {}).get("setMembers") or []) if isinstance(aot_obj, dict) else 0
    return {
        "incoming_forms": incoming_forms,
        "exact_matches": classified["exact_matches"],
        "suspected_matches": classified["suspected_matches"],
        "all_existing_forms": classified["all_existing_forms"],
        "obs_templates_count": obs_count,
        "form_builder_count": len(fb_forms),
        "warnings": warnings,
    }


def run_legacy21_apply_existing_forms_worker(
    ctx: JobContext,
    policy: str = "readonly_ui",
    selected_forms: Optional[List[Dict[str, Any]]] = None,
    server_type: Optional[str] = "bahmni",
    deployment_type: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    output_dir: Optional[str] = None,
    deploy_configs_ssh: bool = True,
    ssh_host: Optional[str] = None,
    ssh_port: Optional[int] = None,
    ssh_user: Optional[str] = None,
    ssh_password: Optional[str] = None,
    ssh_remote_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
):
    """Apply Option A (``readonly_ui``) or Option B (``archive_dashboard``) directly to
    user-selected existing EMR forms WITHOUT importing concepts or creating duplicates."""
    from backend.modules.concepts import bahmni_concept_importer as bci
    from backend.modules.concepts import bahmni_existing_forms as bef
    from backend.modules.concepts.bahmni_ssh_deployer import (
        DEFAULT_CLINICAL_DIR,
        DEFAULT_DOCKER_DIR,
        deploy_clinical_files_via_ssh,
        deploy_configs_via_ssh,
        deploy_custom_display_control_via_ssh,
        fetch_clinical_files_via_ssh,
        fetch_configs_via_ssh,
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_target,
        sanitize_remote_dir_for_mode,
    )
    from backend.modules.concepts.bahmni_tabular_importer import merge_dashboard_json

    eff_policy = bef.normalize_existing_form_policy(policy)
    if eff_policy == "keep":
        raise ValueError("Choose Option A (readonly_ui) or Option B (archive_dashboard) to apply to existing forms.")

    matches = bef.parse_extra_existing_form_matches(selected_forms or [])
    if not matches:
        raise ValueError("No existing forms selected. Scan and tick at least one form first.")

    job_dest_dir = settings.exports_dir / f"legacy21_existing_forms_{ctx.job_id}"
    config_dir = job_dest_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    user_out_path = _resolve_user_output_dir(output_dir, ctx)

    saved_ssh = get_server_connection("bahmni_ssh")
    deploy_mode = normalize_deployment_type(
        deployment_type,
        ssh_url=(ssh_host or (saved_ssh.get("base_url") if saved_ssh else "")),
        remote_dir=ssh_remote_dir,
    )
    is_docker_mode = deploy_mode in ("docker", "windows_docker")
    platform_label = (
        "Windows Docker"
        if deploy_mode == "windows_docker"
        else ("Ubuntu Docker" if deploy_mode == "docker" else "CentOS Bare-Metal")
    )
    eff_default_dir = DEFAULT_DOCKER_DIR if is_docker_mode else DEFAULT_CLINICAL_DIR
    default_ssh_user = "Administrator" if deploy_mode == "windows_docker" else "root"

    conn = get_server_connection(server_type or "bahmni") or get_server_connection("bahmni")
    eff_url = normalize_container_url((base_url or "").strip() or (conn.get("base_url") if conn else "") or "")
    eff_user = (username or "").strip() or (conn.get("username") if conn else "") or ""
    eff_pass = (password or "").strip() or (conn.get("secret") if conn else "") or ""

    ctx.log(
        f"Starting standalone existing-forms update ({eff_policy}, {len(matches)} selected form(s), "
        f"NO concept import / NO duplicates, {platform_label})..."
    )
    ctx.update_progress(progress=15, message=f"Preparing {len(matches)} selected existing form(s)...")

    action_rows: List[Dict[str, str]] = []
    backup_payload: Optional[Dict[str, Any]] = None
    if eff_policy == "archive_dashboard":
        if not eff_url or not eff_user or not eff_pass:
            raise ValueError("Bahmni/OpenMRS server credentials are required for Archive & Dashboard mode.")
        api = bci.ApiClient(eff_url, eff_user, eff_pass, insecure=True)
        try:
            api.resolve_https_redirect()
            aot_obj, aot_err = bci.find_obs_templates_concept(api, bci.ServerExport(), bci.ALL_OBS_TEMPLATES_NAME)
            if aot_err and aot_obj is None:
                ctx.log(f"WARNING: Could not inspect '{bci.ALL_OBS_TEMPLATES_NAME}': {aot_err}")
            ctx.update_progress(progress=40, message="Archiving selected existing forms with backup...")
            action_rows, backup_payload = bef.apply_archive_existing_forms(api, aot_obj, matches, say=ctx.log)
        finally:
            api.close()
    else:
        for m in matches:
            action_rows.append({
                "source": m.source,
                "existing_name": m.name,
                "existing_uuid": m.uuid,
                "replacement_name": m.replacement_name,
                "replacement_uuid": m.replacement_uuid,
                "action": "LOCK_READONLY_UI",
                "detail": "Kept published in Patient Chart; queued for read-only UI guard",
            })

    bef.write_existing_forms_artifacts(str(job_dest_dir), eff_policy, matches, action_rows, backup_payload=backup_payload)

    if deploy_configs_ssh:
        eff_ssh_host, saved_port, saved_rdir = parse_ssh_target(
            ssh_host or (saved_ssh.get("base_url") if saved_ssh else ""),
            fallback_url=eff_url or None,
            default_dir=eff_default_dir,
        )
        eff_ssh_port = int(ssh_port or saved_port or 22)
        eff_ssh_remote_dir = sanitize_remote_dir_for_mode(
            (ssh_remote_dir or "").strip() or saved_rdir or eff_default_dir,
            deploy_mode,
            default_dir=eff_default_dir,
        )
        eff_ssh_user = (ssh_user or "").strip() or (saved_ssh.get("username") if saved_ssh else "") or default_ssh_user
        eff_ssh_password = ssh_password or (saved_ssh.get("secret") if saved_ssh else "") or ""
        local_win = is_local_windows_docker(
            eff_ssh_host,
            deploy_mode,
            ssh_url=ssh_host or (saved_ssh.get("base_url") if saved_ssh else ""),
            remote_dir=eff_ssh_remote_dir,
        )
        if not eff_ssh_host or (not eff_ssh_password and not local_win):
            ctx.log("WARNING: SSH credentials not configured; generated config files were saved locally only.")
        elif eff_policy == "readonly_ui":
            ctx.update_progress(progress=65, message="Fetching & merging formConditions.js + customControl.js...")
            _, ex_fc_text, ssh_warns = fetch_configs_via_ssh(
                host=eff_ssh_host,
                username=eff_ssh_user,
                password=eff_ssh_password,
                port=eff_ssh_port,
                remote_clinical_dir=eff_ssh_remote_dir,
                deployment_type=deploy_mode,
                docker_container=docker_container,
            )
            for sw in ssh_warns:
                ctx.log(f"WARNING (SSH fetch): {sw}")
            ro_entries = [m.to_readonly_entry() for m in matches]
            if ex_fc_text is not None:
                bak_fc = config_dir / "backup" / "formConditions.js"
                bak_fc.parent.mkdir(parents=True, exist_ok=True)
                bak_fc.write_text(ex_fc_text, encoding="utf-8")
            updated_fc, merged_list = bef.merge_readonly_forms_into_fc(ex_fc_text or "Bahmni.ConceptSet.FormConditions.rules = {};\n", ro_entries)
            merged_fc_p = config_dir / "merged" / "formConditions.js"
            merged_fc_p.parent.mkdir(parents=True, exist_ok=True)
            merged_fc_p.write_text(updated_fc, encoding="utf-8")
            if ex_fc_text is not None:
                dep = deploy_configs_via_ssh(
                    host=eff_ssh_host,
                    username=eff_ssh_user,
                    password=eff_ssh_password,
                    merged_app_path=None,
                    merged_fc_path=str(merged_fc_p),
                    port=eff_ssh_port,
                    remote_clinical_dir=eff_ssh_remote_dir,
                    deployment_type=deploy_mode,
                    docker_container=docker_container,
                    verify_base_url=eff_url or None,
                )
                ctx.artifacts["ssh_deployment"] = dep
                ctx.log(
                    f"Deployed read-only UI guard for {len(merged_list)} form(s) into formConditions.js "
                    f"| remote backup: {dep['remote_backup_dir']}"
                )
            else:
                ctx.log(
                    "WARNING: Could not read existing formConditions.js over SSH; refused to overwrite live file. "
                    "Merged guard saved locally in config/merged/formConditions.js."
                )
            merged_cc_p = _prepare_safe_custom_control_js(
                ro_entries=ro_entries,
                config_dir=config_dir,
                eff_ssh_host=eff_ssh_host,
                eff_ssh_user=eff_ssh_user,
                eff_ssh_password=eff_ssh_password,
                eff_ssh_port=eff_ssh_port,
                eff_ssh_remote_dir=eff_ssh_remote_dir,
                deploy_mode=deploy_mode,
                docker_container=docker_container,
                base_url=eff_url or None,
                log_fn=ctx.log,
            )
            if merged_cc_p:
                cc_dep = deploy_custom_display_control_via_ssh(
                    host=eff_ssh_host,
                    username=eff_ssh_user,
                    password=eff_ssh_password,
                    files={"js/customControl.js": merged_cc_p},
                    port=eff_ssh_port,
                    remote_clinical_dir=eff_ssh_remote_dir,
                    deployment_type=deploy_mode,
                    docker_container=docker_container,
                    verify_base_url=eff_url or None,
                )
                ctx.artifacts["custom_control_ssh_deployment"] = cc_dep
                ctx.log(
                    f"Deployed formsTableDirective edit-lock guard to customControl.js | "
                    f"remote backup: {cc_dep['remote_backup_dir']}"
                )
        else:
            ctx.update_progress(progress=65, message="Fetching & merging archived history into dashboard.json...")
            fetched_dash, dash_warns = fetch_clinical_files_via_ssh(
                host=eff_ssh_host,
                username=eff_ssh_user,
                password=eff_ssh_password,
                filenames=("dashboard.json",),
                port=eff_ssh_port,
                remote_clinical_dir=eff_ssh_remote_dir,
                deployment_type=deploy_mode,
                docker_container=docker_container,
            )
            for dw in dash_warns:
                ctx.log(f"WARNING (dashboard fetch): {dw}")
            ex_dash_text = fetched_dash.get("dashboard.json")
            if ex_dash_text is not None:
                bak_dash = config_dir / "backup" / "dashboard.json"
                bak_dash.parent.mkdir(parents=True, exist_ok=True)
                bak_dash.write_text(ex_dash_text, encoding="utf-8")
                sections = bef.build_archived_dashboard_sections(matches, existing_dashboard_text=ex_dash_text)
                m_dash_txt, _, d_stats = merge_dashboard_json(ex_dash_text, sections, tab_placement="general")
                m_dash_file = config_dir / "merged" / "dashboard.json"
                m_dash_file.parent.mkdir(parents=True, exist_ok=True)
                m_dash_file.write_text(m_dash_txt, encoding="utf-8")
                d_dep = deploy_clinical_files_via_ssh(
                    host=eff_ssh_host,
                    username=eff_ssh_user,
                    password=eff_ssh_password,
                    files={"dashboard.json": str(m_dash_file)},
                    port=eff_ssh_port,
                    remote_clinical_dir=eff_ssh_remote_dir,
                    deployment_type=deploy_mode,
                    docker_container=docker_container,
                    verify_base_url=eff_url or None,
                )
                ctx.artifacts["dashboard_ssh_deployment"] = d_dep
                ctx.log(
                    f"Deployed {len(sections)} archived history section(s) to dashboard.json "
                    f"(added={d_stats.get('added', 0)}, updated={d_stats.get('updated', 0)}) | "
                    f"remote backup: {d_dep['remote_backup_dir']}"
                )
            else:
                ctx.log(
                    "WARNING: Could not read existing dashboard.json over SSH; "
                    "archived section definitions saved in config/existing_forms_dashboard_sections.json."
                )
    elif eff_policy == "readonly_ui":
        ro_entries = [m.to_readonly_entry() for m in matches]
        fc_txt, _ = bef.merge_readonly_forms_into_fc("Bahmni.ConceptSet.FormConditions.rules = {};\n", ro_entries)
        (config_dir / "merged").mkdir(parents=True, exist_ok=True)
        (config_dir / "merged" / "formConditions.js").write_text(fc_txt, encoding="utf-8")
        cc_snip, _ = bef.merge_readonly_forms_into_custom_control_js("", ro_entries)
        (config_dir / "readonly_customControl_snippet.js").write_text(cc_snip, encoding="utf-8")

    zip_name = f"legacy21_existing_forms_{ctx.job_id}.zip"
    zip_path = settings.exports_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(job_dest_dir.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(job_dest_dir))
    output_files = [zip_name]
    if user_out_path:
        try:
            user_out_path.mkdir(parents=True, exist_ok=True)
            shutil.copy2(zip_path, user_out_path / zip_name)
        except Exception as exc:  # noqa: BLE001
            ctx.log(f"WARNING: Could not copy ZIP to {user_out_path}: {exc}")

    ctx.artifacts["output_files"] = output_files
    ctx.set_result_file(str(zip_path))
    ctx.update_progress(
        progress=100,
        message=f"Applied '{eff_policy}' to {len(matches)} selected existing form(s) (no concepts imported).",
    )


# ==============================================================================
# Helpers & Worker: Unlock Read-Only Forms (CM-21: reverse of Option A)
# ==============================================================================
def _fetch_text_via_http(url: str, timeout: int = 8) -> Tuple[Optional[str], Optional[str]]:
    """Read-only HTTP(S) GET for Bahmni config files (ignores self-signed certs)."""
    import ssl
    import urllib.error
    import urllib.request

    ssl_ctx = ssl._create_unverified_context()
    try:
        req = urllib.request.Request(url, method="GET", headers={"Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
            raw = resp.read()
            return raw.decode("utf-8-sig", errors="replace"), None
    except urllib.error.HTTPError as he:
        if he.code == 404:
            return None, None
        return None, f"HTTP {he.code} fetching {url}"
    except Exception as exc:  # noqa: BLE001
        return None, f"{url}: {exc}"


def _derive_bahmni_config_http_urls(base_url: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    if not base_url:
        return None, None
    import urllib.parse

    parsed = urllib.parse.urlparse(normalize_container_url(base_url))
    if not parsed.netloc:
        return None, None
    scheme = parsed.scheme or "https"
    root = f"{scheme}://{parsed.netloc}/bahmni_config/openmrs/apps"
    return (
        f"{root}/clinical/formConditions.js",
        f"{root}/customDisplayControl/js/customControl.js",
    )


def _fetch_live_readonly_config_texts(
    *,
    server_type: Optional[str],
    deployment_type: Optional[str],
    base_url: Optional[str],
    ssh_host: Optional[str],
    ssh_port: Optional[int],
    ssh_user: Optional[str],
    ssh_password: Optional[str],
    ssh_remote_dir: Optional[str],
    docker_container: Optional[str],
    allow_http_fallback: bool = True,
) -> Dict[str, Any]:
    from backend.modules.concepts.bahmni_ssh_deployer import (
        DEFAULT_CLINICAL_DIR,
        DEFAULT_DOCKER_DIR,
        fetch_configs_via_ssh,
        fetch_custom_display_control_via_ssh,
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_target,
        sanitize_remote_dir_for_mode,
    )

    saved_ssh = get_server_connection("bahmni_ssh")
    conn = get_server_connection(server_type or "bahmni") or get_server_connection("bahmni")
    eff_base_url = (base_url or "").strip() or (conn.get("base_url") if conn else "") or ""

    deploy_mode = normalize_deployment_type(
        deployment_type,
        ssh_url=(ssh_host or (saved_ssh.get("base_url") if saved_ssh else "")),
        remote_dir=ssh_remote_dir,
    )
    is_docker_mode = deploy_mode in ("docker", "windows_docker")
    eff_default_dir = DEFAULT_DOCKER_DIR if is_docker_mode else DEFAULT_CLINICAL_DIR
    default_ssh_user = "Administrator" if deploy_mode == "windows_docker" else "root"

    eff_ssh_host, saved_port, saved_rdir = parse_ssh_target(
        ssh_host or (saved_ssh.get("base_url") if saved_ssh else ""),
        fallback_url=eff_base_url or None,
        default_dir=eff_default_dir,
    )
    eff_ssh_port = int(ssh_port or saved_port or 22)
    eff_ssh_remote_dir = sanitize_remote_dir_for_mode(
        (ssh_remote_dir or "").strip() or saved_rdir or eff_default_dir,
        deploy_mode,
        default_dir=eff_default_dir,
    )
    eff_ssh_user = (ssh_user or "").strip() or (saved_ssh.get("username") if saved_ssh else "") or default_ssh_user
    eff_ssh_password = ssh_password or (saved_ssh.get("secret") if saved_ssh else "") or ""
    local_win = is_local_windows_docker(
        eff_ssh_host,
        deploy_mode,
        ssh_url=ssh_host or (saved_ssh.get("base_url") if saved_ssh else ""),
        remote_dir=eff_ssh_remote_dir,
    )
    ssh_available = bool(eff_ssh_host and (eff_ssh_password or local_win))

    warnings: List[str] = []
    fc_text: Optional[str] = None
    cc_text: Optional[str] = None
    source_used = "ssh"

    if ssh_available:
        try:
            _, fc_text, fc_warns = fetch_configs_via_ssh(
                host=eff_ssh_host,
                username=eff_ssh_user,
                password=eff_ssh_password,
                port=eff_ssh_port,
                remote_clinical_dir=eff_ssh_remote_dir,
                deployment_type=deploy_mode,
                docker_container=docker_container,
            )
            warnings.extend(fc_warns)
            cdc_fetched, cdc_warns = fetch_custom_display_control_via_ssh(
                host=eff_ssh_host,
                username=eff_ssh_user,
                password=eff_ssh_password,
                relpaths=("js/customControl.js",),
                port=eff_ssh_port,
                remote_clinical_dir=eff_ssh_remote_dir,
                deployment_type=deploy_mode,
                docker_container=docker_container,
            )
            warnings.extend(cdc_warns)
            cc_text = cdc_fetched.get("js/customControl.js")
        except Exception as ssh_exc:  # noqa: BLE001
            warnings.append(f"SSH fetch failed ({ssh_exc}).")
            if not allow_http_fallback:
                raise

    if fc_text is None and cc_text is None and allow_http_fallback and eff_base_url:
        fc_url, cc_url = _derive_bahmni_config_http_urls(eff_base_url)
        if fc_url:
            h_fc, e_fc = _fetch_text_via_http(fc_url)
            if h_fc is None and fc_url.startswith("https://"):
                h_fc, e_fc = _fetch_text_via_http("http://" + fc_url[len("https://"):])
            if e_fc:
                warnings.append(e_fc)
            fc_text = h_fc
        if cc_url:
            h_cc, e_cc = _fetch_text_via_http(cc_url)
            if h_cc is None and cc_url.startswith("https://"):
                h_cc, e_cc = _fetch_text_via_http("http://" + cc_url[len("https://"):])
            if e_cc:
                warnings.append(e_cc)
            cc_text = h_cc
        if fc_text is not None or cc_text is not None:
            source_used = "http"

    if fc_text is None and cc_text is None:
        if not ssh_available and not eff_base_url:
            raise ValueError(
                "Configure 'Bahmni Server (SSH)' or 'Bahmni' connection in Settings & Connections "
                "before fetching read-only forms."
            )
        detail = "; ".join(warnings) or "Could not read formConditions.js or customControl.js from server."
        raise ValueError(detail)

    return {
        "fc_text": fc_text,
        "cc_text": cc_text,
        "source": source_used,
        "ssh_available": ssh_available,
        "warnings": warnings,
        "deploy_mode": deploy_mode,
        "ssh_host": eff_ssh_host,
        "ssh_port": eff_ssh_port,
        "ssh_user": eff_ssh_user,
        "ssh_password": eff_ssh_password,
        "ssh_remote_dir": eff_ssh_remote_dir,
        "base_url": eff_base_url,
    }


def fetch_readonly_forms_sync(
    *,
    server_type: Optional[str] = "bahmni",
    deployment_type: Optional[str] = None,
    base_url: Optional[str] = None,
    ssh_host: Optional[str] = None,
    ssh_port: Optional[int] = None,
    ssh_user: Optional[str] = None,
    ssh_password: Optional[str] = None,
    ssh_remote_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Dict[str, Any]:
    """Read-only fetch listing all forms locked by CM-13 Option A on the target Bahmni server."""
    from backend.modules.concepts import bahmni_existing_forms as bef

    fetched = _fetch_live_readonly_config_texts(
        server_type=server_type,
        deployment_type=deployment_type,
        base_url=base_url,
        ssh_host=ssh_host,
        ssh_port=ssh_port,
        ssh_user=ssh_user,
        ssh_password=ssh_password,
        ssh_remote_dir=ssh_remote_dir,
        docker_container=docker_container,
        allow_http_fallback=True,
    )
    fc_text = fetched["fc_text"]
    cc_text = fetched["cc_text"]
    locked = bef.collect_readonly_forms_from_texts(fc_text, cc_text)
    lock_after_hours = bef.detect_lock_after_hours_forms(cc_text)
    sources_checked = [
        name
        for name, txt in (("formConditions.js", fc_text), ("customControl.js", cc_text))
        if txt is not None
    ]
    return {
        "locked_forms": locked,
        "count": len(locked),
        "source": fetched["source"],
        "sources_checked": sources_checked,
        "ssh_available": fetched["ssh_available"],
        "lock_after_hours_forms": lock_after_hours,
        "warnings": fetched["warnings"],
    }


def run_legacy21_unlock_readonly_forms_worker(
    ctx: JobContext,
    selected_forms: Optional[List[Dict[str, Any]]] = None,
    unlock_all: bool = False,
    server_type: Optional[str] = "bahmni",
    deployment_type: Optional[str] = None,
    base_url: Optional[str] = None,
    output_dir: Optional[str] = None,
    deploy_configs_ssh: bool = True,
    ssh_host: Optional[str] = None,
    ssh_port: Optional[int] = None,
    ssh_user: Optional[str] = None,
    ssh_password: Optional[str] = None,
    ssh_remote_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
):
    """Remove selected (or all) CM-13 Option A read-only form locks from ``formConditions.js``
    and ``customControl.js`` so those forms allow new data entry and editing again.

    Preserves all remaining locked forms, all hospital rules, all IMNID skip logic, and all
    custom display controls. Saves local and remote backups before deploying.
    """
    from backend.modules.concepts import bahmni_existing_forms as bef
    from backend.modules.concepts.bahmni_ssh_deployer import (
        deploy_configs_via_ssh,
        deploy_custom_display_control_via_ssh,
    )

    if not unlock_all and not selected_forms:
        raise ValueError("Fetch read-only forms and tick at least one form to unlock.")

    job_dest_dir = settings.exports_dir / f"legacy21_unlock_readonly_{ctx.job_id}"
    config_dir = job_dest_dir / "config"
    backup_dir = config_dir / "backup"
    merged_dir = config_dir / "merged"
    config_dir.mkdir(parents=True, exist_ok=True)
    user_out_path = _resolve_user_output_dir(output_dir, ctx)

    ctx.update_progress(progress=15, message="Fetching live formConditions.js & customControl.js...")
    fetched = _fetch_live_readonly_config_texts(
        server_type=server_type,
        deployment_type=deployment_type,
        base_url=base_url,
        ssh_host=ssh_host,
        ssh_port=ssh_port,
        ssh_user=ssh_user,
        ssh_password=ssh_password,
        ssh_remote_dir=ssh_remote_dir,
        docker_container=docker_container,
        allow_http_fallback=not deploy_configs_ssh,
    )
    for fw in fetched["warnings"]:
        ctx.log(f"WARNING (fetch): {fw}")

    deploy_mode = fetched["deploy_mode"]
    platform_label = (
        "Windows Docker"
        if deploy_mode == "windows_docker"
        else ("Ubuntu Docker" if deploy_mode == "docker" else "CentOS Bare-Metal")
    )
    fc_text = fetched["fc_text"]
    cc_text = fetched["cc_text"]
    ctx.log(
        f"Loaded live configs via {fetched['source'].upper()} [{platform_label}]: "
        f"formConditions.js={'yes' if fc_text is not None else 'no'}, "
        f"customControl.js={'yes' if cc_text is not None else 'no'}."
    )

    if deploy_configs_ssh and fetched["source"] != "ssh":
        raise RuntimeError(
            "Refusing to overwrite live hospital files without a direct SSH read. "
            "Configure Bahmni Server (SSH) in Settings & Connections, or disable SSH deploy for preview ZIP."
        )

    fc_entries = bef.extract_readonly_forms_entries(fc_text)
    cc_entries = bef.extract_readonly_forms_entries(cc_text)
    all_locked = bef.collect_readonly_forms_from_texts(fc_text, cc_text)
    if not all_locked:
        raise ValueError("No IMNID read-only locked forms were found on this server.")

    targets = all_locked if unlock_all else list(selected_forms or [])
    fc_remaining, fc_removed = bef.remove_readonly_forms_entries(fc_entries, targets)
    cc_remaining, cc_removed = bef.remove_readonly_forms_entries(cc_entries, targets)

    if not fc_removed and not cc_removed:
        raise ValueError("None of the selected forms matched currently locked entries on this server.")

    ctx.update_progress(progress=45, message="Preparing unlocked clinical config files...")
    merged_fc_p: Optional[str] = None
    merged_cc_p: Optional[str] = None
    if fc_removed and fc_text is not None:
        backup_dir.mkdir(parents=True, exist_ok=True)
        merged_dir.mkdir(parents=True, exist_ok=True)
        (backup_dir / "formConditions.js").write_text(fc_text, encoding="utf-8")
        new_fc_txt = bef.replace_readonly_forms_in_fc(fc_text, fc_remaining)
        fc_out = merged_dir / "formConditions.js"
        fc_out.write_text(new_fc_txt, encoding="utf-8")
        merged_fc_p = str(fc_out)
        ctx.log(
            f"Prepared formConditions.js: unlocked {len(fc_removed)} form(s), "
            f"{len(fc_remaining)} remain read-only."
        )
    if cc_removed and cc_text is not None:
        backup_dir.mkdir(parents=True, exist_ok=True)
        merged_dir.mkdir(parents=True, exist_ok=True)
        (backup_dir / "customControl.js").write_text(cc_text, encoding="utf-8")
        new_cc_txt = bef.replace_readonly_forms_in_custom_control_js(cc_text, cc_remaining)
        cc_out = merged_dir / "customControl.js"
        cc_out.write_text(new_cc_txt, encoding="utf-8")
        merged_cc_p = str(cc_out)
        ctx.log(
            f"Prepared customControl.js: unlocked {len(cc_removed)} form(s), "
            f"{len(cc_remaining)} remain read-only."
        )

    # Write CSV report of unlocked forms
    report_csv = job_dest_dir / "unlocked_forms_report.csv"
    with report_csv.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "source", "form_name", "form_uuid", "previous_replacement", "action"])
        for row in fc_removed:
            w.writerow(["formConditions.js", row["source"], row["name"], row["uuid"], row["replacement"], "UNLOCKED"])
        for row in cc_removed:
            w.writerow(["customControl.js", row["source"], row["name"], row["uuid"], row["replacement"], "UNLOCKED"])

    # Deploy over SSH when requested (backs up remotely & validates JS syntax before overwrite)
    if deploy_configs_ssh and fetched["ssh_available"]:
        verify_url = fetched["base_url"] or None
        if merged_fc_p:
            ctx.update_progress(progress=72, message="Deploying unlocked formConditions.js via SSH...")
            dep = deploy_configs_via_ssh(
                host=fetched["ssh_host"],
                username=fetched["ssh_user"],
                password=fetched["ssh_password"],
                merged_app_path=None,
                merged_fc_path=merged_fc_p,
                port=fetched["ssh_port"],
                remote_clinical_dir=fetched["ssh_remote_dir"],
                deployment_type=deploy_mode,
                docker_container=docker_container,
                verify_base_url=verify_url,
            )
            ctx.artifacts["ssh_deployment"] = dep
            ctx.log(
                f"Deployed unlocked formConditions.js [{platform_label}] to {dep['host']}:{dep['remote_clinical_dir']} "
                f"| remote backup: {dep['remote_backup_dir']}"
            )
        if merged_cc_p:
            ctx.update_progress(progress=86, message="Deploying unlocked customControl.js via SSH...")
            cc_dep = deploy_custom_display_control_via_ssh(
                host=fetched["ssh_host"],
                username=fetched["ssh_user"],
                password=fetched["ssh_password"],
                files={"js/customControl.js": merged_cc_p},
                port=fetched["ssh_port"],
                remote_clinical_dir=fetched["ssh_remote_dir"],
                deployment_type=deploy_mode,
                docker_container=docker_container,
                verify_base_url=verify_url,
            )
            ctx.artifacts["custom_control_ssh_deployment"] = cc_dep
            if not ctx.artifacts.get("ssh_deployment"):
                ctx.artifacts["ssh_deployment"] = cc_dep
            ctx.log(
                f"Deployed unlocked customControl.js [{platform_label}] to {cc_dep['host']}:{cc_dep['remote_custom_dir']} "
                f"| remote backup: {cc_dep['remote_backup_dir']}"
            )
        ctx.log("Hard-refresh Bahmni Clinical Consultation (Ctrl+Shift+R) to confirm unlocked forms allow data entry & editing.")
    else:
        ctx.log("SSH auto-deploy disabled; unlocked files saved inside output ZIP for review/manual deployment.")

    # Surface file lists for download cards & auto-save
    merged_meta = [
        {"name": f.name, "path": f"legacy21_unlock_readonly_{ctx.job_id}/config/merged/{f.name}"}
        for f in sorted(merged_dir.glob("*")) if f.is_file()
    ] if merged_dir.is_dir() else []
    backup_meta = [
        {"name": f.name, "path": f"legacy21_unlock_readonly_{ctx.job_id}/config/backup/{f.name}"}
        for f in sorted(backup_dir.glob("*")) if f.is_file()
    ] if backup_dir.is_dir() else []
    if merged_meta:
        ctx.artifacts["merged_config_files"] = merged_meta
    if backup_meta:
        ctx.artifacts["backup_config_files"] = backup_meta

    zip_name = f"legacy21_unlock_readonly_{ctx.job_id}.zip"
    zip_path = settings.exports_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(job_dest_dir.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(job_dest_dir))
    output_files = [
        {"name": zip_name, "rel": zip_name, "path": zip_name},
        *[{"name": f["name"], "rel": f"config/merged/{f['name']}", "path": f["path"]} for f in merged_meta],
        *[{"name": f["name"], "rel": f"config/backup/{f['name']}", "path": f["path"]} for f in backup_meta],
    ]
    if user_out_path:
        try:
            user_out_path.mkdir(parents=True, exist_ok=True)
            shutil.copy2(zip_path, user_out_path / zip_name)
        except Exception as exc:  # noqa: BLE001
            ctx.log(f"WARNING: Could not copy ZIP to {user_out_path}: {exc}")

    unique_unlocked = {(r["name"].lower(), r["uuid"].lower()) for r in (fc_removed + cc_removed)}
    ctx.artifacts["output_files"] = output_files
    ctx.set_result_file(str(zip_path))
    ctx.update_progress(
        progress=100,
        message=f"Unlocked {len(unique_unlocked)} read-only form(s) ({'deployed via SSH' if deploy_configs_ssh else 'preview ZIP generated'}).",
    )


# ==============================================================================
# Worker: Bahmni 0.93 Tabular Form & Dashboard Importer (CM-17)
# ==============================================================================
def run_legacy21_tabular_import_worker(
    ctx: JobContext,
    folder: str,
    export_file: Optional[str] = None,
    apply: bool = False,
    config_only: bool = False,
    server_type: Optional[str] = "bahmni",
    deployment_type: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    output_dir: Optional[str] = None,
    strict_set_check: bool = False,
    add_to_obs_templates: bool = True,
    auto_allow_decimal: bool = True,
    table_widget_mode: str = "interactive_html",
    dashboard_tab_placement: str = "observations",
    dedicated_tab_title: Optional[str] = None,
    enable_native_tabular_obs: bool = True,
    publish_forms2: bool = True,
    deploy_configs_ssh: bool = True,
    delay_ms: int = 200,
    batch_size: int = 100,
    max_latency_ms: Optional[int] = None,
    ssh_host: Optional[str] = None,
    ssh_port: Optional[int] = None,
    ssh_user: Optional[str] = None,
    ssh_password: Optional[str] = None,
    ssh_remote_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
):
    from backend.modules.concepts.bahmni_ssh_deployer import (
        DEFAULT_CLINICAL_DIR,
        DEFAULT_DOCKER_DIR,
        deploy_clinical_files_via_ssh,
        deploy_custom_display_control_via_ssh,
        fetch_clinical_files_via_ssh,
        fetch_custom_display_control_via_ssh,
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_target,
        sanitize_remote_dir_for_mode,
    )
    from backend.modules.concepts.bahmni_tabular_importer import run_tabular_import

    saved_ssh_preview = get_server_connection("bahmni_ssh")
    deploy_mode = normalize_deployment_type(
        deployment_type,
        ssh_url=(ssh_host or (saved_ssh_preview.get("base_url") if saved_ssh_preview else "")),
        remote_dir=ssh_remote_dir,
    )
    is_docker_mode = deploy_mode in ("docker", "windows_docker")
    platform_label = (
        "Windows Docker"
        if deploy_mode == "windows_docker"
        else ("Ubuntu Docker" if deploy_mode == "docker" else "CentOS Bare-Metal")
    )

    action_label = "Live Apply" if apply else "Dry-Run Plan"
    scope_label = "Table Configs Only" if config_only else "Full Import (Concepts + Table View)"
    ctx.log(
        f"Starting CM-17 Tabular Form & Dashboard Importer "
        f"({action_label}, {scope_label}, {platform_label}, widget={table_widget_mode}, tab={dashboard_tab_placement})..."
    )

    job_dest_dir = settings.exports_dir / f"legacy21_tabular_{ctx.job_id}"
    job_dest_dir.mkdir(parents=True, exist_ok=True)
    user_out_path = _resolve_user_output_dir(output_dir, ctx)

    try:
        # 1. Resolve package ZIP or folder
        raw_folder = str(folder or "").strip()
        if raw_folder.startswith("[Local Folder]"):
            clean_name = raw_folder[len("[Local Folder]"):].strip()
        else:
            clean_name = raw_folder

        folder_candidate = Path(clean_name)
        if not folder_candidate.exists():
            for cand in [
                settings.uploads_dir / clean_name,
                settings.exports_dir / clean_name,
                Path(clean_name).resolve(),
            ]:
                if cand.exists():
                    folder_candidate = cand
                    break

        if not folder_candidate.exists():
            raise ValueError(f"Tabular form package folder or ZIP archive not found: {folder}")

        if folder_candidate.is_file() and folder_candidate.suffix.lower() == ".zip":
            extract_dir = job_dest_dir / "unpacked_package"
            extract_dir.mkdir(parents=True, exist_ok=True)
            ctx.log(f"Unpacking tabular form ZIP archive: {folder_candidate.name}...")
            with zipfile.ZipFile(folder_candidate, "r") as zf:
                zf.extractall(extract_dir)
            folder_candidate = extract_dir

        # 2. Resolve optional server concept snapshot CSV (only when supplied, never silently reusing stale exports)
        export_csv_path: Optional[str] = None
        if not config_only and (export_file or "").strip():
            raw_exp = str(export_file).strip()
            exp_cand = Path(raw_exp)
            if not exp_cand.exists():
                for cand in [
                    settings.uploads_dir / raw_exp,
                    settings.exports_dir / raw_exp,
                    Path(raw_exp).resolve(),
                ]:
                    if cand.exists() and cand.is_file():
                        exp_cand = cand
                        break
            if exp_cand.exists() and exp_cand.is_file():
                export_csv_path = str(exp_cand)
            else:
                raise ValueError(f"Server concepts snapshot CSV not found: {export_file}")

        # 3. Resolve OpenMRS / Bahmni REST URL & credentials
        explicit_base_url_cm17 = (base_url or "").strip()
        saved_rest_url_cm17 = ""
        target_sys = server_type or "bahmni"
        conn = (
            get_server_connection(target_sys)
            or get_server_connection("bahmni")
            or get_server_connection("openmrs")
        )
        if conn:
            saved_rest_url_cm17 = (conn.get("base_url") or "").strip()
            base_url = base_url or conn.get("base_url")
            username = username or conn.get("username")
            password = password or conn.get("secret")

        base_url = normalize_container_url(base_url or "https://172.16.75.128/openmrs")
        username = username or settings.BAHMNI_USERNAME or "superman"
        password = password or settings.BAHMNI_PASSWORD or "Admin123"
        if is_docker_mode:
            base_url = _resolve_docker_rest_url(base_url, username, password, log_fn=ctx.log)

        # 4. Pre-fetch existing hospital app.json & dashboard.json via SSH/Docker if configured
        from backend.modules.concepts.bahmni_ssh_deployer import (
            parse_ssh_host,
            sanitize_remote_dir_for_mode,
        )
        saved_ssh = get_server_connection("bahmni_ssh")
        eff_default_dir = DEFAULT_DOCKER_DIR if is_docker_mode else DEFAULT_CLINICAL_DIR
        saved_ssh_host, saved_ssh_port, saved_ssh_rdir = parse_ssh_target(
            saved_ssh.get("base_url") if saved_ssh else "",
            fallback_url=base_url,
            default_dir=eff_default_dir,
        )
        saved_ssh_rdir = sanitize_remote_dir_for_mode(saved_ssh_rdir, deploy_mode, default_dir=eff_default_dir)
        if (ssh_host or "").strip():
            eff_ssh_host, parsed_port, parsed_rdir = parse_ssh_target(
                ssh_host, default_dir=saved_ssh_rdir or eff_default_dir
            )
            eff_ssh_port = int(ssh_port or parsed_port or saved_ssh_port or 22)
            eff_ssh_remote_dir = sanitize_remote_dir_for_mode(
                (ssh_remote_dir or "").strip() or parsed_rdir or saved_ssh_rdir or eff_default_dir,
                deploy_mode,
                default_dir=eff_default_dir,
            )
        else:
            override_host_17 = parse_ssh_host(explicit_base_url_cm17) if explicit_base_url_cm17 else ""
            saved_rest_host_17 = parse_ssh_host(saved_rest_url_cm17) if saved_rest_url_cm17 else ""
            if override_host_17 and override_host_17.lower() != saved_rest_host_17.lower():
                eff_ssh_host = override_host_17
            else:
                eff_ssh_host = saved_ssh_host
            eff_ssh_port = int(ssh_port or saved_ssh_port or 22)
            eff_ssh_remote_dir = sanitize_remote_dir_for_mode(
                (ssh_remote_dir or "").strip() or saved_ssh_rdir or eff_default_dir,
                deploy_mode,
                default_dir=eff_default_dir,
            )

        default_ssh_user = "Administrator" if deploy_mode == "windows_docker" else "root"
        eff_ssh_user = (ssh_user or "").strip() or (saved_ssh.get("username") if saved_ssh else "") or default_ssh_user
        eff_ssh_password = ssh_password or (saved_ssh.get("secret") if saved_ssh else "") or ""
        local_win_ssh = is_local_windows_docker(
            eff_ssh_host,
            deploy_mode,
            ssh_url=ssh_host or (saved_ssh.get("base_url") if saved_ssh else ""),
            remote_dir=eff_ssh_remote_dir,
        )
        ssh_available = bool(eff_ssh_host and (eff_ssh_password or local_win_ssh))

        existing_app_text: Optional[str] = None
        existing_dash_text: Optional[str] = None
        existing_fc_text: Optional[str] = None
        existing_cdc_js: Optional[str] = None
        config_source_desc = ""

        want_interactive_cdc = (table_widget_mode or "primary").strip().lower() in ("interactive_html", "interactive_both")

        if ssh_available and deploy_configs_ssh:
            try:
                ctx.update_progress(12, 100, f"Fetching existing app.json & dashboard.json via SSH [{platform_label}]...", log_update=False)
                fetched, ssh_warns = fetch_clinical_files_via_ssh(
                    host=eff_ssh_host,
                    username=eff_ssh_user,
                    password=eff_ssh_password,
                    filenames=("app.json", "dashboard.json", "formConditions.js"),
                    port=eff_ssh_port,
                    remote_clinical_dir=eff_ssh_remote_dir,
                    deployment_type=deploy_mode,
                    docker_container=docker_container,
                )
                for w_msg in ssh_warns:
                    ctx.log(f"WARNING (SSH fetch): {w_msg}")
                existing_app_text = fetched.get("app.json")
                existing_dash_text = fetched.get("dashboard.json")
                existing_fc_text = fetched.get("formConditions.js")
                if want_interactive_cdc:
                    try:
                        cdc_fetched, _ = fetch_custom_display_control_via_ssh(
                            host=eff_ssh_host,
                            username=eff_ssh_user,
                            password=eff_ssh_password,
                            relpaths=("js/customControl.js",),
                            port=eff_ssh_port,
                            remote_clinical_dir=eff_ssh_remote_dir,
                            deployment_type=deploy_mode,
                            docker_container=docker_container,
                        )
                        existing_cdc_js = cdc_fetched.get("js/customControl.js")
                    except Exception as cdc_f_exc:
                        ctx.log(f"NOTE: Could not pre-fetch existing customControl.js ({cdc_f_exc}); will create fresh customControl.js.")
                if existing_app_text is not None or existing_dash_text is not None:
                    config_source_desc = f"Fetched via SSH [{platform_label}] from {eff_ssh_user}@{eff_ssh_host}:{eff_ssh_remote_dir}"
                    ctx.log(
                        f"Fetched clinical configs via SSH: app.json={'yes' if existing_app_text else 'no'}, "
                        f"dashboard.json={'yes' if existing_dash_text else 'no'}"
                        + (f", customControl.js={'yes' if existing_cdc_js else 'new'}" if want_interactive_cdc else "")
                    )
            except Exception as f_exc:
                ctx.log(f"WARNING: SSH config pre-fetch failed ({f_exc}); will fall back to HTTP(S) config fetch.")

        # 5. Execute CM-17 Tabular Importer pipeline
        ctx.checkpoint.dir_path.mkdir(parents=True, exist_ok=True)
        cm17_state_ckpt = ctx.checkpoint.dir_path / "cm17_import_state.jsonl"
        local_tab_state = job_dest_dir / "import_state.jsonl"
        prior_cm17_done = 0
        if cm17_state_ckpt.is_file() and cm17_state_ckpt.stat().st_size > 0:
            try:
                prior_cm17_done = sum(1 for ln in cm17_state_ckpt.read_text(encoding="utf-8").splitlines() if ln.strip())
            except Exception:
                prior_cm17_done = 0
            ctx.log(f"Resuming CM-17 tabular import using saved state checkpoint ({prior_cm17_done} concept(s) already created).")

        prog_state = {"pct": 18, "done": prior_cm17_done}
        _created_re = re.compile(r"created\s+(\d+)\s*/\s*(\d+)", re.IGNORECASE)

        def _tab_log(msg: str) -> None:
            ctx.log(msg)
            text = str(msg or "").strip()
            m = _created_re.search(text)
            if m:
                done_c, total_c = max(prog_state["done"], int(m.group(1))), int(m.group(2))
                prog_state["done"] = done_c
                pct = 32 + int(round((done_c / max(total_c, 1)) * 42))
                prog_state["pct"] = max(prog_state["pct"], min(74, pct))
                ctx.checkpoint.save_state(
                    stage="cm17_tabular_import",
                    items_done=done_c,
                    total=total_c,
                )
                ctx.update_progress(
                    progress=prog_state["pct"],
                    total=total_c,
                    success_count=done_c,
                    message=f"Creating tabular concepts on server ({done_c}/{total_c})...",
                    log_update=False,
                )
            elif text.startswith("Planning tabular"):
                prog_state["pct"] = max(prog_state["pct"], 26)
                ctx.update_progress(prog_state["pct"], 100, text, log_update=False)
            elif text.startswith("Updating '"):
                prog_state["pct"] = max(prog_state["pct"], 76)
                ctx.update_progress(prog_state["pct"], 100, text, log_update=False)
            elif text.startswith("Merged "):
                prog_state["pct"] = max(prog_state["pct"], 82)
                ctx.update_progress(prog_state["pct"], 100, text, log_update=False)

        ctx.update_progress(18, 100, "Running tabular concept & dashboard config pipeline...")
        try:
            t_res = run_tabular_import(
                folder=str(folder_candidate),
                out_dir=str(job_dest_dir),
                export_csv=export_csv_path,
                url=base_url,
                user=username,
                password=password,
                apply=apply,
                config_only=config_only,
                add_to_obs_templates=add_to_obs_templates,
                auto_allow_decimal=auto_allow_decimal,
                strict_set_check=strict_set_check,
                table_widget_mode=table_widget_mode or "interactive_html",
                dashboard_tab_placement=dashboard_tab_placement or "observations",
                dedicated_tab_title=dedicated_tab_title,
                enable_native_tabular_obs=enable_native_tabular_obs,
                publish_forms2=publish_forms2,
                delay_ms=delay_ms,
                batch_size=batch_size,
                max_latency_ms=max_latency_ms,
                insecure=True,
                existing_app_text=existing_app_text,
                existing_dashboard_text=existing_dash_text,
                existing_fc_text=existing_fc_text,
                existing_custom_control_js=existing_cdc_js,
                config_source_description=config_source_desc,
                state_file=str(cm17_state_ckpt),
                log_fn=_tab_log,
                cancel_fn=lambda: ctx.is_canceled(),
            )
        finally:
            if cm17_state_ckpt.is_file():
                try:
                    shutil.copy2(cm17_state_ckpt, local_tab_state)
                except Exception:
                    pass

        # 6. Deploy merged app.json + dashboard.json (+ optional formConditions.js) via SSH/Docker on Live Apply
        if apply and deploy_configs_ssh and t_res.exit_code != 2 and not ctx.is_canceled():
            files_to_deploy: Dict[str, str] = {}
            if t_res.merged_app_path and os.path.isfile(t_res.merged_app_path):
                files_to_deploy["app.json"] = t_res.merged_app_path
            if t_res.merged_dashboard_path and os.path.isfile(t_res.merged_dashboard_path):
                files_to_deploy["dashboard.json"] = t_res.merged_dashboard_path
            if t_res.merged_fc_path and os.path.isfile(t_res.merged_fc_path):
                files_to_deploy["formConditions.js"] = t_res.merged_fc_path

            # Prepare customDisplayControl files (views/ + js/) independently so they always deploy
            cdc_files_to_deploy: Dict[str, str] = {}
            if t_res.lcg_html_path and os.path.isfile(t_res.lcg_html_path):
                cdc_files_to_deploy["views/whoLabourCareGuide.html"] = t_res.lcg_html_path
            if getattr(t_res, "tabular_html_path", None) and os.path.isfile(t_res.tabular_html_path):
                cdc_files_to_deploy["views/imnidTabularForm.html"] = t_res.tabular_html_path
            eff_cdc_js = getattr(t_res, "custom_control_js_path", None) or t_res.lcg_custom_js_path
            if eff_cdc_js and os.path.isfile(eff_cdc_js):
                cdc_files_to_deploy["js/customControl.js"] = eff_cdc_js

            if not files_to_deploy and not cdc_files_to_deploy:
                warn_msg = (
                    "WARNING: No merged app.json, dashboard.json, or customDisplayControl files were produced to deploy "
                    "(standalone snippets are saved in config/ inside the output ZIP)."
                )
                ctx.log(warn_msg)
                _append_summary_line(job_dest_dir / "summary.txt", warn_msg)
            elif not ssh_available:
                warn_msg = (
                    "WARNING: Bahmni Server (SSH) credentials are not configured in Settings & Connections — "
                    "merged configs were saved locally in config/ inside the output ZIP but NOT deployed."
                )
                ctx.log(warn_msg)
                _append_summary_line(job_dest_dir / "summary.txt", warn_msg)
            else:
                try:
                    dep: Dict[str, Any] = {"deployed_files": []}
                    if files_to_deploy:
                        ctx.update_progress(
                            90,
                            100,
                            f"Deploying {', '.join(files_to_deploy.keys())} to {eff_ssh_host} ({platform_label})...",
                        )
                        dep = deploy_clinical_files_via_ssh(
                            host=eff_ssh_host,
                            username=eff_ssh_user,
                            password=eff_ssh_password,
                            files=files_to_deploy,
                            port=eff_ssh_port,
                            remote_clinical_dir=eff_ssh_remote_dir,
                            deployment_type=deploy_mode,
                            docker_container=docker_container,
                            verify_base_url=base_url,
                        )
                        ctx.artifacts["ssh_deployment"] = dep
                        dep_line = (
                            f"SSH tabular config deploy [{platform_label}] succeeded on {dep['host']}:{dep['remote_clinical_dir']} "
                            f"({', '.join(dep['deployed_files'])}) | remote backup: {dep['remote_backup_dir']} | "
                            f"JSON valid={dep['json_valid']} | HTTP app.json={dep['http_app_status'] or 'n/a'}, "
                            f"dashboard.json={dep.get('http_dashboard_status') or 'n/a'}"
                        )
                        ctx.log(dep_line)
                        _append_summary_line(job_dest_dir / "summary.txt", dep_line)
                        if dep.get("persistence_warning"):
                            ctx.log(f"NOTE (Docker): {dep['persistence_warning']}")
                            _append_summary_line(job_dest_dir / "summary.txt", f"NOTE (Docker): {dep['persistence_warning']}")

                    if cdc_files_to_deploy:
                        ctx.update_progress(
                            95,
                            100,
                            f"Deploying Interactive Tabular customDisplayControl to {eff_ssh_host} ({platform_label})...",
                        )
                        cdc_dep = deploy_custom_display_control_via_ssh(
                            host=eff_ssh_host,
                            username=eff_ssh_user,
                            password=eff_ssh_password,
                            files=cdc_files_to_deploy,
                            port=eff_ssh_port,
                            remote_clinical_dir=eff_ssh_remote_dir,
                            deployment_type=deploy_mode,
                            docker_container=docker_container,
                            verify_base_url=base_url,
                        )
                        ctx.artifacts["custom_control_deployment"] = cdc_dep
                        dep["deployed_files"] = list(dep.get("deployed_files") or []) + list(cdc_dep.get("deployed_files") or [])
                        if cdc_dep.get("http_custom_control_status"):
                            dep["http_custom_control_status"] = cdc_dep["http_custom_control_status"]
                        if "ssh_deployment" not in ctx.artifacts:
                            ctx.artifacts["ssh_deployment"] = dep
                        cdc_line = (
                            f"SSH customDisplayControl deploy [{platform_label}] succeeded on "
                            f"{cdc_dep['host']}:{cdc_dep['remote_custom_dir']} ({', '.join(cdc_dep['deployed_files'])}) "
                            f"| backup: {cdc_dep.get('remote_backup_dir') or 'n/a'}"
                            + (
                                f" | HTTP customControl.js={cdc_dep['http_custom_control_status']}"
                                if cdc_dep.get("http_custom_control_status")
                                else ""
                            )
                        )
                        ctx.log(cdc_line)
                        _append_summary_line(job_dest_dir / "summary.txt", cdc_line)
                except Exception as dep_exc:
                    warn_msg = (
                        f"WARNING: Tabular concepts/configs were prepared, but SSH deploy failed: {dep_exc}. "
                        "Merged files are saved locally in config/merged/ inside the output ZIP."
                    )
                    ctx.log(warn_msg)
                    _append_summary_line(job_dest_dir / "summary.txt", warn_msg)

        # 7. Package artifacts cleanly
        config_dir = job_dest_dir / "config"
        merged_dir = config_dir / "merged"
        backup_dir = config_dir / "backup"
        forms2_dir = config_dir / "forms2"
        cdc_root_dir = config_dir / "customDisplayControl"

        produced_files = sorted(
            list(job_dest_dir.glob("*.csv")) + list(job_dest_dir.glob("*.txt")),
            key=lambda p: p.name,
        )
        config_files = sorted([f for f in config_dir.iterdir() if f.is_file()], key=lambda p: p.name) if config_dir.is_dir() else []
        merged_files = sorted([f for f in merged_dir.iterdir() if f.is_file()], key=lambda p: p.name) if merged_dir.is_dir() else []
        backup_files = sorted([f for f in backup_dir.iterdir() if f.is_file()], key=lambda p: p.name) if backup_dir.is_dir() else []
        forms2_files = sorted([f for f in forms2_dir.iterdir() if f.is_file()], key=lambda p: p.name) if forms2_dir.is_dir() else []
        cdc_files = sorted([f for f in cdc_root_dir.rglob("*") if f.is_file()], key=lambda p: str(p)) if cdc_root_dir.is_dir() else []

        prefix = f"legacy21_tabular_{ctx.job_id}"
        cdc_rels = [f"config/customDisplayControl/{f.relative_to(cdc_root_dir).as_posix()}" for f in cdc_files]
        ctx.artifacts["files"] = (
            [f.name for f in produced_files]
            + [f"config/{f.name}" for f in config_files]
            + [f"config/merged/{f.name}" for f in merged_files]
            + [f"config/backup/{f.name}" for f in backup_files]
            + [f"config/forms2/{f.name}" for f in forms2_files]
            + cdc_rels
        )
        if config_files:
            ctx.artifacts["config_files"] = [{"name": f.name, "path": f"{prefix}/config/{f.name}"} for f in config_files]
        if merged_files:
            ctx.artifacts["merged_config_files"] = [{"name": f.name, "path": f"{prefix}/config/merged/{f.name}"} for f in merged_files]
        if backup_files:
            ctx.artifacts["backup_config_files"] = [{"name": f.name, "path": f"{prefix}/config/backup/{f.name}"} for f in backup_files]
        if forms2_files:
            ctx.artifacts["forms2_files"] = [{"name": f.name, "path": f"{prefix}/config/forms2/{f.name}"} for f in forms2_files]
        if cdc_files:
            ctx.artifacts["custom_display_control_files"] = [{"name": rel, "path": f"{prefix}/{rel}"} for rel in cdc_rels]

        all_output_files = (
            [{"rel": f.name, "path": f"{prefix}/{f.name}"} for f in produced_files]
            + [{"rel": f"config/{f.name}", "path": f"{prefix}/config/{f.name}"} for f in config_files]
            + [{"rel": f"config/merged/{f.name}", "path": f"{prefix}/config/merged/{f.name}"} for f in merged_files]
            + [{"rel": f"config/backup/{f.name}", "path": f"{prefix}/config/backup/{f.name}"} for f in backup_files]
            + [{"rel": f"config/forms2/{f.name}", "path": f"{prefix}/config/forms2/{f.name}"} for f in forms2_files]
            + [{"rel": rel, "path": f"{prefix}/{rel}"} for rel in cdc_rels]
        )
        ctx.artifacts["output_files"] = all_output_files

        zip_path = settings.exports_dir / f"legacy21_tabular_import_result_{ctx.job_id}.zip"
        zip_directory(job_dest_dir, zip_path)

        if user_out_path:
            for f in produced_files:
                shutil.copy2(f, user_out_path / f.name)
            if config_dir.is_dir():
                shutil.copytree(config_dir, user_out_path / "config", dirs_exist_ok=True)
            try:
                shutil.copy2(zip_path, user_out_path / zip_path.name)
            except Exception:
                pass
            ctx.log(f"Saved {len(all_output_files)} artifact(s) + ZIP to destination directory: {user_out_path}")

        ctx.set_result_file(str(zip_path))

        if getattr(t_res, "forms2_publish_results", None):
            ctx.artifacts["forms2_publish_results"] = t_res.forms2_publish_results

        summary_path = job_dest_dir / "summary.txt"
        if summary_path.is_file():
            try:
                ctx.artifacts["summary"] = summary_path.read_text(encoding="utf-8")
            except Exception:
                pass

        ssh_dep = ctx.artifacts.get("ssh_deployment") or {}
        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = "Tabular import canceled by operator (checkpoint saved for resume)."
        elif t_res.exit_code == 2:
            ctx.status = "failed"
            ctx.message = t_res.stop_msg or "Tabular import stopped due to error or cancellation."
        else:
            if not apply:
                done_msg = "Tabular import Dry-Run plan completed (no server changes made)."
            elif ssh_dep.get("ok"):
                done_msg = (
                    f"Tabular form imported & {', '.join(ssh_dep.get('deployed_files', []))} deployed via SSH "
                    f"to {ssh_dep['host']} (backup: {ssh_dep['remote_backup_dir']}). Hard-refresh Bahmni (Ctrl+Shift+R)."
                )
            elif t_res.exit_code == 1:
                done_msg = "Tabular import finished with warnings or skipped items (see conflicts_and_errors.csv)."
                ctx.meta["_preserve_checkpoint"] = True
            else:
                done_msg = "Tabular form import completed (merged configs saved in output ZIP)."
            ctx.update_progress(progress=100, message=done_msg)
            ctx.status = "completed"
    except Exception as e:
        err_msg = f"Tabular form & dashboard import failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"


# ==============================================================================
# CM-18: OpenMRS 3 (O3) Tabular Form & Live In-Form Table Importer
# ==============================================================================
def _extract_zip_recursively(zip_path: Path, dest_dir: Path, max_depth: int = 3) -> List[str]:
    """Safely extract a ZIP archive and any nested `.zip` archives inside it (e.g. Oxytocin.zip bundles)."""
    nested_extracted: List[str] = []

    def _safe_extract(archive: Path, target: Path) -> None:
        target.mkdir(parents=True, exist_ok=True)
        base = target.resolve()
        with zipfile.ZipFile(archive, "r") as zf:
            for member in zf.infolist():
                norm_name = member.filename.replace("\\", "/")
                if not norm_name or norm_name.startswith("__MACOSX/") or "/__MACOSX/" in norm_name:
                    continue
                out_path = (base / norm_name).resolve()
                if out_path != base and base not in out_path.parents:
                    continue
                if member.is_dir():
                    out_path.mkdir(parents=True, exist_ok=True)
                    continue
                out_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src_f, open(out_path, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)

    def _unpack(archive: Path, target: Path, depth: int) -> None:
        _safe_extract(archive, target)
        if depth >= max_depth:
            return
        for child_zip in sorted(target.rglob("*.zip")):
            if not child_zip.is_file() or "__MACOSX" in child_zip.parts:
                continue
            nested_extracted.append(child_zip.name)
            sub_dir = child_zip.parent / f"__nested_{child_zip.stem}"
            counter = 2
            while sub_dir.exists():
                sub_dir = child_zip.parent / f"__nested_{child_zip.stem}_{counter}"
                counter += 1
            try:
                _unpack(child_zip, sub_dir, depth + 1)
            except zipfile.BadZipFile:
                continue
            try:
                child_zip.unlink()
            except OSError:
                pass

    _unpack(zip_path, dest_dir, 0)
    return nested_extracted


def run_openmrs3_tabular_import_worker(
    ctx: JobContext,
    folder: str,
    apply: bool = False,
    config_only: bool = False,
    publish_form: bool = True,
    auto_allow_decimal: bool = True,
    encounter_type: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    output_dir: Optional[str] = None,
    deploy_spa_ssh: bool = False,
    deployment_type: Optional[str] = None,
    ssh_host: Optional[str] = None,
    ssh_port: Optional[int] = None,
    ssh_user: Optional[str] = None,
    ssh_password: Optional[str] = None,
    docker_container: Optional[str] = None,
    spa_dir: Optional[str] = None,
):
    from backend.modules.concepts.openmrs3_tabular_importer import (
        deploy_o3_spa_live_table_via_ssh,
        fetch_o3_spa_files_via_ssh,
        is_local_docker_target,
        run_o3_tabular_import,
    )
    from backend.modules.concepts.bahmni_ssh_deployer import (
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_host,
        parse_ssh_target,
    )

    try:
        action_label = "LIVE APPLY" if apply else "DRY RUN"
        scope_label = "Form & Live Table Only" if config_only else "Full Import (Concepts + O3 Form + Live Table)"
        ctx.update_progress(4, 100, f"Initializing OpenMRS 3 Tabular Form Importer ({action_label}, {scope_label})...")

        # 1. Resolve OpenMRS 3 REST credentials from vault (or overrides)
        if not base_url or not username or not password:
            conn = get_server_connection("openmrs")
            if conn:
                if not base_url:
                    base_url = conn.get("base_url")
                if not username:
                    username = conn.get("username")
                if not password:
                    password = conn.get("secret")

        if base_url:
            base_url = normalize_container_url(base_url)
        elif apply:
            base_url = normalize_container_url(settings.OPENMRS_URL or "")
            username = username or settings.OPENMRS_USERNAME
            password = password or settings.OPENMRS_PASSWORD

        if apply and (not base_url or not username or not password):
            raise ValueError(
                "Live Apply requires OpenMRS 3 server credentials. "
                "Please configure OpenMRS 3 in Settings & Connections."
            )

        # 2. Prepare isolated job output directory & unpack uploaded ZIP if needed
        job_dest_dir = settings.exports_dir / f"openmrs3_tabular_{ctx.job_id}"
        job_dest_dir.mkdir(parents=True, exist_ok=True)
        user_out_path = _resolve_user_output_dir(output_dir, ctx)

        raw_folder = str(folder or "").strip()
        if raw_folder.startswith("[Local Folder]"):
            clean_name = raw_folder[len("[Local Folder]"):].strip()
        else:
            clean_name = raw_folder

        src_path = Path(clean_name)
        if not src_path.exists():
            for cand in [
                settings.uploads_dir / clean_name,
                settings.exports_dir / clean_name,
                Path(clean_name).resolve(),
            ]:
                if cand.exists():
                    src_path = cand
                    break
        if not src_path.exists():
            raise ValueError(f"Package ZIP or folder not found: {folder}")

        if src_path.is_file() and src_path.suffix.lower() == ".zip":
            unpacked = job_dest_dir / "unpacked_package"
            unpacked.mkdir(parents=True, exist_ok=True)
            nested_names = _extract_zip_recursively(src_path, unpacked, max_depth=3)
            folder_candidate = unpacked
            ctx.log(f"Extracted OpenMRS 3 tabular package ZIP: {src_path.name}")
            if nested_names:
                ctx.log(
                    f"  Extracted {len(nested_names)} nested package ZIP(s): {', '.join(nested_names)}"
                )
        elif src_path.is_dir():
            folder_candidate = src_path
        else:
            # Single .form.json file
            single_dir = job_dest_dir / "single_form_pkg"
            single_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, single_dir / src_path.name)
            folder_candidate = single_dir

        # 3. Resolve optional local Docker / SSH SPA deployment settings
        # Never inherit a stale remote Bahmni SSH IP when OpenMRS 3 runs on localhost or a different host.
        saved_ssh_conn = get_server_connection("bahmni_ssh")
        eff_ssh_host = ""
        eff_ssh_port = int(ssh_port or 22)
        eff_ssh_user = (ssh_user or "").strip()
        eff_ssh_password = ssh_password or ""
        saved_ssh_url = (saved_ssh_conn.get("base_url") or "") if saved_ssh_conn else ""
        o3_url_host = parse_ssh_host(base_url or "").lower().strip("[]")
        local_host_set = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}

        if ssh_host:
            h, p, _ = parse_ssh_target(ssh_host, fallback_url=base_url)
            eff_ssh_host = h
            eff_ssh_port = int(ssh_port or p or 22)
        elif o3_url_host in local_host_set:
            eff_ssh_host = "localhost"
        elif o3_url_host:
            saved_h, saved_p, _ = parse_ssh_target(saved_ssh_url, fallback_url="") if saved_ssh_url else ("", 22, "")
            if saved_h and saved_h.lower().strip("[]") == o3_url_host:
                eff_ssh_host = saved_h
                eff_ssh_port = int(ssh_port or saved_p or 22)
            else:
                eff_ssh_host = o3_url_host
        elif saved_ssh_url:
            h, p, _ = parse_ssh_target(saved_ssh_url, fallback_url=base_url)
            eff_ssh_host = h
            eff_ssh_port = int(ssh_port or p or 22)

        deploy_mode = normalize_deployment_type(deployment_type, ssh_url=ssh_host or (saved_ssh_url if eff_ssh_host != "localhost" else ""))
        if saved_ssh_conn:
            if not eff_ssh_user:
                eff_ssh_user = (saved_ssh_conn.get("username") or "").strip()
            if not eff_ssh_password:
                eff_ssh_password = saved_ssh_conn.get("secret") or ""

        local_docker = (
            is_local_windows_docker(eff_ssh_host or "localhost", deploy_mode)
            or is_local_docker_target(eff_ssh_host or "localhost", deploy_mode)
        )
        ssh_ready = bool(local_docker or (eff_ssh_host and eff_ssh_user and eff_ssh_password))

        existing_live_js: Optional[str] = None
        if deploy_spa_ssh and ssh_ready:
            try:
                ctx.update_progress(12, 100, "Checking existing OpenMRS 3 SPA live table script...")
                fetched_spa = fetch_o3_spa_files_via_ssh(
                    host=eff_ssh_host or "localhost",
                    username=eff_ssh_user,
                    password=eff_ssh_password,
                    port=eff_ssh_port,
                    deployment_type=deploy_mode,
                    docker_container=docker_container,
                    spa_dir=spa_dir,
                )
                existing_live_js = fetched_spa.get("live_table_js")
                ctx.log(
                    f"Located OpenMRS 3 SPA at {fetched_spa['spa_dir']}"
                    + (f" (container={fetched_spa['docker_container']})" if fetched_spa.get("docker_container") else "")
                    + f" | existing imnid-tabular-o3.js={'yes' if existing_live_js else 'new'}"
                )
            except Exception as spa_f_exc:
                ctx.log(f"NOTE: Could not pre-fetch existing O3 SPA script ({spa_f_exc}); will generate fresh imnid-tabular-o3.js.")

        # 4. Run end-to-end OpenMRS 3 tabular import pipeline
        ctx.update_progress(20, 100, "Running OpenMRS 3 concept, form schema & live table pipeline...")
        o3_res = run_o3_tabular_import(
            folder=str(folder_candidate),
            out_dir=str(job_dest_dir),
            url=base_url,
            user=username,
            password=password,
            apply=apply,
            config_only=config_only,
            publish_form=publish_form,
            auto_allow_decimal=auto_allow_decimal,
            encounter_type=encounter_type,
            existing_live_table_js=existing_live_js,
            log_fn=ctx.log,
            cancel_fn=lambda: ctx.is_canceled(),
        )

        # 5. Deploy live in-form table script to O3 SPA via SSH/Docker on Live Apply
        if apply and deploy_spa_ssh and o3_res.exit_code != 2 and o3_res.live_table_js_path and not ctx.is_canceled():
            if not ssh_ready:
                warn = (
                    "WARNING: SSH/Docker credentials not configured — OpenMRS 3 form & concepts were imported, "
                    "and imnid-tabular-o3.js is saved in the output ZIP (see INSTALL_O3_LIVE_TABLE.txt)."
                )
                ctx.log(warn)
                _append_summary_line(job_dest_dir / "summary.txt", warn)
            else:
                try:
                    ctx.update_progress(88, 100, "Deploying live in-form table script to OpenMRS 3 SPA...")
                    js_text = Path(o3_res.live_table_js_path).read_text(encoding="utf-8")
                    spa_dep = deploy_o3_spa_live_table_via_ssh(
                        host=eff_ssh_host or "localhost",
                        username=eff_ssh_user,
                        password=eff_ssh_password,
                        live_table_js_text=js_text,
                        port=eff_ssh_port,
                        deployment_type=deploy_mode,
                        docker_container=docker_container,
                        spa_dir=spa_dir,
                    )
                    ctx.artifacts["o3_spa_deployment"] = spa_dep
                    dep_line = (
                        f"O3 SPA live table deploy succeeded on {spa_dep['host']}:{spa_dep['spa_dir']}"
                        + (f" (container={spa_dep['docker_container']})" if spa_dep.get("docker_container") else "")
                        + f" ({', '.join(spa_dep['deployed_files'])}) | backup: {spa_dep['backup_path']}"
                    )
                    ctx.log(dep_line)
                    _append_summary_line(job_dest_dir / "summary.txt", dep_line)
                except Exception as dep_exc:
                    warn = (
                        f"WARNING: OpenMRS 3 concepts & form imported, but O3 SPA SSH/Docker deploy failed: {dep_exc}. "
                        "imnid-tabular-o3.js is saved inside the output ZIP (see INSTALL_O3_LIVE_TABLE.txt)."
                    )
                    ctx.log(warn)
                    _append_summary_line(job_dest_dir / "summary.txt", warn)

        # 6. Package artifacts cleanly
        forms_dir = job_dest_dir / "forms"
        live_dir = job_dest_dir / "o3_live_table"
        top_files = sorted(
            [p for p in job_dest_dir.iterdir() if p.is_file()],
            key=lambda p: p.name,
        )
        form_files = sorted(forms_dir.glob("*.json"), key=lambda p: p.name) if forms_dir.is_dir() else []
        live_files = sorted(live_dir.glob("*"), key=lambda p: p.name) if live_dir.is_dir() else []

        prefix = f"openmrs3_tabular_{ctx.job_id}"
        all_output_files = (
            [{"rel": f.name, "path": f"{prefix}/{f.name}"} for f in top_files]
            + [{"rel": f"forms/{f.name}", "path": f"{prefix}/forms/{f.name}"} for f in form_files]
            + [{"rel": f"o3_live_table/{f.name}", "path": f"{prefix}/o3_live_table/{f.name}"} for f in live_files]
        )
        ctx.artifacts["output_files"] = all_output_files
        ctx.artifacts["files"] = [x["rel"] for x in all_output_files]
        ctx.artifacts["forms_imported"] = o3_res.forms_imported

        zip_path = settings.exports_dir / f"openmrs3_tabular_import_result_{ctx.job_id}.zip"
        # Exclude unpacked_package from output ZIP to keep result bundle crisp
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in all_output_files:
                fp = job_dest_dir / item["rel"]
                if fp.is_file():
                    zf.write(fp, arcname=item["rel"])

        if user_out_path:
            for item in all_output_files:
                src_f = job_dest_dir / item["rel"]
                dst_f = user_out_path / item["rel"]
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, dst_f)
            try:
                shutil.copy2(zip_path, user_out_path / zip_path.name)
            except Exception:
                pass
            ctx.log(f"Saved {len(all_output_files)} artifact(s) + ZIP to: {user_out_path}")

        ctx.set_result_file(str(zip_path))

        summary_path = job_dest_dir / "summary.txt"
        if summary_path.is_file():
            try:
                ctx.artifacts["summary"] = summary_path.read_text(encoding="utf-8")
            except Exception:
                pass

        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = "OpenMRS 3 tabular import canceled by operator (click Resume to continue)."
        elif o3_res.exit_code == 2:
            ctx.status = "failed"
            ctx.message = o3_res.stop_msg or "OpenMRS 3 tabular import failed."
        elif apply and o3_res.failed > 0:
            ctx.status = "failed"
            ctx.message = (
                f"OpenMRS 3 tabular import finished with {o3_res.failed} failed item(s) "
                f"({o3_res.created} created, {o3_res.reused} reused — click Resume to retry)."
            )
        else:
            spa_dep = ctx.artifacts.get("o3_spa_deployment") or {}
            if not apply:
                done_msg = "OpenMRS 3 tabular import Dry-Run completed (no server writes made)."
            elif spa_dep.get("deployed_files"):
                done_msg = (
                    f"OpenMRS 3 concepts, form(s) ({len(o3_res.forms_imported)}), and live in-form table "
                    f"deployed to {spa_dep['host']}:{spa_dep['spa_dir']}. Hard-refresh OpenMRS 3 (Ctrl+Shift+R)."
                )
            elif o3_res.exit_code == 1:
                done_msg = "OpenMRS 3 tabular import finished with warnings (see summary.txt & import_plan.csv)."
            else:
                done_msg = (
                    f"OpenMRS 3 tabular import completed ({o3_res.created} created, {o3_res.reused} reused, "
                    f"{len(o3_res.forms_imported)} form(s) published). Output ZIP includes imnid-tabular-o3.js."
                )
            ctx.update_progress(progress=100, message=done_msg)
            ctx.status = "completed"
    except Exception as e:
        err_msg = f"OpenMRS 3 tabular form import failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"


# ==============================================================================
# CM-19: OpenMRS 3 Careforms Bundle Importer (Concepts + UUID-Safe Schemas)
# ==============================================================================
def _resolve_careforms_input_path(raw_path: str, label: str = "Path") -> Path:
    clean = str(raw_path or "").strip().strip("'\"")
    if clean.startswith("[Local Folder]"):
        clean = clean[len("[Local Folder]"):].strip()
    if not clean:
        raise ValueError(f"{label} is required.")
    p = Path(clean)
    if p.exists():
        return p
    for cand in [
        settings.uploads_dir / clean,
        settings.uploads_dir / p.name,
        settings.exports_dir / clean,
        settings.exports_dir / p.name,
        Path(settings.DATA_DIR) / clean.lstrip("/"),
    ]:
        if cand.exists():
            return cand
    raise ValueError(f"{label} not found on server: {raw_path}")


def run_openmrs3_careforms_import_worker(
    ctx: JobContext,
    bundle_path: str,
    snapshot_path: str,
    apply: bool = False,
    existing_form_policy: str = "side_by_side",
    publish_forms: Optional[List[str]] = None,
    maternal_encounter_type: Optional[str] = None,
    neonatal_encounter_type: Optional[str] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    output_dir: Optional[str] = None,
):
    from backend.modules.concepts.openmrs3_careforms_importer import run_o3_careforms_import
    from backend.modules.concepts.openmrs_importer import OpenMRSClient

    try:
        mode_lbl = "LIVE APPLY" if apply else "DRY RUN"
        pub_count = len(publish_forms or [])
        ctx.update_progress(
            4,
            100,
            f"Initializing OpenMRS 3 Careforms Bundle Importer ({mode_lbl}, policy={existing_form_policy}, publish_selected={pub_count})...",
        )

        # 1. Resolve inputs (bundle folder/ZIP & CM-07 snapshot JSON/CSV)
        resolved_snap = _resolve_careforms_input_path(snapshot_path, "CM-07 concept snapshot file")
        if not resolved_snap.is_file():
            raise ValueError(f"CM-07 concept snapshot must be a .json or .csv file: {resolved_snap}")

        resolved_bundle = _resolve_careforms_input_path(bundle_path, "Careforms bundle folder or ZIP")
        job_dest_dir = settings.exports_dir / f"openmrs3_careforms_{ctx.job_id}"
        job_dest_dir.mkdir(parents=True, exist_ok=True)
        user_out_path = _resolve_user_output_dir(output_dir, ctx)

        if resolved_bundle.is_file() and resolved_bundle.suffix.lower() == ".zip":
            unpacked = job_dest_dir / "unpacked_bundle"
            unpacked.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(resolved_bundle, "r") as zf:
                zf.extractall(unpacked)
            bundle_dir = unpacked
            ctx.log(f"Extracted Careforms bundle ZIP: {resolved_bundle.name}")
        elif resolved_bundle.is_dir():
            bundle_dir = resolved_bundle
        else:
            raise ValueError(f"Careforms bundle must be a folder or .zip archive: {resolved_bundle}")

        # 2. Resolve OpenMRS 3 REST credentials (required on Live Apply; optional read-only check on Dry-Run)
        if not base_url or not username or not password:
            conn = get_server_connection("openmrs")
            if conn:
                base_url = base_url or conn.get("base_url")
                username = username or conn.get("username")
                password = password or conn.get("secret")
        if base_url:
            base_url = normalize_container_url(base_url)
        elif apply:
            base_url = normalize_container_url(settings.OPENMRS_URL or "")
            username = username or settings.OPENMRS_USERNAME
            password = password or settings.OPENMRS_PASSWORD

        if apply and (not base_url or not username or not password):
            raise ValueError(
                "Live Apply requires OpenMRS 3 server credentials. "
                "Please configure OpenMRS 3 in Settings & Connections."
            )

        client: Optional[OpenMRSClient] = None
        if base_url and username and password:
            try:
                cand_client = OpenMRSClient(base_url, username, password)
                cand_client.test_connection()
                client = cand_client
                ctx.log(f"Authenticated to OpenMRS 3 REST API ({base_url}).")
            except Exception as auth_exc:
                if apply:
                    raise RuntimeError(f"Failed authenticating to OpenMRS 3 ({base_url}): {auth_exc}")
                ctx.log(f"NOTE: Could not connect to OpenMRS 3 for read-only form comparison ({auth_exc}); continuing offline dry-run.")

        # 3. Execute planner + UUID rewriter + optional Live Apply
        result = run_o3_careforms_import(
            bundle_dir=bundle_dir,
            snapshot_path=resolved_snap,
            out_dir=job_dest_dir,
            client=client,
            apply=apply,
            existing_form_policy=existing_form_policy,
            publish_forms=list(publish_forms or []),
            maternal_encounter_type=maternal_encounter_type,
            neonatal_encounter_type=neonatal_encounter_type,
            log_fn=ctx.log,
            progress_fn=lambda cur, tot, msg: ctx.update_progress(progress=cur, total=tot, message=msg, log_update=False),
            cancel_fn=ctx.is_canceled,
        )

        # 4. Package downloadable ZIP containing reports + rewritten_forms/
        zip_name = f"openmrs3_careforms_{ctx.job_id}.zip"
        zip_path = job_dest_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(job_dest_dir.rglob("*")):
                if not item.is_file():
                    continue
                rel = item.relative_to(job_dest_dir)
                if item == zip_path or rel.parts[0] == "unpacked_bundle":
                    continue
                zf.write(item, arcname=rel.as_posix())

        if user_out_path and user_out_path.resolve() != job_dest_dir.resolve():
            try:
                user_out_path.mkdir(parents=True, exist_ok=True)
                shutil.copy2(zip_path, user_out_path / zip_name)
                for fn in (
                    "import_plan.csv",
                    "uuid_map.csv",
                    "concept_rename_report.csv",
                    "missing_external_concepts.csv",
                    "form_import_report.csv",
                    "rewrite_report.csv",
                    "summary.txt",
                ):
                    src_f = job_dest_dir / fn
                    if src_f.is_file():
                        shutil.copy2(src_f, user_out_path / fn)
                ctx.log(f"Copied reports & ZIP to: {user_out_path}")
            except Exception as copy_exc:
                ctx.log(f"WARNING: Could not copy outputs to {user_out_path}: {copy_exc}")

        ctx.set_result_file(str(zip_path))
        ctx.artifacts.update(
            {
                "counts": result.counts,
                "created": result.created,
                "reused": result.reused,
                "renamed": result.renamed,
                "failed": result.failed,
                "forms_created": result.forms_created,
                "forms_updated": result.forms_updated,
                "forms_skipped": result.forms_skipped,
                "forms_published": result.forms_published,
                "forms_draft": result.forms_draft,
                "warnings": result.warnings,
            }
        )
        if result.summary_path and Path(result.summary_path).is_file():
            ctx.artifacts["summary"] = Path(result.summary_path).read_text(encoding="utf-8")

        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = result.stop_msg or "OpenMRS 3 Careforms import canceled (checkpoint saved)."
        elif apply and result.failed > 0:
            ctx.status = "failed"
            ctx.message = (
                f"Careforms import finished with {result.failed} error(s) "
                f"({result.created} created, {result.reused} reused, {result.renamed} renamed — click Resume to retry)."
            )
        else:
            if not apply:
                done_msg = (
                    f"Careforms Dry-Run plan complete: {result.counts.get('reuse', 0)} reuse, "
                    f"{result.counts.get('create', 0)} create, {result.counts.get('create_renamed', 0)} renamed, "
                    f"{result.forms_created + result.forms_updated + result.forms_skipped} form(s) analyzed."
                )
            else:
                done_msg = (
                    f"Careforms import complete: {result.created} created, {result.reused} reused, "
                    f"{result.renamed} renamed | forms: {result.forms_created} created, {result.forms_updated} updated, "
                    f"{result.forms_skipped} skipped ({result.forms_published} published, {result.forms_draft} draft)."
                )
            ctx.update_progress(progress=100, message=done_msg)
            ctx.status = "completed"
    except Exception as e:
        err_msg = f"OpenMRS 3 Careforms import failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"


# ==============================================================================
# CM-20: OpenMRS 3 Existing Form Schema & Rules Updater (Zero Concept Writes)
# ==============================================================================
def run_openmrs3_form_update_worker(
    ctx: JobContext,
    forms_path: str,
    update_mode: str = "rules_only",
    publish_mode: str = "preserve",
    clear_removed_rules: bool = False,
    target_form_override: Optional[str] = None,
    apply: bool = False,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    output_dir: Optional[str] = None,
):
    from backend.modules.concepts.openmrs3_form_updater import run_o3_form_update
    from backend.modules.concepts.openmrs_importer import OpenMRSClient

    try:
        mode_lbl = "LIVE APPLY" if apply else "DRY RUN"
        ctx.update_progress(
            5,
            100,
            f"Initializing OpenMRS 3 Form Schema & Rules Updater ({mode_lbl}, {update_mode}, publish={publish_mode})...",
        )

        resolved_input = _resolve_careforms_input_path(forms_path, "Updated form schema (.json / folder / .zip)")
        job_dest_dir = settings.exports_dir / f"openmrs3_form_update_{ctx.job_id}"
        job_dest_dir.mkdir(parents=True, exist_ok=True)
        user_out_path = _resolve_user_output_dir(output_dir, ctx)

        if resolved_input.is_file() and resolved_input.suffix.lower() == ".zip":
            unpacked = job_dest_dir / "unpacked_forms"
            unpacked.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(resolved_input, "r") as zf:
                zf.extractall(unpacked)
            target_path = unpacked
            ctx.log(f"Extracted form schemas ZIP: {resolved_input.name}")
        else:
            target_path = resolved_input

        if not base_url or not username or not password:
            conn = get_server_connection("openmrs")
            if conn:
                base_url = base_url or conn.get("base_url")
                username = username or conn.get("username")
                password = password or conn.get("secret")
        if base_url:
            base_url = normalize_container_url(base_url)
        else:
            base_url = normalize_container_url(settings.OPENMRS_URL or "")
            username = username or settings.OPENMRS_USERNAME
            password = password or settings.OPENMRS_PASSWORD

        if not base_url or not username or not password:
            raise ValueError(
                "OpenMRS 3 server credentials are required to fetch and compare existing live forms. "
                "Please configure OpenMRS 3 in Settings & Connections."
            )

        client = OpenMRSClient(base_url, username, password)
        client.test_connection()
        ctx.log(f"Authenticated to OpenMRS 3 REST API ({base_url}).")

        res = run_o3_form_update(
            forms_path=target_path,
            out_dir=job_dest_dir,
            client=client,
            update_mode=update_mode,
            publish_mode=publish_mode,
            clear_removed_rules=clear_removed_rules,
            target_form_override=target_form_override,
            apply=apply,
            log_fn=ctx.log,
            progress_fn=lambda cur, tot, msg: ctx.update_progress(progress=cur, total=tot, message=msg, log_update=False),
            cancel_fn=ctx.is_canceled,
        )

        zip_name = f"openmrs3_form_update_{ctx.job_id}.zip"
        zip_path = job_dest_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(job_dest_dir.rglob("*")):
                if not item.is_file():
                    continue
                rel = item.relative_to(job_dest_dir)
                if item == zip_path or rel.parts[0] == "unpacked_forms":
                    continue
                zf.write(item, arcname=rel.as_posix())

        if user_out_path and user_out_path.resolve() != job_dest_dir.resolve():
            try:
                user_out_path.mkdir(parents=True, exist_ok=True)
                shutil.copy2(zip_path, user_out_path / zip_name)
                for fn in ("update_report.csv", "rules_diff.csv", "summary.txt"):
                    sf = job_dest_dir / fn
                    if sf.is_file():
                        shutil.copy2(sf, user_out_path / fn)
                ctx.log(f"Copied backup ZIP & reports to: {user_out_path}")
            except Exception as copy_exc:
                ctx.log(f"WARNING: Could not copy outputs to {user_out_path}: {copy_exc}")

        ctx.set_result_file(str(zip_path))
        ctx.artifacts.update(
            {
                "updated": res.updated,
                "unchanged": res.unchanged,
                "not_found": res.not_found,
                "failed": res.failed,
                "total_rule_changes": res.total_rule_changes,
                "warnings": res.warnings,
            }
        )
        if res.summary_path and Path(res.summary_path).is_file():
            ctx.artifacts["summary"] = Path(res.summary_path).read_text(encoding="utf-8")

        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = "Form schema update canceled by operator."
        elif apply and res.failed > 0:
            ctx.status = "failed"
            ctx.message = f"Form schema update finished with {res.failed} error(s) ({res.updated} updated)."
        else:
            if not apply:
                done_msg = f"Dry-Run diff complete: {res.updated} form(s) would update ({res.total_rule_changes} change(s)), {res.unchanged} unchanged, {res.not_found} not found."
            else:
                done_msg = f"Updated {res.updated} form(s) ({res.total_rule_changes} change(s), 0 concepts touched). Backups saved in output ZIP."
            ctx.update_progress(progress=100, message=done_msg)
            ctx.status = "completed"
    except Exception as e:
        err_msg = f"OpenMRS 3 form schema update failed: {str(e)}"
        ctx.add_error(err_msg)
        ctx.message = err_msg
        ctx.status = "failed"







