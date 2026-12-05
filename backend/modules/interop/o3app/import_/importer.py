"""Unified DHIS2 Tracker importer (delegated from core interop engine for O3 parity)."""
try:
    from import_.importer import (
        default_import_log_path,
        generate_dhis2_uid,
        import_rows,
        write_import_value_log,
    )
except ImportError:
    from backend.modules.interop.import_.importer import (
        default_import_log_path,
        generate_dhis2_uid,
        import_rows,
        write_import_value_log,
    )

__all__ = [
    "default_import_log_path",
    "generate_dhis2_uid",
    "import_rows",
    "write_import_value_log",
]
