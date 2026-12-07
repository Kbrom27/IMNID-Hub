# -*- coding: utf-8 -*-
"""Tests for zero-EMR-impact Legacy 2.1 Concept Export (Fast Read-Only MySQL + Clinician-Safe REST)."""
from __future__ import annotations

import base64
import csv
import gzip
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.core.jobs.engine import JobContext
from backend.modules.concepts import legacy21_db_exporter as DbExp
from backend.modules.concepts import legacy21_exporter as RestExp
from backend.modules.concepts import service as concepts_svc


def _make_sample_tsv(*, wrap_gzip_b64: bool = True, many_answers: int = 0) -> str:
    lines = [
        DbExp._MARK_CONCEPTS,
        "101\tuuid-c-101\tCoded",
        "102\tuuid-c-102\tN/A",
        "103\tuuid-c-103\tN/A",
        "104\tuuid-c-104\tNumeric",
    ]
    for i in range(many_answers):
        lines.append(f"{1000 + i}\tuuid-ans-{i}\tN/A")

    lines.extend([
        DbExp._MARK_NAMES,
        # French vs English preference test + escaped tab/newline/backslash + Amharic UTF-8
        "101\tFULLY_SPECIFIED\tfr\t0\tCondition Maternelle",
        "101\tFULLY_SPECIFIED\ten\t1\tMaternal\\tCondition\\n(Primary)",
        "101\tSHORT\ten\t1\tMatCond",
        "102\tFULLY_SPECIFIED\ten\t1\tYes / አዎ",
        "103\tFULLY_SPECIFIED\ten\t1\tNo",
        "104\tFULLY_SPECIFIED\ten\t1\tBirth Weight (g)",
        "104\tSHORT\ten\t0\tBW",
    ])
    for i in range(many_answers):
        lines.append(f"{1000 + i}\tFULLY_SPECIFIED\ten\t1\tAnswer Option Number {i:03d} Long Label")

    lines.extend([
        DbExp._MARK_ANSWERS,
        "101\t102",
        "101\t103",
    ])
    for i in range(many_answers):
        lines.append(f"101\t{1000 + i}")

    lines.extend([
        DbExp._MARK_FORMS,
        "101\tDelivery Form\tuuid-f-1",
        "101\tANC Intake\tuuid-f-2",
        "104\tNICU Admission\tuuid-f-3",
        DbExp._MARK_FORM_COUNT,
        "3",
        DbExp._MARK_END,
    ])
    plain = "\n".join(lines) + "\n"
    if not wrap_gzip_b64:
        return plain
    gz = gzip.compress(plain.encode("utf-8"))
    b64 = base64.b64encode(gz).decode("ascii")
    return f"{DbExp._MARK_GZIP_B64_BEGIN}\n{b64}\n{DbExp._MARK_GZIP_B64_END}\n"


