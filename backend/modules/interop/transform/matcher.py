from __future__ import annotations

from difflib import SequenceMatcher
from typing import Dict, List, Optional, Sequence, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from backend.modules.interop.core.context import PipelineContext

try:
    from config import HEADER_SEPARATOR
except ImportError:
    from backend.modules.interop.config import HEADER_SEPARATOR

try:
    from models import HeaderInfo, MappingField
except ImportError:
    from backend.modules.interop.models import HeaderInfo, MappingField

try:
    from rules.tracker_mapping_rules import (
        get_preferred_source_headers,
        uses_strict_preferred_sources,
    )
except ImportError:
    from backend.modules.interop.rules.tracker_mapping_rules import (
        get_preferred_source_headers,
        uses_strict_preferred_sources,
    )

try:
    from utils import (
        build_header_info,
        deduplicate,
        extract_bracket_label,
        find_exact_header,
        normalize_form_label,
        normalize_label,
        strip_bahmni_suffixes,
        strip_bracket_suffix,
        token_signature,
    )
except ImportError:
    from backend.modules.interop.utils import (
        build_header_info,
        deduplicate,
        extract_bracket_label,
        find_exact_header,
        normalize_form_label,
        normalize_label,
        strip_bahmni_suffixes,
        strip_bracket_suffix,
        token_signature,
    )

try:
    from transform.mapping import is_system_mapping_active
except ImportError:
    from backend.modules.interop.transform.mapping import is_system_mapping_active


FIELD_SOURCE_ALIASES = {
    "neonate first name": "first_name",
    "neonate last name": "family_name",
    "neonate mrn": "patient_id",
    "neonate sex": "gender",
    "mothers first name": "first_name",
    "mother first name": "first_name",
    "mothers father name": "middle_name_local",
    "mother father name": "middle_name_local",
    "mothers grandfather name": "family_name",
    "mother grandfather name": "family_name",
    "mothers adress": "address1",
    "mother adress": "address1",
    "mothers address": "address1",
    "age": "age",
    "mothers phone number": "primary_contact",
    "mother phone number": "primary_contact",
    "mrn": "patient_id",
    "education level": "education_details",
    "occupation": "occupation",
}


def canonical_stage_label(label: str) -> str:
    try:
        from core.context import canonical_stage_label as _canon
    except ImportError:
        from backend.modules.interop.core.context import canonical_stage_label as _canon
    return _canon(label)


def in_same_stage(source_label: str, header: HeaderInfo) -> bool:
    if not header.source_label:
        return False
    normalized_source = normalize_label(source_label)
    normalized_header = normalize_label(header.source_label)
    if not normalized_source or not normalized_header:
        return False
    if normalized_source == normalized_header:
        return True
    c_source = canonical_stage_label(source_label)
    c_header = canonical_stage_label(header.source_label)
    if c_source and c_source == c_header:
        return True
    return SequenceMatcher(None, c_source or normalized_source, c_header or normalized_header).ratio() >= 0.80


def score_header_match(
    candidate: str,
    header: HeaderInfo,
    stage_name: str,
    form_name: str,
    has_explicit_source: bool,
) -> float:
    candidate_base = strip_bracket_suffix(candidate)
    candidate_norm = normalize_label(candidate_base)
    if not candidate_norm:
        return 0.0

    candidate_tokens = token_signature(candidate_base)
    score = 0.0

    if header.normalized_header == candidate_norm or header.normalized_base == candidate_norm:
        score = 1.0
    elif candidate_tokens and header.base_tokens == candidate_tokens:
        score = 0.97
    elif candidate_tokens and set(candidate_tokens).issubset(set(header.base_tokens)):
        score = 0.91
    else:
        score = SequenceMatcher(None, candidate_norm, header.normalized_base).ratio()

    if form_name and header.source_label:
        score += 0.03 * SequenceMatcher(
            None, normalize_form_label(form_name), normalize_form_label(header.source_label)
        ).ratio()
    if stage_name and header.source_label:
        score += 0.02 * SequenceMatcher(
            None, normalize_form_label(stage_name), normalize_form_label(header.source_label)
        ).ratio()
    if has_explicit_source:
        score += 0.01

    return score


def resolve_alias_source_header(field: MappingField, header_info: Sequence[HeaderInfo]) -> str:
    alias = FIELD_SOURCE_ALIASES.get(normalize_label(field.data_element_name))
    if not alias:
        return ""
    return find_exact_header(alias, header_info)


