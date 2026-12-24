from __future__ import annotations

import datetime
import json
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

try:
    from backend.modules.interop.clients.fhir_client import FhirR4Client
    from backend.modules.interop.clients.openmrs_client import ApiClient, normalize_base_url
    from backend.modules.interop.config import FACILITY_CODES, MATERNAL_PROGRAM, O3_SCHEMA_ROOT
    from backend.modules.interop.core.context import PipelineContext, build_pipeline_context
    from backend.modules.interop.export.extractors import (
        determine_program_from_visit_type,
        get_patients_by_visit_type,
        normalize_date_filter,
        validate_date_range,
        write_patients_csv,
    )
    from backend.modules.interop.import_.importer import import_rows
    from backend.modules.interop.o3app.extract import (
        determine_program_from_visit_type as determine_o3_program,
        get_patients_by_visit_type as get_o3_patients,
        write_o3_patients_csv,
    )
    from backend.modules.interop.o3app.schemas import FormRegistry, load_default_forms
    from backend.modules.interop.transform.pipeline import transform_rows
except ImportError:
    from clients.fhir_client import FhirR4Client
    from clients.openmrs_client import ApiClient, normalize_base_url
    from config import FACILITY_CODES, MATERNAL_PROGRAM, O3_SCHEMA_ROOT
    from core.context import PipelineContext, build_pipeline_context
    from export.extractors import (
        determine_program_from_visit_type,
        get_patients_by_visit_type,
        normalize_date_filter,
        validate_date_range,
        write_patients_csv,
    )
    from import_.importer import import_rows
    from o3app.extract import (
        determine_program_from_visit_type as determine_o3_program,
        get_patients_by_visit_type as get_o3_patients,
        write_o3_patients_csv,
    )
    from o3app.schemas import FormRegistry, load_default_forms
    from transform.pipeline import transform_rows


class EmrAdapter(ABC):
    """Pluggable read-only EMR extraction adapter feeding the unified IMNID ETL core."""

    system_name: str
    display_name: str

    def __init__(
        self,
        *,
        base_url: str,
        username: str,
        password: str,
        tls_verify=True,
    ) -> None:
        self.base_url = normalize_base_url(base_url)
        self.username = username
        self.password = password
        self.tls_verify = tls_verify
        self.api = ApiClient(
            base_url=self.base_url,
            username=username,
            password=password,
            tls_verify=tls_verify,
        )

    def authenticate(self) -> None:
        try:
            self.api.session_ok = self.api.login_session()
        except Exception:
            self.api.session_ok = False
            self.api.get_json(f"{self.api.base_url}/session")

    def resolve_program(self, visit_type_name: str) -> str:
        return determine_program_from_visit_type(visit_type_name)

    @abstractmethod
    def extract_to_csv(
        self,
        *,
        visit_type_name: str,
        facility_code: str,
        start_date: Optional[str],
        end_date: Optional[str],
        output_path: Path,
        program_value: str,
        pipeline_ctx: PipelineContext,
        log_callback: Optional[Callable[[str], None]] = None,
        progress_callback: Optional[Callable[..., None]] = None,
    ) -> Tuple[int, str]:
        """Extract bounded eligible visits to CSV and return (exported_count, active_protocol_label)."""


class BahmniAdapter(EmrAdapter):
    """Read-only adapter for Bahmni / OpenMRS 2.x via paginated REST v1."""

    system_name = "bahmni"
    display_name = "Bahmni (OpenMRS 2.x)"

    def extract_to_csv(
        self,
        *,
        visit_type_name: str,
        facility_code: str,
        start_date: Optional[str],
        end_date: Optional[str],
        output_path: Path,
        program_value: str,
        pipeline_ctx: PipelineContext,
        log_callback: Optional[Callable[[str], None]] = None,
        progress_callback: Optional[Callable[..., None]] = None,
    ) -> Tuple[int, str]:
        pipeline_ctx.check_cancelled()
        visit_types = self.api.get_visit_types()
        matched_visit = next(
            (
                vt
                for vt in visit_types
                if str(vt.get("name") or vt.get("display") or "").strip().lower() == visit_type_name.strip().lower()
            ),
            None,
        )
        if not matched_visit:
            raise RuntimeError(f"Visit type '{visit_type_name}' was not found on the Bahmni EMR server.")

        visits = self.api.get_visits(
            visit_start_date=start_date,
            visit_end_date=end_date,
            visit_type_uuid=matched_visit["uuid"],
        )
        patients = get_patients_by_visit_type(
            visits=visits,
            visit_type_uuid=matched_visit["uuid"],
            visit_start_date=start_date,
            visit_end_date=end_date,
            include_visit_end=True,
        )
        if log_callback:
            log_callback(f"[Bahmni REST v1] Matched {len(patients)} bounded visit(s) for '{visit_type_name}'.")

        count = write_patients_csv(
            api=self.api,
            patients=patients,
            output_filename=output_path,
            org_unit_code=facility_code,
            program_value=program_value,
            fetch_concurrency=8,
            cancel_event=pipeline_ctx.cancel_event,
            progress_callback=progress_callback,
            log_callback=log_callback,
        )
        return count, "OpenMRS REST v1"