class TestLegacy21FastConceptExport(unittest.TestCase):
    def test_generated_posix_shell_scripts_pass_sh_n(self):
        sql_b64 = base64.b64encode(DbExp.READONLY_EXPORT_SQL.encode("utf-8")).decode("ascii")
        scripts = [
            DbExp._build_centos_mysql_runner_sh(sql_b64),
            DbExp._build_centos_mysql_runner_sh(
                sql_b64,
                db_host="10.0.0.5",
                db_port=3307,
                db_name="openmrs_hosp",
                db_user="openmrs_ro",
                db_password="P@ss'word\"$123!",
            ),
            DbExp._build_in_container_mysql_runner_sh(sql_b64),
            DbExp._build_in_container_mysql_runner_sh(
                sql_b64,
                db_name="openmrs",
                db_user="root",
                db_password="S3cr3t'\"$`pw",
            ),
        ]
        for idx, sh_src in enumerate(scripts):
            proc = subprocess.run(
                ["/bin/sh", "-n"],
                input=sh_src,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=f"sh -n failed on script #{idx}: {proc.stderr}")
            # Confirm password is never placed on mysql CLI (-p...)
            self.assertNotIn(" -p", sh_src)
            self.assertIn("MYSQL_PWD", sh_src)

    def test_centos_properties_java_escaped_url_parsing_real_sh(self):
        """Verify Java-escaped `jdbc\\:mysql\\://host\\:3307/openmrs_hosp?...` parses cleanly in real /bin/sh."""
        with tempfile.TemporaryDirectory() as td:
            prop = Path(td) / "openmrs-runtime.properties"
            prop.write_text(
                "connection.username=openmrs_user\n"
                "connection.password=Secr3t#99\n"
                "connection.url=jdbc\\:mysql\\://10.1.2.3\\:3307/openmrs_hosp?autoReconnect=true\n",
                encoding="utf-8",
            )
            fake_bin = Path(td) / "bin"
            fake_bin.mkdir()
            fake_mysql = fake_bin / "mysql"
            captured = Path(td) / "captured_args.txt"
            fake_mysql.write_text(
                "#!/bin/sh\n"
                f'printf "ARGS=%s\\nPWD=%s\\n" "$*" "$MYSQL_PWD" > "{captured}"\n'
                f'printf "%s\\n1\\tu1\\tText\\n%s\\n1\\tFULLY_SPECIFIED\\ten\\t1\\tTest\\n%s\\n%s\\n%s\\n0\\n%s\\n" '
                f'"{DbExp._MARK_CONCEPTS}" "{DbExp._MARK_NAMES}" "{DbExp._MARK_ANSWERS}" '
                f'"{DbExp._MARK_FORMS}" "{DbExp._MARK_FORM_COUNT}" "{DbExp._MARK_END}"\n',
                encoding="utf-8",
            )
            fake_mysql.chmod(0o755)

            sql_b64 = base64.b64encode(DbExp.READONLY_EXPORT_SQL.encode("utf-8")).decode("ascii")
            script = DbExp._build_centos_mysql_runner_sh(sql_b64).replace(
                "/opt/openmrs/etc/openmrs-runtime.properties",
                str(prop),
            )
            proc = subprocess.run(
                ["/bin/sh", "-s"],
                input=script,
                text=True,
                capture_output=True,
                env={"PATH": f"{fake_bin}:/usr/bin:/bin"},
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            cap_text = captured.read_text(encoding="utf-8")
            self.assertIn("-h 10.1.2.3", cap_text)
            self.assertIn("-P 3307", cap_text)
            self.assertIn("-u openmrs_user", cap_text)
            self.assertIn("openmrs_hosp", cap_text)
            self.assertIn("PWD=Secr3t#99", cap_text)
            # Decodes cleanly into valid CSV
            out_csv = Path(td) / "out.csv"
            res = DbExp.parse_mysql_export_tsv_to_csv(proc.stdout, out_csv)
            self.assertEqual(res["total_concepts"], 1)

    def test_tsv_parser_exact_8_columns_utf8_escapes_and_no_group_concat_truncation(self):
        # 60 long answers (> 2,000 bytes) proves zero 1024-byte GROUP_CONCAT truncation
        for wrapped in (True, False):
            raw = _make_sample_tsv(wrap_gzip_b64=wrapped, many_answers=60)
            with tempfile.TemporaryDirectory() as td:
                out_csv = Path(td) / "concepts.csv"
                res = DbExp.parse_mysql_export_tsv_to_csv(raw, out_csv)
                self.assertEqual(res["status"], "completed")
                self.assertEqual(res["export_method"], "db_readonly")
                self.assertEqual(res["total_concepts"], 64)
                self.assertEqual(res["total_forms"], 3)

                with out_csv.open("r", encoding="utf-8") as fh:
                    rows = list(csv.DictReader(fh))
                self.assertEqual(list(rows[0].keys()), list(DbExp.CSV_HEADERS))

                r101 = rows[0]
                self.assertEqual(r101["EMR Concept Fully Specified Name"], "Maternal\tCondition\n(Primary)")
                self.assertEqual(r101["EMR Concept short name"], "MatCond")
                self.assertEqual(r101["EMR Concept UUID"], "uuid-c-101")
                self.assertEqual(r101["EMR Concept ID"], "101")
                self.assertEqual(r101["EMR concept Data Type"], "Coded")
                answers_list = r101["EMR Options (Answers)"].split("; ")
                self.assertEqual(len(answers_list), 62)
                self.assertEqual(answers_list[0], "Yes / አዎ")
                self.assertEqual(answers_list[1], "No")
                self.assertEqual(answers_list[-1], "Answer Option Number 059 Long Label")
                self.assertEqual(r101["EMR Form Name"], "Delivery Form; ANC Intake")
                self.assertEqual(r101["EMR Form UUID"], "uuid-f-1; uuid-f-2")

    def test_tsv_parser_incomplete_output_surfaces_mysql_stderr(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(RuntimeError) as ctx:
                DbExp.parse_mysql_export_tsv_to_csv(
                    "",
                    Path(td) / "out.csv",
                    stderr_hint="ERROR 1045 (28000): Access denied for user 'openmrs'@'localhost'",
                )
            self.assertIn("ERROR 1045", str(ctx.exception))

    def test_docker_db_container_ranking_prioritizes_openmrsdb_over_postgres_and_proxy(self):
        containers = [
            ("bahmni-standard-proxy-1", "bahmni/proxy:latest"),
            ("bahmni-standard-bahmnidb-1", "postgres:12"),
            ("bahmni-standard-martdb-1", "postgres:12"),
            ("bahmni-standard-openelisdb-1", "postgres:12"),
            ("bahmni-standard-openmrsdb-1", "mysql:5.6"),
        ]
        scored = sorted(
            ((DbExp._score_db_container(n, img), n) for n, img in containers),
            reverse=True,
        )
        self.assertEqual(scored[0][1], "bahmni-standard-openmrsdb-1")
        self.assertGreater(scored[0][0], 0)
        self.assertLess(DbExp._score_db_container("bahmni-standard-proxy-1", "bahmni/proxy"), 0)
        # Explicit override wins
        self.assertEqual(
            DbExp._score_db_container("custom-hospital-db", "mysql:8", preferred="custom-hospital-db"),
            1000,
        )

    def test_centos_ubuntu_docker_and_windows_docker_db_exports(self):
        sample_payload = _make_sample_tsv(wrap_gzip_b64=True)

        # 1. CentOS bare-metal via SSH
        fake_ssh = MagicMock()
        fake_ssh.__enter__.return_value = fake_ssh
        fake_ssh.host = "172.16.75.128"
        fake_ssh.exec_privileged.return_value = (0, sample_payload, "")
        with tempfile.TemporaryDirectory() as td, patch.object(DbExp, "_SSHClient", return_value=fake_ssh):
            res = DbExp.export_legacy21_concepts_via_db(
                ssh_host="172.16.75.128",
                ssh_username="root",
                ssh_password="secret",
                deployment_type="centos",
                out_dir=td,
                filename="centos_fast.csv",
            )
            self.assertEqual(res["total_concepts"], 4)
            self.assertEqual(res["export_method"], "db_readonly")
            self.assertTrue((Path(td) / "centos_fast.csv").is_file())

        # 2. Ubuntu Docker via SSH
        fake_ubuntu_ssh = MagicMock()
        fake_ubuntu_ssh.__enter__.return_value = fake_ubuntu_ssh
        fake_ubuntu_ssh.host = "10.0.0.50"
        fake_ubuntu_ssh.exec.side_effect = [
            (0, "bahmni-proxy-1|bahmni/proxy\nbahmni-openmrsdb-1|mysql:5.6\n", ""),
            (0, sample_payload, ""),
        ]
        with tempfile.TemporaryDirectory() as td, patch.object(DbExp, "_SSHClient", return_value=fake_ubuntu_ssh):
            res = DbExp.export_legacy21_concepts_via_db(
                ssh_host="10.0.0.50",
                ssh_username="root",
                ssh_password="secret",
                deployment_type="docker",
                out_dir=td,
                filename="ubuntu_fast.csv",
            )
            self.assertEqual(res["total_concepts"], 4)
            second_cmd = fake_ubuntu_ssh.exec.call_args_list[1][0][0]
            self.assertIn("docker exec -i bahmni-openmrsdb-1 sh -s", second_cmd)

        # 3. Windows Docker (Local PowerShell mode, no SSH password needed!)
        fake_win_cli = MagicMock()
        fake_win_cli.__enter__.return_value = fake_win_cli
        with tempfile.TemporaryDirectory() as td, \
             patch.object(DbExp, "is_local_windows_docker", return_value=True), \
             patch.object(DbExp, "_open_windows_docker_client", return_value=fake_win_cli), \
             patch.object(
                 DbExp,
                 "_exec_powershell",
                 side_effect=[
                     (0, "bahmni-standard-openmrsdb-1|mysql:5.6\n", ""),
                     (0, sample_payload, ""),
                 ],
             ):
            res = DbExp.export_legacy21_concepts_via_db(
                ssh_host="localhost",
                deployment_type="windows_docker",
                out_dir=td,
                filename="win_fast.csv",
            )
            self.assertEqual(res["total_concepts"], 4)
            self.assertTrue((Path(td) / "win_fast.csv").is_file())

    def test_worker_auto_mode_prefers_db_and_falls_back_to_rest_on_db_error(self):
        sample_payload = _make_sample_tsv(wrap_gzip_b64=True)

        # Case A: Auto mode with saved SSH -> uses Fast Read-Only DB and NEVER calls REST!
        with tempfile.TemporaryDirectory() as td:
            ctx = JobContext("job-auto-db", "concepts", "legacy21_export")
            fake_ssh = MagicMock()
            fake_ssh.__enter__.return_value = fake_ssh
            fake_ssh.host = "172.16.75.128"
            fake_ssh.exec_privileged.return_value = (0, sample_payload, "")

            def fake_get_conn(name):
                if name == "bahmni_ssh":
                    return {"base_url": "ssh://172.16.75.128:22", "username": "root", "secret": "pw"}
                if name == "bahmni":
                    return {"base_url": "https://172.16.75.128/openmrs", "username": "superman", "secret": "Admin123"}
                return None

            with patch.object(concepts_svc, "get_server_connection", side_effect=fake_get_conn), \
                 patch.object(DbExp, "_SSHClient", return_value=fake_ssh), \
                 patch.object(RestExp, "export_legacy21_concepts") as mock_rest:
                concepts_svc.run_legacy21_export_worker(
                    ctx,
                    output_dir=td,
                    filename="auto_db.csv",
                    deployment_type="centos",
                    export_mode="auto",
                )
            self.assertNotEqual(ctx.status, "failed", msg=ctx.errors)
            self.assertEqual(ctx.artifacts["export_method"], "db_readonly")
            self.assertEqual(ctx.artifacts["total_concepts"], 4)
            mock_rest.assert_not_called()

        # Case B: Auto mode where DB export errors -> automatically falls back to Clinician-Safe REST!
        with tempfile.TemporaryDirectory() as td:
            ctx = JobContext("job-auto-fallback", "concepts", "legacy21_export")

            def fake_get_conn(name):
                if name == "bahmni_ssh":
                    return {"base_url": "ssh://172.16.75.128:22", "username": "root", "secret": "pw"}
                return None

            def fake_rest_get(url, **kw):
                resp = MagicMock()
                resp.status_code = 200
                resp.url = url
                resp.text = "{}"
                if url.endswith("/session"):
                    resp.json.return_value = {"authenticated": True, "user": {"display": "superman"}}
                elif url.endswith("/concept"):
                    resp.json.return_value = {
                        "results": [
                            {
                                "uuid": "u-1",
                                "conceptId": 1,
                                "datatype": {"name": "Text"},
                                "names": [{"display": "Fallback Concept", "conceptNameType": "FULLY_SPECIFIED"}],
                                "answers": [],
                            }
                        ]
                    }
                else:
                    resp.json.return_value = {"results": []}
                return resp

            with patch.object(concepts_svc, "get_server_connection", side_effect=fake_get_conn), \
                 patch.object(DbExp, "_SSHClient", side_effect=RuntimeError("SSH port 22 refused")), \
                 patch.object(RestExp.requests, "get", side_effect=fake_rest_get):
                concepts_svc.run_legacy21_export_worker(
                    ctx,
                    output_dir=td,
                    filename="auto_fallback.csv",
                    deployment_type="centos",
                    export_mode="auto",
                )
            self.assertNotEqual(ctx.status, "failed", msg=ctx.errors)
            self.assertEqual(ctx.artifacts["export_method"], "rest_safe")
            self.assertEqual(ctx.artifacts["total_concepts"], 1)

        # Case C: Strict DB mode without SSH -> fails fast, never touches REST!
        with tempfile.TemporaryDirectory() as td:
            ctx = JobContext("job-strict-db", "concepts", "legacy21_export")
            with patch.object(concepts_svc, "get_server_connection", return_value=None), \
                 patch.object(RestExp, "export_legacy21_concepts") as mock_rest:
                concepts_svc.run_legacy21_export_worker(
                    ctx,
                    output_dir=td,
                    filename="strict_db.csv",
                    deployment_type="centos",
                    export_mode="db",
                )
            self.assertEqual(ctx.status, "failed")
            mock_rest.assert_not_called()

    def test_clinician_safe_rest_session_reuse_adaptive_throttling_and_step_down(self):
        # 1. Adaptive pause calculation
        self.assertEqual(RestExp._compute_adaptive_pause_seconds(0.4, 500, True), (0.5, False))
        pause_med, heavy_med = RestExp._compute_adaptive_pause_seconds(2.5, 500, True)
        self.assertEqual((pause_med, heavy_med), (2.5, False))
        pause_heavy, heavy_flag = RestExp._compute_adaptive_pause_seconds(6.0, 500, True)
        self.assertEqual((pause_heavy, heavy_flag), (9.0, True))
        # Capped at 15s
        self.assertEqual(RestExp._compute_adaptive_pause_seconds(20.0, 500, True), (15.0, True))
        # Adaptive OFF -> strictly base delay
        self.assertEqual(RestExp._compute_adaptive_pause_seconds(8.0, 300, False), (0.3, False))

        # 2. Session reuse + DELETE /session cleanup in production path + step-down on 500
        seen_limits = []
        fake_session = MagicMock()

        def fake_sess_get(url, params=None, **kw):
            r = MagicMock()
            r.url = url
            if url.endswith("/session"):
                r.status_code = 200
                r.text = "{}"
                r.json.return_value = {"authenticated": True, "user": {"display": "superman"}}
                return r
            if url.endswith("/concept"):
                lim = params["limit"]
                seen_limits.append(lim)
                # Confirm unused conceptClass was stripped!
                self.assertNotIn("conceptClass", params["v"])
                if lim > 125:
                    r.status_code = 500
                    r.text = "OutOfMemoryError Java heap space"
                    return r
                r.status_code = 200
                r.text = "{}"
                r.json.return_value = {
                    "results": [
                        {
                            "uuid": "c-safe-1",
                            "conceptId": 7,
                            "datatype": {"name": "Numeric"},
                            "names": [{"display": "Safe Concept", "conceptNameType": "FULLY_SPECIFIED"}],
                            "answers": [],
                        }
                    ]
                }
                return r
            r.status_code = 200
            r.text = "{}"
            r.json.return_value = {"results": []}
            return r

        fake_session.get.side_effect = fake_sess_get
        with tempfile.TemporaryDirectory() as td, \
             patch.object(RestExp.requests, "Session", return_value=fake_session), \
             patch.object(RestExp, "_sleep_cancelable"):
            res = RestExp.export_legacy21_concepts(
                base_url="https://172.16.75.128/openmrs",
                username="superman",
                password="secret",
                out_dir=td,
                page_limit=250,
                delay_ms=500,
                adaptive_throttle=True,
            )
            self.assertEqual(res["total_concepts"], 1)
            self.assertEqual(res["export_method"], "rest_safe")
            # Tried 250 (hit 500), stepped down cleanly to 125 and succeeded!
            self.assertIn(250, seen_limits)
            self.assertIn(125, seen_limits)
            # Terminated Tomcat session cleanly on exit!
            fake_session.delete.assert_called_once()
            fake_session.close.assert_called_once()

    def test_rest_exporter_detects_openmrs_max_results_absolute_cap(self):
        """If caller asks for limit=250 but OpenMRS caps pages at 100 (maxResultsAbsolute=100),
        exporter must auto-calibrate to 100 and fetch ALL pages instead of stopping at 100."""
        seen_calls = []

        def fake_get(url, params=None, **kw):
            r = MagicMock()
            r.status_code = 200
            r.url = url
            r.text = "{}"
            if url.endswith("/session"):
                r.json.return_value = {"authenticated": True, "user": {"display": "superman"}}
            elif url.endswith("/concept"):
                idx = int(params["startIndex"])
                lim = int(params["limit"])
                seen_calls.append((idx, lim))
                if idx == 0:
                    # Server caps to 100 despite limit=250
                    r.json.return_value = {
                        "results": [
                            {"uuid": f"u-{i}", "conceptId": i, "datatype": {"name": "Text"}, "names": [{"display": f"C{i}", "conceptNameType": "FULLY_SPECIFIED"}], "answers": []}
                            for i in range(100)
                        ],
                        "links": [{"rel": "next", "uri": f"{url}?startIndex=100"}],
                    }
                elif idx == 100:
                    r.json.return_value = {
                        "results": [
                            {"uuid": f"u-{i}", "conceptId": i, "datatype": {"name": "Text"}, "names": [{"display": f"C{i}", "conceptNameType": "FULLY_SPECIFIED"}], "answers": []}
                            for i in range(100, 135)
                        ]
                    }
                else:
                    r.json.return_value = {"results": []}
            else:
                r.json.return_value = {"results": []}
            return r

        with tempfile.TemporaryDirectory() as td, \
             patch.object(RestExp.requests, "get", side_effect=fake_get), \
             patch.object(RestExp, "_sleep_cancelable"):
            res = RestExp.export_legacy21_concepts(
                base_url="https://172.16.75.128/openmrs",
                username="superman",
                password="secret",
                out_dir=td,
                page_limit=250,
                delay_ms=0,
            )
            self.assertEqual(res["total_concepts"], 135)
            self.assertEqual(seen_calls, [(0, 250), (100, 100)])

    def test_whitespace_only_ssh_password_accepted_for_ubuntu_docker(self):
        """A single space (' ') is a valid Linux/Ubuntu SSH password and must never be stripped to empty."""
        from backend.core import connections as core_conns
        from backend.routers import connections as conns_router
        from backend.routers import settings as settings_router
        from backend.modules.concepts import bahmni_ssh_deployer as ssh_dep

        ssh_url = "ssh://10.0.0.50:22/auto?mode=docker"
        self.assertTrue(settings_router._is_configured(ssh_url, " ", "bahmni_ssh"))
        self.assertIsNone(conns_router._not_configured_reason(ssh_url, " ", "bahmni_ssh"))

        captured_pw = {}

        def fake_test_ssh(**kw):
            captured_pw["password"] = kw["password"]
            return {
                "ok": True,
                "dir_exists": True,
                "remote_hostname": "ubuntu-hosp",
                "remote_clinical_dir": "/opt/bahmni-config/openmrs/apps/clinical",
                "can_write_direct": True,
                "can_sudo": True,
            }

        with patch.object(ssh_dep, "test_ssh_connection", side_effect=fake_test_ssh):
            res = core_conns.test_bahmni_ssh(ssh_url, "ubuntu", " ")
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(captured_pw["password"], " ")

        # Also verify PTY fallback preserves space-only sudo_password instead of stripping it
        cli = ssh_dep._SSHClient("10.0.0.50", "ubuntu", " ", port=22)
        with patch.object(cli, "_run_pty", return_value=(0, "ok")) as mock_pty:
            rc, out, _ = cli.exec("sudo -S id", stdin_data=" \n")
            self.assertEqual(rc, 0)
            self.assertEqual(mock_pty.call_args.kwargs["sudo_password"], " ")

        # And verify Ubuntu Docker Fast Read-Only DB Export accepts space password
        sample_payload = _make_sample_tsv(wrap_gzip_b64=True)
        fake_ssh = MagicMock()
        fake_ssh.__enter__.return_value = fake_ssh
        fake_ssh.host = "10.0.0.50"
        fake_ssh.exec.side_effect = [
            (0, "bahmni-openmrsdb-1|mysql:5.6\n", ""),
            (0, sample_payload, ""),
        ]
        with tempfile.TemporaryDirectory() as td, patch.object(DbExp, "_SSHClient", return_value=fake_ssh) as mock_cls:
            db_res = DbExp.export_legacy21_concepts_via_db(
                ssh_host="10.0.0.50",
                ssh_username="ubuntu",
                ssh_password=" ",
                deployment_type="docker",
                out_dir=td,
                filename="space_pw.csv",
            )
            self.assertEqual(db_res["total_concepts"], 4)
            self.assertEqual(mock_cls.call_args.args[2], " ")

    def test_cm13_adaptive_latency_auto_scaling_cap_and_recovery(self):
        """Verify CM-13 auto-scales latency brake for 68k+ concept servers (5000ms),
        caps pure-latency slowdown at 4s (not 10s), recovers at 75%, and still caps HTTP errors at 10s."""
        from backend.modules.concepts import bahmni_concept_importer as bci

        self.assertEqual(bci.resolve_max_latency_ms(None, 5_000), 2500)
        self.assertEqual(bci.resolve_max_latency_ms(0, 30_000), 4000)
        self.assertEqual(bci.resolve_max_latency_ms(0, 68_421), 5000)
        self.assertEqual(bci.resolve_max_latency_ms(3200, 68_421), 3200)

        sleeps = []
        fake_sess = MagicMock()
        api = bci.ApiClient(
            "https://10.0.0.50/openmrs",
            "superman",
            "secret",
            delay_ms=200,
            max_latency_ms=bci.resolve_max_latency_ms(0, 68_421),
            sleep=sleeps.append,
            session=fake_sess,
        )
        self.assertEqual(api.max_latency, 5.0)

        # Normal 2.8s writes on a 68,421-concept server must NOT trigger slowdown!
        for _ in range(10):
            api._note("POST", 201, 2.8, False)
        self.assertEqual(api.throttle_events, 0)
        self.assertAlmostEqual(api.delay, 0.2)

        # Genuine overload (>5.0s average) slows down smoothly, capped at 4.0s (not 10s!)
        for _ in range(40):
            api._note("POST", 201, 6.2, False)
        self.assertGreater(api.throttle_events, 0)
        self.assertLessEqual(api.delay, 4.0)

        # When latency returns to healthy ~2.8s (< 75% of 5.0s = 3.75s), delay recovers smoothly back down!
        prev_delay = api.delay
        for _ in range(10):
            api._note("POST", 201, 2.8, False)
        self.assertLess(api.delay, prev_delay)

        # Real HTTP 503 overload still allows higher back-off cap (> 4.0s up to 10.0s)
        api.delay = 4.0
        api._note("GET", 503, 1.0, False)
        self.assertEqual(api.delay, 8.0)

        # Clean session teardown
        api.close()
        fake_sess.delete.assert_called_once()
        fake_sess.close.assert_called_once()

    def test_paramiko_exec_waits_for_eof_after_early_exit_status_and_sftp_binary_db_export(self):
        """Regression test for multi-MB base64 truncation (3,286,801 chars):
        1) Paramiko _SSHClient.exec() must wait for chan.eof_received even if exit_status_ready()
           becomes True while final TCP chunks are still in flight.
        2) Ubuntu Docker & CentOS Fast DB export must transfer raw binary gzip via SFTP when
           Paramiko is active (zero base64 overhead/corruption) and remove the remote temp file.
        3) Truncated base64 stream without end marker raises a clear RuntimeError.
        """
        from backend.modules.concepts import bahmni_ssh_deployer as Ssh

        # 1. Verify raw_binary_gzip POSIX scripts pass /bin/sh -n
        sql_b64 = base64.b64encode(DbExp.READONLY_EXPORT_SQL.encode("utf-8")).decode("ascii")
        for sh_src in (
            DbExp._build_in_container_mysql_runner_sh(sql_b64, raw_binary_gzip=True),
            DbExp._build_centos_mysql_runner_sh(sql_b64, raw_binary_gzip=True),
        ):
            proc = subprocess.run(["/bin/sh", "-n"], input=sh_src, text=True, capture_output=True, check=False)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertNotIn(_MARK_B64 := DbExp._MARK_GZIP_B64_BEGIN, sh_src)
            self.assertIn("gzip -1", sh_src)

        # 2. Truncated stream without end marker raises clear diagnostic error
        with self.assertRaises(RuntimeError) as ctx_trunc:
            DbExp._decode_stream_payload(f"{DbExp._MARK_GZIP_B64_BEGIN}\nABCDE")
        self.assertIn("truncated before end marker", str(ctx_trunc.exception))

        # 3. Paramiko early exit-status before EOF must NOT truncate trailing stdout chunks
        full_payload = _make_sample_tsv(wrap_gzip_b64=True, many_answers=50).encode("utf-8")
        split_at = len(full_payload) // 2

        class DelayedEofChannel:
            def __init__(self):
                self.eof_received = 0
                self.closed = False
                self._polls = 0
                self._queue = [full_payload[:split_at]]

            def settimeout(self, t):
                pass

            def recv_ready(self):
                # Deliver second half + EOF 3 ticks AFTER exit_status_ready() is already True!
                if not self._queue and not self.eof_received:
                    self._polls += 1
                    if self._polls == 3:
                        self._queue.append(full_payload[split_at:])
                    elif self._polls >= 4:
                        self.eof_received = 1
                return bool(self._queue)

            def recv(self, n):
                return self._queue.pop(0) if self._queue else b""

            def recv_stderr_ready(self):
                return False

            def recv_stderr(self, n):
                return b""

            def exit_status_ready(self):
                return True  # Early exit-status while TCP packets still in flight!

            def recv_exit_status(self):
                return 0

            def close(self):
                self.closed = True

        fake_chan = DelayedEofChannel()
        fake_stdout = MagicMock()
        fake_stdout.channel = fake_chan
        fake_stdin = MagicMock()
        fake_stderr = MagicMock()
        fake_client = MagicMock()
        fake_client.exec_command.return_value = (fake_stdin, fake_stdout, fake_stderr)

        cli = Ssh._SSHClient("192.168.10.5", "bmh", " ", timeout=10)
        cli._client = fake_client
        rc, out, err = cli.exec("fake_dump")
        self.assertEqual(rc, 0)
        self.assertEqual(out, full_payload.decode("utf-8"))
        # Decodes cleanly end-to-end with zero truncation
        decoded = DbExp._decode_stream_payload(out)
        self.assertIn(DbExp._MARK_END, decoded)

        # 4. Ubuntu Docker SFTP binary gzip path downloads raw .gz bytes and cleans up remote temp file
        plain_tsv = _make_sample_tsv(wrap_gzip_b64=False, many_answers=20)
        gz_bytes = gzip.compress(plain_tsv.encode("utf-8"), compresslevel=1)
        cmds_seen = []
        downloaded_paths = []

        class FakeSftpDockerSSH:
            def __init__(self, *a, **kw):
                self.host = "192.168.10.5"
                self._client = object()  # Paramiko active!

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def exec(self, cmd, **kw):
                cmds_seen.append(("exec", cmd))
                if "docker ps --format" in cmd:
                    return 0, "bahmni-standard-openmrsdb-1|mysql:5.6\n", ""
                return 0, "", ""

            def exec_privileged(self, cmd, use_sudo=False):
                cmds_seen.append(("priv", cmd))
                return 0, "", ""

            def read_binary_file(self, rpath):
                downloaded_paths.append(rpath)
                return gz_bytes

        with patch.object(DbExp, "_SSHClient", FakeSftpDockerSSH):
            with tempfile.TemporaryDirectory() as td:
                res = DbExp.export_legacy21_concepts_via_db(
                    out_dir=td,
                    filename="concepts.csv",
                    ssh_host="192.168.10.5",
                    ssh_username="bmh",
                    ssh_password=" ",
                    deployment_type="docker",
                )
        self.assertEqual(res["total_concepts"], 24)
        self.assertEqual(len(downloaded_paths), 1)
        self.assertTrue(downloaded_paths[0].startswith("/tmp/imnid_db_exp_"))
        self.assertTrue(any(f"rm -f {downloaded_paths[0]}" in c for _, c in cmds_seen))


if __name__ == "__main__":
    unittest.main()
