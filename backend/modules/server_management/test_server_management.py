"""Tests for the Server Management module (OpenMRS 3 DB backups, scheduling, retention, catch-up & RBAC)."""

from __future__ import annotations

import gzip
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import app
from backend.core.database import get_db_connection, init_db
from backend.core.jobs.engine import JobContext
from backend.core.security import create_access_token
from backend.modules.interop.scheduler import get_local_now
from backend.modules.server_management.scheduler import (
    DbBackupScheduler,
    compute_next_run,
    compute_previous_due_run,
    create_backup_schedule,
    delete_backup_schedule,
    get_backup_schedule,
    list_backup_schedules,
    update_backup_schedule,
)
from backend.modules.server_management.service import (
    _select_openmrs_db_container,
    delete_backup_file,
    list_backup_files,
    prune_old_backups,
    resolve_safe_backup_file,
    run_openmrs_backup_worker,
)


FAKE_SQL_DUMP = (
    b"-- MariaDB dump 10.19  Distrib 10.11.7-MariaDB, for debian-linux-gnu (x86_64)\n"
    b"-- Host: localhost    Database: openmrs\n"
    b"DROP TABLE IF EXISTS `patient`;\n"
    b"CREATE TABLE `patient` (`patient_id` int(11) NOT NULL, PRIMARY KEY (`patient_id`));\n"
    b"INSERT INTO `patient` VALUES (1),(2),(3);\n"
    + (b"-- padding line for realistic dump verification size\n" * 12)
)


class _FakePopen:
    def __init__(self, stdout_bytes: bytes, returncode: int = 0, stderr_bytes: bytes = b""):
        import io
        self.stdout = io.BytesIO(stdout_bytes)
        self.stderr = io.BytesIO(stderr_bytes)
        self._rc = returncode

    def wait(self, timeout=None):
        return self._rc

    def terminate(self):
        pass

    def kill(self):
        pass


