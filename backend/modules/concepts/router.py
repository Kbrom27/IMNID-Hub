"""Concept and Form Management API Router (Module 4: CM-01 through CM-15)."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from pydantic import BaseModel, Field

from backend.core.config import settings
from backend.core.jobs.engine import job_engine
from backend.routers.auth import get_current_user

from backend.modules.concepts.service import (
    fetch_readonly_forms_sync,
    get_openmrs_client,
    run_bahmni_convert_worker,
    run_bulk_folder_import_worker,
    run_concept_drug_import_worker,
    run_concept_import_worker,
    run_dhis2_metadata_convert_worker,
    run_export_all_worker,
    run_export_form_concepts_worker,
    run_export_set_worker,
    run_generate_enhanced_schemas_worker,
    run_generate_schemas_worker,
    run_import_form_schemas_worker,
    run_legacy21_apply_existing_forms_worker,
    run_legacy21_bulk_import_worker,
    run_legacy21_config_merge_worker,
    run_legacy21_convert_worker,
    run_legacy21_dd_diff_convert_worker,
    run_legacy21_export_worker,
    run_legacy21_tabular_import_worker,
    run_legacy21_unlock_readonly_forms_worker,
    run_merge_schemas_worker,
    run_openmrs3_careforms_import_worker,
    run_openmrs3_form_update_worker,
    run_openmrs3_tabular_import_worker,
    scan_similar_existing_forms_sync,
)
from backend.modules.concepts.openmrs_importer import check_concept_classes
from backend.modules.concepts.openmrs_set_exporter import search_concept_sets
from backend.modules.concepts.dhis2_metadata_converter import extract_programs_from_file
from backend.modules.concepts.concept_drug_importer import (
    scan_drug_files,
    resolve_drug_input_files,
)

router = APIRouter(prefix="/api/concepts", tags=["Concepts & Form Tools"])


def _start_concept_job(action: str, worker_fn, **kwargs) -> str:
    """Start a concept job with encrypted worker_spec so it can resume even after restart."""
    return job_engine.start_job(
        module="concepts",
        action=action,
        target=lambda ctx: worker_fn(ctx, **kwargs),
        worker_spec={
            "module_path": "backend.modules.concepts.service",
            "func_name": worker_fn.__name__,
            "kwargs": kwargs,
        },
    )


# ==============================================================================
# File Upload Endpoint
# ==============================================================================
@router.post("/upload")
async def upload_concept_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "upload.bin").name
    # Always prefix with a short unique token so uploading two files with the same basename
    # (e.g. hospital's formConditions.js + IMNID's generated formConditions.js in CM-16 Upload mode,
    # or concurrent uploads by multiple operators) NEVER overwrites the earlier upload on disk.
    dest = settings.uploads_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"

    with open(dest, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    return {
        "status": "success",
        "filename": file.filename,
        "filepath": str(dest),
        "size": dest.stat().st_size,
    }


@router.post("/upload-folder")
async def upload_concept_folder(
    folder_name: str = Form("uploaded_folder"),
    files: list[UploadFile] = File(...),
    rel_paths: Optional[list[str]] = Form(None),
    current_user: dict = Depends(get_current_user),
):
    from pathlib import PurePosixPath

    raw_folder = Path(str(folder_name or "").replace("\\", "/")).name
    safe_folder = raw_folder if raw_folder not in ("", ".", "..") else "uploaded_folder"
    # Always prefix with a short unique token so re-uploading a modified folder never
    # mixes stale/deleted files from an earlier upload (matching /upload behavior).
    target_dir = settings.uploads_dir / f"{uuid.uuid4().hex[:8]}_{safe_folder}"
    target_dir.mkdir(parents=True, exist_ok=True)
    target_root = target_dir.resolve()

    saved_files = []
    for idx, f in enumerate(files):
        raw_name = (
            rel_paths[idx]
            if rel_paths is not None and idx < len(rel_paths) and rel_paths[idx]
            else (f.filename or "file")
        )
        posix = PurePosixPath(str(raw_name).replace("\\", "/"))
        if ".." in posix.parts:
            raise HTTPException(status_code=400, detail=f"Invalid relative path in folder upload: {raw_name}")
        parts = [p for p in posix.parts if p not in ("", ".", "/")]
        if parts:
            if parts[0].lower() == safe_folder.lower() and len(parts) > 1:
                parts = parts[1:]
            dest = target_dir.joinpath(*parts)
        else:
            dest = target_dir / (Path(str(raw_name).replace("\\", "/")).name or f"file_{idx}")
        if not dest.resolve().is_relative_to(target_root):
            raise HTTPException(status_code=400, detail=f"Path escapes upload folder: {raw_name}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as buffer:
            shutil.copyfileobj(f.file, buffer)
        saved_files.append(str(dest))

    return {
        "status": "success",
        "folder_name": safe_folder,
        "folder_path": str(target_dir),
        "total_files": len(saved_files),
        "files": saved_files,
    }


# ==============================================================================
# CM-01: Bahmni CSV to Concept JSON Converter
# ==============================================================================
class BahmniConvertRequest(BaseModel):
    concepts_csv: str
    sets_csv: Optional[str] = None
    output_dir: Optional[str] = None


@router.post("/bahmni-convert")
@router.post("/convert-bahmni")
async def bahmni_convert(
    req: BahmniConvertRequest,
    current_user: dict = Depends(get_current_user),
):
    if not req.concepts_csv or not Path(req.concepts_csv).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"Bahmni concepts CSV file not found on server: {req.concepts_csv or '(none provided)'}. Please select or upload the concepts CSV file first."
        )
    if req.sets_csv and not Path(req.sets_csv).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"Bahmni concept sets CSV file not found on server: {req.sets_csv}."
        )
    job_id = _start_concept_job(
        "bahmni_convert",
        run_bahmni_convert_worker,
        concepts_csv=req.concepts_csv,
        sets_csv=req.sets_csv,
        output_dir=req.output_dir,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-02: OpenMRS 3.x Concept & Set Importer
# ==============================================================================
class CheckClassesRequest(BaseModel):
    concepts_file: str
    sets_file: Optional[str] = None
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/check-classes")
async def check_classes(
    req: CheckClassesRequest,
    current_user: dict = Depends(get_current_user),
):
    client = get_openmrs_client(req.base_url, req.username, req.password)
    with open(req.concepts_file, encoding="utf-8") as f:
        concepts = json.load(f)
    concept_sets = []
    if req.sets_file and Path(req.sets_file).is_file():
        with open(req.sets_file, encoding="utf-8") as f:
            concept_sets = json.load(f)

    res = check_concept_classes(client, concepts, concept_sets)
    return res


class ConceptImportRequest(BaseModel):
    concepts_file: str
    sets_file: Optional[str] = None
    dry_run: bool = True
    output_dir: Optional[str] = None
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/import")
async def import_concepts(
    req: ConceptImportRequest,
    current_user: dict = Depends(get_current_user),
):
    if not req.concepts_file or not Path(req.concepts_file).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"Concepts JSON file not found on server: {req.concepts_file or '(none provided)'}. Please select or upload the file first."
        )
    if req.sets_file and not Path(req.sets_file).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"Concept sets JSON file not found on server: {req.sets_file}."
        )
    job_id = _start_concept_job(
        "concept_import",
        run_concept_import_worker,
        concepts_file=req.concepts_file,
        sets_file=req.sets_file,
        dry_run=req.dry_run,
        output_dir=req.output_dir,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-03: Export Concept Set from Live OpenMRS 3.x
# ==============================================================================
class SearchSetsRequest(BaseModel):
    term: str
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/search-sets")
async def search_sets(
    req: SearchSetsRequest,
    current_user: dict = Depends(get_current_user),
):
    client = get_openmrs_client(req.base_url, req.username, req.password)
    results = search_concept_sets(client, req.term)
    return {
        "results": [
            {
                "uuid": c["uuid"],
                "display": c.get("display") or (c.get("names", [{}])[0].get("name", "") if c.get("names") else c.get("uuid", "")),
                "concept_class": (c.get("conceptClass") or {}).get("display", "Set"),
                "members_count": len(c.get("setMembers", [])) if c.get("setMembers") is not None else 0,
            }
            for c in results
        ]
    }


class ExportSetRequest(BaseModel):
    root_uuid: Optional[str] = None
    concept_set_uuid: Optional[str] = None
    concept_set_name: Optional[str] = None
    name: Optional[str] = None
    term: Optional[str] = None
    output_dir: Optional[str] = None
    dry_run: bool = False
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/export-set")
async def export_set(
    req: ExportSetRequest,
    current_user: dict = Depends(get_current_user),
):
    target = (req.concept_set_name or req.name or req.term or req.root_uuid or req.concept_set_uuid or "").strip()
    if not target:
        raise HTTPException(
            status_code=400,
            detail="Concept Set Name or UUID is required. Please provide a concept set name or UUID to export."
        )
    job_id = _start_concept_job(
        "export_concept_set",
        run_export_set_worker,
        root_uuid=target,
        output_dir=req.output_dir,
        dry_run=req.dry_run,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-04: DHIS2 Metadata/Excel to Concept Folders
# ==============================================================================
class ExtractProgramsRequest(BaseModel):
    file_path: str


@router.post("/extract-programs")
async def extract_programs_endpoint(
    req: ExtractProgramsRequest,
    current_user: dict = Depends(get_current_user),
):
    path = Path(req.file_path)
    if not path.is_file():
        raise HTTPException(
            status_code=400,
            detail=f"File not found on server: {req.file_path}. Please upload or select a valid file."
        )
    try:
        programs = extract_programs_from_file(path)
        return {
            "status": "ok",
            "file_path": str(path),
            "file_name": path.name,
            "programs": programs,
            "count": len(programs),
        }
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Failed to extract programs from {path.name}: {str(e)}"
        )


class Dhis2ToConceptsRequest(BaseModel):
    source_type: Optional[str] = "json"  # "json" or "dictionary" / "csv"
    file_path: Optional[str] = None
    excel_paths: Optional[Any] = None
    json_path: Optional[str] = None
    selected_program_ids: Optional[List[str]] = None
    output_dir: Optional[str] = None
    dry_run: bool = False


@router.post("/dhis2-to-concepts")
@router.post("/convert-dhis2")
async def dhis2_to_concepts(
    req: Dhis2ToConceptsRequest,
    current_user: dict = Depends(get_current_user),
):
    json_file = req.json_path
    excel_list = None

    if req.file_path:
        p = Path(req.file_path.strip())
        if req.source_type == "json" or p.suffix.lower() == ".json":
            json_file = str(p)
        else:
            excel_list = [str(p)]

    if req.excel_paths and not excel_list:
        if isinstance(req.excel_paths, list):
            excel_list = [str(p).strip() for p in req.excel_paths if str(p).strip()]
        elif isinstance(req.excel_paths, str):
            excel_list = [p.strip() for p in req.excel_paths.split(",") if p.strip()]

    if not json_file and not excel_list:
        raise HTTPException(
            status_code=400,
            detail="At least one DHIS2 metadata JSON file or Data Dictionary CSV/Excel file must be provided."
        )
    if json_file and not Path(json_file).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"DHIS2 metadata JSON file not found: {json_file}."
        )
    if excel_list:
        for ep in excel_list:
            if not Path(ep).is_file():
                raise HTTPException(
                    status_code=400,
                    detail=f"Data dictionary file not found on server: {ep}."
                )

    job_id = _start_concept_job(
        "dhis2_to_concepts",
        run_dhis2_metadata_convert_worker,
        excel_paths=excel_list,
        json_path=json_file,
        selected_program_ids=req.selected_program_ids,
        output_dir=req.output_dir,
        dry_run=req.dry_run,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-05: Bulk Import Concepts from Program Folders
# ==============================================================================
class BulkFolderImportRequest(BaseModel):
    program_dir: Optional[str] = None
    folder_path: Optional[str] = None
    dry_run: bool = True
    output_dir: Optional[str] = None
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.get("/concept-directories")
async def get_concept_directories_endpoint(current_user: dict = Depends(get_current_user)):
    """List all detected concept program directories containing concept JSON files."""
    from backend.modules.concepts.bulk_folder_importer import get_available_concept_directories
    return {"directories": get_available_concept_directories()}


@router.post("/scan-bulk-folder")
async def scan_bulk_folder_endpoint(
    req: BulkFolderImportRequest,
    current_user: dict = Depends(get_current_user),
):
    target_dir_raw = (req.program_dir or req.folder_path or "").strip()
    if not target_dir_raw:
        raise HTTPException(status_code=400, detail="Please select or provide a program directory path.")

    from backend.modules.concepts.bulk_folder_importer import resolve_concept_directory, scan_folder
    try:
        resolved_dir = resolve_concept_directory(target_dir_raw)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    steps = scan_folder(resolved_dir)
    total_c = sum(len(s["concepts"]) for s in steps)
    total_s = sum(len(s["concept_sets"]) for s in steps)
    preview = [
        {
            "rel_path": s["rel_path"],
            "concepts_count": len(s["concepts"]),
            "sets_count": len(s["concept_sets"]),
        }
        for s in steps[:20]
    ]
    return {
        "status": "success",
        "resolved_path": str(resolved_dir),
        "folders_count": len(steps),
        "total_concepts": total_c,
        "total_sets": total_s,
        "preview": preview,
    }


@router.post("/bulk-folder-import")
@router.post("/bulk-import")
async def bulk_folder_import(
    req: BulkFolderImportRequest,
    current_user: dict = Depends(get_current_user),
):
    target_dir_raw = (req.program_dir or req.folder_path or "").strip()
    if not target_dir_raw:
        raise HTTPException(
            status_code=400,
            detail="Program directory path is required. Please select or browse a directory containing concept JSON files."
        )

    from backend.modules.concepts.bulk_folder_importer import resolve_concept_directory
    try:
        resolved_dir = resolve_concept_directory(target_dir_raw)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    job_id = _start_concept_job(
        "bulk_folder_import",
        run_bulk_folder_import_worker,
        program_dir=str(resolved_dir),
        dry_run=req.dry_run,
        output_dir=req.output_dir,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
    )
    return {
        "status": "submitted",
        "job_id": job_id,
        "resolved_path": str(resolved_dir),
    }


# ==============================================================================
# CM-06: DHIS2 Metadata to O3 Form Schemas
# ==============================================================================
class GenerateSchemasRequest(BaseModel):
    program_name: Optional[str] = "Program"
    metadata_path: Optional[str] = None
    metadata_file: Optional[str] = None
    concepts_path: Optional[str] = None
    concepts_file: Optional[str] = None
    output_dir: Optional[str] = None
    encounter_type: str = ""
    data_dictionary_path: Optional[str] = None
    dry_run: bool = False


@router.post("/generate-schemas")
async def generate_schemas(
    req: GenerateSchemasRequest,
    current_user: dict = Depends(get_current_user),
):
    prog_name = req.program_name or "Program"
    meta_p = (req.metadata_path or req.metadata_file or "").strip()
    conc_p = (req.concepts_path or req.concepts_file or "").strip()

    if not meta_p or not Path(meta_p).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"DHIS2 metadata JSON file not found: {meta_p or '(none provided)'}. Please select or upload the file first."
        )
    if not conc_p or not Path(conc_p).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"OpenMRS concepts CSV file not found: {conc_p or '(none provided)'}. Please select or upload the file first."
        )
    if req.data_dictionary_path and not Path(req.data_dictionary_path).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"Data dictionary Excel file not found: {req.data_dictionary_path}."
        )

    job_id = _start_concept_job(
        "generate_schemas",
        run_generate_schemas_worker,
        program_name=prog_name,
        metadata_path=meta_p,
        concepts_path=conc_p,
        output_dir=req.output_dir,
        encounter_type=req.encounter_type,
        data_dictionary_path=req.data_dictionary_path,
        dry_run=req.dry_run,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-07: Export All Concepts from OpenMRS 3.x
# ==============================================================================
class ExportAllConceptsRequest(BaseModel):
    export_format: Optional[str] = None
    format: Optional[str] = None
    output_dir: Optional[str] = None
    output_file: Optional[str] = None
    output_filename: Optional[str] = None
    dry_run: bool = False
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/export-all")
async def export_all(
    req: ExportAllConceptsRequest,
    current_user: dict = Depends(get_current_user),
):
    fmt = (req.export_format or req.format or "csv").strip().lower()
    if fmt not in ("csv", "json"):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid export format: {fmt}. Must be 'csv' or 'json'."
        )

    out_file = (req.output_file or req.output_filename or "").strip() or None

    job_id = _start_concept_job(
        "export_all_concepts",
        run_export_all_worker,
        export_format=fmt,
        output_dir=req.output_dir,
        output_filename=out_file,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-08: Advanced Form Schema Generator with Logic
# ==============================================================================
class GenerateEnhancedSchemasRequest(BaseModel):
    program_name: Optional[str] = "Program"
    metadata_path: Optional[str] = None
    metadata_file: Optional[str] = None
    concepts_path: Optional[str] = None
    concepts_file: Optional[str] = None
    output_dir: Optional[str] = None
    encounter_type: str = ""
    data_dictionary_path: Optional[str] = None
    dry_run: bool = False


@router.post("/generate-enhanced-schemas")
@router.post("/enhanced-generator")
async def generate_enhanced_schemas(
    req: GenerateEnhancedSchemasRequest,
    current_user: dict = Depends(get_current_user),
):
    prog_name = req.program_name or "Program"
    meta_p = (req.metadata_path or req.metadata_file or "").strip()
    conc_p = (req.concepts_path or req.concepts_file or "").strip()

    if not meta_p or not Path(meta_p).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"DHIS2 metadata JSON file not found: {meta_p or '(none provided)'}. Please select or upload the file first."
        )
    if not conc_p or not Path(conc_p).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"OpenMRS concepts CSV file not found: {conc_p or '(none provided)'}. Please select or upload the file first."
        )
    if req.data_dictionary_path and not Path(req.data_dictionary_path).is_file():
        raise HTTPException(
            status_code=400,
            detail=f"Data dictionary Excel file not found: {req.data_dictionary_path}."
        )

    job_id = _start_concept_job(
        "generate_enhanced_schemas",
        run_generate_enhanced_schemas_worker,
        program_name=prog_name,
        metadata_path=meta_p,
        concepts_path=conc_p,
        output_dir=req.output_dir,
        encounter_type=req.encounter_type,
        data_dictionary_path=req.data_dictionary_path,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-09: Merge Form Schemas (Rules + Layout)
# ==============================================================================
class MergeSchemasRequest(BaseModel):
    base_dir: str
    fix_dir: Optional[str] = None
    source_dir: Optional[str] = None
    adjusted_dir: Optional[str] = None
    output_dir: Optional[str] = None
    out_dir: Optional[str] = None
    dry_run: bool = False


@router.post("/merge-schemas")
async def merge_schemas(
    req: MergeSchemasRequest,
    current_user: dict = Depends(get_current_user),
):
    target_fix = (req.fix_dir or req.source_dir or req.adjusted_dir or "").strip()
    if not req.base_dir or not Path(req.base_dir).is_dir():
        raise HTTPException(
            status_code=400,
            detail=f"Base schemas directory not found: {req.base_dir or '(none provided)'}."
        )
    if not target_fix or not Path(target_fix).is_dir():
        raise HTTPException(
            status_code=400,
            detail=f"Adjusted / Fixed schemas directory not found: {target_fix or '(none provided)'}."
        )

    out_d = req.output_dir or req.out_dir or None
    job_id = _start_concept_job(
        "merge_schemas",
        run_merge_schemas_worker,
        base_dir=req.base_dir,
        fix_dir=target_fix,
        output_dir=out_d,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-09: Export Form Concepts (JSON) from OpenMRS 3.x
# ==============================================================================
class ExportFormConceptsRequest(BaseModel):
    forms_dir: str
    output_dir: Optional[str] = None
    dry_run: bool = False
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/export-form-concepts")
async def export_form_concepts_endpoint(
    req: ExportFormConceptsRequest,
    current_user: dict = Depends(get_current_user),
):
    if not req.forms_dir or not Path(req.forms_dir).is_dir():
        raise HTTPException(
            status_code=400,
            detail=f"Forms directory not found on server: {req.forms_dir or '(none provided)'}."
        )

    job_id = _start_concept_job(
        "export_form_concepts",
        run_export_form_concepts_worker,
        forms_dir=req.forms_dir,
        output_dir=req.output_dir,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-10: Batch Import Form Schemas to OpenMRS 3.x
# ==============================================================================
class ImportFormSchemasRequest(BaseModel):
    forms_dir: str
    dry_run: bool = False
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/import-schemas")
async def import_form_schemas_endpoint(
    req: ImportFormSchemasRequest,
    current_user: dict = Depends(get_current_user),
):
    target_path = Path(req.forms_dir) if req.forms_dir else None
    if not target_path or not target_path.exists():
        fname = Path(req.forms_dir).name if req.forms_dir else ""
        cand_upload = settings.uploads_dir / fname
        cand_schema_local = Path(settings.DATA_DIR) / "schemas" / fname
        cand_schema_docker = Path("/data/schemas") / fname
        if fname and cand_upload.exists():
            req.forms_dir = str(cand_upload)
        elif fname and cand_schema_local.exists():
            req.forms_dir = str(cand_schema_local)
        elif fname and cand_schema_docker.exists():
            req.forms_dir = str(cand_schema_docker)
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Forms directory or file not found on server: {req.forms_dir or '(none provided)'}."
            )

    job_id = _start_concept_job(
        "import_form_schemas",
        run_import_form_schemas_worker,
        forms_dir=req.forms_dir,
        dry_run=req.dry_run,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-14: Import Concept Drug Formulations to OpenMRS 3.x
# ==============================================================================
class ConceptDrugImportRequest(BaseModel):
    path: str
    file_format: Optional[str] = "auto"
    dry_run: bool = True
    output_dir: Optional[str] = None
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/scan-drugs")
async def scan_concept_drugs_endpoint(
    req: ConceptDrugImportRequest,
    current_user: dict = Depends(get_current_user),
):
    target_path = (req.path or "").strip()
    if not target_path:
        raise HTTPException(status_code=400, detail="Please select or provide a CSV or JSON file or directory path.")

    try:
        files = resolve_drug_input_files(target_path, file_format=req.file_format or "auto")
        scan = scan_drug_files(files, file_format=req.file_format or "auto")
        return {
            "status": "success",
            "path": target_path,
            "format": req.file_format or "auto",
            "total_files": len(files),
            **scan,
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/import-drugs")
async def import_concept_drugs_endpoint(
    req: ConceptDrugImportRequest,
    current_user: dict = Depends(get_current_user),
):
    target_path = (req.path or "").strip()
    if not target_path:
        raise HTTPException(
            status_code=400,
            detail="Drug formulation file or directory path is required. Please select or upload a CSV or JSON file."
        )

    try:
        resolve_drug_input_files(target_path, file_format=req.file_format or "auto")
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    job_id = _start_concept_job(
        "concept_drug_import",
        run_concept_drug_import_worker,
        path=target_path,
        file_format=req.file_format or "auto",
        dry_run=req.dry_run,
        output_dir=req.output_dir,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-11: OpenMRS 2.1 Concept Exporter (Legacy)
# ==============================================================================
class Legacy21ExportRequest(BaseModel):
    output_dir: Optional[str] = None
    filename: Optional[str] = "concepts.csv"
    server_type: Optional[str] = "bahmni"
    deployment_type: Optional[str] = None  # 'centos' | 'docker' | 'windows_docker' (None inherits saved SSH mode)
    export_mode: Optional[str] = "auto"  # 'auto' | 'db' | 'rest'
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    page_limit: Optional[int] = 250
    delay_ms: Optional[int] = 500
    adaptive_throttle: Optional[bool] = True
    db_container: Optional[str] = None
    db_name: Optional[str] = None
    db_user: Optional[str] = None
    db_password: Optional[str] = None
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None


@router.post("/legacy-21/export")
@router.post("/legacy-export")
async def legacy21_export(
    req: Legacy21ExportRequest,
    current_user: dict = Depends(get_current_user),
):
    job_id = _start_concept_job(
        "legacy21_export",
        run_legacy21_export_worker,
        output_dir=req.output_dir,
        filename=req.filename,
        server_type=req.server_type,
        deployment_type=req.deployment_type,
        export_mode=req.export_mode,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
        page_limit=req.page_limit,
        delay_ms=req.delay_ms,
        adaptive_throttle=req.adaptive_throttle,
        db_container=req.db_container,
        db_name=req.db_name,
        db_user=req.db_user,
        db_password=req.db_password,
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_user=req.ssh_user,
        ssh_password=req.ssh_password,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-12: OpenMRS 2.1 DHIS2 Concept Converter (Legacy)
# ==============================================================================
class Legacy21ConvertRequest(BaseModel):
    input_file: str
    parent_folder: str = "MID"
    output_dir: Optional[str] = None


@router.post("/legacy-21/dhis2-convert")
@router.post("/legacy-convert")
async def legacy21_convert(
    req: Legacy21ConvertRequest,
    current_user: dict = Depends(get_current_user),
):
    job_id = _start_concept_job(
        "legacy21_convert",
        run_legacy21_convert_worker,
        input_file=req.input_file,
        parent_folder=req.parent_folder,
        output_dir=req.output_dir,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-13: OpenMRS 2.1 / Bahmni Bulk Concept Importer (Legacy)
# ==============================================================================
class Legacy21BulkImportRequest(BaseModel):
    export_file: Optional[str] = None
    folder: Optional[str] = None
    mode: str = "api"
    apply: bool = False
    server_type: Optional[str] = "bahmni"
    deployment_type: Optional[str] = None  # 'centos' | 'docker' | 'windows_docker' (None inherits saved SSH mode)
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    output_dir: Optional[str] = None
    strict_set_check: bool = False
    check_only: bool = False
    delay_ms: int = 200
    batch_size: int = 100
    max_latency_ms: Optional[int] = None
    add_to_obs_templates: bool = True
    existing_form_policy: str = "keep"  # 'keep' | 'readonly_ui' | 'archive_dashboard'
    extra_existing_form_matches: Optional[List[Dict[str, Any]]] = None
    deploy_configs_ssh: bool = True
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    docker_container: Optional[str] = None


@router.post("/legacy-21/bulk-import")
@router.post("/legacy-bulk-import")
async def legacy21_bulk_import(
    req: Legacy21BulkImportRequest,
    current_user: dict = Depends(get_current_user),
):
    if not req.folder and not req.check_only:
        raise HTTPException(
            status_code=400,
            detail="Concept folder path or zip archive is required.",
        )

    job_id = _start_concept_job(
        "legacy21_bulk_import",
        run_legacy21_bulk_import_worker,
        export_file=req.export_file or "",
        folder=req.folder or "",
        mode=req.mode or "api",
        apply=req.apply,
        server_type=req.server_type or "bahmni",
        deployment_type=req.deployment_type,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
        output_dir=req.output_dir,
        strict_set_check=req.strict_set_check,
        check_only=req.check_only,
        delay_ms=req.delay_ms if req.delay_ms is not None else 200,
        batch_size=req.batch_size or 100,
        max_latency_ms=req.max_latency_ms,
        add_to_obs_templates=req.add_to_obs_templates,
        existing_form_policy=req.existing_form_policy or "keep",
        extra_existing_form_matches=req.extra_existing_form_matches,
        deploy_configs_ssh=req.deploy_configs_ssh,
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_user=req.ssh_user,
        ssh_password=req.ssh_password,
        ssh_remote_dir=req.ssh_remote_dir,
        docker_container=req.docker_container,
    )
    return {"status": "submitted", "job_id": job_id}


class Legacy21SimilarFormsScanRequest(BaseModel):
    folder: Optional[str] = None
    export_file: Optional[str] = None
    server_type: Optional[str] = "bahmni"
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@router.post("/legacy-21/similar-forms-scan")
@router.post("/legacy-similar-forms-scan")
async def legacy21_similar_forms_scan(
    req: Legacy21SimilarFormsScanRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        return scan_similar_existing_forms_sync(
            folder=req.folder,
            export_file=req.export_file,
            server_type=req.server_type or "bahmni",
            base_url=req.base_url,
            username=req.username,
            password=req.password,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Could not scan existing forms: {exc}")


class Legacy21ApplyExistingFormsRequest(BaseModel):
    policy: str = "readonly_ui"  # 'readonly_ui' | 'archive_dashboard'
    selected_forms: List[Dict[str, Any]] = Field(default_factory=list)
    server_type: Optional[str] = "bahmni"
    deployment_type: Optional[str] = None
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    output_dir: Optional[str] = None
    deploy_configs_ssh: bool = True
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    docker_container: Optional[str] = None


@router.post("/legacy-21/apply-existing-forms")
@router.post("/legacy-apply-existing-forms")
async def legacy21_apply_existing_forms(
    req: Legacy21ApplyExistingFormsRequest,
    current_user: dict = Depends(get_current_user),
):
    if not req.selected_forms:
        raise HTTPException(
            status_code=400,
            detail="Please scan and tick at least one existing form first.",
        )
    job_id = _start_concept_job(
        "legacy21_apply_existing_forms",
        run_legacy21_apply_existing_forms_worker,
        policy=req.policy or "readonly_ui",
        selected_forms=req.selected_forms,
        server_type=req.server_type or "bahmni",
        deployment_type=req.deployment_type,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
        output_dir=req.output_dir,
        deploy_configs_ssh=req.deploy_configs_ssh,
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_user=req.ssh_user,
        ssh_password=req.ssh_password,
        ssh_remote_dir=req.ssh_remote_dir,
        docker_container=req.docker_container,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-21: Unlock Read-Only Forms (Restore Data Entry & Editing)
# ==============================================================================
class Legacy21FetchReadonlyFormsRequest(BaseModel):
    server_type: Optional[str] = "bahmni"
    deployment_type: Optional[str] = None
    base_url: Optional[str] = None
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    docker_container: Optional[str] = None


@router.post("/legacy-21/readonly-forms-fetch")
@router.post("/legacy-readonly-forms-fetch")
async def legacy21_readonly_forms_fetch(
    req: Legacy21FetchReadonlyFormsRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        return fetch_readonly_forms_sync(
            server_type=req.server_type or "bahmni",
            deployment_type=req.deployment_type,
            base_url=req.base_url,
            ssh_host=req.ssh_host,
            ssh_port=req.ssh_port,
            ssh_user=req.ssh_user,
            ssh_password=req.ssh_password,
            ssh_remote_dir=req.ssh_remote_dir,
            docker_container=req.docker_container,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"Could not fetch read-only forms: {exc}")


class Legacy21UnlockReadonlyFormsRequest(BaseModel):
    selected_forms: List[Dict[str, Any]] = Field(default_factory=list)
    unlock_all: bool = False
    server_type: Optional[str] = "bahmni"
    deployment_type: Optional[str] = None
    base_url: Optional[str] = None
    output_dir: Optional[str] = None
    deploy_configs_ssh: bool = True
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    docker_container: Optional[str] = None


@router.post("/legacy-21/unlock-readonly-forms")
@router.post("/legacy-unlock-readonly-forms")
async def legacy21_unlock_readonly_forms(
    req: Legacy21UnlockReadonlyFormsRequest,
    current_user: dict = Depends(get_current_user),
):
    if not req.unlock_all and not req.selected_forms:
        raise HTTPException(
            status_code=400,
            detail="Please fetch read-only forms and tick at least one form to unlock.",
        )
    job_id = _start_concept_job(
        "legacy21_unlock_readonly_forms",
        run_legacy21_unlock_readonly_forms_worker,
        selected_forms=req.selected_forms,
        unlock_all=req.unlock_all,
        server_type=req.server_type or "bahmni",
        deployment_type=req.deployment_type,
        base_url=req.base_url,
        output_dir=req.output_dir,
        deploy_configs_ssh=req.deploy_configs_ssh,
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_user=req.ssh_user,
        ssh_password=req.ssh_password,
        ssh_remote_dir=req.ssh_remote_dir,
        docker_container=req.docker_container,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-15: OpenMRS 2.1 / Bahmni DD Differences Concept Converter (Legacy)
# ==============================================================================
class Legacy21DdDiffConvertRequest(BaseModel):
    dd_file: str
    existing_concepts_file: str
    parent_folder: str = "NCF_Added"
    output_dir: Optional[str] = None


@router.post("/legacy-21/dd-diff-convert")
@router.post("/legacy-dd-diff-convert")
async def legacy21_dd_diff_convert(
    req: Legacy21DdDiffConvertRequest,
    current_user: dict = Depends(get_current_user),
):
    if not (req.dd_file or "").strip():
        raise HTTPException(
            status_code=400,
            detail="DD Differences Excel (.xlsx) file is required.",
        )
    if not (req.existing_concepts_file or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Existing Server Concepts CSV file is required.",
        )

    job_id = _start_concept_job(
        "legacy21_dd_diff_convert",
        run_legacy21_dd_diff_convert_worker,
        dd_file=req.dd_file,
        existing_concepts_file=req.existing_concepts_file,
        parent_folder=req.parent_folder or "NCF_Added",
        output_dir=req.output_dir,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-16: Bahmni 0.93 Clinical Config Merger & SSH Deployer (Legacy)
# ==============================================================================
class Legacy21SshTestRequest(BaseModel):
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    server_type: Optional[str] = "bahmni"
    deployment_type: Optional[str] = None  # 'centos' | 'docker' | 'windows_docker'
    docker_container: Optional[str] = None


@router.post("/legacy-21/ssh-test")
@router.post("/legacy-ssh-test")
async def legacy21_ssh_test(
    req: Legacy21SshTestRequest,
    current_user: dict = Depends(get_current_user),
):
    from backend.core.database import get_server_connection
    from backend.modules.concepts.bahmni_ssh_deployer import (
        DEFAULT_CLINICAL_DIR,
        DEFAULT_DOCKER_DIR,
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_target,
        sanitize_remote_dir_for_mode,
        test_ssh_connection,
    )

    saved_ssh = get_server_connection("bahmni_ssh")
    saved_ssh_url = saved_ssh.get("base_url") if saved_ssh else ""
    deploy_mode = normalize_deployment_type(
        req.deployment_type,
        ssh_url=req.ssh_host or saved_ssh_url,
        remote_dir=req.ssh_remote_dir,
    )
    eff_default_dir = DEFAULT_DOCKER_DIR if deploy_mode in ("docker", "windows_docker") else DEFAULT_CLINICAL_DIR

    saved_host, saved_port, saved_rdir = parse_ssh_target(saved_ssh_url, default_dir=eff_default_dir)
    saved_rdir = sanitize_remote_dir_for_mode(saved_rdir, deploy_mode, default_dir=eff_default_dir)

    fallback_url = ""
    if not (req.ssh_host or "").strip() and not saved_host:
        conn = get_server_connection(req.server_type or "bahmni") or get_server_connection("bahmni")
        if conn:
            fallback_url = (conn.get("base_url") or "").strip()

    if (req.ssh_host or "").strip():
        host, parsed_port, parsed_rdir = parse_ssh_target(req.ssh_host, default_dir=saved_rdir or eff_default_dir)
        port = int(req.ssh_port or parsed_port or saved_port or 22)
        remote_dir = sanitize_remote_dir_for_mode(
            (req.ssh_remote_dir or "").strip() or parsed_rdir or saved_rdir or eff_default_dir,
            deploy_mode,
            default_dir=eff_default_dir,
        )
    else:
        host = saved_host or parse_ssh_target("", fallback_url or "https://172.16.75.128")[0]
        port = int(req.ssh_port or saved_port or 22)
        remote_dir = sanitize_remote_dir_for_mode(
            (req.ssh_remote_dir or "").strip() or saved_rdir or eff_default_dir,
            deploy_mode,
            default_dir=eff_default_dir,
        )

    default_user = "Administrator" if deploy_mode == "windows_docker" else "root"
    username = (req.ssh_user or "").strip() or (saved_ssh.get("username") if saved_ssh else "") or default_user
    password = req.ssh_password or (saved_ssh.get("secret") if saved_ssh else "") or ""

    if not host:
        raise HTTPException(status_code=400, detail="SSH host/IP is required (configure Bahmni Server SSH in Settings & Connections).")
    local_win = is_local_windows_docker(host, deploy_mode, ssh_url=req.ssh_host or saved_ssh_url, remote_dir=remote_dir)
    if not password and not local_win:
        raise HTTPException(status_code=400, detail="SSH password is required (configure Bahmni Server SSH in Settings & Connections or provide an override).")
    try:
        return test_ssh_connection(
            host=host,
            username=username,
            password=password,
            port=port,
            remote_clinical_dir=remote_dir,
            deployment_type=deploy_mode,
            docker_container=req.docker_container,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"SSH connection failed: {exc}")


class Legacy21SshRollbackRequest(BaseModel):
    backup_dir: str
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    deployment_type: Optional[str] = None
    docker_container: Optional[str] = None
    filenames: Optional[List[str]] = None


@router.post("/legacy-21/ssh-rollback")
@router.post("/legacy-ssh-rollback")
async def legacy21_ssh_rollback(
    req: Legacy21SshRollbackRequest,
    current_user: dict = Depends(get_current_user),
):
    if (current_user.get("role") or "").lower() == "viewer":
        raise HTTPException(status_code=403, detail="Viewer role cannot perform server rollbacks.")
    from backend.core.database import get_server_connection
    from backend.modules.concepts.bahmni_ssh_deployer import (
        DEFAULT_CLINICAL_DIR,
        DEFAULT_DOCKER_DIR,
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_target,
        rollback_configs_via_ssh,
        sanitize_remote_dir_for_mode,
    )

    saved_ssh = get_server_connection("bahmni_ssh")
    saved_ssh_url = saved_ssh.get("base_url") if saved_ssh else ""
    deploy_mode = normalize_deployment_type(
        req.deployment_type,
        ssh_url=req.ssh_host or saved_ssh_url,
        remote_dir=req.ssh_remote_dir,
    )
    eff_default_dir = DEFAULT_DOCKER_DIR if deploy_mode in ("docker", "windows_docker") else DEFAULT_CLINICAL_DIR
    saved_host, saved_port, saved_rdir = parse_ssh_target(saved_ssh_url, default_dir=eff_default_dir)
    saved_rdir = sanitize_remote_dir_for_mode(saved_rdir, deploy_mode, default_dir=eff_default_dir)

    if (req.ssh_host or "").strip():
        host, parsed_port, parsed_rdir = parse_ssh_target(req.ssh_host, default_dir=saved_rdir or eff_default_dir)
        port = int(req.ssh_port or parsed_port or saved_port or 22)
        remote_dir = sanitize_remote_dir_for_mode(
            (req.ssh_remote_dir or "").strip() or parsed_rdir or saved_rdir or eff_default_dir,
            deploy_mode,
            default_dir=eff_default_dir,
        )
    else:
        host = saved_host
        port = int(req.ssh_port or saved_port or 22)
        remote_dir = sanitize_remote_dir_for_mode(
            (req.ssh_remote_dir or "").strip() or saved_rdir or eff_default_dir,
            deploy_mode,
            default_dir=eff_default_dir,
        )
    default_user = "Administrator" if deploy_mode == "windows_docker" else "root"
    username = (req.ssh_user or "").strip() or (saved_ssh.get("username") if saved_ssh else "") or default_user
    password = req.ssh_password or (saved_ssh.get("secret") if saved_ssh else "") or ""
    if not host:
        raise HTTPException(status_code=400, detail="SSH host/IP is required for rollback.")
    local_win = is_local_windows_docker(host, deploy_mode, ssh_url=req.ssh_host or saved_ssh_url, remote_dir=remote_dir)
    if not password and not local_win:
        raise HTTPException(status_code=400, detail="SSH password is required for rollback.")
    try:
        return rollback_configs_via_ssh(
            host=host,
            username=username,
            password=password,
            backup_dir=req.backup_dir,
            filenames=tuple(req.filenames) if req.filenames else ("app.json", "formConditions.js", "dashboard.json"),
            port=port,
            remote_clinical_dir=remote_dir,
            deployment_type=deploy_mode,
            docker_container=req.docker_container,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"SSH rollback failed: {exc}")


class Legacy21ConfigMergeRequest(BaseModel):
    source_mode: str = "live"  # 'live' (fetch via HTTPS) | 'upload' (manual files) | 'ssh' (fetch & deploy via SSH)
    server_type: Optional[str] = "bahmni"
    deployment_type: Optional[str] = None  # 'centos' | 'docker' | 'windows_docker'
    base_url: Optional[str] = None
    existing_app_file: Optional[str] = None
    existing_fc_file: Optional[str] = None
    generated_zip_file: Optional[str] = None
    generated_ui_file: Optional[str] = None
    generated_fc_file: Optional[str] = None
    output_dir: Optional[str] = None
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    docker_container: Optional[str] = None
    ssh_deploy: bool = False


@router.post("/legacy-21/config-merge")
@router.post("/legacy-config-merge")
async def legacy21_config_merge(
    req: Legacy21ConfigMergeRequest,
    current_user: dict = Depends(get_current_user),
):
    if not (
        (req.generated_zip_file or "").strip()
        or (req.generated_ui_file or "").strip()
        or (req.generated_fc_file or "").strip()
    ):
        raise HTTPException(
            status_code=400,
            detail="Please provide a CM-13 result ZIP archive or at least one generated config file (conceptSetUI.json / formConditions.js).",
        )
    if req.source_mode == "upload" and not (
        (req.existing_app_file or "").strip() or (req.existing_fc_file or "").strip()
    ):
        raise HTTPException(
            status_code=400,
            detail="In upload mode, please provide the hospital's existing app.json and/or formConditions.js.",
        )
    if req.source_mode == "ssh":
        from backend.core.database import get_server_connection
        from backend.modules.concepts.bahmni_ssh_deployer import is_local_windows_docker
        saved_ssh = get_server_connection("bahmni_ssh")
        saved_ssh_url = saved_ssh.get("base_url") if saved_ssh else ""
        has_pwd = bool((req.ssh_password or "") or (saved_ssh and (saved_ssh.get("secret") or "")))
        local_win = is_local_windows_docker(
            req.ssh_host or saved_ssh_url,
            req.deployment_type,
            ssh_url=req.ssh_host or saved_ssh_url,
            remote_dir=req.ssh_remote_dir,
        )
        if not has_pwd and not local_win:
            raise HTTPException(
                status_code=400,
                detail="No SSH password configured. Please save 'Bahmni Server (SSH)' in Settings & Connections or enter an override password.",
            )

    job_id = _start_concept_job(
        "legacy21_config_merge",
        run_legacy21_config_merge_worker,
        source_mode=req.source_mode or "live",
        server_type=req.server_type or "bahmni",
        deployment_type=req.deployment_type,
        base_url=req.base_url,
        existing_app_file=req.existing_app_file,
        existing_fc_file=req.existing_fc_file,
        generated_zip_file=req.generated_zip_file,
        generated_ui_file=req.generated_ui_file,
        generated_fc_file=req.generated_fc_file,
        output_dir=req.output_dir,
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_user=req.ssh_user,
        ssh_password=req.ssh_password,
        ssh_remote_dir=req.ssh_remote_dir,
        docker_container=req.docker_container,
        ssh_deploy=req.ssh_deploy,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-17: Bahmni 0.93 Tabular Form & Dashboard Importer (Legacy 2.1)
# ==============================================================================
class Legacy21TabularImportRequest(BaseModel):
    folder: str
    export_file: Optional[str] = None
    apply: bool = False
    config_only: bool = False
    server_type: Optional[str] = "bahmni"
    deployment_type: Optional[str] = None  # 'centos' | 'docker' | 'windows_docker' (None inherits saved SSH mode)
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    output_dir: Optional[str] = None
    strict_set_check: bool = False
    add_to_obs_templates: bool = True
    auto_allow_decimal: bool = True
    table_widget_mode: str = "interactive_html"  # 'interactive_html' | 'interactive_both' | 'primary' | 'fallback' | 'both'
    dashboard_tab_placement: str = "observations"  # 'observations' | 'dedicated' | 'general' | 'both'
    dedicated_tab_title: Optional[str] = None
    enable_native_tabular_obs: bool = True
    publish_forms2: bool = True
    deploy_configs_ssh: bool = True
    delay_ms: int = 200
    batch_size: int = 100
    max_latency_ms: Optional[int] = None
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    docker_container: Optional[str] = None


@router.post("/legacy-21/tabular-import")
@router.post("/legacy-tabular-import")
async def legacy21_tabular_import(
    req: Legacy21TabularImportRequest,
    current_user: dict = Depends(get_current_user),
):
    if not (req.folder or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Tabular form ZIP archive or folder path is required.",
        )

    job_id = _start_concept_job(
        "legacy21_tabular_import",
        run_legacy21_tabular_import_worker,
        folder=req.folder,
        export_file=req.export_file,
        apply=req.apply,
        config_only=req.config_only,
        server_type=req.server_type or "bahmni",
        deployment_type=req.deployment_type,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
        output_dir=req.output_dir,
        strict_set_check=req.strict_set_check,
        add_to_obs_templates=req.add_to_obs_templates,
        auto_allow_decimal=req.auto_allow_decimal,
        table_widget_mode=req.table_widget_mode or "interactive_html",
        dashboard_tab_placement=req.dashboard_tab_placement or "observations",
        dedicated_tab_title=req.dedicated_tab_title,
        enable_native_tabular_obs=req.enable_native_tabular_obs,
        publish_forms2=req.publish_forms2,
        deploy_configs_ssh=req.deploy_configs_ssh,
        delay_ms=req.delay_ms if req.delay_ms is not None else 200,
        batch_size=req.batch_size or 100,
        max_latency_ms=req.max_latency_ms,
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_user=req.ssh_user,
        ssh_password=req.ssh_password,
        ssh_remote_dir=req.ssh_remote_dir,
        docker_container=req.docker_container,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-18: OpenMRS 3 (O3) Tabular Form & Live In-Form Table Importer
# ==============================================================================
class Openmrs3TabularImportRequest(BaseModel):
    folder: str
    apply: bool = False
    config_only: bool = False
    publish_form: bool = True
    auto_allow_decimal: bool = True
    encounter_type: Optional[str] = None
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    output_dir: Optional[str] = None
    deploy_spa_ssh: bool = False
    deployment_type: Optional[str] = "docker"  # 'docker' | 'centos' | 'windows_docker'
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    docker_container: Optional[str] = None
    spa_dir: Optional[str] = None


@router.post("/openmrs3-tabular-import")
async def openmrs3_tabular_import(
    req: Openmrs3TabularImportRequest,
    current_user: dict = Depends(get_current_user),
):
    if not (req.folder or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Tabular form ZIP archive or folder path is required.",
        )

    job_id = _start_concept_job(
        "openmrs3_tabular_import",
        run_openmrs3_tabular_import_worker,
        folder=req.folder,
        apply=req.apply,
        config_only=req.config_only,
        publish_form=req.publish_form,
        auto_allow_decimal=req.auto_allow_decimal,
        encounter_type=req.encounter_type,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
        output_dir=req.output_dir,
        deploy_spa_ssh=req.deploy_spa_ssh,
        deployment_type=req.deployment_type or "docker",
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_user=req.ssh_user,
        ssh_password=req.ssh_password,
        docker_container=req.docker_container,
        spa_dir=req.spa_dir,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-19: OpenMRS 3 Careforms Bundle Importer (Concepts + UUID-Safe Schemas)
# ==============================================================================
class Openmrs3CareformsScanRequest(BaseModel):
    bundle_path: str


class Openmrs3CareformsImportRequest(BaseModel):
    bundle_path: str
    snapshot_path: str
    apply: bool = False
    existing_form_policy: str = "side_by_side"  # 'side_by_side' | 'update_draft' | 'skip'
    publish_forms: List[str] = Field(default_factory=list)
    maternal_encounter_type: Optional[str] = None
    neonatal_encounter_type: Optional[str] = None
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    output_dir: Optional[str] = None


@router.post("/careforms-scan")
async def openmrs3_careforms_scan(
    req: Openmrs3CareformsScanRequest,
    current_user: dict = Depends(get_current_user),
):
    import zipfile
    from backend.modules.concepts.openmrs3_careforms_importer import preview_careforms_bundle
    from backend.modules.concepts.service import _resolve_careforms_input_path

    try:
        resolved = _resolve_careforms_input_path(req.bundle_path, "Careforms bundle folder or ZIP")
        if resolved.is_file() and resolved.suffix.lower() == ".zip":
            import shutil

            extract_dir = settings.uploads_dir / f"careforms_scan_{resolved.stem}"
            shutil.rmtree(extract_dir, ignore_errors=True)
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(resolved, "r") as zf:
                zf.extractall(extract_dir)
            target_dir = extract_dir
        elif resolved.is_dir():
            target_dir = resolved
        else:
            raise ValueError("Careforms bundle must be a folder or .zip archive.")
        preview = preview_careforms_bundle(target_dir)
        return {"status": "success", **preview}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/careforms-import")
async def openmrs3_careforms_import(
    req: Openmrs3CareformsImportRequest,
    current_user: dict = Depends(get_current_user),
):
    if not (req.bundle_path or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Careforms bundle folder or ZIP archive path is required.",
        )
    if not (req.snapshot_path or "").strip():
        raise HTTPException(
            status_code=400,
            detail="CM-07 server concept snapshot (.json recommended or .csv) is required.",
        )

    job_id = _start_concept_job(
        "openmrs3_careforms_import",
        run_openmrs3_careforms_import_worker,
        bundle_path=req.bundle_path,
        snapshot_path=req.snapshot_path,
        apply=req.apply,
        existing_form_policy=req.existing_form_policy or "side_by_side",
        publish_forms=list(req.publish_forms or []),
        maternal_encounter_type=req.maternal_encounter_type,
        neonatal_encounter_type=req.neonatal_encounter_type,
        base_url=req.base_url,
        username=req.username,
        password=req.password,
        output_dir=req.output_dir,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# CM-20: OpenMRS 3 Existing Form Schema & Rules Updater (Zero Concept Writes)
# ==============================================================================
class Openmrs3FormUpdateScanRequest(BaseModel):
    forms_path: str


class Openmrs3FormUpdateRequest(BaseModel):
    forms_path: str
    update_mode: str = "rules_only"  # 'rules_only' | 'replace_schema'
    publish_mode: str = "preserve"  # 'preserve' | 'draft' | 'publish'
    clear_removed_rules: bool = False
    target_form_override: Optional[str] = None
    apply: bool = False
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    output_dir: Optional[str] = None


@router.post("/form-update-scan")
async def openmrs3_form_update_scan(
    req: Openmrs3FormUpdateScanRequest,
    current_user: dict = Depends(get_current_user),
):
    import zipfile
    from backend.modules.concepts.openmrs3_form_updater import preview_form_update_inputs
    from backend.modules.concepts.service import _resolve_careforms_input_path

    try:
        resolved = _resolve_careforms_input_path(req.forms_path, "Updated form schema (.json / folder / .zip)")
        if resolved.is_file() and resolved.suffix.lower() == ".zip":
            import shutil

            extract_dir = settings.uploads_dir / f"form_update_scan_{resolved.stem}"
            shutil.rmtree(extract_dir, ignore_errors=True)
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(resolved, "r") as zf:
                zf.extractall(extract_dir)
            target = extract_dir
        else:
            target = resolved
        preview = preview_form_update_inputs(target)
        return {"status": "success", **preview}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/form-update")
async def openmrs3_form_update(
    req: Openmrs3FormUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    if not (req.forms_path or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Updated form schema file (.json), folder, or .zip path is required.",
        )

    job_id = _start_concept_job(
        "openmrs3_form_update",
        run_openmrs3_form_update_worker,
        forms_path=req.forms_path,
        update_mode=req.update_mode or "rules_only",
        publish_mode=req.publish_mode or "preserve",
        clear_removed_rules=bool(req.clear_removed_rules),
        target_form_override=req.target_form_override,
        apply=bool(req.apply),
        base_url=req.base_url,
        username=req.username,
        password=req.password,
        output_dir=req.output_dir,
    )
    return {"status": "submitted", "job_id": job_id}


# ==============================================================================
# Unified Form Designer & Rule Studio (OpenMRS 3.x + Bahmni Legacy 2.1)
# ==============================================================================
class DesignerConnRequest(BaseModel):
    platform: str = "o3"  # 'o3' | 'bahmni'
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    insecure: bool = True
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_user: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_remote_dir: Optional[str] = None
    deployment_type: Optional[str] = None
    docker_container: Optional[str] = None


class DesignerConceptSearchRequest(DesignerConnRequest):
    query: str
    limit: int = 25


class DesignerLoadFormRequest(DesignerConnRequest):
    form_uuid: str
    form_type: str = "o3_schema"


class DesignerPreviewRequest(DesignerConnRequest):
    model: Dict[str, Any]


class DesignerApplyRequest(DesignerConnRequest):
    model: Dict[str, Any]
    apply: bool = False
    save_as_new: bool = False
    publish_mode: str = "preserve"  # 'preserve' | 'draft' | 'publish'
    deploy_via_ssh: bool = False


class DesignerDraftSaveRequest(BaseModel):
    name: str
    model: Dict[str, Any]
    draft_id: Optional[str] = None


class DesignerRollbackRequest(DesignerConnRequest):
    backup_id: str


def _resolve_designer_emr_creds(req: DesignerConnRequest) -> Dict[str, Any]:
    from backend.core.database import get_server_connection

    plat = "bahmni" if str(req.platform or "").lower() in ("bahmni", "legacy", "legacy21", "2.1") else "o3"
    saved = get_server_connection("bahmni") if plat == "bahmni" else get_server_connection("openmrs")
    saved_ssh = get_server_connection("bahmni_ssh") if plat == "bahmni" else None
    base_url = (req.base_url or "").strip() or (saved.get("base_url") if saved else "") or (
        settings.BAHMNI_URL if plat == "bahmni" else settings.OPENMRS_URL
    )
    username = (req.username or "").strip() or (saved.get("username") if saved else "") or (
        settings.BAHMNI_USERNAME if plat == "bahmni" else settings.OPENMRS_USERNAME
    )
    password = req.password or (saved.get("secret") if saved else "") or (
        settings.BAHMNI_PASSWORD if plat == "bahmni" else settings.OPENMRS_PASSWORD
    )
    ssh_cfg = {
        "ssh_host": req.ssh_host,
        "ssh_port": req.ssh_port,
        "ssh_user": req.ssh_user,
        "ssh_password": req.ssh_password,
        "ssh_remote_dir": req.ssh_remote_dir,
        "deployment_type": req.deployment_type,
        "docker_container": req.docker_container,
    }
    return {
        "platform": plat,
        "base_url": base_url,
        "username": username,
        "password": password,
        "insecure": bool(req.insecure),
        "ssh_cfg": ssh_cfg,
        "saved_ssh": saved_ssh,
    }


def _require_non_viewer(current_user: dict) -> None:
    if str(current_user.get("role") or "").strip().lower() == "viewer":
        raise HTTPException(status_code=403, detail="Viewer role cannot modify forms, rules, or drafts.")


@router.post("/designer/forms")
async def designer_list_forms(
    req: DesignerConnRequest,
    current_user: dict = Depends(get_current_user),
):
    from backend.modules.concepts.form_designer import list_designer_forms

    creds = _resolve_designer_emr_creds(req)
    try:
        return list_designer_forms(
            platform=creds["platform"],
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            insecure=creds["insecure"],
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/designer/concepts/search")
async def designer_search_concepts(
    req: DesignerConceptSearchRequest,
    current_user: dict = Depends(get_current_user),
):
    from backend.modules.concepts.form_designer import search_designer_concepts

    creds = _resolve_designer_emr_creds(req)
    try:
        items = search_designer_concepts(
            platform=creds["platform"],
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            query=req.query,
            limit=req.limit,
            insecure=creds["insecure"],
        )
        return {"concepts": items}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/designer/load")
async def designer_load_form(
    req: DesignerLoadFormRequest,
    current_user: dict = Depends(get_current_user),
):
    from backend.modules.concepts.form_designer import load_designer_form

    creds = _resolve_designer_emr_creds(req)
    try:
        return load_designer_form(
            platform=creds["platform"],
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            form_uuid=req.form_uuid,
            form_type=req.form_type,
            insecure=creds["insecure"],
            ssh_cfg=creds["ssh_cfg"],
            saved_ssh=creds["saved_ssh"],
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/designer/preview")
async def designer_preview(
    req: DesignerPreviewRequest,
    current_user: dict = Depends(get_current_user),
):
    from backend.modules.concepts.form_designer import preview_designer_output

    creds = _resolve_designer_emr_creds(req)
    try:
        return preview_designer_output(
            model=req.model,
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            insecure=creds["insecure"],
            ssh_cfg=creds["ssh_cfg"],
            saved_ssh=creds["saved_ssh"],
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/designer/apply")
async def designer_apply(
    req: DesignerApplyRequest,
    current_user: dict = Depends(get_current_user),
):
    if req.apply:
        _require_non_viewer(current_user)
    from backend.modules.concepts.form_designer import apply_designer_to_emr

    creds = _resolve_designer_emr_creds(req)
    try:
        return apply_designer_to_emr(
            model=req.model,
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            insecure=creds["insecure"],
            apply=bool(req.apply),
            save_as_new=bool(req.save_as_new),
            publish_mode=req.publish_mode or "preserve",
            ssh_cfg=creds["ssh_cfg"],
            saved_ssh=creds["saved_ssh"],
            deploy_via_ssh=bool(req.deploy_via_ssh),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/designer/drafts")
async def designer_get_drafts(current_user: dict = Depends(get_current_user)):
    from backend.modules.concepts.form_designer import list_drafts

    return {"drafts": list_drafts()}


@router.post("/designer/drafts")
async def designer_save_draft(
    req: DesignerDraftSaveRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_non_viewer(current_user)
    from backend.modules.concepts.form_designer import save_draft

    return save_draft(req.name, req.model, draft_id=req.draft_id)


@router.delete("/designer/drafts/{draft_id}")
async def designer_delete_draft(
    draft_id: str,
    current_user: dict = Depends(get_current_user),
):
    _require_non_viewer(current_user)
    from backend.modules.concepts.form_designer import delete_draft

    if not delete_draft(draft_id):
        raise HTTPException(status_code=404, detail="Draft not found")
    return {"status": "deleted", "draftId": draft_id}


@router.get("/designer/backups")
async def designer_get_backups(current_user: dict = Depends(get_current_user)):
    from backend.modules.concepts.form_designer import list_backups

    return {"backups": list_backups()}


@router.post("/designer/rollback")
async def designer_rollback(
    req: DesignerRollbackRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_non_viewer(current_user)
    from backend.modules.concepts.form_designer import rollback_backup

    creds = _resolve_designer_emr_creds(req)
    try:
        return rollback_backup(
            backup_id=req.backup_id,
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            insecure=creds["insecure"],
            ssh_cfg=creds["ssh_cfg"],
            saved_ssh=creds["saved_ssh"],
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ==============================================================================
# Concept Artifact Download
# ==============================================================================
@router.get("/download/{filename:path}")
async def download_concept_artifact(
    filename: str,
    current_user: dict = Depends(get_current_user),
):
    from backend.core.storage import resolve_export_file, build_file_response

    file_path = resolve_export_file(filename)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail="Export file not found")

    return build_file_response(file_path)

