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
    WINDOWS_DRIVES_ROOT,
    _select_openmrs_db_container,
    create_host_directory,
    delete_backup_file,
    get_default_backup_dir,
    list_backup_files,
    list_server_subdirectories,
    prune_old_backups,
    resolve_backup_directory,
    resolve_safe_backup_file,
    run_emr_restore_worker,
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


class _CapturingBytesIO:
    def __init__(self):
        import io
        self._buf = io.BytesIO()
        self.captured = b""

    def write(self, data: bytes):
        return self._buf.write(data)

    def close(self):
        self.captured = self._buf.getvalue()
        self._buf.close()


class _FakePopen:
    def __init__(self, stdout_bytes: bytes, returncode: int = 0, stderr_bytes: bytes = b""):
        import io
        self.stdin = _CapturingBytesIO()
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

    def test_bahmni_bare_metal_backup_and_restore_with_safety_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)

            # 1) Bahmni bare-metal backup (.sql.gz)
            ctx_bkp = JobContext(job_id="bahmni_bkp_1", module="server_management", action="bahmni_db_backup")
            with patch("subprocess.Popen", return_value=_FakePopen(FAKE_SQL_DUMP, 0)):
                run_openmrs_backup_worker(
                    ctx_bkp,
                    emr_system="bahmni",
                    deployment_type="bare_metal",
                    target_mode="local",
                    db_name="openmrs",
                    output_dir=str(out_dir),
                    filename_prefix="bahmni-backup",
                    file_format="sql.gz",
                    retention_count=10,
                )
            self.assertEqual(ctx_bkp.status, "completed", ctx_bkp.errors)
            bkp_res = ctx_bkp.meta["backup_result"]
            self.assertEqual(bkp_res["emr_system"], "bahmni")
            self.assertEqual(bkp_res["deployment"], "bare_metal")
            self.assertTrue(bkp_res["filename"].startswith("bahmni-backup-"))
            self.assertTrue(bkp_res["filename"].endswith(".sql.gz"))

            # 2) Restore Bahmni bare-metal from that .sql.gz dump with pre-restore safety snapshot
            restore_stdin_capture = []

            class _RestoreAwarePopen(_FakePopen):
                def __init__(self, cmd, **kwargs):
                    # First Popen is the safety snapshot dump (stdout=PIPE); second is restore (stdin=PIPE)
                    is_restore = kwargs.get("stdin") is not None
                    super().__init__(b"" if is_restore else FAKE_SQL_DUMP, 0)
                    self._is_restore = is_restore

                def wait(self, timeout=None):
                    if self._is_restore:
                        restore_stdin_capture.append(self.stdin.captured)
                    return 0

            ctx_res = JobContext(job_id="bahmni_res_1", module="server_management", action="bahmni_db_restore")
            fake_env = {
                "emr_system": "bahmni",
                "effective_deployment": "bare_metal",
                "docker_available": False,
                "stack_containers": [],
                "detected_db_name": "openmrs",
            }
            with (
                patch("backend.modules.server_management.service.detect_openmrs_environment", return_value=fake_env),
                patch("backend.modules.server_management.service.test_openmrs_backup_connection", return_value={"ok": True, "detail": "210 tables", "table_count": "210"}),
                patch("subprocess.Popen", side_effect=lambda cmd, **kw: _RestoreAwarePopen(cmd, **kw)),
                patch("subprocess.run"),
            ):
                run_emr_restore_worker(
                    ctx_res,
                    emr_system="bahmni",
                    deployment_type="bare_metal",
                    target_mode="local",
                    db_name="openmrs",
                    backup_file_path=bkp_res["path"],
                    create_safety_backup=True,
                    safety_backup_dir=str(out_dir),
                    restart_emr_service=False,
                )

            self.assertEqual(ctx_res.status, "completed", ctx_res.errors)
            res_meta = ctx_res.meta["restore_result"]
            self.assertEqual(res_meta["emr_system"], "bahmni")
            self.assertEqual(res_meta["tables_verified"], "210")
            self.assertTrue(res_meta["safety_backup_file"].startswith("pre-restore-bahmni-"))
            # Verify decompressed SQL was piped into mysql stdin
            self.assertEqual(len(restore_stdin_capture), 1)
            self.assertIn(b"CREATE TABLE `patient`", restore_stdin_capture[0])

    def test_restore_api_requires_typed_confirm_and_accepts_uploaded_dump(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            dump_file = out_dir / "openmrs-backup-20261214-020000.sql.gz"
            with gzip.open(dump_file, "wb") as gz:
                gz.write(FAKE_SQL_DUMP)

            with TestClient(app) as client:
                # Wrong confirmation text must fail with 400
                r_no = client.post(
                    "/api/server-management/backups/restore",
                    headers=self.admin_headers,
                    json={
                        "emr_system": "openmrs3",
                        "source_type": "backup_dir",
                        "backup_dir": str(out_dir),
                        "filename": dump_file.name,
                        "confirm_text": "YES",
                    },
                )
                self.assertEqual(r_no.status_code, 400)

                # Upload .sql.gz for restore succeeds and validates contents
                with open(dump_file, "rb") as fh:
                    r_up = client.post(
                        "/api/server-management/backups/upload",
                        headers=self.admin_headers,
                        files={"file": (dump_file.name, fh, "application/gzip")},
                    )
                self.assertEqual(r_up.status_code, 200, r_up.text)
                self.assertEqual(r_up.json()["file_format"], "sql.gz")

                # Bahmni schedule creation via API
                r_bahmni_sched = client.post(
                    "/api/server-management/backups/schedules",
                    headers=self.admin_headers,
                    json={
                        "name": "Nightly Bahmni CentOS Backup",
                        "emr_system": "bahmni",
                        "deployment_type": "bare_metal",
                        "target_mode": "ssh",
                        "ssh_host": "172.16.75.128",
                        "ssh_username": "root",
                        "output_dir": str(out_dir),
                        "filename_prefix": "bahmni-backup",
                        "file_format": "sql.gz",
                        "cron_expr": "0 3 * * *",
                    },
                )
                self.assertEqual(r_bahmni_sched.status_code, 200, r_bahmni_sched.text)
                sched_out = r_bahmni_sched.json()["schedule"]
                self.assertEqual(sched_out["emr_system"], "bahmni")
                self.assertEqual(sched_out["deployment_type"], "bare_metal")

                # Deleting backup files externally (or deleting the directory) must NEVER prevent
                # deleting the backup schedule or cleaning up an already-removed file entry.
                dump_file.unlink(missing_ok=True)
                r_del_missing = client.request(
                    "DELETE",
                    "/api/server-management/backups/file",
                    headers=self.admin_headers,
                    json={"output_dir": str(out_dir), "filename": dump_file.name},
                )
                self.assertEqual(r_del_missing.status_code, 200, r_del_missing.text)
                self.assertTrue(r_del_missing.json().get("deleted"))
                self.assertTrue(r_del_missing.json().get("already_missing"))

                r_del_sched = client.delete(
                    f"/api/server-management/backups/schedules/{sched_out['id']}",
                    headers=self.admin_headers,
                )
                self.assertEqual(r_del_sched.status_code, 200, r_del_sched.text)
                self.assertTrue(r_del_sched.json().get("deleted"))

    def test_any_host_directory_allowed_plus_mkdir_tilde_quotes_and_cross_platform(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1) Nested non-existent custom folder + surrounding quotes should resolve & auto-create
            nested = Path(tmp) / "custom_hospital_drive" / "2026_backups"
            resolved_quoted = resolve_backup_directory(f'"{nested}"')
            self.assertEqual(resolved_quoted, nested)

            # 2) Home-relative '~/' path resolves cleanly to an absolute directory
            tilde_resolved = resolve_backup_directory("~/imnid_custom_backups")
            self.assertTrue(tilde_resolved.is_absolute())
            self.assertTrue(str(tilde_resolved).endswith("imnid_custom_backups"))

            # 3) mkdir endpoint creates arbitrary writable folder anywhere on host
            with TestClient(app) as client:
                r_mk = client.post(
                    "/api/server-management/filesystem/mkdir",
                    headers=self.admin_headers,
                    json={"path": str(nested)},
                )
                self.assertEqual(r_mk.status_code, 200, r_mk.text)
                self.assertTrue(r_mk.json()["created"])
                self.assertTrue(r_mk.json()["writable"])
                self.assertTrue(nested.is_dir())

                # 4) filesystem/list returns host_info, Root (/) shortcut on Linux, and preserves non-existent requested_path
                missing_sub = nested / "future_folder"
                r_fs = client.get(
                    f"/api/server-management/filesystem/list?path={missing_sub}",
                    headers=self.admin_headers,
                )
                self.assertEqual(r_fs.status_code, 200, r_fs.text)
                fs = r_fs.json()
                self.assertEqual(fs["current_path"], str(nested.resolve()))
                self.assertEqual(fs["requested_path"], str(missing_sub))
                self.assertFalse(fs["requested_exists"])
                self.assertIn("host_info", fs)
                self.assertTrue(any(sc["path"] == "/" for sc in fs["shortcuts"]))

                # 5) Submitting a Windows drive path on a Linux host explains clearly where backups save
                r_win_on_linux = client.post(
                    "/api/server-management/backups/schedules",
                    headers=self.admin_headers,
                    json={
                        "name": "Wrong OS Path",
                        "output_dir": r"D:\HospitalBackups",
                        "cron_expr": "0 2 * * *",
                    },
                )
                self.assertEqual(r_win_on_linux.status_code, 400)
                self.assertIn("Windows path", r_win_on_linux.json()["detail"])

        # 6) Cross-platform Windows host behavior: default dir + virtual All Drives browsing
        fake_drives = [
            {"name": "Local Disk (C:)", "path": "C:\\", "writable": True, "is_drive": True},
            {"name": "Local Disk (D:)", "path": "D:\\", "writable": True, "is_drive": True},
        ]
        with (
            patch("backend.modules.server_management.service.get_host_os", return_value="windows"),
            patch("backend.modules.server_management.service._list_windows_drives", return_value=fake_drives),
        ):
            win_default = get_default_backup_dir()
            self.assertTrue(win_default.endswith("IMNID-Backups"))
            self.assertNotEqual(win_default, "/home/backup")

            drives_view = list_server_subdirectories(WINDOWS_DRIVES_ROOT)
            self.assertTrue(drives_view["is_virtual_root"])
            self.assertEqual(len(drives_view["directories"]), 2)
            self.assertEqual(drives_view["directories"][1]["path"], "D:\\")
            self.assertTrue(any(sc["path"] == WINDOWS_DRIVES_ROOT for sc in drives_view["shortcuts"]))
            self.assertTrue(drives_view["host_info"]["is_windows"])

    def test_backup_and_restore_api_return_job_status_and_never_mark_resumable(self):
        from backend.core.jobs.engine import job_engine

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            dump_file = out_dir / "bahmni-backup-20261218-020000.sql.gz"
            with gzip.open(dump_file, "wb") as gz:
                gz.write(FAKE_SQL_DUMP)

            with (
                patch("backend.modules.server_management.router.run_openmrs_backup_worker") as mock_backup_worker,
                patch(
                    "backend.modules.server_management.service.detect_openmrs_environment",
                    return_value={
                        "effective_deployment": "docker",
                        "docker_available": False,
                        "docker_error": "Docker daemon not reachable (simulated)",
                    },
                ),
                TestClient(app) as client,
            ):
                # 1. Manual backup API must return HTTP 200 with job_id + valid status (no _JobRef.status error)
                r_bkp = client.post(
                    "/api/server-management/backups/run",
                    headers=self.admin_headers,
                    json={
                        "emr_system": "openmrs3",
                        "target_mode": "local",
                        "output_dir": str(out_dir),
                        "file_format": "sql.gz",
                    },
                )
                self.assertEqual(r_bkp.status_code, 200, r_bkp.text)
                bkp_data = r_bkp.json()
                self.assertTrue(bkp_data["job_id"])
                self.assertIn(bkp_data["status"], ("pending", "running", "completed", "failed"))

                # 2. Upload backup file then immediately start Bahmni restore
                with open(dump_file, "rb") as fh:
                    r_up = client.post(
                        "/api/server-management/backups/upload",
                        headers=self.admin_headers,
                        files={"file": (dump_file.name, fh, "application/gzip")},
                    )
                self.assertEqual(r_up.status_code, 200, r_up.text)
                uploaded_name = r_up.json()["filename"]

                r_res = client.post(
                    "/api/server-management/backups/restore",
                    headers=self.admin_headers,
                    json={
                        "emr_system": "bahmni",
                        "deployment_type": "auto",
                        "target_mode": "local",
                        "source_type": "uploaded",
                        "backup_dir": str(out_dir),
                        "filename": uploaded_name,
                        "create_safety_backup": True,
                        "safety_backup_dir": str(out_dir),
                        "restart_emr_service": True,
                        "confirm_text": "RESTORE",
                    },
                )
                self.assertEqual(r_res.status_code, 200, r_res.text)
                res_data = r_res.json()
                restore_jid = res_data["job_id"]
                self.assertTrue(restore_jid)
                self.assertIn(res_data["status"], ("pending", "running", "completed", "failed"))
                self.assertEqual(res_data["emr_system"], "bahmni")
                self.assertEqual(res_data["source_file"], uploaded_name)

                # Wait for restore background job to fail cleanly with diagnostic message
                deadline = time.time() + 5.0
                job_detail = None
                while time.time() < deadline:
                    j_resp = client.get(f"/api/jobs/{restore_jid}", headers=self.admin_headers)
                    if j_resp.status_code == 200 and j_resp.json()["status"] in ("failed", "completed"):
                        job_detail = j_resp.json()
                        break
                    time.sleep(0.05)

                self.assertIsNotNone(job_detail)
                self.assertEqual(job_detail["status"], "failed")
                self.assertFalse(job_detail["can_resume"])
                self.assertIsNone(job_detail["checkpoint_summary"])
                self.assertIn("Docker daemon not reachable", job_detail.get("message") or "")

                # Verify list endpoint & legacy DB row also never advertise checkpoint resume
                listed = client.get("/api/jobs?limit=20&module=server_management", headers=self.admin_headers)
                self.assertEqual(listed.status_code, 200)
                match = [j for j in listed.json()["jobs"] if j["id"] == restore_jid]
                self.assertEqual(len(match), 1)
                self.assertFalse(match[0]["can_resume"])

                # Simulate pre-upgrade persisted bahmni_db_restore row with stale worker_spec
                from backend.core.jobs.resume import JobCheckpoint

                legacy_jid = "db00fa96"
                conn = get_db_connection()
                conn.execute(
                    """
                    INSERT OR REPLACE INTO jobs (id, module, action, status, progress, total, success_count, fail_count, message, errors, created_at, completed_at)
                    VALUES (?, 'server_management', 'bahmni_db_restore', 'failed', 12, 0, 0, 1, 'Failed', '[]', '2026-12-18T00:00:00Z', '2026-12-18T00:01:00Z')
                    """,
                    (legacy_jid,),
                )
                conn.commit()
                conn.close()
                JobCheckpoint(legacy_jid).save_worker_spec(
                    module_path="backend.modules.server_management.service",
                    func_name="run_emr_restore_worker",
                    job_module="server_management",
                    job_action="bahmni_db_restore",
                    kwargs={},
                )
                self.assertFalse(job_engine.can_resume_job(legacy_jid, status="failed"))
                legacy_detail = client.get(f"/api/jobs/{legacy_jid}", headers=self.admin_headers).json()
                self.assertFalse(legacy_detail["can_resume"])
                mock_backup_worker.assert_called()


if __name__ == "__main__":
    unittest.main()
