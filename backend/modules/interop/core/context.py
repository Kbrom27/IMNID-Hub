from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple, Union

try:
    from config import MATERNAL_PROGRAM, NEONATAL_PROGRAM, RESOURCES_DIR, normalize_program_value
except ImportError:
    from backend.modules.interop.config import (
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        RESOURCES_DIR,
        normalize_program_value,
    )


class PipelineCancelledError(RuntimeError):
    """Raised when an operator requests cooperative cancellation of an active pipeline run."""


_STAGE_NAME_ALIASES: Dict[str, str] = {
    "nicu admission careform": "Admission Careform",
    "admission careform": "Admission Careform",
    "neonatal discharge summary": "Discharge summary",
    "discharge summary": "Discharge summary",
    "cpap followup sheet": "CPAP Followup sheet",
    "medication and intervention": "Medication and Intervention",
}


def normalize_stage_name(stage_name: str) -> str:
    cleaned = str(stage_name or "").strip()
    if not cleaned:
        return ""
    return _STAGE_NAME_ALIASES.get(cleaned.casefold(), cleaned)


def canonical_stage_label(label: str) -> str:
    try:
        from utils import normalize_label
    except ImportError:
        from backend.modules.interop.utils import normalize_label

    cleaned = normalize_stage_name(label)
    norm = normalize_label(cleaned)
    tokens = [t for t in norm.split() if t not in ("mch", "maternal", "neonatal", "nicu", "o3")]
    return " ".join(tokens)