class O3Adapter(EmrAdapter):
    """
    Read-only adapter for OpenMRS 3.x (O3) supporting FHIR R4
    (Patient, Encounter, Observation, RelatedPerson) alongside REST v1 Form Engine schemas.
    """

    system_name = "o3"
    display_name = "OpenMRS 3.x (O3)"

    def __init__(
        self,
        *,
        base_url: str,
        username: str,
        password: str,
        tls_verify=True,
        extraction_mode: str = "auto",
        schema_root: Optional[Path] = None,
    ) -> None:
        super().__init__(base_url=base_url, username=username, password=password, tls_verify=tls_verify)
        self.extraction_mode = (extraction_mode or "auto").strip().lower()
        self.schema_root = schema_root or O3_SCHEMA_ROOT
        self.fhir_client: Optional[FhirR4Client] = None
        if self.extraction_mode in ("auto", "fhir"):
            self.fhir_client = FhirR4Client(
                base_url=self.api.base_url,
                username=username,
                password=password,
                tls_verify=self.api.session.verify,
            )

    def resolve_program(self, visit_type_name: str) -> str:
        return determine_o3_program(visit_type_name)

    def extract_to_csv(
        self,
        *,
        visit_type_name: str,
        facility_code: str,
        start_date: Optional[str],
        end_date: Optional[str],
        output_path: Path,
        program_value: str,
        pipeline_ctx: PipelineContext,
        log_callback: Optional[Callable[[str], None]] = None,
        progress_callback: Optional[Callable[..., None]] = None,
    ) -> Tuple[int, str]:
        pipeline_ctx.check_cancelled()
        active_fhir: Optional[FhirR4Client] = None
        protocol_label = "OpenMRS REST v1"

        if self.fhir_client is not None and self.extraction_mode in ("auto", "fhir"):
            reachable, resources = self.fhir_client.probe_capability()
            if reachable:
                active_fhir = self.fhir_client
                protocol_label = (
                    "FHIR R4"
                    if self.extraction_mode == "fhir"
                    else "FHIR R4 + OpenMRS REST v1"
                )
                if log_callback:
                    log_callback(
                        f"[O3] FHIR R4 endpoint verified ({len(resources)} resource types); using {protocol_label}."
                    )
            elif self.extraction_mode == "fhir":
                active_fhir = self.fhir_client
                protocol_label = "FHIR R4"
            elif log_callback:
                log_callback("[O3] FHIR R4 /metadata unreachable; falling back to OpenMRS REST v1.")

        visit_types = self.api.get_visit_types()
        matched_visit = next(
            (
                vt
                for vt in visit_types
                if str(vt.get("name") or vt.get("display") or "").strip().lower() == visit_type_name.strip().lower()
            ),
            None,
        )
        if not matched_visit:
            raise RuntimeError(f"Visit type '{visit_type_name}' was not found on the OpenMRS 3 server.")

        visits = self.api.get_visits(
            visit_start_date=start_date,
            visit_end_date=end_date,
            visit_type_uuid=matched_visit["uuid"],
        )
        patients = get_o3_patients(
            visits=visits,
            visit_type_uuid=matched_visit["uuid"],
            visit_start_date=start_date,
            visit_end_date=end_date,
            visit_type_name=visit_type_name,
        )
        registry = load_default_forms(self.schema_root) if self.schema_root.is_dir() else FormRegistry([])
        if log_callback:
            log_callback(
                f"[{protocol_label}] Matched {len(patients)} bounded visit(s); loaded {len(registry.forms)} O3 form schemas."
            )

        count = write_o3_patients_csv(
            api=self.api,
            registry=registry,
            patients=patients,
            output_filename=output_path,
            org_unit_code=facility_code,
            program_value=program_value,
            fetch_concurrency=4,
            progress_callback=progress_callback,
            fhir_client=active_fhir,
            extraction_mode=self.extraction_mode,
            cancel_event=pipeline_ctx.cancel_event,
            log_callback=log_callback,
        )
        return count, protocol_label


