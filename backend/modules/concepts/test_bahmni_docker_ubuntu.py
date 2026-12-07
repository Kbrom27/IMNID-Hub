"""Unit tests for generic Ubuntu Docker SSH auto-discovery, fetch, deploy,
CM-11 Docker export normalization, and CentOS bare-metal isolation.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.modules.concepts import bahmni_ssh_deployer as Ssh
from backend.modules.concepts import legacy21_exporter as Exp


class TestDockerDeploymentHelpers(unittest.TestCase):
    def test_deployment_type_normalization_and_url_formatting(self):
        # CentOS defaults remain 100% identical
        self.assertEqual(Ssh.normalize_deployment_type(None), "centos")
        self.assertEqual(Ssh.normalize_deployment_type("centos"), "centos")
        self.assertEqual(
            Ssh.format_ssh_url("172.16.75.128"),
            "ssh://172.16.75.128:22/var/www/bahmni_config/openmrs/apps/clinical",
        )
        self.assertEqual(
            Ssh.parse_ssh_target("ssh://172.16.75.128:22/var/www/bahmni_config/openmrs/apps/clinical"),
            ("172.16.75.128", 22, "/var/www/bahmni_config/openmrs/apps/clinical"),
        )

        # Docker detection from explicit flag, ?mode=docker query, or docker: spec
        self.assertEqual(Ssh.normalize_deployment_type("docker"), "docker")
        self.assertEqual(
            Ssh.normalize_deployment_type(None, ssh_url="ssh://10.0.0.10:22/auto?mode=docker"),
            "docker",
        )
        self.assertEqual(
            Ssh.normalize_deployment_type(None, remote_dir="docker:bahmni-web:/var/www/bahmni_config/openmrs/apps/clinical"),
            "docker",
        )
        # Explicit centos overrides ?mode=docker in saved URL
        self.assertEqual(
            Ssh.normalize_deployment_type("centos", ssh_url="ssh://10.0.0.10:22/auto?mode=docker"),
            "centos",
        )
        # Docker URL formatting preserves ?mode=docker and defaults path to /auto
        self.assertEqual(
            Ssh.format_ssh_url("10.0.0.10", deployment_type="docker"),
            "ssh://10.0.0.10:22/auto?mode=docker",
        )
        self.assertEqual(
            Ssh.format_ssh_url("ssh://10.0.0.10:2222/auto?mode=docker"),
            "ssh://10.0.0.10:2222/auto?mode=docker",
        )
        self.assertEqual(
            Ssh.parse_ssh_target("ssh://10.0.0.10:2222/auto?mode=docker", default_dir=Ssh.DEFAULT_DOCKER_DIR),
            ("10.0.0.10", 2222, "/auto"),
        )
        self.assertEqual(
            Ssh.parse_docker_remote_spec("docker:bahmni-web:/usr/local/apache2/htdocs/bahmni_config/openmrs/apps/clinical"),
            ("bahmni-web", "/usr/local/apache2/htdocs/bahmni_config/openmrs/apps/clinical"),
        )
        self.assertEqual(Ssh.parse_docker_remote_spec("docker:proxy"), ("proxy", None))
        self.assertEqual(Ssh.parse_docker_remote_spec("/var/www/bahmni_config/openmrs/apps/clinical"), (None, None))

    def test_docker_bind_mount_autodiscovery_fetch_and_deploy(self):
        """Ubuntu host with non-root user + sudo docker + bind mount in /opt/bahmni-docker."""
        calls = []
        mounts = [
            {
                "Type": "bind",
                "Source": "/opt/bahmni-docker/bahmni-standard/bahmni-config",
                "Destination": "/usr/local/apache2/htdocs/bahmni_config",
                "RW": False,  # Read-only inside container, writable on host!
            }
        ]
        target_host_dir = "/opt/bahmni-docker/bahmni-standard/bahmni-config/openmrs/apps/clinical"

        class FakeUbuntuBindSSH:
            def __init__(self, host, username, password, port=22, timeout=20):
                self.host = host
                self.username = username
                self.password = password
                self._client = None

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def exec(self, cmd, stdin_data=None, get_pty=False):
                calls.append(("exec", cmd))
                if "HAS_DOCKER=" in cmd:
                    return 0, "HOST=ubuntu-emr-01\nUID_NUM=1000\nHAS_DOCKER=1\nDOCKER_OK=0\n", ""
                if "BACKUP_DIR=" in cmd:
                    return 0, "BACKUP_DIR=/home/ubuntu/bahmni_config_backup_20261203_110000\n", ""
                return 0, "", ""

            def exec_privileged(self, script, use_sudo):
                calls.append(("exec_privileged", use_sudo, script))
                if script == "true" or "docker ps -q >/dev/null" in script:
                    return 0, "", ""
                if "docker inspect --format" in script:
                    return 0, f"/bahmni-standard-proxy-1\tbahmni/proxy:latest\t{json.dumps(mounts)}\n", ""
                if "HIT\\t" in script:
                    if target_host_dir in script:
                        return 0, f"HIT\t1\t{target_host_dir}\t2048\t512\t0\n", ""
                    return 0, "", ""
                if "JSON_VALID=" in script:
                    return 0, "JSON_VALID=1\nHTTP_APP=200\nHTTP_FC=200\n", ""
                if f"cat {target_host_dir}/app.json" in script:
                    return 0, '{"config": {"conceptSetUI": {}}}', ""
                if f"cat {target_host_dir}/formConditions.js" in script:
                    return 0, "Bahmni.ConceptSet.FormConditions.rules = {};\n", ""
                return 0, "", ""

            def read_file(self, path):
                # Simulate root-owned directory not readable via direct SFTP -> triggers sudo cat fallback
                return None

            def upload_file(self, local_path, remote_path):
                calls.append(("upload", remote_path))

        with patch.object(Ssh, "_SSHClient", FakeUbuntuBindSSH):
            info = Ssh.test_ssh_connection(
                "10.10.1.5",
                "ubuntu",
                "ubuntu_pw",
                remote_clinical_dir="/auto",
                deployment_type="docker",
            )
            self.assertTrue(info["ok"])
            self.assertTrue(info["dir_exists"])
            self.assertEqual(info["deployment_type"], "docker")
            self.assertEqual(info["target_kind"], "docker_mount")
            self.assertTrue(info["persistent"])
            self.assertEqual(info["docker_container"], "bahmni-standard-proxy-1")
            self.assertEqual(info["remote_clinical_dir"], target_host_dir)
            self.assertEqual(info["app_json_bytes"], 2048)
            self.assertEqual(info["form_conditions_bytes"], 512)

            app_txt, fc_txt, warns = Ssh.fetch_configs_via_ssh(
                "10.10.1.5",
                "ubuntu",
                "ubuntu_pw",
                remote_clinical_dir="/auto",
                deployment_type="docker",
            )
            self.assertEqual(warns, [])
            self.assertIn("conceptSetUI", app_txt or "")
            self.assertIn("FormConditions", fc_txt or "")

            with tempfile.TemporaryDirectory() as td:
                app_p = os.path.join(td, "app.json")
                fc_p = os.path.join(td, "formConditions.js")
                Path(app_p).write_text('{"config": {"conceptSetUI": {"A": {}}}}', encoding="utf-8")
                Path(fc_p).write_text("// merged\n", encoding="utf-8")

                dep = Ssh.deploy_configs_via_ssh(
                    "10.10.1.5",
                    "ubuntu",
                    "ubuntu_pw",
                    merged_app_path=app_p,
                    merged_fc_path=fc_p,
                    remote_clinical_dir="/auto",
                    deployment_type="docker",
                    verify_base_url="http://10.10.1.5:8080/openmrs",
                )
                self.assertTrue(dep["ok"])
                self.assertEqual(dep["deployment_type"], "docker")
                self.assertEqual(dep["target_kind"], "docker_mount")
                self.assertTrue(dep["persistent"])
                self.assertEqual(dep["persistence_warning"], "")
                self.assertTrue(dep["used_sudo"])
                self.assertTrue(dep["json_valid"])
                self.assertEqual(dep["http_app_status"], "200")
                self.assertEqual(dep["remote_clinical_dir"], target_host_dir)

                # Confirm in-place cat > write (inode-safe for bind mounts) and custom port 8080 check
                deploy_scripts = [c[2] for c in calls if c[0] == "exec_privileged" and "imnid_deploy_" in c[2]]
                self.assertTrue(any(f"> {target_host_dir}/app.json" in s for s in deploy_scripts))
                verify_scripts = [c[2] for c in calls if c[0] == "exec_privileged" and "HTTP_APP=" in c[2]]
                self.assertTrue(any("localhost:8080/bahmni_config/openmrs/apps/clinical" in s for s in verify_scripts))

    def test_docker_named_volume_autodiscovery(self):
        """Ubuntu Docker server using a named Docker volume under /var/lib/docker/volumes/.../_data."""
        vol_src = "/var/lib/docker/volumes/bahmni_config/_data"
        vol_clinical = f"{vol_src}/openmrs/apps/clinical"
        mounts = [{"Type": "volume", "Source": vol_src, "Destination": "/usr/local/apache2/htdocs/bahmni_config"}]

        class FakeVolumeSSH:
            def __init__(self, *a, **kw):
                self._client = None

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def exec(self, cmd, **kw):
                if "HAS_DOCKER=" in cmd:
                    return 0, "HOST=hosp-docker\nUID_NUM=1000\nHAS_DOCKER=1\nDOCKER_OK=1\n", ""
                return 0, "", ""

            def exec_privileged(self, script, use_sudo):
                if script == "true":
                    return 0, "", ""
                if "docker inspect --format" in script:
                    return 0, f"/emr-web\tnginx:alpine\t{json.dumps(mounts)}\n", ""
                if "HIT\\t" in script:
                    # Only visible when use_sudo=True (root-owned /var/lib/docker/volumes)
                    if use_sudo and vol_clinical in script:
                        return 0, f"HIT\t1\t{vol_clinical}\t4096\t1024\t0\n", ""
                    return 0, "", ""
                return 0, "", ""

        with patch.object(Ssh, "_SSHClient", FakeVolumeSSH):
            info = Ssh.test_ssh_connection("10.0.0.8", "ubuntu", "pw", deployment_type="docker")
            self.assertTrue(info["dir_exists"])
            self.assertEqual(info["target_kind"], "docker_volume")
            self.assertTrue(info["persistent"])
            self.assertEqual(info["remote_clinical_dir"], vol_clinical)

    def test_docker_in_container_fallback_fetch_and_deploy(self):
        """Ubuntu Docker image with bahmni_config baked inside container FS (no host volume)."""
        calls = []
        cdir = "/usr/local/apache2/htdocs/bahmni_config/openmrs/apps/clinical"

        class FakeContainerOnlySSH:
            def __init__(self, *a, **kw):
                self._client = None

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def exec(self, cmd, **kw):
                calls.append(("exec", cmd))
                if "HAS_DOCKER=" in cmd:
                    return 0, "HOST=ubuntu-baked\nUID_NUM=0\nHAS_DOCKER=1\nDOCKER_OK=1\n", ""
                if "BACKUP_DIR=" in cmd:
                    return 0, "BACKUP_DIR=/root/bahmni_config_backup_ts\n", ""
                return 0, "", ""

            def exec_privileged(self, script, use_sudo):
                calls.append(("exec_privileged", use_sudo, script))
                if "docker inspect --format" in script:
                    return 0, "/bahmni-web\tbahmni/web:0.93\t[]\n", ""
                if "CHIT\\t" in script:
                    return 0, f"CHIT\t0\t{cdir}\t1111\t222\n", ""
                if f"cat {cdir}/app.json" in script:
                    return 0, '{"id": "bahmni.clinical"}', ""
                if f"cat {cdir}/formConditions.js" in script:
                    return 0, "// rules\n", ""
                if "JSON_VALID=" in script:
                    return 0, "JSON_VALID=1\nHTTP_APP=200\nHTTP_FC=200\n", ""
                return 0, "", ""

            def upload_file(self, local_path, remote_path):
                calls.append(("upload", remote_path))

        with patch.object(Ssh, "_SSHClient", FakeContainerOnlySSH):
            info = Ssh.test_ssh_connection("10.0.0.9", "root", "pw", deployment_type="docker")
            self.assertTrue(info["dir_exists"])
            self.assertEqual(info["target_kind"], "docker_container")
            self.assertFalse(info["persistent"])
            self.assertEqual(info["docker_container"], "bahmni-web")
            self.assertEqual(info["remote_clinical_dir"], f"docker:bahmni-web:{cdir}")

            app_txt, fc_txt, warns = Ssh.fetch_configs_via_ssh("10.0.0.9", "root", "pw", deployment_type="docker")
            self.assertEqual(warns, [])
            self.assertIn("bahmni.clinical", app_txt or "")

            with tempfile.TemporaryDirectory() as td:
                app_p = os.path.join(td, "app.json")
                Path(app_p).write_text('{"id": "bahmni.clinical"}', encoding="utf-8")
                dep = Ssh.deploy_configs_via_ssh(
                    "10.0.0.9",
                    "root",
                    "pw",
                    merged_app_path=app_p,
                    deployment_type="docker",
                )
                self.assertTrue(dep["ok"])
                self.assertEqual(dep["target_kind"], "docker_container")
                self.assertFalse(dep["persistent"])
                self.assertIn("recreating this container", dep["persistence_warning"])
                # Confirm docker cp was used for deployment
                cp_cmds = [c[2] for c in calls if c[0] == "exec_privileged" and "docker cp" in c[2]]
                self.assertTrue(any(f"bahmni-web:{cdir}/app.json" in s for s in cp_cmds))

    def test_centos_path_never_invokes_docker_and_preserves_selinux(self):
        """Regression guard: CentOS mode must remain 100% untouched and never call docker."""
        cmds = []

        class FakeCentosSSH:
            def __init__(self, *a, **kw):
                self._client = None

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def exec(self, cmd, **kw):
                cmds.append(cmd)
                if "DIR_OK=" in cmd:
                    return 0, "HOST=centos-bahmni\nUID_NUM=0\nDIR_OK=1\nAPP_BYTES=500\nFC_BYTES=100\nCAN_WRITE=1\n", ""
                if "BACKUP_DIR=" in cmd:
                    return 0, "UID_NUM=0\nCAN_WRITE=1\nBACKUP_DIR=/root/bahmni_config_backup_ts\n", ""
                if "JSON_VALID=" in cmd:
                    return 0, "JSON_VALID=1\nHTTP_APP=200\nHTTP_FC=200\n", ""
                return 0, "", ""

            def exec_privileged(self, script, use_sudo):
                cmds.append(script)
                return 0, "", ""

            def upload_file(self, local_path, remote_path):
                pass

        with patch.object(Ssh, "_SSHClient", FakeCentosSSH):
            info = Ssh.test_ssh_connection("172.16.75.128", "root", "pw")
            self.assertTrue(info["dir_exists"])
            self.assertEqual(info["remote_clinical_dir"], Ssh.DEFAULT_CLINICAL_DIR)

            with tempfile.TemporaryDirectory() as td:
                app_p = os.path.join(td, "app.json")
                Path(app_p).write_text("{}", encoding="utf-8")
                dep = Ssh.deploy_configs_via_ssh("172.16.75.128", "root", "pw", merged_app_path=app_p)
                self.assertTrue(dep["ok"])
                self.assertFalse(dep["used_sudo"])

        # CentOS commands must NEVER invoke docker and MUST keep restorecon
        self.assertFalse(any("docker " in c for c in cmds))
        self.assertTrue(any("restorecon" in c for c in cmds))

    def test_cm11_exporter_docker_url_normalization_and_scheme_fallback(self):
        """CM-11 Docker mode strips /bahmni suffix and falls back HTTPS->HTTP on connection error."""
        requested_urls = []

        def fake_get(url, **kw):
            requested_urls.append(url)
            if url.startswith("https://"):
                raise Exp.requests.exceptions.ConnectionError("SSL port closed on HTTP-only docker")
            resp = MagicMock()
            resp.status_code = 200
            resp.url = url
            resp.text = "{}"
            if url.endswith("/session"):
                resp.json.return_value = {"authenticated": True, "user": {"display": "superman"}}
            elif url.endswith("/concept"):
                resp.json.return_value = {"results": []}
            elif url.endswith("/form"):
                resp.json.return_value = {"results": []}
            return resp

        with tempfile.TemporaryDirectory() as td, patch.object(Exp.requests, "get", side_effect=fake_get):
            res = Exp.export_legacy21_concepts(
                base_url="https://10.0.0.15:8080/bahmni",
                username="superman",
                password="secret",
                out_dir=td,
                deployment_type="docker",
            )
            self.assertEqual(res["total_concepts"], 0)
            self.assertTrue(requested_urls[0].startswith("https://10.0.0.15:8080/openmrs/ws/rest/v1/session"))
            self.assertTrue(requested_urls[1].startswith("http://10.0.0.15:8080/openmrs/ws/rest/v1/session"))

    def test_e2e_docker_export_bulk_import_and_skip_rules_execution(self):
        """Full E2E test on Ubuntu Docker:
        1. CM-11 Export (deployment_type='docker') -> concepts.csv
        2. CM-13 Bulk Import (deployment_type='docker', apply=True, deploy_configs_ssh=True)
           with real bundled conceptSetUI.json & formConditions.js (2,685 lines of skip rules!)
           - Case A: Ubuntu Docker hospital with existing app.json + existing formConditions.js (chaining)
           - Case B: Fresh Ubuntu Docker hospital with existing app.json and NO formConditions.js yet
        3. Execute the ACTUAL deployed formConditions.js in Node.js to prove skip patterns & rules work!
        """
        import csv
        import subprocess
        from backend.core.jobs.engine import JobContext
        from backend.modules.concepts import service as concepts_svc
        from backend.modules.concepts import bahmni_concept_importer as bci

        existing_concept_uuid = "11111111-1111-4111-8111-111111111111"
        obs_tpl_uuid = "22222222-2222-4222-8222-222222222222"

        # 1. Mock OpenMRS REST responses for CM-11 Export (HTTP-only Ubuntu Docker server!)
        def fake_export_get(url, **kw):
            if url.startswith("https://"):
                raise Exp.requests.exceptions.ConnectionError("https closed")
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
                            "uuid": existing_concept_uuid,
                            "display": "Hospital Existing Vital",
                            "datatype": {"name": "Text"},
                            "conceptClass": {"name": "Misc"},
                            "names": [{"display": "Hospital Existing Vital", "conceptNameType": "FULLY_SPECIFIED"}],
                            "answers": [],
                        },
                        {
                            "uuid": obs_tpl_uuid,
                            "display": "All Observation Templates",
                            "datatype": {"name": "N/A"},
                            "conceptClass": {"name": "ConvSet"},
                            "names": [{"display": "All Observation Templates", "conceptNameType": "FULLY_SPECIFIED"}],
                            "answers": [],
                        },
                    ]
                }
            elif url.endswith("/form"):
                resp.json.return_value = {"results": []}
            return resp

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Run CM-11 Export worker in Docker mode
            ctx_exp = JobContext("test-cm11-docker", "concepts", "legacy21_export")
            with patch.object(Exp.requests, "get", side_effect=fake_export_get), \
                 patch.object(concepts_svc, "get_server_connection", return_value=None):
                concepts_svc.run_legacy21_export_worker(
                    ctx_exp,
                    output_dir=str(td_path / "exp"),
                    filename="docker_server_concepts.csv",
                    deployment_type="docker",
                    base_url="https://10.0.0.50:8080/bahmni",
                    username="superman",
                    password="secret",
                )
            self.assertNotEqual(ctx_exp.status, "failed", msg=f"CM-11 failed: {ctx_exp.errors}")
            exported_csv = td_path / "exp" / "docker_server_concepts.csv"
            self.assertTrue(exported_csv.is_file())
            with exported_csv.open("r", encoding="utf-8-sig") as fh:
                exp_rows = list(csv.DictReader(fh))
            self.assertEqual(len(exp_rows), 2)

            # Build a realistic IMNID import folder using exact Bahmni CSV column format
            # containing skip-rule trigger & target concepts + multi-select + repeatable form
            pkg = td_path / "imnid_pkg" / "Maternal"
            pkg.mkdir(parents=True)
            with (pkg / "concepts.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow([
                    "uuid", "name", "description", "class", "shortname", "datatype",
                    "units", "High Normal", "Low Normal", "Allow Decimal", "locale", "synonym.1",
                    "answer.1", "answer.2",
                ])
                c_rows = [
                    ("00000000-0000-4000-8000-000000000001", "Yes", "", "Misc", "Yes", "N/A", "", "", "", "", "en", "", "", ""),
                    ("00000000-0000-4000-8000-000000000002", "No", "", "Misc", "No", "N/A", "", "", "", "", "en", "", "", ""),
                    ("00000000-0000-4000-8000-000000000003", "None", "", "Misc", "None", "N/A", "", "", "", "", "en", "", "", ""),
                    ("00000000-0000-4000-8000-000000000004", "Hypertension", "", "Misc", "HTN", "N/A", "", "", "", "", "en", "", "", ""),
                    ("00000000-0000-4000-8000-000000000005", "LNMP known", "", "Question", "LNMP known", "Coded", "", "", "", "", "en", "", "Yes", "No"),
                    ("00000000-0000-4000-8000-000000000006", "LNMP Date", "", "Question", "LNMP Date", "Date", "", "", "", "", "en", "", "", ""),
                    ("00000000-0000-4000-8000-000000000007", "Maternal Chronic Conditions:", "", "Question", "MCC", "Coded", "", "", "", "", "en", "", "None", "Hypertension"),
                    ("00000000-0000-4000-8000-000000000008", "Type of Hypertension", "", "Question", "Type HTN", "Text", "", "", "", "", "en", "", "", ""),
                ]
                for r in c_rows:
                    w.writerow(r)
            with (pkg / "concept_sets.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["uuid", "name", "description", "class", "shortname", "child.1", "child.2", "child.3", "child.4"])
                w.writerow([
                    "00000000-0000-4000-8000-000000000010",
                    "APH CHART",
                    "",
                    "ConvSet",
                    "APH CHART",
                    "LNMP known",
                    "LNMP Date",
                    "Maternal Chronic Conditions:",
                    "Type of Hypertension",
                ])

            # Mock ApiClient inside bahmni_concept_importer so CM-13 runs REAL planning,
            # REAL API execution loop, REAL All Observation Templates update, and REAL config rewriter!
            created_concepts = {}

            class FakeRestSession:
                def __init__(self):
                    self.auth = None
                    self.headers = {}
                    self.verify = False

                def get(self, url, **kw):
                    r = MagicMock()
                    r.status_code = 200
                    r.url = url
                    r.headers = {}
                    r.history = []
                    r.text = "{}"
                    r.json.return_value = {"authenticated": True}
                    return r

                def request(self, method, url, json=None, **kw):
                    r = MagicMock()
                    r.status_code = 200
                    r.url = url
                    r.headers = {}
                    r.history = []
                    r.text = "{}"
                    if method == "GET" and "/session" in url:
                        r.json.return_value = {"authenticated": True}
                    elif method == "GET" and "/conceptdatatype" in url:
                        r.json.return_value = {
                            "results": [
                                {"uuid": "dt-na", "name": "N/A"},
                                {"uuid": "dt-coded", "name": "Coded"},
                                {"uuid": "dt-date", "name": "Date"},
                                {"uuid": "dt-text", "name": "Text"},
                                {"uuid": "dt-num", "name": "Numeric"},
                            ]
                        }
                    elif method == "GET" and "/conceptclass" in url:
                        r.json.return_value = {
                            "results": [
                                {"uuid": "cl-misc", "name": "Misc"},
                                {"uuid": "cl-q", "name": "Question"},
                                {"uuid": "cl-set", "name": "ConvSet"},
                            ]
                        }
                    elif method == "GET" and f"/concept/{obs_tpl_uuid}" in url:
                        r.json.return_value = {
                            "uuid": obs_tpl_uuid,
                            "display": "All Observation Templates",
                            "set": True,
                            "setMembers": [],
                        }
                    elif method == "POST" and "/concept" in url:
                        r.status_code = 201
                        u = (json or {}).get("uuid") or obs_tpl_uuid
                        created_concepts[u] = json
                        r.json.return_value = {"uuid": u}
                    else:
                        r.json.return_value = {"results": []}
                    return r

            hospital_app_json = json.dumps({
                "id": "bahmni.clinical",
                "config": {
                    "conceptSetUI": {
                        "Hospital Existing Form": {"allowAddMore": True},
                    }
                }
            }, indent=2)

            hospital_fc_js = (
                "Bahmni.ConceptSet.FormConditions.rules = {\n"
                "  'LNMP known': function (formName, formFieldValues) {\n"
                "    return { show: ['Hospital Custom Field'], hide: [] };\n"
                "  }\n"
                "};\n"
            )

            # Test BOTH Case A (existing formConditions.js -> chained) and Case B (NO formConditions.js on fresh Docker)
            for case_name, existing_fc in (("with_existing_fc", hospital_fc_js), ("fresh_docker_no_fc", None)):
                deployed_capture = {}

                def fake_fetch_ssh(**kw):
                    self.assertEqual(kw["deployment_type"], "docker")
                    return hospital_app_json, existing_fc, ([] if existing_fc else ["formConditions.js not found"])

                def fake_deploy_ssh(**kw):
                    self.assertEqual(kw["deployment_type"], "docker")
                    if kw.get("merged_app_path"):
                        deployed_capture["app.json"] = Path(kw["merged_app_path"]).read_text(encoding="utf-8")
                    if kw.get("merged_fc_path"):
                        deployed_capture["formConditions.js"] = Path(kw["merged_fc_path"]).read_text(encoding="utf-8")
                    return {
                        "ok": True,
                        "deployment_type": "docker",
                        "target_kind": "docker_mount",
                        "host": kw["host"],
                        "remote_clinical_dir": "/opt/bahmni-docker/bahmni-config/openmrs/apps/clinical",
                        "remote_backup_dir": "/home/ubuntu/bahmni_config_backup_ts",
                        "deployed_files": list(deployed_capture.keys()),
                        "json_valid": True,
                        "http_app_status": "200",
                        "http_fc_status": "200",
                    }

                def fake_get_conn(sys_name):
                    if sys_name == "bahmni_ssh":
                        return {
                            "base_url": "ssh://10.0.0.50:22/auto?mode=docker",
                            "username": "ubuntu",
                            "secret": "ubuntu_pw",
                        }
                    return {
                        "base_url": "http://10.0.0.50:8080/openmrs",
                        "username": "superman",
                        "secret": "secret",
                    }

                ctx_imp = JobContext(f"test-cm13-{case_name}", "concepts", "legacy21_bulk_import")
                orig_api_init = bci.ApiClient.__init__

                def patched_api_init(self_api, *a, **kw):
                    kw["session"] = FakeRestSession()
                    kw["sleep"] = lambda _s: None
                    return orig_api_init(self_api, *a, **kw)

                with patch.object(bci.ApiClient, "__init__", patched_api_init), \
                     patch.object(concepts_svc, "get_server_connection", side_effect=fake_get_conn), \
                     patch("backend.modules.concepts.bahmni_config_merger.fetch_live_bahmni_configs", return_value=(None, None, None, [])), \
                     patch("backend.modules.concepts.bahmni_ssh_deployer.fetch_configs_via_ssh", side_effect=fake_fetch_ssh), \
                     patch("backend.modules.concepts.bahmni_ssh_deployer.deploy_configs_via_ssh", side_effect=fake_deploy_ssh), \
                     patch("requests.get", side_effect=fake_export_get):
                    concepts_svc.run_legacy21_bulk_import_worker(
                        ctx_imp,
                        export_file=str(exported_csv),
                        folder=str(td_path / "imnid_pkg"),
                        mode="api",
                        apply=True,
                        deployment_type="docker",
                        base_url="https://10.0.0.50:8080/bahmni",
                        username="superman",
                        password="secret",
                        deploy_configs_ssh=True,
                        delay_ms=0,
                    )

                self.assertEqual(ctx_imp.status, "completed", msg=f"{case_name} failed: {ctx_imp.message} {ctx_imp.errors}")
                self.assertIn("app.json", deployed_capture, msg=f"{case_name}: app.json not deployed")
                self.assertIn("formConditions.js", deployed_capture, msg=f"{case_name}: formConditions.js not deployed!")

                # Verify concepts + repeatable inner wrapper + All Observation Templates were actually created via API
                self.assertGreaterEqual(len(created_concepts), 9)

                # Verify deployed app.json preserves hospital entries AND adds IMNID repeatable allowAddMore
                merged_app = json.loads(deployed_capture["app.json"])
                csui = merged_app["config"]["conceptSetUI"]
                self.assertIn("Hospital Existing Form", csui)
                self.assertTrue(csui.get("APH CHART Section", {}).get("allowAddMore"))

                # Execute the ACTUAL deployed formConditions.js in Node.js to prove skip rules,
                # multi-select None exclusivity, hospital rule guard, and rule chaining ALL work!
                fc_path = td_path / f"deployed_{case_name}_formConditions.js"
                fc_path.write_text(deployed_capture["formConditions.js"], encoding="utf-8")
                expect_hospital_chain = "true" if existing_fc else "false"
                node_verify = f"""