def resolve_source_header(
    field: MappingField,
    header_info: Sequence[HeaderInfo],
    *,
    system_mapping: Optional[bool] = None,
    stage_scoped: bool = False,
) -> str:
    use_sys = is_system_mapping_active() if system_mapping is None else bool(system_mapping)
    # In System Mapping mode (IMNID Bahmni standard forms), match strictly by exact /
    # CM-13 suffix-normalized concept & form name without un-scoped cross-form fuzzy guessing.
    if use_sys:
        if field.source_name:
            exact_sys = find_exact_header(field.source_name, header_info)
            if exact_sys:
                return exact_sys
        if field.stage_name == "Tracked Entity Attributes":
            alias_sys = resolve_alias_source_header(field, header_info)
            if alias_sys:
                return alias_sys
        else:
            for cand in deduplicate(
                v for v in (
                    f"{field.data_element_name} [{field.stage_name}]" if field.data_element_name and field.stage_name else "",
                    f"{field.form_name} [{field.stage_name}]" if field.form_name and field.stage_name else "",
                )
                if v
            ):
                exact_sys = find_exact_header(cand, header_info)
                if exact_sys:
                    return exact_sys
        return ""

    preferred_candidates = deduplicate(get_preferred_source_headers(field.target_header))
    strict_preferred_sources = uses_strict_preferred_sources(field.target_header)
    for candidate in preferred_candidates:
        exact = find_exact_header(candidate, header_info)
        if exact:
            return exact
    if strict_preferred_sources:
        return ""

    # Stage-scoped resolution (used by OpenMRS 3.x Form Engine schemas)
    if stage_scoped:
        if field.source_name:
            exact_source = find_exact_header(field.source_name, header_info)
            if exact_source:
                return exact_source

        source_label = extract_bracket_label(field.source_name)
        if not source_label:
            alias = resolve_alias_source_header(field, header_info)
            if alias:
                return alias
            for candidate in deduplicate(
                v for v in (field.source_name, field.form_name, field.data_element_name) if v
            ):
                exact = find_exact_header(candidate, header_info)
                if exact:
                    return exact
            return ""

        c_stage = canonical_stage_label(field.stage_name)
        eligible_headers = [
            header
            for header in header_info
            if in_same_stage(source_label, header)
            or (
                field.stage_name
                and header.source_label
                and (
                    normalize_label(field.stage_name) == normalize_label(header.source_label)
                    or (c_stage and canonical_stage_label(header.source_label) == c_stage)
                )
            )
        ]
        if not eligible_headers:
            return ""

        candidates = deduplicate(
            v for v in (field.source_name, field.form_name, field.data_element_name) if v
        )
        for candidate in candidates:
            exact = find_exact_header(candidate, eligible_headers)
            if exact:
                return exact

        preferred_best_header = ""
        preferred_best_score = 0.0
        for candidate in preferred_candidates:
            for header in eligible_headers:
                score = score_header_match(
                    candidate=candidate,
                    header=header,
                    stage_name=field.stage_name,
                    form_name=field.form_name,
                    has_explicit_source=True,
                )
                if score > preferred_best_score:
                    preferred_best_score = score
                    preferred_best_header = header.header
        if preferred_best_score >= 0.82:
            return preferred_best_header

        alias_header = resolve_alias_source_header(field, header_info)
        if alias_header:
            return alias_header

        best_header = ""
        best_score = 0.0
        for candidate in candidates:
            for header in eligible_headers:
                score = score_header_match(
                    candidate=candidate,
                    header=header,
                    stage_name=field.stage_name,
                    form_name=field.form_name,
                    has_explicit_source=bool(field.source_name),
                )
                if score > best_score:
                    best_score = score
                    best_header = header.header
        threshold = 0.80 if field.source_name else 0.90
        return best_header if best_score >= threshold else ""

    preferred_best_header = ""
    preferred_best_score = 0.0
    for candidate in preferred_candidates:
        for header in header_info:
            score = score_header_match(
                candidate=candidate,
                header=header,
                stage_name=field.stage_name,
                form_name=field.form_name,
                has_explicit_source=True,
            )
            if score > preferred_best_score:
                preferred_best_score = score
                preferred_best_header = header.header
    if preferred_best_score >= 0.82:
        return preferred_best_header

    alias_header = resolve_alias_source_header(field, header_info)
    if alias_header:
        return alias_header

    candidates = deduplicate(
        value
        for value in (
            field.source_name,
            field.form_name,
            field.data_element_name,
        )
        if value
    )

    for candidate in candidates:
        exact = find_exact_header(candidate, header_info)
        if exact:
            return exact

    best_header = ""
    best_score = 0.0
    for candidate in candidates:
        for header in header_info:
            score = score_header_match(
                candidate=candidate,
                header=header,
                stage_name=field.stage_name,
                form_name=field.form_name,
                has_explicit_source=bool(field.source_name),
            )
            if score > best_score:
                best_score = score
                best_header = header.header

    threshold = 0.82 if field.source_name else 0.90
    return best_header if best_score >= threshold else ""