def run_unified_sync(
    *,
    system: str,
    emr_base_url: str,
    emr_username: str,
    emr_password: str,
    facility_name: str,
    facility_code: str,
    visit_type_name: str,
    start_date: str,
    end_date: str,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    custom_mapping: Optional[Path] = None,
    custom_dict: Optional[Path] = None,
    custom_value: Optional[Path] = None,
    use_system_mapping: bool = False,
    extraction_mode: str = "auto",
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    emr_tls_verify=True,
    dhis2_tls_verify=True,
    output_dir: Optional[Path] = None,
    checkpoint_file: Optional[Path] = None,
    dry_run: bool = False,
    job_id: Optional[str] = None,
    cancel_event=None,
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[..., None]] = None,
) -> Dict[str, Any]:
    """
    Unified, thread-safe ETL orchestrator shared across Bahmni (OpenMRS 2.x) and OpenMRS 3.x (O3):
      1. Adapter-based non-invasive extraction (REST v1 / FHIR R4) with bounded visit windows
      2. Context-isolated transformation (PipelineContext, O(1) index, polarity-safe normalizer)
      3. Batched DHIS2 2.41 Tracker loading (POST /api/tracker?async=false&importStrategy=CREATE_AND_UPDATE&atomicMode=OBJECT)
         with cross-generation pre-flight dry-run parity and durable per-row cursor checkpoints.
    """
    start_ts = time.time()
    norm_start = normalize_date_filter(start_date or "")
    norm_end = normalize_date_filter(end_date or "")
    validate_date_range(norm_start, norm_end)

    norm_sys = "o3" if system.lower() in ("o3", "openmrs3", "openmrs 3.x") else "bahmni"
    adapter: EmrAdapter = (
        O3Adapter(
            base_url=emr_base_url,
            username=emr_username,
            password=emr_password,
            tls_verify=emr_tls_verify,
            extraction_mode=extraction_mode,
        )
        if norm_sys == "o3"
        else BahmniAdapter(
            base_url=emr_base_url,
            username=emr_username,
            password=emr_password,
            tls_verify=emr_tls_verify,
        )
    )

    program_value = adapter.resolve_program(visit_type_name)
    if not program_value or program_value == "Unknown":
        raise ValueError(f"Cannot determine DHIS2 program for visit type '{visit_type_name}'.")

    resolved_code = (facility_code or "").strip() or FACILITY_CODES.get(facility_name.strip(), facility_name.strip())
    if not resolved_code:
        raise ValueError("Please provide a valid facility name or code.")

    ctx = build_pipeline_context(
        system=norm_sys,
        program_value=program_value,
        custom_mapping=custom_mapping,
        custom_dict=custom_dict,
        custom_value=custom_value,
        use_system_mapping=use_system_mapping,
        extraction_mode=extraction_mode,
        use_tracker_api=use_tracker_api,
        batch_size=batch_size,
        atomic_mode=atomic_mode,
        tls_verify=dhis2_tls_verify,
        dry_run=dry_run,
        job_id=job_id,
        cancel_event=cancel_event,
    )

    work_dir = Path(output_dir) if output_dir else Path("exports") / f"job_{norm_sys}_{ctx.job_id}"
    work_dir.mkdir(parents=True, exist_ok=True)
    export_path = work_dir / ("openmrs3_export.csv" if norm_sys == "o3" else "openmrs_export.csv")
    transformed_path = work_dir / "dhis2_tracker_import.csv"
    import_log_path = work_dir / "dhis2_import_value_issues.csv"

    if progress_callback:
        progress_callback(5, 100, f"Step 1/3: Connecting to {adapter.display_name}...")
    adapter.authenticate()

    def _on_extract(done, total, msg):
        if progress_callback:
            pct = 8 + int(round((done / max(total, 1)) * 32))
            progress_callback(min(pct, 40), total, f"Step 1/3: {msg}")

    exported_count, active_protocol = adapter.extract_to_csv(
        visit_type_name=visit_type_name,
        facility_code=resolved_code,
        start_date=norm_start,
        end_date=norm_end,
        output_path=export_path,
        program_value=program_value,
        pipeline_ctx=ctx,
        log_callback=log_callback,
        progress_callback=_on_extract,
    )

    if exported_count == 0:
        return {
            "status": "success",
            "message": "No eligible patients matched the selected visit type and date range.",
            "system": adapter.display_name,
            "protocol": active_protocol,
            "program": program_value,
            "facility_code": resolved_code,
            "patients_extracted": 0,
            "transformed_rows": 0,
            "dhis2_import_stats": {},
            "dry_run": dry_run,
            "artifacts": {"work_dir": str(work_dir), "export_csv": str(export_path)},
        }

    # Step 2: Context-isolated transformation
    if progress_callback:
        progress_callback(42, exported_count, f"Step 2/3: Transforming {exported_count} record(s)...")
    if log_callback:
        log_callback(f"Step 2/3: Transforming {exported_count} extracted record(s) via unified PipelineContext ({ctx.job_id})...")

    def _on_transform(done, total, msg):
        if progress_callback:
            pct = 42 + int(round((done / max(total, 1)) * 13))
            progress_callback(min(pct, 55), total, f"Step 2/3: {msg}")

    row_count, transform_counts, missing_fields = transform_rows(
        export_path,
        transformed_path,
        progress_callback=_on_transform,
        pipeline_ctx=ctx,
    )

    # Persist intermediate checkpoint before DHIS2 loading (only for live runs, written atomically)
    if checkpoint_file and not dry_run:
        try:
            import os
            import tempfile
            checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
            payload_str = json.dumps(
                {
                    "job_id": ctx.job_id,
                    "status": "in_progress",
                    "system": adapter.display_name,
                    "system_key": norm_sys,
                    "protocol": active_protocol,
                    "facility_name": facility_name,
                    "facility_code": resolved_code,
                    "program": program_value,
                    "visit_type": visit_type_name,
                    "use_system_mapping": bool(use_system_mapping),
                    "mapping_path": str(custom_mapping) if custom_mapping else "",
                    "dict_path": str(custom_dict) if custom_dict else "",
                    "value_mapping_path": str(custom_value) if custom_value else "",
                    "patients_extracted": exported_count,
                    "transformed_rows": row_count,
                    "artifacts": {
                        "work_dir": str(work_dir),
                        "export_csv": str(export_path),
                        "transformed_csv": str(transformed_path),
                        "import_log_csv": str(import_log_path),
                    },
                    "can_resume": True,
                    "updated_at": datetime.datetime.now().isoformat(),
                },
                indent=2,
            )
            fd, tmp_name = tempfile.mkstemp(prefix=".chk_", suffix=".tmp", dir=str(checkpoint_file.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(payload_str)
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

    # Step 3: DHIS2 Tracker import (including FULL live pre-flight dry-run validation across BOTH 2.x and 3.x!)
    if progress_callback:
        progress_callback(
            56,
            max(row_count, 1),
            f"Step 3/3: {'[DRY RUN] Validating' if dry_run else 'Importing'} {row_count} record(s) against DHIS2 Tracker...",
        )
    if log_callback:
        log_callback(
            f"Step 3/3: {'[DRY RUN] Running live pre-flight DHIS2 validation' if dry_run else 'Loading batched records via DHIS2 2.41 Tracker API'}..."
        )

    def _on_import(done, total, msg, succ=0, errs=0):
        if progress_callback:
            pct = 56 + int(round((float(done) / max(float(total), 1.0)) * 43))
            progress_callback(min(pct, 99), int(total), f"Step 3/3: {msg}", succ, errs)

    import_stats = import_rows(
        base_url=dhis2_url,
        username=dhis2_username,
        password=dhis2_password,
        input_path=transformed_path,
        log_path=import_log_path,
        dry_run=dry_run,
        log_callback=log_callback,
        progress_callback=_on_import,
        pipeline_ctx=ctx,
        checkpoint_file=checkpoint_file,
        checkpoint_key=ctx.job_id,
    )

    elapsed = round(time.time() - start_ts, 2)
    final_status = "completed" if int(import_stats.get("row_errors", 0) or 0) == 0 else "completed_with_errors"
    return {
        "job_id": ctx.job_id,
        "status": final_status,
        "system": adapter.display_name,
        "protocol": active_protocol,
        "execution_time_seconds": elapsed,
        "patients_extracted": exported_count,
        "transformed_rows": row_count,
        "transform_counts": transform_counts,
        "missing_fields": missing_fields,
        "dhis2_import_stats": import_stats,
        "dry_run": dry_run,
        "export_csv": str(export_path),
        "transformed_csv": str(transformed_path),
        "import_log_csv": str(import_log_path),
    }