const fs = require('fs');
const vm = require('vm');
const sandbox = {{
  Bahmni: {{ ConceptSet: {{ FormConditions: {{ rules: {{}} }} }} }},
  console,
}};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(fc_path))}, 'utf8'), sandbox);
const rules = sandbox.Bahmni.ConceptSet.FormConditions.rules;

// 1. Skip pattern on 'LNMP known': 'No' hides 'LNMP Date', 'Yes' shows 'LNMP Date'
const rNo = rules['LNMP known']('APH CHART', {{ 'LNMP known': 'No', 'LNMP Date': null }});
if (!rNo.hide.includes('LNMP Date')) throw new Error('Expected LNMP Date hidden when LNMP known=No, got: ' + JSON.stringify(rNo));
const rYes = rules['LNMP known']('APH CHART', {{ 'LNMP known': 'Yes', 'LNMP Date': null }});
if (!rYes.show.includes('LNMP Date')) throw new Error('Expected LNMP Date shown when LNMP known=Yes, got: ' + JSON.stringify(rYes));

// 1b. Repeatable inner section wrapper ('APH CHART Section') resolves to 'APH CHART' so skip rules work inside [+ Add Section]
const rSecNo = rules['LNMP known']('APH CHART Section', {{ 'LNMP known': 'No', 'LNMP Date': null }});
if (!rSecNo.hide.includes('LNMP Date')) throw new Error('Expected skip rule to work inside repeatable APH CHART Section, got: ' + JSON.stringify(rSecNo));