class TestServerManagementBackups(unittest.TestCase):
    def setUp(self):
        init_db()
        self.admin_headers = {
            "Authorization": f"Bearer {create_access_token({'sub': 'admin', 'role': 'admin'})}"
        }
        # Clean up any leftover test schedules
        conn = get_db_connection()
        conn.execute("DELETE FROM db_backup_schedules")
        conn.commit()
        conn.close()

    def test_select_openmrs_db_container_prefers_openmrs_production_db(self):
        containers = [
            {
                "name": "electronics_pos-db-1",
                "image": "postgres:16-alpine",
                "status": "Exited (0) 2 days ago",
                "running": False,
                "healthy": False,
                "project": "electronics_pos",
                "service": "db",
                "working_dir": "/opt/pos",
            },
            {
                "name": "openmrs-production-backend-1",
                "image": "openmrs/openmrs-reference-application-3-backend:3.7.1",
                "status": "Up 3 hours (healthy)",
                "running": True,
                "healthy": True,
                "project": "openmrs-production",
                "service": "backend",
                "working_dir": "/home/kbrom/openmrs-production",
            },
            {
                "name": "openmrs-production-db-1",
                "image": "mariadb:10.11.7",
                "status": "Up 3 hours (healthy)",
                "running": True,
                "healthy": True,
                "project": "openmrs-production",
                "service": "db",
                "working_dir": "/home/kbrom/openmrs-production",
            },
        ]
        chosen, stack = _select_openmrs_db_container(containers)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["name"], "openmrs-production-db-1")
        self.assertEqual(len(stack), 2)

    def test_backup_worker_supports_sql_gz_and_plain_sql_and_retention(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            # Pre-seed 3 older backups so retention_count=2 prunes down cleanly
            for i, ts in enumerate(["20261201-020000", "20261202-020000", "20261203-020000"]):
                old_p = out_dir / f"openmrs-backup-{ts}.sql.gz"
                with gzip.open(old_p, "wb") as gz:
                    gz.write(FAKE_SQL_DUMP)
                mtime = time.time() - (500 - i * 100)
                os.utime(old_p, (mtime, mtime))

            # 1) Compressed .sql.gz run with retention_count=2
            ctx_gz = JobContext(job_id="bkp_gz_1", module="server_management", action="openmrs3_db_backup")
            with (
                patch("shutil.which", return_value="/usr/bin/docker"),
                patch("subprocess.Popen", return_value=_FakePopen(FAKE_SQL_DUMP, 0)),
            ):
                run_openmrs_backup_worker(
                    ctx_gz,
                    target_mode="local",
                    container_name="openmrs-production-db-1",
                    db_name="openmrs",
                    output_dir=str(out_dir),
                    filename_prefix="openmrs-backup",
                    file_format="sql.gz",
                    retention_count=2,
                )

            self.assertEqual(ctx_gz.status, "completed", ctx_gz.errors)
            res_gz = ctx_gz.meta["backup_result"]
            self.assertTrue(res_gz["filename"].endswith(".sql.gz"))
            self.assertEqual(len(res_gz["pruned_files"]), 2)
            # Verify gzip contents are valid SQL
            with gzip.open(res_gz["path"], "rb") as gz:
                self.assertIn(b"MariaDB dump", gz.read())

            # 2) Plain .sql run with retention_count=0 (keep all)
            ctx_sql = JobContext(job_id="bkp_sql_1", module="server_management", action="openmrs3_db_backup")
            with (
                patch("shutil.which", return_value="/usr/bin/docker"),
                patch("subprocess.Popen", return_value=_FakePopen(FAKE_SQL_DUMP, 0)),
            ):
                run_openmrs_backup_worker(
                    ctx_sql,
                    target_mode="local",
                    container_name="openmrs-production-db-1",
                    db_name="openmrs",
                    output_dir=str(out_dir),
                    filename_prefix="plain-dump",
                    file_format="sql",
                    retention_count=0,
                )

            self.assertEqual(ctx_sql.status, "completed", ctx_sql.errors)
            res_sql = ctx_sql.meta["backup_result"]
            self.assertTrue(res_sql["filename"].endswith(".sql"))
            self.assertFalse(res_sql["filename"].endswith(".sql.gz"))
            self.assertIn(b"CREATE TABLE `patient`", Path(res_sql["path"]).read_bytes())

            # Verify file listing & path traversal guard
            listing = list_backup_files(str(out_dir))
            self.assertEqual(listing["count"], 3)
            with self.assertRaises(ValueError):
                resolve_safe_backup_file(str(out_dir), "../etc/passwd")

            deleted = delete_backup_file(str(out_dir), res_sql["filename"])
            self.assertTrue(deleted["deleted"])

    def test_schedule_crud_and_missed_run_catchup(self):
        sched = create_backup_schedule(
            name="Nightly Hospital Backup",
            target_mode="local",
            output_dir="/home/backup",
            file_format="sql.gz",
            retention_count=14,
            catch_up_missed=True,
            cron_expr="0 2 * * *",
            enabled=True,
            created_by="admin",
        )
        self.assertEqual(sched["file_format"], "sql.gz")
        self.assertTrue(sched["catch_up_missed"])
        self.assertIsNotNone(sched["next_run_at"])

        # Switch format to plain sql & update retention
        updated = update_backup_schedule(sched["id"], {"file_format": "sql", "retention_count": 7})
        self.assertEqual(updated["file_format"], "sql")
        self.assertEqual(updated["retention_count"], 7)

        # Simulate hospital PC was off at 02:00 AM and powered on at 08:30 AM:
        # last_run_at was yesterday at 08:30 AM -> missed today's 02:00 AM run!
        now_830 = get_local_now().replace(hour=8, minute=30, second=0, microsecond=0)
        yesterday_830 = (now_830 - timedelta(days=1)).isoformat()
        conn = get_db_connection()
        conn.execute(
            "UPDATE db_backup_schedules SET last_run_at = ?, created_at = ? WHERE id = ?",
            (yesterday_830, yesterday_830, sched["id"]),
        )
        conn.commit()
        conn.close()

        prev_due = compute_previous_due_run("0 2 * * *", now_830)
        self.assertIsNotNone(prev_due)
        self.assertEqual(prev_due.hour, 2)
        self.assertEqual(prev_due.minute, 0)

        scheduler = DbBackupScheduler(poll_seconds=30)
        with patch(
            "backend.modules.server_management.scheduler.trigger_backup_schedule_now",
            return_value={"schedule_id": sched["id"], "job_id": "catchup_job_1", "triggered_by": "catch_up"},
        ) as mock_trigger:
            dispatched = scheduler.tick(now=now_830)
            self.assertEqual(len(dispatched), 1)
            self.assertEqual(dispatched[0]["triggered_by"], "catch_up")
            mock_trigger.assert_called_once_with(sched["id"], triggered_by="catch_up")

            # Subsequent tick at 08:31 must NOT double-fire for the same missed 02:00 slot
            dispatched_again = scheduler.tick(now=now_830 + timedelta(minutes=1))
            self.assertEqual(len(dispatched_again), 0)

        self.assertTrue(delete_backup_schedule(sched["id"]))
        self.assertEqual(list_backup_schedules(), [])

    def test_api_rbac_enforces_server_management_permissions(self):
        viewer_headers = {
            "Authorization": f"Bearer {create_access_token({'sub': 'srv_viewer', 'role': 'custom', 'module_permissions': {'server_management': 'view'}})}",
        }
        blocked_headers = {
            "Authorization": f"Bearer {create_access_token({'sub': 'hmis_only', 'role': 'custom', 'module_permissions': {'hmis': 'edit', 'server_management': 'none'}})}",
        }

        with TestClient(app) as client:
            # Blocked user gets 403 on GET
            r_blocked = client.get("/api/server-management/backups/schedules", headers=blocked_headers)
            self.assertEqual(r_blocked.status_code, 403)

            # Viewer can GET schedules (200), but gets 403 on POST schedule creation
            r_view = client.get("/api/server-management/backups/schedules", headers=viewer_headers)
            self.assertEqual(r_view.status_code, 200)
            r_post = client.post(
                "/api/server-management/backups/schedules",
                headers=viewer_headers,
                json={"name": "Blocked Create", "cron_expr": "0 2 * * *"},
            )
            self.assertEqual(r_post.status_code, 403)

            # Admin can create, list, and delete schedule
            r_create = client.post(
                "/api/server-management/backups/schedules",
                headers=self.admin_headers,
                json={
                    "name": "API Test Backup",
                    "target_mode": "local",
                    "file_format": "sql.gz",
                    "output_dir": "/home/backup",
                    "retention_count": 30,
                    "catch_up_missed": True,
                    "cron_expr": "0 2 * * *",
                },
            )
            self.assertEqual(r_create.status_code, 200, r_create.text)
            sid = r_create.json()["schedule"]["id"]
            r_del = client.delete(f"/api/server-management/backups/schedules/{sid}", headers=self.admin_headers)
            self.assertEqual(r_del.status_code, 200)

            # Browser-only "[Local Folder] ..." placeholder must be rejected with HTTP 400
            r_bad_dir = client.post(
                "/api/server-management/backups/schedules",
                headers=self.admin_headers,
                json={
                    "name": "Bad Folder Schedule",
                    "output_dir": "[Local Folder] Leku",
                    "cron_expr": "0 2 * * *",
                },
            )
            self.assertEqual(r_bad_dir.status_code, 400)
            self.assertIn("real server path", r_bad_dir.json()["detail"])

            # Clear stray autofilled DB credentials via clear_db_credentials=True
            r_autofill = client.post(
                "/api/server-management/backups/schedules",
                headers=self.admin_headers,
                json={
                    "name": "Autofill Cleanup",
                    "db_user": "admin",
                    "db_password": "wrong_hub_password",
                    "output_dir": "/home/backup",
                    "cron_expr": "0 2 * * *",
                },
            )
            self.assertEqual(r_autofill.status_code, 200)
            aid = r_autofill.json()["schedule"]["id"]
            self.assertEqual(r_autofill.json()["schedule"]["db_user"], "admin")
            self.assertTrue(r_autofill.json()["schedule"]["has_db_password"])

            r_clear = client.put(
                f"/api/server-management/backups/schedules/{aid}",
                headers=self.admin_headers,
                json={"clear_db_credentials": True},
            )
            self.assertEqual(r_clear.status_code, 200)
            self.assertEqual(r_clear.json()["schedule"]["db_user"], "")
            self.assertFalse(r_clear.json()["schedule"]["has_db_password"])
            client.delete(f"/api/server-management/backups/schedules/{aid}", headers=self.admin_headers)

            # Server folder browser returns genuine absolute paths
            r_fs = client.get("/api/server-management/filesystem/list?path=/home", headers=self.admin_headers)
            self.assertEqual(r_fs.status_code, 200)
            fs_data = r_fs.json()
            self.assertTrue(fs_data["current_path"].startswith("/"))
            self.assertIsInstance(fs_data["directories"], list)


if __name__ == "__main__":
    unittest.main()
