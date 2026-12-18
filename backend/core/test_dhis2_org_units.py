"""Unit and FastAPI endpoint tests for DHIS2 user-access-scoped organisation unit fetching."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import app
from backend.core.dhis2_org_units import fetch_user_accessible_org_units
from backend.core.security import create_access_token


FULL_OU_TREE = [
    {"id": "eth_root", "displayName": "Ethiopia", "name": "Ethiopia", "level": 1, "path": "/eth_root"},
    {"id": "reg_oro", "displayName": "Oromia", "name": "Oromia", "level": 2, "path": "/eth_root/reg_oro"},
    {"id": "ou_adama", "displayName": "Adama Hospital", "name": "Adama Hospital", "level": 3, "path": "/eth_root/reg_oro/ou_adama"},
    {"id": "ou_adama_ward", "displayName": "Adama NICU Ward", "name": "Adama NICU Ward", "level": 4, "path": "/eth_root/reg_oro/ou_adama/ou_adama_ward"},
    {"id": "ou_asella", "displayName": "Asella Hospital", "name": "Asella Hospital", "level": 3, "path": "/eth_root/reg_oro/ou_asella"},
    {"id": "reg_amh", "displayName": "Amhara", "name": "Amhara", "level": 2, "path": "/eth_root/reg_amh"},
    {"id": "ou_boru", "displayName": "Boru Meda Hospital", "name": "Boru Meda Hospital", "level": 3, "path": "/eth_root/reg_amh/ou_boru"},
]


class _FakeHttpResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = ""

    def json(self):
        return self._payload


class Dhis2UserScopedOrgUnitsTests(unittest.TestCase):
    def test_facility_user_only_sees_assigned_facility_and_descendants(self):
        calls = []

        def fake_get(endpoint, params):
            calls.append((endpoint, params))
            if endpoint == "me.json":
                return {
                    "id": "u_adama",
                    "username": "adama_clerk",
                    "organisationUnits": [{"id": "ou_adama", "path": "/eth_root/reg_oro/ou_adama"}],
                    "dataViewOrganisationUnits": [],
                    "teiSearchOrganisationUnits": [],
                    "authorities": ["F_TRACKED_ENTITY_INSTANCE_SEARCH"],
                }
            # Simulate even a permissive server returning the full tree: helper must still enforce access!
            return {"organisationUnits": list(FULL_OU_TREE)}

        ous, me = fetch_user_accessible_org_units(fake_get)
        self.assertEqual(me["username"], "adama_clerk")
        ou_ids = [o["id"] for o in ous]
        self.assertEqual(ou_ids, ["ou_adama", "ou_adama_ward"])
        # Server-side withinUserHierarchy=true was requested
        ou_call = [p for ep, p in calls if ep == "organisationUnits.json"][0]
        self.assertEqual(ou_call.get("withinUserHierarchy"), "true")

    def test_regional_dataview_user_unions_capture_and_dataview_subtrees(self):
        calls = []

        def fake_get(endpoint, params):
            calls.append((endpoint, params))
            if endpoint == "me.json":
                return {
                    "id": "u_reg",
                    "username": "oromia_me",
                    "organisationUnits": [{"id": "ou_adama", "path": "/eth_root/reg_oro/ou_adama"}],
                    "dataViewOrganisationUnits": [{"id": "reg_oro", "path": "/eth_root/reg_oro"}],
                    "teiSearchOrganisationUnits": [],
                    "authorities": ["F_VIEW_EVENT_ANALYTICS"],
                }
            if isinstance(params, dict) and params.get("withinUserHierarchy") == "true":
                return {"organisationUnits": [o for o in FULL_OU_TREE if "ou_adama" in o["path"]]}
            if isinstance(params, list) and ("filter", "path:like:reg_oro") in params:
                return {"organisationUnits": [o for o in FULL_OU_TREE if "reg_oro" in o["path"]]}
            return {"organisationUnits": []}

        ous, _ = fetch_user_accessible_org_units(fake_get)
        ou_ids = [o["id"] for o in ous]
        self.assertEqual(ou_ids, ["reg_oro", "ou_adama", "ou_adama_ward", "ou_asella"])
        self.assertNotIn("ou_boru", ou_ids)
        self.assertNotIn("reg_amh", ou_ids)

    def test_unrestricted_superuser_gets_full_tree_while_unassigned_non_admin_gets_empty(self):
        def superuser_get(endpoint, params):
            if endpoint == "me.json":
                return {
                    "id": "u_admin",
                    "username": "admin",
                    "organisationUnits": [],
                    "dataViewOrganisationUnits": [],
                    "teiSearchOrganisationUnits": [],
                    "authorities": ["ALL"],
                }
            return {"organisationUnits": list(FULL_OU_TREE)}

        ous_admin, _ = fetch_user_accessible_org_units(superuser_get)
        self.assertEqual(len(ous_admin), len(FULL_OU_TREE))

        def unassigned_get(endpoint, params):
            if endpoint == "me.json":
                return {
                    "id": "u_none",
                    "username": "no_ou_user",
                    "organisationUnits": [],
                    "dataViewOrganisationUnits": [],
                    "teiSearchOrganisationUnits": [],
                    "authorities": ["F_TRACKED_ENTITY_INSTANCE_SEARCH"],
                }
            return {"organisationUnits": list(FULL_OU_TREE)}

        ous_none, _ = fetch_user_accessible_org_units(unassigned_get)
        self.assertEqual(ous_none, [])

    def test_hmis_and_data_management_endpoints_filter_by_dhis2_user_access(self):
        token = create_access_token({"id": 1, "username": "admin", "role": "admin"})
        client = TestClient(app)
        hdr = {"Authorization": f"Bearer {token}"}

        me_payload = {
            "id": "u_boru",
            "username": "boru_user",
            "displayName": "Boru Nurse",
            "organisationUnits": [{"id": "ou_boru", "path": "/eth_root/reg_amh/ou_boru"}],
            "dataViewOrganisationUnits": [],
            "teiSearchOrganisationUnits": [],
            "authorities": [],
        }

        def fake_requests_get(url, **kwargs):
            if "/me.json" in url:
                return _FakeHttpResp(me_payload)
            if "/organisationUnits.json" in url:
                return _FakeHttpResp({"organisationUnits": list(FULL_OU_TREE)})
            return _FakeHttpResp({}, status_code=404)

        fake_creds = {
            "base_url": "https://dhis2.example.org",
            "username": "boru_user",
            "password": "secret",
            "tls_verify": False,
        }

        with (
            patch("backend.modules.hmis.router._resolve_dhis2_creds", return_value=fake_creds),
            patch("backend.modules.hmis.router.requests.get", side_effect=fake_requests_get),
            patch("backend.modules.data_management.router.get_dhis2_credentials", return_value=fake_creds),
            patch("backend.modules.data_management.router.requests.get", side_effect=fake_requests_get),
        ):
            r_hmis = client.get("/api/hmis/dhis2/org-units?system=dhis2_online", headers=hdr)
            self.assertEqual(r_hmis.status_code, 200)
            hmis_ids = [o["id"] for o in r_hmis.json()["org_units"]]
            self.assertEqual(hmis_ids, ["ou_boru"])

            r_dm = client.get("/api/data-management/dhis2/org-units?system=dhis2_online", headers=hdr)
            self.assertEqual(r_dm.status_code, 200)
            dm_ids = [o["id"] for o in r_dm.json()["org_units"]]
            self.assertEqual(dm_ids, ["ou_boru"])

            r_ncf = client.post(
                "/api/data-management/ncf-nid/connect",
                json={"system": "dhis2_online"},
                headers=hdr,
            )
            self.assertEqual(r_ncf.status_code, 200)
            ncf_body = r_ncf.json()
            self.assertTrue(ncf_body["ok"])
            self.assertEqual([o["id"] for o in ncf_body["org_units"]], ["ou_boru"])

    def test_unreachable_dhis2_returns_clean_unreachable_flag_without_raw_pool_error(self):
        import requests
        from fastapi.testclient import TestClient

        from backend.app import app
        from backend.core.database import init_db
        from backend.core.security import create_access_token

        init_db()
        token = create_access_token({"sub": "admin", "role": "admin"})
        hdr = {"Authorization": f"Bearer {token}"}
        client = TestClient(app)
        offline_creds = {
            "base_url": "http://localhost:8080",
            "username": "admin",
            "password": "secret",
        }
        raw_err = requests.exceptions.ConnectionError(
            "HTTPConnectionPool(host='localhost', port=8080): Max retries exceeded with url: /api/me.json "
            "(Caused by NewConnectionError('Failed to establish a new connection: [Errno 111] Connection refused'))"
        )

        with (
            patch("backend.modules.data_management.router.get_dhis2_credentials", return_value=offline_creds),
            patch("backend.modules.data_management.router.requests.get", side_effect=raw_err),
            patch("backend.modules.data_management.mother_neonate_linker.requests.Session.get", side_effect=raw_err),
        ):
            r_ncf = client.post("/api/data-management/ncf-nid/connect", json={"system": "dhis2_offline"}, headers=hdr)
            self.assertEqual(r_ncf.status_code, 200)
            b_ncf = r_ncf.json()
            self.assertFalse(b_ncf["ok"])
            self.assertTrue(b_ncf["unreachable"])
            self.assertNotIn("HTTPConnectionPool", b_ncf["error"])
            self.assertEqual(b_ncf["org_units"], [])

            r_lnk = client.post("/api/data-management/mother-neonate-linker/meta", json={"system": "dhis2_offline"}, headers=hdr)
            self.assertEqual(r_lnk.status_code, 200)
            b_lnk = r_lnk.json()
            self.assertFalse(b_lnk["ok"])
            self.assertTrue(b_lnk["unreachable"])
            self.assertNotIn("HTTPConnectionPool", b_lnk["error"])
            self.assertEqual(b_lnk["org_units"], [])
            self.assertEqual(b_lnk["relationship_types"], [])

            r_ous = client.get("/api/data-management/dhis2/org-units?system=dhis2_offline", headers=hdr)
            self.assertEqual(r_ous.status_code, 200)
            self.assertTrue(r_ous.json()["unreachable"])

            r_progs = client.get("/api/data-management/dhis2/programs?system=dhis2_offline", headers=hdr)
            self.assertEqual(r_progs.status_code, 200)
            self.assertTrue(r_progs.json()["unreachable"])


if __name__ == "__main__":
    unittest.main()