def build_target_field_index(fields: Sequence[MappingField]) -> Dict[str, List[MappingField]]:
    """Pre-group resolved MappingFields by target_header for O(1) hash-indexed dispatch."""
    index: Dict[str, List[MappingField]] = {}
    for field in fields:
        if field.source_header:
            index.setdefault(field.target_header, []).append(field)
    return index


def order_mapping_fields_from_index(
    target_index: Dict[str, List[MappingField]],
    org_unit: str,
    target_header: str,
) -> List[MappingField]:
    candidates = target_index.get(target_header)
    if not candidates:
        return []
    if len(candidates) == 1:
        return candidates

    normalized_org = str(org_unit or "").strip().casefold()
    normalized_org_label = normalize_label(org_unit)

    def org_rank(field: MappingField) -> int:
        if normalized_org and (
            field.org_unit.casefold() == normalized_org
            or normalize_label(field.org_unit) == normalized_org_label
        ):
            return 0
        if not field.org_unit:
            return 1
        return 2

    return sorted(candidates, key=org_rank)


def order_mapping_fields(
    fields: Sequence[MappingField],
    org_unit: str,
    target_header: str,
) -> List[MappingField]:
    candidates = [
        field for field in fields if field.target_header == target_header and field.source_header
    ]
    if not candidates:
        return []

    normalized_org = str(org_unit or "").strip().casefold()
    normalized_org_label = normalize_label(org_unit)

    def org_rank(field: MappingField) -> int:
        if normalized_org and (
            field.org_unit.casefold() == normalized_org
            or normalize_label(field.org_unit) == normalized_org_label
        ):
            return 0
        if not field.org_unit:
            return 1
        return 2

    return sorted(candidates, key=org_rank)


def select_mapping_field(
    fields: Sequence[MappingField],
    org_unit: str,
    target_header: str,
) -> Optional[MappingField]:
    ordered = order_mapping_fields(fields, org_unit, target_header)
    return ordered[0] if ordered else None


def resolve_program_sources(
    program_fields: Dict[str, List[MappingField]],
    export_headers: Sequence[str],
    programs: Optional[Sequence[str]] = None,
    pipeline_ctx: Optional["PipelineContext"] = None,
) -> Tuple[Dict[str, List[MappingField]], Dict[str, List[str]]]:
    header_info = build_header_info(export_headers)
    resolved_fields: Dict[str, List[MappingField]] = {}
    missing_fields: Dict[str, List[str]] = {}

    use_sys = pipeline_ctx.system_mapping if pipeline_ctx is not None else None
    stage_scoped = pipeline_ctx.stage_scoped if pipeline_ctx is not None else False

    selected_programs = programs or tuple(program_fields.keys())
    for program in selected_programs:
        fields = program_fields[program]
        resolved: List[MappingField] = []
        missing: List[str] = []
        for field in fields:
            source_header = resolve_source_header(
                field,
                header_info,
                system_mapping=use_sys,
                stage_scoped=stage_scoped,
            )
            resolved_field = MappingField(
                stage_name=field.stage_name,
                data_element_name=field.data_element_name,
                target_header=field.target_header,
                source_name=field.source_name,
                form_name=field.form_name,
                data_type=field.data_type,
                options_text=field.options_text,
                org_unit=field.org_unit,
                source_header=source_header,
            )
            if source_header:
                resolved.append(resolved_field)
            else:
                missing.append(resolved_field.target_header)
        resolved_fields[program] = resolved
        missing_fields[program] = missing

    return resolved_fields, missing_fields