// 2. Bidirectional hospital rule guard & chaining:
// 2a. Pre-existing hospital rule must NOT leak 'Hospital Custom Field' into IMNID form 'APH CHART'
if ((rYes.show || []).includes('Hospital Custom Field')) {{
  throw new Error('Hospital rule leaked into IMNID form: ' + JSON.stringify(rYes));
}}
// 2b. On a non-IMNID hospital form, IMNID's 'LNMP Date' must NOT fire, while existing hospital rule MUST still fire!
const rOtherForm = rules['LNMP known']('Other Hospital Form', {{ 'LNMP known': 'No' }});
if ((rOtherForm.hide || []).includes('LNMP Date') || (rOtherForm.show || []).includes('LNMP Date')) {{
  throw new Error('IMNID rule leaked into hospital form: ' + JSON.stringify(rOtherForm));
}}
if ({expect_hospital_chain}) {{
  if (!(rOtherForm.show || []).includes('Hospital Custom Field')) {{
    throw new Error('Expected existing hospital rule to remain active on hospital form, got: ' + JSON.stringify(rOtherForm));
  }}
}}

// 3. Multi-select skip rule + None exclusivity on 'Maternal Chronic Conditions:'
const rNone = rules['Maternal Chronic Conditions:']('APH CHART', {{ 'Maternal Chronic Conditions:': ['None'], 'Type of Hypertension': null, 'Type of Diabetes': null }});
if (!rNone.hide.includes('Type of Hypertension')) throw new Error('Expected Type of Hypertension hidden when None, got: ' + JSON.stringify(rNone));
const rHtn = rules['Maternal Chronic Conditions:']('APH CHART', {{ 'Maternal Chronic Conditions:': ['Hypertension'], 'Type of Hypertension': null, 'Type of Diabetes': null }});
if (!rHtn.show.includes('Type of Hypertension')) throw new Error('Expected Type of Hypertension shown when Hypertension, got: ' + JSON.stringify(rHtn));
const rBoth = rules['Maternal Chronic Conditions:']('APH CHART', {{ 'Maternal Chronic Conditions:': ['None', 'Hypertension'], 'Type of Hypertension': null }});
if (!rBoth.error || !rBoth.error.toLowerCase().includes('none')) {{
  throw new Error('Expected None exclusivity error, got: ' + JSON.stringify(rBoth));
}}
console.log('NODE_SKIP_RULES_OK:{case_name}');
"""
                proc = subprocess.run(["node", "-e", node_verify], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, msg=f"Node verify failed ({case_name}): {proc.stderr}\n{proc.stdout}")
                self.assertIn(f"NODE_SKIP_RULES_OK:{case_name}", proc.stdout)

    def test_cm16_docker_live_http_fallback_and_fresh_form_conditions(self):
        """CM-16 standalone on Ubuntu Docker: Live HTTPS->HTTP fallback + fresh Docker with no formConditions.js."""
        import json
        import requests
        import subprocess
        import tempfile
        from pathlib import Path
        from backend.core.jobs.engine import JobContext
        from backend.modules.concepts import service as concepts_svc
        from backend.modules.concepts import bahmni_config_merger as bcm

        bundled_dir = Path(__file__).resolve().parent / "bahmni_config"
        bundled_ui = bundled_dir / "conceptSetUI.json"
        bundled_fc = bundled_dir / "formConditions.js"

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            adapted_fc = td_path / "adapted_formConditions.js"
            adapted_fc.write_text(
                '// IMNID_REPEATABLE_SECTIONS: {"APH CHART Section": "APH CHART"}\n'
                + bundled_fc.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            hospital_app_json = json.dumps({
                "id": "bahmni.clinical",
                "config": {
                    "conceptSetUI": {
                        "Hospital Existing Form": {"allowAddMore": True},
                    }
                }
            }, indent=2)

            fetch_urls = []
            deployed_capture = {}

            def fake_fetch_live(base_url, timeout=15, insecure=True):
                fetch_urls.append(base_url)
                if base_url.startswith("https://"):
                    return None, None, None, ["Connection refused on HTTPS"]
                # Fresh Docker HTTP server serves app.json, but NO formConditions.js
                return hospital_app_json, None, f"{base_url}/bahmni_config/openmrs/apps/clinical", ["404 formConditions.js"]

            def fake_deploy_ssh(**kw):
                self.assertEqual(kw["deployment_type"], "docker")
                if kw.get("merged_app_path"):
                    deployed_capture["app.json"] = Path(kw["merged_app_path"]).read_text(encoding="utf-8")
                if kw.get("merged_fc_path"):
                    deployed_capture["formConditions.js"] = Path(kw["merged_fc_path"]).read_text(encoding="utf-8")
                return {
                    "ok": True,
                    "deployment_type": "docker",
                    "target_kind": "docker_mount",
                    "host": kw["host"],
                    "remote_clinical_dir": "/opt/bahmni-docker/bahmni-config/openmrs/apps/clinical",
                    "remote_backup_dir": "/home/ubuntu/bahmni_config_backup_cm16",
                    "deployed_files": list(deployed_capture.keys()),
                    "json_valid": True,
                    "http_app_status": "200",
                    "http_fc_status": "200",
                }

            def fake_get_conn(sys_name):
                if sys_name == "bahmni_ssh":
                    return {
                        "base_url": "ssh://10.0.0.50:22/auto?mode=docker",
                        "username": "ubuntu",
                        "secret": "ubuntu_pw",
                    }
                return {
                    "base_url": "https://10.0.0.50:8080/bahmni",
                    "username": "superman",
                    "secret": "secret",
                }

            wrap_calls = []

            def fake_wrap(**kw):
                wrap_calls.append(kw["base_url"])
                return {"wrapped": ["APH CHART"], "already_wrapped": [], "not_found": [], "errors": []}

            def fake_req_get(url, **kw):
                if url.startswith("https://"):
                    raise requests.exceptions.ConnectionError("https refused")
                r = MagicMock()
                r.status_code = 200
                return r

            ctx = JobContext("test-cm16-docker-live", "concepts", "legacy21_config_merge")
            with patch.object(bcm, "fetch_live_bahmni_configs", side_effect=fake_fetch_live), \
                 patch.object(concepts_svc, "get_server_connection", side_effect=fake_get_conn), \
                 patch("backend.modules.concepts.bahmni_ssh_deployer.deploy_configs_via_ssh", side_effect=fake_deploy_ssh), \
                 patch("backend.modules.concepts.bahmni_concept_importer.ensure_repeatable_section_wrappers_on_server", side_effect=fake_wrap), \
                 patch("requests.get", side_effect=fake_req_get):
                concepts_svc.run_legacy21_config_merge_worker(
                    ctx,
                    source_mode="live",
                    deployment_type="docker",
                    base_url="https://10.0.0.50:8080/bahmni",
                    generated_ui_file=str(bundled_ui),
                    generated_fc_file=str(adapted_fc),
                    ssh_deploy=True,
                )

            self.assertNotEqual(ctx.status, "failed", msg=f"CM-16 failed: {ctx.message} {ctx.errors}")
            self.assertEqual(ctx.progress, 100)
            # Verified HTTPS -> HTTP Live fallback happened
            self.assertEqual(len(fetch_urls), 2)
            self.assertTrue(fetch_urls[0].startswith("https://"))
            self.assertTrue(fetch_urls[1].startswith("http://"))
            # Verified repeatable wrapper got normalized HTTP /openmrs URL (not /bahmni/openmrs)
            self.assertEqual(wrap_calls, ["http://10.0.0.50:8080/openmrs"])
            # Verified BOTH app.json and newly created formConditions.js were deployed and valid JS
            self.assertIn("app.json", deployed_capture)
            self.assertIn("formConditions.js", deployed_capture)
            fc_file = td_path / "cm16_fc.js"
            fc_file.write_text(deployed_capture["formConditions.js"], encoding="utf-8")
            proc = subprocess.run(["node", "--check", str(fc_file)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, msg=f"Node syntax check failed: {proc.stderr}")

    def test_remote_ubuntu_docker_named_volume_deploys_with_sudo_for_non_root_user(self):
        """Regression test for hospital scenario: Windows laptop -> remote Ubuntu Docker server
        with non-root SSH user ('ubuntu') and Docker named volume (/var/lib/docker/volumes/...)
        requiring sudo. Ensures sudo probe does NOT falsely mark can_write_direct=True."""
        sudo_calls = []

        class FakeRemoteUbuntuVolumeSSH:
            def __init__(self, host, username, password, port=22, timeout=20):
                self.host = host
                self.username = username
                self.password = password

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def exec(self, command, stdin_data=None, get_pty=False):
                if "HAS_DOCKER=" in command:
                    return 0, "HOST=hospital-ubuntu\nUID_NUM=1000\nHAS_DOCKER=1\nDOCKER_OK=0\n", ""
                if "BACKUP_DIR=" in command:
                    return 0, "BACKUP_DIR=/home/ubuntu/bahmni_config_backup_20261204\n", ""
                return 0, "", ""

            def exec_privileged(self, shell_script, use_sudo):
                sudo_calls.append((use_sudo, shell_script))
                if shell_script == "true":
                    return 0, "", ""
                if "docker ps -q >/dev/null" in shell_script:
                    return (0, "", "") if use_sudo else (1, "", "permission denied")
                if "docker inspect --format" in shell_script:
                    mounts = json.dumps([
                        {
                            "Type": "volume",
                            "Source": "/var/lib/docker/volumes/bahmni_config/_data",
                            "Destination": "/usr/local/apache2/htdocs/bahmni_config",
                        }
                    ])
                    return 0, f"/bahmni-standard-proxy-1\tbahmni/proxy:latest\t{mounts}\n", ""
                if "printf 'HIT\\t" in shell_script:
                    if not use_sudo:
                        # Non-root cannot inspect /var/lib/docker/volumes without sudo
                        return 0, "", ""
                    # Inside sudo sh -c (as root), [ -w ] evaluates to 1!
                    return (
                        0,
                        "HIT\t1\t/var/lib/docker/volumes/bahmni_config/_data/openmrs/apps/clinical\t2048\t512\t1\n",
                        "",
                    )
                if "cat '/tmp/imnid_deploy_" in shell_script:
                    # Must run WITH sudo; reject non-sudo write to /var/lib/docker/volumes
                    if not use_sudo:
                        return 1, "", "sh: permission denied"
                    return 0, "", ""
                if "JSON_VALID=" in shell_script:
                    return 0, "JSON_VALID=1\nHTTP_APP=200\nHTTP_FC=200\n", ""
                return 0, "", ""

            def upload_file(self, local_path, remote_path):
                pass

        # Simulate IMNID Hub running on a Windows laptop connecting to a remote Ubuntu Docker hospital server
        with patch.object(Ssh, "_is_windows_host", return_value=True), \
             patch.object(Ssh, "_SSHClient", FakeRemoteUbuntuVolumeSSH), \
             tempfile.TemporaryDirectory() as td:
            self.assertFalse(Ssh.is_local_windows_docker("ssh://192.168.1.50:22/auto?mode=docker"))

            info = Ssh.test_ssh_connection(
                host="192.168.1.50",
                username="ubuntu",
                password="hospital_ssh_password",
                remote_clinical_dir="/auto",
                deployment_type="docker",
            )
            self.assertTrue(info["ok"])
            self.assertTrue(info["dir_exists"])
            self.assertEqual(info["target_kind"], "docker_volume")
            self.assertFalse(info["can_write_direct"])
            self.assertTrue(info["can_sudo"])
            self.assertIn("will deploy using sudo", info["message"])

            p_app = Path(td) / "app.json"
            p_app.write_text('{"id":"bahmni.clinical"}', encoding="utf-8")
            dep = Ssh.deploy_configs_via_ssh(
                host="192.168.1.50",
                username="ubuntu",
                password="hospital_ssh_password",
                merged_app_path=str(p_app),
                remote_clinical_dir="/auto",
                deployment_type="docker",
                verify_base_url="http://192.168.1.50:8080/openmrs",
            )
            self.assertTrue(dep["ok"])
            self.assertTrue(dep["used_sudo"])
            self.assertTrue(dep["json_valid"])
            self.assertEqual(dep["http_app_status"], "200")

    def test_expand_clinical_candidates_supports_hyphenated_bahmni_config(self):
        cands = Ssh._expand_clinical_candidates("/opt/bahmni-docker")
        self.assertIn("/opt/bahmni-docker/bahmni-config/openmrs/apps/clinical", cands)
        self.assertIn("/opt/bahmni-docker/bahmni_config/openmrs/apps/clinical", cands)

    def test_paramiko_exec_drains_large_stdout_before_exit_status(self):
        """Ensure _SSHClient.exec drains large outputs (e.g. 200KB formConditions.js)
        before calling recv_exit_status(), preventing Paramiko channel buffer deadlocks."""
        payload = ("Bahmni.ConceptSet.FormConditions.rules['Q'] = function(){};\n" * 4000).encode("utf-8")
        chunks = [payload[i : i + 32768] for i in range(0, len(payload), 32768)]

        class FakeChannel:
            def __init__(self):
                self._chunks = list(chunks)
                self.exit_called_before_drained = False

            def settimeout(self, t):
                pass

            def shutdown_write(self):
                pass

            def recv_ready(self):
                return bool(self._chunks)

            def recv(self, n):
                return self._chunks.pop(0) if self._chunks else b""

            def recv_stderr_ready(self):
                return False

            def recv_stderr(self, n):
                return b""

            def exit_status_ready(self):
                return not self._chunks

            def recv_exit_status(self):
                if self._chunks:
                    self.exit_called_before_drained = True
                return 0

        fake_chan = FakeChannel()
        fake_stdin = MagicMock(channel=fake_chan)
        fake_stdout = MagicMock(channel=fake_chan)
        fake_stderr = MagicMock(channel=fake_chan)
        fake_paramiko_client = MagicMock()
        fake_paramiko_client.exec_command.return_value = (fake_stdin, fake_stdout, fake_stderr)

        cli = Ssh._SSHClient("192.168.1.50", "ubuntu", "pw", port=22, timeout=20)
        cli._client = fake_paramiko_client
        rc, out, err = cli.exec("cat /path/to/formConditions.js")
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        self.assertEqual(len(out.encode("utf-8")), len(payload))
        self.assertFalse(fake_chan.exit_called_before_drained)

    def test_cross_platform_asi_safety_auto_rollback_centos_sanitize_and_upload_isolation(self):
        """Regression suite ensuring existing hospital configs are never broken across
        CentOS, Ubuntu Docker, and Windows Docker:
        - Hospital formConditions.js omitting trailing semicolon runs cleanly in Node.js (no ASI crash)
        - Mutually exclusive dropdown/multiSelect flags clean up cleanly on IMNID keys
        - sanitize_remote_dir_for_mode prevents /auto or Windows paths leaking into CentOS
        - Automatic rollback restores backed-up files on CentOS & Ubuntu Docker if post-deploy validation fails
        - /api/concepts/upload never overwrites same-basename uploads (CM-16 Upload mode collision)."""
        import subprocess
        from backend.modules.concepts import bahmni_config_merger as M

        # 1. JS ASI safety: hospital formConditions.js WITHOUT trailing semicolon + trailing comment in IMNID file
        hosp_no_semi = (
            "Bahmni.ConceptSet.FormConditions.rules = {\n"
            "  'Hospital Existing Q': function (formName, f) {\n"
            "    return f['Hospital Existing Q'] === 'Yes' ? { show: ['Hospital Target'] } : { hide: ['Hospital Target'] };\n"
            "  }\n"
            "}\n"
        )
        imnid_with_trailing_comment = (
            "Bahmni.ConceptSet.FormConditions.rules = (function () {\n"
            "  return {\n"
            "    'IMNID Trigger': function (formName, f) {\n"
            "      return f['IMNID Trigger'] === 'Yes' ? { show: ['IMNID Target'] } : { hide: ['IMNID Target'] };\n"
            "    }\n"
            "  };\n"
            "})();\n"
            "// trailing comment after IIFE\n"
        )
        merged_fc, _, stats = M.merge_form_conditions_js(hosp_no_semi, imnid_with_trailing_comment)
        self.assertIn(";(function () {", merged_fc)
        self.assertEqual(stats["existing_count"], 1)
        self.assertEqual(stats["imnid_count"], 1)

        # Execute merged JS in real Node.js vm to prove zero ASI TypeError and both rules work!
        node_script = (
            "const vm = require('vm');\n"
            "const ctx = { Bahmni: { ConceptSet: { FormConditions: {} } } };\n"
            "vm.createContext(ctx);\n"
            f"vm.runInContext({json.dumps(merged_fc)}, ctx);\n"
            "const r = ctx.Bahmni.ConceptSet.FormConditions.rules;\n"
            "const hOut = r['Hospital Existing Q']('Hospital Form', { 'Hospital Existing Q': 'Yes' });\n"
            "const iOut = r['IMNID Trigger']('Delivery summary', { 'IMNID Trigger': 'Yes' });\n"
            "console.log(JSON.stringify({ hOut, iOut }));\n"
        )
        proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, msg=f"Node execution failed: {proc.stderr}")
        out_obj = json.loads(proc.stdout.strip())
        self.assertEqual(out_obj["hOut"]["show"], ["Hospital Target"])
        self.assertEqual(out_obj["iOut"]["show"], ["IMNID Target"])

        # 2. Mutually exclusive conceptSetUI flags clear stale dropdown <-> multiSelect cleanly
        ex_app = json.dumps({"id": "bahmni.clinical", "config": {"conceptSetUI": {"Mode of Delivery": {"dropdown": True}, "Hospital Custom": {"autocomplete": True}}}})
        new_ui = json.dumps({"Mode of Delivery": {"multiSelect": True}})
        m_app, _, _ = M.merge_app_json(ex_app, new_ui)
        parsed_ui = json.loads(m_app)["config"]["conceptSetUI"]
        self.assertEqual(parsed_ui["Mode of Delivery"], {"multiSelect": True})
        self.assertEqual(parsed_ui["Hospital Custom"], {"autocomplete": True})

        # 3. CentOS remote_dir sanitizer prevents /auto, docker:..., and C:\... from breaking CentOS
        self.assertEqual(Ssh.sanitize_remote_dir_for_mode("/auto", "centos"), Ssh.DEFAULT_CLINICAL_DIR)
        self.assertEqual(Ssh.sanitize_remote_dir_for_mode("docker:bahmni-proxy", "centos"), Ssh.DEFAULT_CLINICAL_DIR)
        self.assertEqual(Ssh.sanitize_remote_dir_for_mode(r"C:\bahmni-config", "centos"), Ssh.DEFAULT_CLINICAL_DIR)
        self.assertEqual(Ssh.sanitize_remote_dir_for_mode("/opt/custom/clinical", "centos"), "/opt/custom/clinical")
        self.assertEqual(Ssh.sanitize_remote_dir_for_mode("/auto", "docker"), "/auto")

        # 4. Ubuntu Docker _expand_clinical_candidates prioritizes openmrs/apps/clinical over bare mount root
        cands = Ssh._expand_clinical_candidates("/srv/bahmni-config")
        self.assertEqual(cands[0], "/srv/bahmni-config/openmrs/apps/clinical")
        self.assertEqual(cands[-1], "/srv/bahmni-config")
        # Container-only spec `docker:<container>` (without `:path`) must not crash with None.strip()
        self.assertEqual(Ssh.parse_docker_remote_spec("docker:bahmni-proxy"), ("bahmni-proxy", None))

        # 5. CentOS automatic rollback runs when post-deploy JSON validation fails
        rollback_cmds = []

        class FailingVerifyCentOS:
            def __init__(self, *a, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def upload_file(self, lp, rp): pass
            def exec(self, cmd, stdin_data=None, get_pty=False):
                if "BACKUP_DIR=" in cmd:
                    return 0, "UID_NUM=0\nCAN_WRITE=1\nBACKUP_DIR=/root/bahmni_config_backup_20261206\n", ""
                if "JSON_VALID=" in cmd:
                    return 0, "JSON_VALID=0\nHTTP_APP=200\n", ""
                rollback_cmds.append(cmd)
                return 0, "", ""
            def exec_privileged(self, script, use_sudo=False):
                rollback_cmds.append(script)
                return 0, "", ""

        with tempfile.TemporaryDirectory() as td:
            app_p = os.path.join(td, "app.json")
            Path(app_p).write_text('{"id":"bahmni.clinical"}', encoding="utf-8")
            with patch.object(Ssh, "_SSHClient", FailingVerifyCentOS):
                with self.assertRaises(RuntimeError) as ctx_err:
                    Ssh.deploy_configs_via_ssh(
                        "172.16.75.128", "root", "pw", merged_app_path=app_p, deployment_type="centos"
                    )
            self.assertIn("Automatic rollback restored original files", str(ctx_err.exception))
            self.assertTrue(
                any("cat /root/bahmni_config_backup_20261206/app.json >" in c for c in rollback_cmds),
                f"Expected rollback cat command in {rollback_cmds}",
            )

        # 6. Fresh server HTTP 404 on formConditions.js + HTTP 200 on app.json initializes stub automatically
        with tempfile.TemporaryDirectory() as td:
            with patch.object(
                M,
                "fetch_live_bahmni_configs",
                return_value=(ex_app, None, "https://hospital.local/bahmni_config/openmrs/apps/clinical", ["Could not fetch formConditions.js: HTTP 404 from https://hospital.local/..."]),
            ):
                m_res = M.write_merged_configs(
                    out_dir=td,
                    new_ui_text=new_ui,
                    new_fc_text=imnid_with_trailing_comment,
                    base_url="https://hospital.local/openmrs",
                    deployment_type="centos",
                )
            self.assertIsNotNone(m_res.merged_app_path)
            self.assertIsNotNone(m_res.merged_fc_path)
            self.assertTrue(os.path.isfile(m_res.merged_fc_path))

        # 7. Upload endpoint never overwrites same-basename files (e.g. hospital + generated formConditions.js)
        import asyncio
        import io
        from fastapi import UploadFile
        from backend.modules.concepts import router as concepts_router

        u1 = UploadFile(filename="formConditions.js", file=io.BytesIO(b"// hospital rules\n"))
        u2 = UploadFile(filename="formConditions.js", file=io.BytesIO(b"// imnid rules\n"))
        r1 = asyncio.run(concepts_router.upload_concept_file(file=u1, current_user={"role": "admin"}))
        r2 = asyncio.run(concepts_router.upload_concept_file(file=u2, current_user={"role": "admin"}))
        self.assertNotEqual(r1["filepath"], r2["filepath"])
        self.assertEqual(Path(r1["filepath"]).read_text(encoding="utf-8"), "// hospital rules\n")
        self.assertEqual(Path(r2["filepath"]).read_text(encoding="utf-8"), "// imnid rules\n")

    def test_ubuntu_docker_flushes_proxy_cache_syncs_shadow_web_container_and_flags_impl_override(self):
        """Ubuntu Docker deploy must:
        1) flush Apache mod_cache_disk (/var/cache/mod_proxy) inside proxy/web containers,
        2) verify IMNID_FORM_CONDITIONS_START over live HTTP (not just HTTP 200),
        3) self-heal by syncing into bahmni-web if host_dir did not serve live formConditions.js,
        4) warn if /implementation_config/.../formConditions.js overrides FormConditions.rules.
        """
        priv_cmds = []
        mounts_openmrs = [
            {
                "Type": "bind",
                "Source": "/opt/emr/config",
                "Destination": "/etc/bahmni_config",
                "RW": True,
            }
        ]
        target_host_dir = "/opt/emr/config/openmrs/apps/clinical"

        class ShadowWebDockerSSH:
            def __init__(self, *a, **kw):
                self.synced = False

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def upload_file(self, lp, rp):
                pass

            def exec(self, cmd, stdin_data=None, get_pty=False):
                if "HAS_DOCKER=" in cmd:
                    return 0, "HOST=boru-emr\nUID_NUM=1000\nHAS_DOCKER=1\nDOCKER_OK=1\n", ""
                if "BACKUP_DIR=" in cmd:
                    return 0, "BACKUP_DIR=/home/bmh/bahmni_config_backup_20261207\n", ""
                return 0, "", ""

            def exec_privileged(self, script, use_sudo=False):
                priv_cmds.append(script)
                if script == "true" or "docker ps -q >/dev/null" in script:
                    return 0, "", ""
                if "docker inspect --format" in script:
                    # bahmni-web has NO host mount (baked config), proxy caches /bahmni, openmrs mounts /opt/emr/config
                    return 0, (
                        f"/bahmni-web\tbahmni/bahmni-web:latest\t[]\n"
                        f"/bahmni-proxy\tbahmni/proxy:latest\t[]\n"
                        f"/openmrs\tbahmni/openmrs:latest\t{json.dumps(mounts_openmrs)}\n"
                    ), ""
                if "CHIT\\t" in script and "bahmni-web" in script:
                    return 0, "CHIT\t0\t/usr/local/apache2/htdocs/bahmni_config/openmrs/apps/clinical\t21547\t27268\n", ""
                if "HIT\\t" in script and "CHIT\\t" not in script:
                    if target_host_dir in script:
                        return 0, f"HIT\t0\t{target_host_dir}\t21547\t27268\t1\n", ""
                    return 0, "", ""
                if "__IMNID_CACHE_OK__" in script:
                    return 0, "CACHE_FLUSHED=bahmni-proxy\n", ""
                if "HAS_IMNID=1" in script:
                    return 0, "HAS_IMNID=0\n", ""
                if "docker cp" in script and "bahmni-web:/usr/local/apache2/htdocs/bahmni_config" in script:
                    self.synced = True
                    return 0, "", ""
                if "HTTP_FC_IMNID=" in script:
                    if not self.synced:
                        # Before shadow sync: HTTP 200, but stale (HTTP_FC_IMNID=0)
                        return 0, (
                            "JSON_VALID=1\nHTTP_APP=200\nHTTP_FC=200\n"
                            "HTTP_FC_IMNID=0\nHTTP_IMPL_FC=404\nHTTP_IMPL_FC_OVERRIDES=0\n"
                        ), ""
                    # After shadow sync + second cache flush: live verified AND test impl_config override warning!
                    return 0, (
                        "HTTP_APP=200\nHTTP_FC=200\n"
                        "HTTP_FC_IMNID=1\nHTTP_IMPL_FC=200\nHTTP_IMPL_FC_OVERRIDES=1\n"
                    ), ""
                return 0, "", ""

        with tempfile.TemporaryDirectory() as td:
            app_p = os.path.join(td, "app.json")
            fc_p = os.path.join(td, "formConditions.js")
            Path(app_p).write_text('{"id":"bahmni.clinical","config":{"conceptSetUI":{}}}', encoding="utf-8")
            Path(fc_p).write_text(
                "Bahmni.ConceptSet.FormConditions.rules = {};\n"
                "// === IMNID_FORM_CONDITIONS_START ===\n"
                "// === IMNID_FORM_CONDITIONS_END ===\n",
                encoding="utf-8",
            )
            with patch.object(Ssh, "_SSHClient", ShadowWebDockerSSH):
                dep = Ssh.deploy_configs_via_ssh(
                    "192.168.10.5",
                    "bmh",
                    " ",
                    merged_app_path=app_p,
                    merged_fc_path=fc_p,
                    deployment_type="docker",
                    verify_base_url="http://192.168.10.5/openmrs",
                )

        self.assertTrue(dep["ok"])
        self.assertEqual(dep["proxy_cache_flushed"], ["bahmni-proxy"])
        self.assertEqual(
            dep["synced_web_containers"],
            ["bahmni-web:/usr/local/apache2/htdocs/bahmni_config/openmrs/apps/clinical"],
        )
        self.assertTrue(dep["http_fc_imnid_verified"])
        self.assertIn("/implementation_config/openmrs/apps/clinical/formConditions.js", dep["fc_verification_warning"])
        self.assertTrue(any("/var/cache/mod_proxy" in c for c in priv_cmds))

    def test_docker_skip_logics_fetch_deploy_rollback_and_default_live_reads(self):
        """Verify Ethiopia MoH skipLogics.json SSH fetch/deploy/rollback and CM-13 default max_live_reads=5000."""
        from backend.modules.concepts import bahmni_concept_importer as B

        self.assertEqual(B.build_parser().parse_args(["--export", "e.csv"]).max_live_reads, 5000)

        # Path derivation across POSIX & Windows
        self.assertEqual(
            Ssh._derive_skip_logics_path("/opt/emr/config/openmrs/apps/clinical"),
            "/opt/emr/config/openmrs/apps/logicsAndConditions/skipLogics.json",
        )
        self.assertEqual(
            Ssh._derive_skip_logics_path(r"C:\bahmni\openmrs\apps\clinical"),
            r"C:\bahmni\openmrs\apps\logicsAndConditions\skipLogics.json",
        )

        mounts = [
            {
                "Type": "bind",
                "Source": "/opt/emr/config",
                "Destination": "/etc/bahmni_config",
                "RW": True,
            }
        ]
        target_host_dir = "/opt/emr/config/openmrs/apps/clinical"
        skip_host_path = "/opt/emr/config/openmrs/apps/logicsAndConditions/skipLogics.json"

        state = {"has_skip": True, "fail_skip_json": False, "priv_cmds": []}

        class EthiopiaDockerSSH:
            def __init__(self, *a, **kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read_file(self, path):
                if path == skip_host_path and state["has_skip"]:
                    return json.dumps([{"logics": [{"hiddenFields": []}], "action": "none", "dependent": "none", "logic_key": 0}])
                return None

            def upload_file(self, lp, rp):
                pass

            def exec(self, cmd, stdin_data=None, get_pty=False):
                if "HAS_DOCKER=" in cmd:
                    return 0, "HOST=boru-emr\nUID_NUM=1000\nHAS_DOCKER=1\nDOCKER_OK=1\n", ""
                if "BACKUP_DIR=" in cmd:
                    return 0, "BACKUP_DIR=/home/bmh/bahmni_config_backup_20261207\n", ""
                return 0, "", ""

            def exec_privileged(self, script, use_sudo=False):
                state["priv_cmds"].append(script)
                if script == "true" or "docker ps -q >/dev/null" in script:
                    return 0, "", ""
                if "docker inspect --format" in script:
                    return 0, (
                        f"/bahmni-proxy\tbahmni/proxy:latest\t[]\n"
                        f"/openmrs\tbahmni/openmrs:latest\t{json.dumps(mounts)}\n"
                    ), ""
                if "HIT\\t" in script:
                    if target_host_dir in script:
                        return 0, f"HIT\t0\t{target_host_dir}\t21547\t27268\t1\n", ""
                    return 0, "", ""
                if "__IMNID_CACHE_OK__" in script:
                    return 0, "CACHE_FLUSHED=bahmni-proxy\n", ""
                if "SKIP_JSON_VALID=" in script:
                    sval = "0" if state["fail_skip_json"] else "1"
                    return 0, (
                        f"JSON_VALID=1\nSKIP_JSON_VALID={sval}\nHTTP_APP=200\nHTTP_FC=200\n"
                        "HTTP_FC_IMNID=1\nHTTP_SKIP=200\nHTTP_SKIP_IMNID=1\n"
                        "HTTP_IMPL_FC=404\nHTTP_IMPL_FC_OVERRIDES=0\n"
                    ), ""
                if "exit 44" in script:
                    return 44, "", ""
                return 0, "", ""

        with patch.object(Ssh, "_SSHClient", EthiopiaDockerSSH):
            # 1. Fetch succeeds on Ethiopia MoH server (both standalone helper AND single-session fetch_configs_via_ssh)
            fetched = Ssh.fetch_skip_logics_via_ssh("192.168.10.5", "bmh", "pw", deployment_type="docker")
            self.assertIsNotNone(fetched)
            self.assertIsInstance(json.loads(fetched), list)

            Ssh.pop_fetched_skip_logics()
            Ssh.fetch_configs_via_ssh("192.168.10.5", "bmh", "pw", deployment_type="docker")
            single_session_skip = Ssh.pop_fetched_skip_logics()
            self.assertIsNotNone(single_session_skip)
            self.assertIsInstance(json.loads(single_session_skip), list)
            self.assertIsNone(Ssh.pop_fetched_skip_logics())

            # 2. Fetch cleanly returns None on standard Bahmni server without skipLogics.json
            state["has_skip"] = False
            self.assertIsNone(
                Ssh.fetch_skip_logics_via_ssh("192.168.10.5", "bmh", "pw", deployment_type="docker")
            )
            Ssh.fetch_configs_via_ssh("192.168.10.5", "bmh", "pw", deployment_type="docker")
            self.assertIsNone(Ssh.pop_fetched_skip_logics())
            state["has_skip"] = True

            with tempfile.TemporaryDirectory() as td:
                app_p = os.path.join(td, "app.json")
                fc_p = os.path.join(td, "formConditions.js")
                skip_p = os.path.join(td, "skipLogics.json")
                bad_skip_p = os.path.join(td, "bad_skipLogics.json")
                Path(app_p).write_text('{"id":"bahmni.clinical","config":{"conceptSetUI":{}}}', encoding="utf-8")
                Path(fc_p).write_text(
                    "Bahmni.ConceptSet.FormConditions.rules = {};\n"
                    "// === IMNID_FORM_CONDITIONS_START ===\n"
                    "// === IMNID_FORM_CONDITIONS_END ===\n",
                    encoding="utf-8",
                )
                Path(skip_p).write_text(
                    json.dumps([
                        {"logics": [{"hiddenFields": []}], "action": "none", "dependent": "none", "logic_key": 0},
                        {"logics": [{"trigger": "ANC Contact", "value": "Yes", "operator": "="}], "action": "show", "dependent": "Place of ANC Visit", "logic_key": 1, "imnid_managed": True},
                    ]),
                    encoding="utf-8",
                )
                Path(bad_skip_p).write_text('{"not":"a list"}', encoding="utf-8")

                # 3. Rejects non-array skipLogics.json locally before touching remote server
                with self.assertRaises(ValueError):
                    Ssh.deploy_configs_via_ssh(
                        "192.168.10.5",
                        "bmh",
                        "pw",
                        merged_app_path=app_p,
                        merged_skip_logics_path=bad_skip_p,
                        deployment_type="docker",
                    )

                # 4. Full deploy backs up, writes in-place, validates JSON & HTTP imnid_managed
                state["priv_cmds"].clear()
                dep = Ssh.deploy_configs_via_ssh(
                    "192.168.10.5",
                    "bmh",
                    "pw",
                    merged_app_path=app_p,
                    merged_fc_path=fc_p,
                    merged_skip_logics_path=skip_p,
                    deployment_type="docker",
                    verify_base_url="https://192.168.10.5/openmrs",
                )
                self.assertTrue(dep["ok"])
                self.assertIn("skipLogics.json", dep["deployed_files"])
                self.assertEqual(dep["http_skip_status"], "200")
                self.assertTrue(dep["http_skip_imnid_verified"])
                self.assertTrue(any(skip_host_path in c and "cp -p" in c for c in state["priv_cmds"]))
                self.assertTrue(any(skip_host_path in c and "cat " in c for c in state["priv_cmds"]))

                # 5. Remote SKIP_JSON_VALID=0 triggers automatic rollback of skipLogics.json
                state["fail_skip_json"] = True
                state["priv_cmds"].clear()
                with self.assertRaises(RuntimeError) as ctx:
                    Ssh.deploy_configs_via_ssh(
                        "192.168.10.5",
                        "bmh",
                        "pw",
                        merged_app_path=app_p,
                        merged_fc_path=fc_p,
                        merged_skip_logics_path=skip_p,
                        deployment_type="docker",
                    )
                self.assertIn("Automatic rollback restored original files", str(ctx.exception))
                self.assertTrue(
                    any("skipLogics.json" in c and f"> {skip_host_path}" in c for c in state["priv_cmds"])
                )

    def test_cm13_e2e_three_platforms_centos_standard_docker_and_moh_docker(self):
        """End-to-end CM-13 Bulk Concept Importer regression test across ALL 3 target platforms:
        1) CentOS Bare-Metal (previously working — zero Docker, zero sudo probe for missing skipLogics,
           zero skipLogics deployed, zero cross-section REST mutations, SELinux-safe deploy)
        2) Standard Default Ubuntu Docker (non-MoH — no skipLogics.json, deploys app.json + formConditions.js,
           flushes proxy cache, zero cross-section REST mutations)
        3) Ethiopia MoH Customized Ubuntu Docker (CM-13 ALONE, no CM-16 needed — single-session SSH fetch of
           app.json + formConditions.js + skipLogics.json, merges skipLogics.json preserving hospital rules,
           automatically aligns Delivery summary cross-section trigger on OpenMRS REST, deploys all 3 files +
           flushes proxy cache + verifies HTTP skipLogics.json=200 & IMNID live=True + zips artifacts)."""
        import csv
        import zipfile
        from backend.core.jobs.engine import JobContext
        from backend.modules.concepts import service as concepts_svc
        from backend.modules.concepts import bahmni_concept_importer as bci

        obs_tpl_uuid = "22222222-2222-4222-8222-222222222222"
        existing_hospital_skip = json.dumps([
            {"logics": [{"hiddenFields": ["Placeholder"]}], "action": "none", "dependent": "none", "logic_key": 0},
            {"logics": [{"trigger": "Triage Chief Complaint", "value": "Other", "operator": "="}], "action": "show", "dependent": "Other", "logic_key": 6},
            {"logics": [{"trigger": "ANC Visit Number", "value": "Visit 7", "operator": "="}], "conditionType": "either", "action": "show", "dependent": "ANC Seventh Visit", "logic_key": 59},
        ], indent=2)
        existing_hospital_app = json.dumps({
            "id": "bahmni.clinical",
            "config": {"conceptSetUI": {"Hospital Existing Form": {"allowAddMore": True}}},
        }, indent=2)
        existing_hospital_fc = (
            "Bahmni.ConceptSet.FormConditions.rules = {\n"
            "  'Hospital Trigger': function () { return { show: ['Hospital Target'] }; }\n"
            "};\n"
        )

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Shared server snapshot CSV + mini IMNID package containing Maternal History + Delivery summary
            export_csv = td_path / "server_export.csv"
            with open(export_csv, "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow([
                    "EMR Concept Fully Specified Name", "EMR Concept short name",
                    "EMR Concept UUID", "EMR Concept ID", "EMR concept Data Type",
                    "EMR Options (Answers)", "EMR Form Name", "EMR Form UUID",
                ])
                w.writerow(["All Observation Templates", "", obs_tpl_uuid, "10", "N/A", "", "", ""])

            pkg = td_path / "imnid_pkg"
            mh_dir = pkg / "Maternal History"
            ds_dir = pkg / "Delivery summary"
            mh_dir.mkdir(parents=True)
            ds_dir.mkdir(parents=True)

            with open(mh_dir / "concepts.csv", "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow([
                    "uuid", "name", "description", "class", "shortname", "datatype",
                    "units", "High Normal", "Low Normal", "Allow Decimal", "locale", "synonym.1",
                    "answer.1", "answer.2",
                ])
                w.writerow(["10000000-0000-4000-8000-000000000001", "Yes", "", "Misc", "Yes", "N/A", "", "", "", "", "en", "", "", ""])
                w.writerow(["10000000-0000-4000-8000-000000000002", "No", "", "Misc", "No", "N/A", "", "", "", "", "en", "", "", ""])
                w.writerow(["10000000-0000-4000-8000-000000000003", "LNMP known", "", "Question", "LNMP known", "Coded", "", "", "", "", "en", "", "Yes", "No"])
                w.writerow(["10000000-0000-4000-8000-000000000004", "LNMP Date", "", "Question", "LNMP Date", "Date", "", "", "", "", "en", "", "", ""])
                w.writerow(["10000000-0000-4000-8000-000000000005", "ANC Contact", "", "Question", "ANC Contact", "Coded", "", "", "", "", "en", "", "Yes", "No"])
                w.writerow(["10000000-0000-4000-8000-000000000006", "Place of ANC Visit", "", "Question", "Place of ANC Visit", "Text", "", "", "", "", "en", "", "", ""])
            with open(mh_dir / "concept_sets.csv", "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["uuid", "name", "description", "class", "shortname", "child.1", "child.2", "child.3", "child.4"])
                w.writerow(["10000000-0000-4000-8000-000000000010", "Maternal History", "", "ConvSet", "Maternal History", "LNMP known", "LNMP Date", "ANC Contact", "Place of ANC Visit"])

            with open(ds_dir / "concepts.csv", "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow([
                    "uuid", "name", "description", "class", "shortname", "datatype",
                    "units", "High Normal", "Low Normal", "Allow Decimal", "locale", "synonym.1",
                    "answer.1", "answer.2", "answer.3", "answer.4",
                ])
                w.writerow(["20000000-0000-4000-8000-000000000001", "Single", "", "Misc", "Single", "N/A", "", "", "", "", "en", "", "", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000002", "Twin", "", "Misc", "Twin", "N/A", "", "", "", "", "en", "", "", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000003", "Triplet", "", "Misc", "Triplet", "N/A", "", "", "", "", "en", "", "", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000004", "other", "", "Misc", "other", "N/A", "", "", "", "", "en", "", "", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000005", "Number of Newborns", "", "Question", "Number of Newborns", "Coded", "", "", "", "", "en", "", "Single", "Twin", "Triplet", "other"])
                w.writerow(["20000000-0000-4000-8000-000000000006", "Other Number of Newborns", "", "Question", "Other Number of Newborns", "Numeric", "", "", "", "", "en", "", "", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000007", "birth outcome", "", "Question", "birth outcome", "Text", "", "", "", "", "en", "", "", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000008", "birth outcome newborn 2", "", "Question", "birth outcome newborn 2", "Text", "", "", "", "", "en", "", "", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000009", "birth outcome newborn 3", "", "Question", "birth outcome newborn 3", "Text", "", "", "", "", "en", "", "", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000010", "birth outcome newborn 4", "", "Question", "birth outcome newborn 4", "Text", "", "", "", "", "en", "", "", "", "", ""])
            with open(ds_dir / "concept_sets.csv", "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["uuid", "name", "description", "class", "shortname", "child.1", "child.2", "child.3", "child.4"])
                w.writerow(["20000000-0000-4000-8000-000000000021", "Newborn Information", "", "ConvSet", "Newborn Information", "Number of Newborns", "Other Number of Newborns", "birth outcome", ""])
                w.writerow(["20000000-0000-4000-8000-000000000022", "Newborn 2 Information", "", "ConvSet", "Newborn 2 Information", "birth outcome newborn 2", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000023", "Newborn 3 Information", "", "ConvSet", "Newborn 3 Information", "birth outcome newborn 3", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000024", "Newborn 4 Information", "", "ConvSet", "Newborn 4 Information", "birth outcome newborn 4", "", "", ""])
                w.writerow(["20000000-0000-4000-8000-000000000025", "Delivery summary", "", "ConvSet", "Delivery summary", "Newborn Information", "Newborn 2 Information", "Newborn 3 Information", "Newborn 4 Information"])

            for scenario in ("centos", "docker_standard", "docker_moh"):
                is_centos = (scenario == "centos")
                has_moh_skip = (scenario == "docker_moh")
                dep_type = "centos" if is_centos else "docker"

                # In-memory OpenMRS concept store so CM-13 creates concepts AND cross-section alignment reads/updates them!
                concept_store = {
                    obs_tpl_uuid: {
                        "uuid": obs_tpl_uuid,
                        "display": "All Observation Templates",
                        "name": {"name": "All Observation Templates"},
                        "names": [{"name": "All Observation Templates", "conceptNameType": "FULLY_SPECIFIED"}],
                        "set": True,
                        "setMembers": [],
                    }
                }
                rest_updates = []
                ssh_execs = []
                ssh_privs = []
                uploaded_remote_files = {}

                def _hydrate(cobj):
                    out = dict(cobj)
                    if cobj.get("setMembers"):
                        out["setMembers"] = [
                            {
                                "uuid": mu,
                                "display": concept_store[mu]["display"],
                                "name": concept_store[mu]["name"],
                                "names": concept_store[mu].get("names", []),
                                "set": concept_store[mu].get("set", False),
                            }
                            for mu in cobj["setMembers"]
                            if mu in concept_store
                        ]
                    return out

                class FakeSession:
                    def __init__(self):
                        self.auth = None
                        self.headers = {}
                        self.verify = False

                    def get(self, url, **kw):
                        r = MagicMock()
                        r.status_code = 200
                        r.url = url
                        r.headers = {}
                        r.history = []
                        r.text = "{}"
                        r.json.return_value = {"authenticated": True}
                        return r

                    def request(self, method, url, json=None, **kw):
                        import urllib.parse as _up
                        r = MagicMock()
                        r.status_code = 200
                        r.url = url
                        r.headers = {}
                        r.history = []
                        r.text = "{}"
                        if method == "GET" and "/session" in url:
                            r.json.return_value = {"authenticated": True}
                        elif method == "GET" and "/conceptdatatype" in url:
                            r.json.return_value = {
                                "results": [
                                    {"uuid": "dt-na", "name": "N/A"},
                                    {"uuid": "dt-coded", "name": "Coded"},
                                    {"uuid": "dt-date", "name": "Date"},
                                    {"uuid": "dt-text", "name": "Text"},
                                    {"uuid": "dt-num", "name": "Numeric"},
                                ]
                            }
                        elif method == "GET" and "/conceptclass" in url:
                            r.json.return_value = {
                                "results": [
                                    {"uuid": "cl-misc", "name": "Misc"},
                                    {"uuid": "cl-q", "name": "Question"},
                                    {"uuid": "cl-set", "name": "ConvSet"},
                                ]
                            }
                        elif method == "GET" and "/concept?q=" in url:
                            qs = _up.parse_qs(_up.urlparse(url).query)
                            q = (qs.get("q") or [""])[0].lower()
                            r.json.return_value = {
                                "results": [_hydrate(v) for v in concept_store.values() if q in v["display"].lower()]
                            }
                        elif method == "GET" and "/concept/" in url:
                            u = url.split("/concept/", 1)[1].split("?", 1)[0]
                            if u in concept_store:
                                r.json.return_value = _hydrate(concept_store[u])
                            else:
                                r.status_code = 404
                                r.json.return_value = {}
                        elif method == "POST" and "/concept/" in url:
                            u = url.split("/concept/", 1)[1].split("?", 1)[0]
                            rest_updates.append((u, concept_store.get(u, {}).get("display", ""), dict(json or {})))
                            if u in concept_store and "setMembers" in (json or {}):
                                concept_store[u]["setMembers"] = list(json["setMembers"])
                            r.json.return_value = _hydrate(concept_store.get(u, {"uuid": u}))
                        elif method == "POST" and "/concept" in url:
                            r.status_code = 201
                            body = json or {}
                            u = body.get("uuid") or f"u-{len(concept_store)+1}"
                            names = body.get("names") or []
                            fsn = names[0]["name"] if names else u
                            concept_store[u] = {
                                "uuid": u,
                                "display": fsn,
                                "name": {"name": fsn},
                                "names": names,
                                "set": bool(body.get("set")),
                                "setMembers": list(body.get("setMembers") or []),
                            }
                            r.json.return_value = {"uuid": u}
                        else:
                            r.json.return_value = {"results": []}
                        return r

                target_dir = Ssh.DEFAULT_CLINICAL_DIR if is_centos else "/opt/emr/config/openmrs/apps/clinical"
                skip_path = Ssh._derive_skip_logics_path(target_dir)
                mounts = [{"Type": "bind", "Source": "/opt/emr/config", "Destination": "/etc/bahmni_config", "RW": True}]

                class FakePlatformSSH:
                    def __init__(self, *a, **kw):
                        pass

                    def __enter__(self):
                        return self

                    def __exit__(self, *a):
                        return False

                    def read_file(self, path):
                        if path == f"{target_dir}/app.json":
                            return existing_hospital_app
                        if path == f"{target_dir}/formConditions.js":
                            return existing_hospital_fc
                        if path == skip_path and has_moh_skip:
                            return existing_hospital_skip
                        return None

                    def upload_file(self, lp, rp):
                        uploaded_remote_files[rp] = Path(lp).read_text(encoding="utf-8")

                    def exec(self, cmd, stdin_data=None, get_pty=False):
                        ssh_execs.append(cmd)
                        if "HAS_DOCKER=" in cmd:
                            return 0, "HOST=ubuntu-bahmni\nUID_NUM=1000\nHAS_DOCKER=1\nDOCKER_OK=1\n", ""
                        if "ERR_NO_DIR" in cmd:
                            return 0, "UID_NUM=0\nCAN_WRITE=1\nBACKUP_DIR=/root/bahmni_config_backup_ts\n", ""
                        if "BACKUP_DIR=" in cmd:
                            return 0, "BACKUP_DIR=/home/bmh/bahmni_config_backup_ts\n", ""
                        if "JSON_VALID=" in cmd:
                            return 0, "JSON_VALID=1\nHTTP_APP=200\nHTTP_FC=200\nHTTP_FC_IMNID=1\nHTTP_IMPL_FC=404\nHTTP_IMPL_FC_OVERRIDES=0\n", ""
                        return 0, "", ""

                    def exec_privileged(self, script, use_sudo=False):
                        ssh_privs.append((script, use_sudo))
                        if script == "true" or "docker ps -q >/dev/null" in script:
                            return 0, "", ""
                        if "docker inspect --format" in script:
                            return 0, (
                                f"/bahmni-proxy\tbahmni/proxy:latest\t[]\n"
                                f"/openmrs\tbahmni/openmrs:latest\t{json.dumps(mounts)}\n"
                            ), ""
                        if "HIT\\t" in script:
                            if target_dir in script:
                                return 0, f"HIT\t0\t{target_dir}\t2048\t512\t1\n", ""
                            return 0, "", ""
                        if "__IMNID_CACHE_OK__" in script:
                            return 0, "CACHE_FLUSHED=bahmni-proxy\n", ""
                        if "exit 44" in script:
                            return 44, "", ""
                        if "JSON_VALID=" in script:
                            extra_skip = "SKIP_JSON_VALID=1\nHTTP_SKIP=200\nHTTP_SKIP_IMNID=1\n" if "SKIP_JSON_VALID=" in script else ""
                            return 0, (
                                f"JSON_VALID=1\n{extra_skip}HTTP_APP=200\nHTTP_FC=200\n"
                                "HTTP_FC_IMNID=1\nHTTP_IMPL_FC=404\nHTTP_IMPL_FC_OVERRIDES=0\n"
                            ), ""
                        return 0, "", ""

                ctx = JobContext(f"cm13_{scenario}", "concepts", "legacy21_bulk_import")
                orig_api_init = bci.ApiClient.__init__

                def _patched_api_init(self_api, *a, **kw):
                    kw["session"] = FakeSession()
                    kw["sleep"] = lambda _s: None
                    orig_api_init(self_api, *a, **kw)

                with (
                    patch.object(concepts_svc, "get_server_connection", return_value=None),
                    patch.object(bci.ApiClient, "__init__", _patched_api_init),
                    patch.object(Ssh, "_SSHClient", FakePlatformSSH),
                    patch("requests.get", side_effect=lambda *a, **kw: FakeSession().get(*a, **kw)),
                    patch("backend.modules.concepts.bahmni_config_merger.fetch_live_bahmni_configs", return_value=(None, None, None, [])),
                ):
                    concepts_svc.run_legacy21_bulk_import_worker(
                        ctx=ctx,
                        export_file=str(export_csv),
                        folder=str(pkg),
                        mode="api",
                        apply=True,
                        deployment_type=dep_type,
                        base_url="https://192.168.10.5/openmrs",
                        username="superman",
                        password="pw",
                        delay_ms=0,
                        batch_size=50,
                        add_to_obs_templates=True,
                        deploy_configs_ssh=True,
                        ssh_host="192.168.10.5",
                        ssh_user="root" if is_centos else "bmh",
                        ssh_password="pw",
                        ssh_remote_dir=Ssh.DEFAULT_CLINICAL_DIR if is_centos else "/auto",
                    )

                dep_art = ctx.artifacts.get("ssh_deployment") or {}
                self.assertTrue(dep_art.get("ok"), msg=f"{scenario}: SSH deploy failed: {dep_art}")
                self.assertIn("app.json", dep_art["deployed_files"])
                self.assertIn("formConditions.js", dep_art["deployed_files"])
                self.assertTrue(dep_art.get("http_fc_imnid_verified"))

                # Non-obs-template setMembers updates (i.e. cross-section alignment writes)
                cs_updates = [u for u in rest_updates if u[0] != obs_tpl_uuid]

                if scenario == "centos":
                    # CentOS: ZERO Docker commands, ZERO sudo probe for missing skipLogics, ZERO skipLogics deployed, ZERO cross-section REST mutations!
                    self.assertEqual(dep_art["deployment_type"], "centos")
                    self.assertNotIn("skipLogics.json", dep_art["deployed_files"])
                    self.assertFalse(any("docker " in c for c in ssh_execs))
                    self.assertFalse(any("docker " in s for s, _ in ssh_privs))
                    self.assertFalse(any(use_s for _, use_s in ssh_privs), msg="CentOS root must never invoke sudo!")
                    self.assertEqual(cs_updates, [], msg="Standard CentOS must not mutate cross-section sets")
                    self.assertTrue(any("restorecon" in s for s, _ in ssh_privs))
                elif scenario == "docker_standard":
                    # Standard Ubuntu Docker (non-MoH): deploys app.json + formConditions.js, flushes proxy cache, ZERO skipLogics & ZERO cross-section REST mutations!
                    self.assertEqual(dep_art["deployment_type"], "docker")
                    self.assertNotIn("skipLogics.json", dep_art["deployed_files"])
                    self.assertEqual(dep_art["proxy_cache_flushed"], ["bahmni-proxy"])
                    self.assertEqual(cs_updates, [], msg="Standard Ubuntu Docker must not mutate cross-section sets")
                else:
                    # Ethiopia MoH Ubuntu Docker (CM-13 ALONE, no CM-16!):
                    # 1. Deployed skipLogics.json + verified HTTP 200 & IMNID live=True + flushed proxy cache
                    self.assertEqual(dep_art["deployment_type"], "docker")
                    self.assertIn("skipLogics.json", dep_art["deployed_files"])
                    self.assertEqual(dep_art["http_skip_status"], "200")
                    self.assertTrue(dep_art["http_skip_imnid_verified"])
                    self.assertEqual(dep_art["proxy_cache_flushed"], ["bahmni-proxy"])

                    # 2. Merged skipLogics.json preserved existing hospital rules AND uses action:show for LNMP Date, Place of ANC Visit, Newborn 2/3/4
                    skip_uploads = [v for k, v in uploaded_remote_files.items() if k.endswith("_skipLogics.json")]
                    self.assertEqual(len(skip_uploads), 1)
                    sl_data = json.loads(skip_uploads[0])
                    self.assertEqual(sl_data[0]["logic_key"], 0)
                    self.assertEqual(sl_data[1]["dependent"], "Other")
                    self.assertEqual(sl_data[2]["dependent"], "ANC Seventh Visit")
                    by_dep = {r["dependent"]: r for r in sl_data if r.get("imnid_managed")}
                    self.assertEqual(by_dep["LNMP Date"]["action"], "show")
                    self.assertEqual(by_dep["Place of ANC Visit"]["action"], "show")
                    self.assertEqual(by_dep["Newborn 2 Information"]["action"], "show")
                    self.assertEqual(by_dep["Newborn 3 Information"]["action"], "show")
                    self.assertEqual(by_dep["Newborn 4 Information"]["action"], "show")
                    self.assertEqual(by_dep["Other Number of Newborns"]["action"], "show")

                    # 3. CM-13 automatically aligned Delivery summary on OpenMRS REST so Number of Newborns & Other Number of Newborns sit right above Newborn Information!
                    ds_obj = next(v for v in concept_store.values() if v["display"] == "Delivery summary")
                    nb1_obj = next(v for v in concept_store.values() if v["display"] == "Newborn Information")
                    ds_member_names = [concept_store[u]["display"] for u in ds_obj["setMembers"]]
                    nb1_member_names = [concept_store[u]["display"] for u in nb1_obj["setMembers"]]
                    self.assertEqual(
                        ds_member_names,
                        [
                            "Number of Newborns",
                            "Other Number of Newborns",
                            "Newborn Information",
                            "Newborn 2 Information",
                            "Newborn 3 Information",
                            "Newborn 4 Information",
                        ],
                    )
                    self.assertEqual(nb1_member_names, ["birth outcome"])

                    # 4. Result ZIP includes config/merged/skipLogics.json & config/backup/skipLogics.json
                    zpath = concepts_svc.settings.exports_dir / f"legacy21_import_result_cm13_{scenario}.zip"
                    self.assertTrue(zpath.is_file())
                    with zipfile.ZipFile(zpath) as zf:
                        znames = set(zf.namelist())
                    self.assertIn("config/merged/skipLogics.json", znames)
                    self.assertIn("config/backup/skipLogics.json", znames)


if __name__ == "__main__":
    unittest.main()
