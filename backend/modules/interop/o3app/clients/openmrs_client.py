"""Unified OpenMRS REST v1 client (re-exported for O3 backwards compatibility)."""
try:
    from clients.openmrs_client import ApiClient, normalize_base_url
except ImportError:
    from backend.modules.interop.clients.openmrs_client import ApiClient, normalize_base_url

__all__ = ["ApiClient", "normalize_base_url"]