@dataclass(frozen=True)
class PipelineContext:
    """
    Immutable, thread-safe per-run configuration context for the unified
    IMNID Hub EMR-to-DHIS2 Tracker interoperability pipeline.

    Eliminates process-global mutable mapping state so concurrent runs across
    OpenMRS 2.x (Bahmni), OpenMRS 3.x (O3), Maternal, and Neonatal programs
    execute in complete isolation.
    """

    system: str  # "bahmni" or "o3"
    program: str  # MATERNAL_PROGRAM or NEONATAL_PROGRAM
    mapping_path: Path
    dictionary_path: Path
    value_mapping_path: Optional[Path] = None
    metadata_path: Path = field(default_factory=lambda: RESOURCES_DIR / "metadata.json")
    job_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    system_mapping: bool = False
    stage_scoped: bool = False
    extraction_mode: str = "auto"  # "auto", "fhir", "rest"
    use_tracker_api: bool = True
    batch_size: int = 50
    atomic_mode: str = "OBJECT"
    tls_verify: Union[bool, str] = True
    dry_run: bool = False
    cancel_event: Optional[threading.Event] = None

    def check_cancelled(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise PipelineCancelledError(f"Pipeline job {self.job_id} was cancelled by operator.")

    @property
    def is_o3(self) -> bool:
        return self.system.lower() in ("o3", "openmrs3", "openmrs 3.x")

    @property
    def is_bahmni(self) -> bool:
        return not self.is_o3

    def program_specs(self) -> Dict[str, Dict[str, Path]]:
        return {
            self.program: {
                "mapping_path": self.mapping_path,
                "dictionary_path": self.dictionary_path,
            }
        }


def resolve_metadata_path(system: str = "bahmni", resources_dir: Optional[Path] = None) -> Path:
    res = resources_dir or RESOURCES_DIR
    if system.lower() in ("o3", "openmrs3"):
        o3_meta = res / "O3" / "metadata_for_openmrs_3x.json"
        if o3_meta.is_file():
            return o3_meta
    primary = res / "metadata.json"
    if primary.is_file():
        return primary
    legacy = res / "Old" / "metadata.json"
    if legacy.is_file():
        return legacy
    return primary


def resolve_mapping_artifacts(
    system: str,
    program_value: str,
    *,
    custom_mapping: Optional[Path] = None,
    custom_dict: Optional[Path] = None,
    custom_value: Optional[Path] = None,
    use_system_mapping: bool = False,
    resources_dir: Optional[Path] = None,
) -> Tuple[Path, Path, Path, Path]:
    """Resolve (mapping_path, dictionary_path, value_mapping_path, metadata_path) for either EMR generation."""
    res = resources_dir or RESOURCES_DIR
    norm_prog = normalize_program_value(program_value) or MATERNAL_PROGRAM
    is_maternal = (
        norm_prog == MATERNAL_PROGRAM
        or "maternal" in str(program_value).lower()
        or "mid" in str(program_value).lower()
    )
    meta_path = resolve_metadata_path(system=system, resources_dir=res)

    if system.lower() in ("o3", "openmrs3"):
        o3_dir = res / "O3"
        mapping_path = (
            Path(custom_mapping)
            if custom_mapping and Path(custom_mapping).is_file()
            else (
                o3_dir / "EMR-DHIS2 Tracker O3 Maternal Mapping.xlsx"
                if is_maternal
                else o3_dir / "EMR-DHIS2 Tracker O3 Neonatal Mapping.xlsx"
            )
        )
        if custom_dict and Path(custom_dict).is_file():
            dict_path = Path(custom_dict)
        elif meta_path.is_file():
            dict_path = meta_path
        else:
            dict_path = (
                res / "MID data disctionary.xlsx" if is_maternal else res / "NCF data disctionary.xlsx"
            )
        value_path = (
            Path(custom_value)
            if custom_value and Path(custom_value).is_file()
            else (o3_dir / "EMR-DHIS2 Tracker O3 Value Mappings.csv")
        )
        return mapping_path, dict_path, value_path, meta_path

    # Bahmni / OpenMRS 2.x
    if use_system_mapping:
        bahmni_dir = res / "Bahmni"
        if is_maternal:
            mapping_path = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Maternal Mapping.xlsx"
            dict_path = bahmni_dir / "MID System Dictionary.xlsx"
            value_path = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Maternal Value Mappings.csv"
        else:
            mapping_path = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Neonatal Mapping.xlsx"
            dict_path = bahmni_dir / "NCF System Dictionary.xlsx"
            value_path = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Neonatal Value Mappings.csv"
        return mapping_path, dict_path, value_path, meta_path

    if custom_mapping and Path(custom_mapping).is_file():
        mapping_path = Path(custom_mapping)
    elif is_maternal:
        mapping_path = res / "EMR-DHIS2 Tracker Maternal Mapping.xlsx"
        if not mapping_path.is_file():
            mapping_path = res / "EMR-DHIS2 Tracker MID Mapping.xlsx"
    else:
        mapping_path = res / "EMR-DHIS2 Tracker Neonatal Mapping.xlsx"
        if not mapping_path.is_file():
            mapping_path = res / "EMR-DHIS2 Tracker NID Mapping.xlsx"

    if custom_dict and Path(custom_dict).is_file():
        dict_path = Path(custom_dict)
    else:
        dict_path = res / ("MID data disctionary.xlsx" if is_maternal else "NCF data disctionary.xlsx")

    if custom_value and Path(custom_value).is_file():
        value_path = Path(custom_value)
    elif is_maternal:
        value_path = res / "EMR-DHIS2 Tracker Maternal Value Mappings.csv"
        if not value_path.is_file() or value_path.stat().st_size < 200:
            mid_val = res / "Axum Value Mapping" / "MID" / "EMR-DHIS2 Tracker Maternal Value Mappings.csv"
            if mid_val.is_file() and mid_val.stat().st_size > 200:
                value_path = mid_val
            elif (res / "EMR-DHIS2 Tracker Value Mappings_Tula.csv").is_file():
                value_path = res / "EMR-DHIS2 Tracker Value Mappings_Tula.csv"
            elif (res / "EMR-DHIS2 Tracker Value Mappings.csv").is_file():
                value_path = res / "EMR-DHIS2 Tracker Value Mappings.csv"
    else:
        value_path = res / "EMR-DHIS2 Tracker Neonatal Value Mappings.csv"
        if not value_path.is_file() or value_path.stat().st_size < 200:
            ncf_val = res / "Axum Value Mapping" / "NCF" / "EMR-DHIS2 Tracker Neonatal Value Mappings.csv"
            if ncf_val.is_file() and ncf_val.stat().st_size > 200:
                value_path = ncf_val
            elif (res / "EMR-DHIS2 Tracker Value Mappings_ax_old.csv").is_file():
                value_path = res / "EMR-DHIS2 Tracker Value Mappings_ax_old.csv"
            elif (res / "EMR-DHIS2 Tracker Value Mappings.csv").is_file():
                value_path = res / "EMR-DHIS2 Tracker Value Mappings.csv"

    return mapping_path, dict_path, value_path, meta_path


def build_pipeline_context(
    *,
    system: str = "bahmni",
    program_value: str = MATERNAL_PROGRAM,
    custom_mapping: Optional[Path] = None,
    custom_dict: Optional[Path] = None,
    custom_value: Optional[Path] = None,
    use_system_mapping: bool = False,
    extraction_mode: str = "auto",
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    tls_verify: Union[bool, str] = True,
    dry_run: bool = False,
    job_id: Optional[str] = None,
    cancel_event: Optional[threading.Event] = None,
    resources_dir: Optional[Path] = None,
) -> PipelineContext:
    norm_sys = "o3" if system.lower() in ("o3", "openmrs3", "openmrs 3.x") else "bahmni"
    norm_prog = normalize_program_value(program_value) or MATERNAL_PROGRAM
    mapping_path, dict_path, value_path, meta_path = resolve_mapping_artifacts(
        system=norm_sys,
        program_value=norm_prog,
        custom_mapping=custom_mapping,
        custom_dict=custom_dict,
        custom_value=custom_value,
        use_system_mapping=use_system_mapping,
        resources_dir=resources_dir,
    )
    for p in (mapping_path, dict_path, value_path):
        if not p.is_file():
            raise RuntimeError(f"Required mapping artifact not found: {p}")

    return PipelineContext(
        system=norm_sys,
        program=norm_prog,
        mapping_path=mapping_path,
        dictionary_path=dict_path,
        value_mapping_path=value_path,
        metadata_path=meta_path,
        job_id=job_id or str(uuid.uuid4())[:8],
        system_mapping=bool(use_system_mapping and norm_sys == "bahmni"),
        stage_scoped=(norm_sys == "o3"),
        extraction_mode=(extraction_mode or "auto").strip().lower(),
        use_tracker_api=bool(use_tracker_api),
        batch_size=max(1, min(int(batch_size or 50), 200)),
        atomic_mode=(atomic_mode or "OBJECT").strip().upper(),
        tls_verify=tls_verify,
        dry_run=bool(dry_run),
        cancel_event=cancel_event,
    )
