"""End-to-end tests for granular per-module RBAC (none | view | edit) across DB, auth API, and middleware."""

import os
import tempfile
import unittest
from pathlib import Path


class ModulePermissionsRbacTests(unittest.TestCase):
    def test_custom_module_permissions_lifecycle_and_live_enforcement(self):
        from fastapi.testclient import TestClient
        from backend.app import app
        from backend.core.database import init_db
        from backend.core.security import create_access_token

        init_db()
        client = TestClient(app)
        admin_token = create_access_token({"id": 1, "username": "admin", "role": "admin"})
        admin_hdr = {"Authorization": f"Bearer {admin_token}"}

        # 1. Admin creates a Data Sync Officer with Dashboard=view, Data Management=edit, HMIS=view, Interop/Concepts/Settings=none
        create_resp = client.post(
            "/api/auth/users",
            headers=admin_hdr,
            json={
                "username": "rbac_sync_clerk",
                "password": "SyncPassword#2026",
                "role": "custom",
                "allowed_facilities": ["ADMT"],
                "must_change_password": False,
                "module_permissions": {
                    "dashboard": "view",
                    "jobs": "view",
                    "smartcare": "none",
                    "data_management": "edit",
                    "interop": "none",
                    "concepts": "none",
                    "hmis": "view",
                    "settings": "none",
                },
            },
        )
        self.assertEqual(create_resp.status_code, 200, create_resp.text)
        created_user = create_resp.json()["user"]
        user_id = created_user["id"]
        self.assertEqual(created_user["role"], "custom")
        self.assertEqual(created_user["module_permissions"]["dashboard"], "view")
        self.assertEqual(created_user["module_permissions"]["data_management"], "edit")
        self.assertEqual(created_user["module_permissions"]["interop"], "none")
        self.assertEqual(created_user["module_permissions"]["hmis"], "view")

        try:
            # 2. User logs in and gets module_permissions in response
            login_resp = client.post(
                "/api/auth/login",
                json={"username": "rbac_sync_clerk", "password": "SyncPassword#2026"},
            )
            self.assertEqual(login_resp.status_code, 200, login_resp.text)
            login_data = login_resp.json()
            self.assertEqual(login_data["user"]["module_permissions"]["data_management"], "edit")
            user_hdr = {"Authorization": f"Bearer {login_data['access_token']}"}

            # 3. Permitted routes succeed
            self.assertEqual(client.get("/api/dashboard/stats", headers=user_hdr).status_code, 200)
            self.assertEqual(client.get("/api/data-management/dhis2-sync/schedules", headers=user_hdr).status_code, 200)
            self.assertEqual(client.get("/api/v1/interop/facilities", headers=user_hdr).status_code, 200)
            self.assertEqual(client.get("/api/settings/connections", headers=user_hdr).status_code, 200)

            # Data Management edit user CAN create & delete a DHIS2 sync schedule (uses require_operator)
            sched_resp = client.post(
                "/api/data-management/dhis2-sync/schedules",
                headers=user_hdr,
                json={
                    "name": "Clerk Daily Sync",
                    "task_type": "dhis2_sync",
                    "direction": "offline_to_online",
                    "program_ids": ["pLk3Ht2XMKl"],
                    "org_unit_id": "ALL",
                    "cron_expr": "0 3 * * *",
                    "enabled": False,
                },
            )
            self.assertEqual(sched_resp.status_code, 200, sched_resp.text)
            sched_id = (sched_resp.json().get("schedule") or {}).get("id")
            if sched_id:
                del_s = client.delete(f"/api/data-management/dhis2-sync/schedules/{sched_id}", headers=user_hdr)
                self.assertEqual(del_s.status_code, 200)

            # 4. Denied / view-only routes return 403
            self.assertEqual(client.get("/api/v1/interop/schedules", headers=user_hdr).status_code, 403)
            self.assertEqual(client.post("/api/v1/interop/bahmni/sync", headers=user_hdr, json={}).status_code, 403)
            self.assertEqual(client.post("/api/concepts/legacy-export", headers=user_hdr, json={}).status_code, 403)
            self.assertEqual(client.post("/api/hmis/rmh/delivery-register", headers=user_hdr, json={}).status_code, 403)
            self.assertEqual(
                client.put(
                    "/api/settings/connections/dhis2_online",
                    headers=user_hdr,
                    json={"base_url": "http://localhost"},
                ).status_code,
                403,
            )
            self.assertEqual(client.get("/api/auth/users", headers=user_hdr).status_code, 403)

            # 5. Admin downgrades Data Management to view-only -> existing token is blocked immediately
            upd_resp = client.put(
                f"/api/auth/users/{user_id}",
                headers=admin_hdr,
                json={
                    "role": "custom",
                    "module_permissions": {
                        "dashboard": "view",
                        "jobs": "view",
                        "smartcare": "none",
                        "data_management": "view",
                        "interop": "none",
                        "concepts": "none",
                        "hmis": "edit",
                        "settings": "none",
                    },
                },
            )
            self.assertEqual(upd_resp.status_code, 200, upd_resp.text)

            me_resp = client.get("/api/auth/me", headers=user_hdr)
            self.assertEqual(me_resp.status_code, 200)
            self.assertEqual(me_resp.json()["user"]["module_permissions"]["data_management"], "view")
            self.assertEqual(me_resp.json()["user"]["module_permissions"]["hmis"], "edit")

            # Existing token now gets 403 when attempting Data Management write
            blocked_sched = client.post(
                "/api/data-management/dhis2-sync/schedules",
                headers=user_hdr,
                json={
                    "name": "Should Block",
                    "task_type": "dhis2_sync",
                    "direction": "offline_to_online",
                    "program_ids": ["pLk3Ht2XMKl"],
                    "cron_expr": "0 3 * * *",
                },
            )
            self.assertEqual(blocked_sched.status_code, 403)
        finally:
            client.delete(f"/api/auth/users/{user_id}", headers=admin_hdr)


if __name__ == "__main__":
    unittest.main()
