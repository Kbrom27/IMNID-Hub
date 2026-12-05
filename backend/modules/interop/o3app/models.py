"""Unified interop dataclasses (delegated to core models.py)."""
try:
    from backend.modules.interop.models import (
        AttributeField,
        Concept,
        ConceptOption,
        DictionaryField,
        HeaderInfo,
        ImportValueIssue,
        MappingField,
        MappingTarget,
        Option,
        ProgramConfig,
        StageField,
    )
except ImportError:
    from models import (
        AttributeField,
        Concept,
        ConceptOption,
        DictionaryField,
        HeaderInfo,
        ImportValueIssue,
        MappingField,
        MappingTarget,
        Option,
        ProgramConfig,
        StageField,
    )
