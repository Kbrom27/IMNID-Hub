"""Unit and E2E tests for Windows Docker Desktop support across:
- SSH target normalization & Docker Desktop path translation
- PowerShell -EncodedCommand discovery (bind mount, named volume, in-container, WSL2 fallback)
- Fetch, backup, SFTP upload, deploy & JSON/HTTP verification
- CM-11 Export, CM-13 Bulk Import, and real Node.js skip-rule execution on Windows Docker
"""
from __future__ import annotations

import base64
import csv
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from backend.core import connections as Conns
from backend.core.jobs.engine import JobContext
from backend.modules.concepts import bahmni_concept_importer as bci
from backend.modules.concepts import bahmni_ssh_deployer as Ssh
from backend.modules.concepts import legacy21_exporter as Exp
from backend.modules.concepts import service as concepts_svc


def _decode_ps_cmd(command: str) -> str:
    """Decode `-EncodedCommand <b64>` back to PowerShell source for test inspection."""
    marker = "-EncodedCommand "
    if marker in command:
        b64 = command.split(marker, 1)[1].strip().split()[0]
        return base64.b64decode(b64).decode("utf-16-le")
    return command


class TestWindowsDockerSupport(unittest.TestCase):
    def test_windows_deployment_type_normalization_and_path_translation(self):
        # CentOS & Ubuntu Docker defaults untouched
        self.assertEqual(Ssh.normalize_deployment_type(None), "centos")
        self.assertEqual(Ssh.normalize_deployment_type("centos"), "centos")
        self.assertEqual(Ssh.normalize_deployment_type("docker"), "docker")
        self.assertEqual(
            Ssh.normalize_deployment_type(None, ssh_url="ssh://10.0.0.10:22/auto?mode=docker"),
            "docker",
        )

        # Windows Docker normalization
        self.assertEqual(Ssh.normalize_deployment_type("windows_docker"), "windows_docker")
        self.assertEqual(Ssh.normalize_deployment_type("windows"), "windows_docker")
        self.assertEqual(
            Ssh.normalize_deployment_type(None, ssh_url="ssh://10.0.0.20:22/auto?mode=windows_docker"),
            "windows_docker",
        )
        self.assertEqual(
            Ssh.format_ssh_url("10.0.0.20", deployment_type="windows_docker"),
            "ssh://10.0.0.20:22/auto?mode=windows_docker",
        )
        self.assertEqual(
            Ssh.format_ssh_url("ssh://10.0.0.20:22/C:/bahmni-config/openmrs/apps/clinical?mode=windows_docker"),
            "ssh://10.0.0.20:22/C:/bahmni-config/openmrs/apps/clinical?mode=windows_docker",
        )

        # Docker Desktop mount path translations
        self.assertEqual(
            Ssh._normalize_windows_host_path("/run/desktop/mnt/host/c/bahmni-docker/bahmni-config"),
            "C:\\bahmni-docker\\bahmni-config",
        )
        self.assertEqual(
            Ssh._normalize_windows_host_path("/host_mnt/d/bahmni_config/openmrs/apps/clinical"),
            "D:\\bahmni_config\\openmrs\\apps\\clinical",
        )
        self.assertEqual(
            Ssh._normalize_windows_host_path("/C:/bahmni-config/openmrs/apps/clinical"),
            "C:\\bahmni-config\\openmrs\\apps\\clinical",
        )
        self.assertEqual(
            Ssh._normalize_windows_host_path("C:\\bahmni-config\\openmrs\\apps\\clinical\\"),
            "C:\\bahmni-config\\openmrs\\apps\\clinical",
        )

    def test_windows_docker_bind_mount_autodiscovery_fetch_and_deploy(self):
        app_sample = json.dumps({"id": "bahmni.clinical", "config": {"conceptSetUI": {"Old": {}}}})
        fc_sample = "Bahmni.ConceptSet.FormConditions.rules = {};\n"
        uploaded_files = {}
        ps_scripts = []

        class FakeWinSSHClient:
            def __init__(self, host, username, password, port=22, timeout=20):
                self.host = host
                self.username = username
                self.password = password
                self.port = port

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def exec(self, command, stdin_data=None, get_pty=False):
                self.assert_ps = "-EncodedCommand" in command
                ps = _decode_ps_cmd(command)
                ps_scripts.append(ps)
                if "ps --format" in ps:
                    return 0, json.dumps({
                        "hostname": "WIN-HOSP-01",
                        "user": "Administrator",
                        "home": "C:\\Users\\Administrator",
                        "docker_ok": True,
                        "containers": [
                            "bahmni-standard-openmrs-1|bahmni/openmrs:2.5.12|8080/tcp",
                            "bahmni-standard-proxy-1|bahmni/proxy:latest|0.0.0.0:443->443/tcp",
                        ],
                    }) + "\n", ""
                if "inspect 'bahmni-standard-proxy-1'" in ps:
                    return 0, json.dumps({
                        "mounts": [{
                            "type": "bind",
                            "source": "/run/desktop/mnt/host/c/bahmni-docker/bahmni-config",
                            "dest": "/usr/local/apache2/htdocs/bahmni_config",
                            "rw": True,
                            "name": "",
                        }]
                    }) + "\n", ""
                if "Test-Path -LiteralPath $d -PathType Container" in ps:
                    return 0, json.dumps({
                        "found": True,
                        "dir": "C:\\bahmni-docker\\bahmni-config\\openmrs\\apps\\clinical",
                        "app_bytes": len(app_sample.encode("utf-8")),
                        "fc_bytes": len(fc_sample.encode("utf-8")),
                        "writable": True,
                    }) + "\n", ""
                if "IMNID_B64:" in ps and "app.json" in ps:
                    return 0, "IMNID_B64:" + base64.b64encode(app_sample.encode("utf-8")).decode("ascii") + "\n", ""
                if "IMNID_B64:" in ps and "formConditions.js" in ps:
                    return 0, "IMNID_B64:" + base64.b64encode(fc_sample.encode("utf-8")).decode("ascii") + "\n", ""
                if "WriteAllBytes" in ps and "JSON_VALID=" in ps:
                    return 0, (
                        "BACKUP_DIR=C:\\Users\\Administrator\\bahmni_config_backup_20261203\n"
                        "JSON_VALID=1\n"
                        "HTTP_APP=200\n"
                        "HTTP_FC=200\n"
                    ), ""
                return 0, "", ""

            def upload_file(self, local_path, remote_path):
                uploaded_files[remote_path] = Path(local_path).read_text(encoding="utf-8")

        with patch.object(Ssh, "_SSHClient", FakeWinSSHClient):
            # 1. Test connection via Settings helper
            conn_res = Conns.test_bahmni_ssh(
                "ssh://10.0.0.25:22/auto?mode=windows_docker",
                "Administrator",
                "win_pass",
            )
            self.assertTrue(conn_res["ok"], msg=conn_res)
            self.assertEqual(conn_res["details"]["platform"], "Windows (Docker)")
            self.assertEqual(
                conn_res["details"]["clinical_dir"],
                "C:\\bahmni-docker\\bahmni-config\\openmrs\\apps\\clinical",
            )
            self.assertEqual(conn_res["details"]["target_kind"], "windows_bind_mount")
            self.assertTrue(conn_res["details"]["persistent"])

            # 2. Fetch existing configs
            got_app, got_fc, warns = Ssh.fetch_configs_via_ssh(
                host="10.0.0.25",
                username="Administrator",
                password="win_pass",
                remote_clinical_dir="/auto",
                deployment_type="windows_docker",
            )
            self.assertEqual(got_app, app_sample)
            self.assertEqual(got_fc, fc_sample)

            # 3. Deploy merged configs
            with tempfile.TemporaryDirectory() as td:
                p_app = Path(td) / "app.json"
                p_fc = Path(td) / "formConditions.js"
                p_app.write_text('{"id":"bahmni.clinical","config":{"conceptSetUI":{"New":{}}}}', encoding="utf-8")
                p_fc.write_text("Bahmni.ConceptSet.FormConditions.rules = { 'A': function(){return {};} };\n", encoding="utf-8")

                dep = Ssh.deploy_configs_via_ssh(
                    host="10.0.0.25",
                    username="Administrator",
                    password="win_pass",
                    merged_app_path=str(p_app),
                    merged_fc_path=str(p_fc),
                    remote_clinical_dir="/auto",
                    deployment_type="windows_docker",
                    verify_base_url="http://10.0.0.25:8080/openmrs",
                )

            self.assertTrue(dep["ok"])
            self.assertEqual(dep["deployment_type"], "windows_docker")
            self.assertEqual(dep["target_kind"], "windows_bind_mount")
            self.assertTrue(dep["persistent"])
            self.assertEqual(dep["persistence_warning"], "")
            self.assertEqual(dep["http_app_status"], "200")
            self.assertEqual(dep["http_fc_status"], "200")
            self.assertTrue(dep["json_valid"])
            self.assertEqual(len(uploaded_files), 2)
            # Confirm Windows path normalization & Docker Desktop executable lookup were used
            self.assertTrue(any("Docker\\Docker\\resources\\bin\\docker.exe" in s for s in ps_scripts))
            self.assertTrue(any("ConvertFrom-Json" in s for s in ps_scripts))

    def test_windows_docker_named_volume_vs_ephemeral_container_deploy(self):
        for case_name, has_volume in (("named_volume", True), ("ephemeral_container", False)):
            class FakeWinContainerSSH:
                def __init__(self, host, username, password, port=22, timeout=20):
                    self.host = host

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    pass

                def exec(self, command, stdin_data=None, get_pty=False):
                    ps = _decode_ps_cmd(command)
                    if "ps --format" in ps:
                        return 0, json.dumps({
                            "hostname": "WIN-DOCKER-VOL",
                            "docker_ok": True,
                            "containers": ["bahmni-proxy|bahmni/proxy:1.0|80/tcp"],
                        }) + "\n", ""
                    if "inspect 'bahmni-proxy'" in ps:
                        mounts = (
                            [{
                                "type": "volume",
                                "source": "/var/lib/docker/volumes/bahmni_config/_data",
                                "dest": "/usr/local/apache2/htdocs/bahmni_config",
                                "rw": True,
                                "name": "bahmni_config",
                            }]
                            if has_volume
                            else []
                        )
                        return 0, json.dumps({"mounts": mounts}) + "\n", ""
                    if "HIT=" in ps:
                        return 0, json.dumps({
                            "hit": "/usr/local/apache2/htdocs/bahmni_config/openmrs/apps/clinical",
                            "app_bytes": 512,
                            "fc_bytes": 256,
                        }) + "\n", ""
                    if "dockerExe cp" in ps and "JSON_VALID=" in ps:
                        return 0, (
                            "BACKUP_DIR=C:\\Users\\Administrator\\bahmni_config_backup_ts\n"
                            "JSON_VALID=1\n"
                            "HTTP_APP=200\n"
                            "HTTP_FC=200\n"
                        ), ""
                    return 0, "", ""

                def upload_file(self, local_path, remote_path):
                    pass

            with patch.object(Ssh, "_SSHClient", FakeWinContainerSSH), tempfile.TemporaryDirectory() as td:
                p_app = Path(td) / "app.json"
                p_app.write_text('{"id":"bahmni.clinical"}', encoding="utf-8")
                dep = Ssh.deploy_configs_via_ssh(
                    host="10.0.0.26",
                    username="Administrator",
                    password="pw",
                    merged_app_path=str(p_app),
                    remote_clinical_dir="/auto",
                    deployment_type="windows_docker",
                )
                if has_volume:
                    self.assertEqual(dep["target_kind"], "windows_docker_volume", msg=case_name)
                    self.assertTrue(dep["persistent"], msg=case_name)
                    self.assertEqual(dep["persistence_warning"], "", msg=case_name)
                else:
                    self.assertEqual(dep["target_kind"], "windows_docker_container", msg=case_name)
                    self.assertFalse(dep["persistent"], msg=case_name)
                    self.assertIn("recreating this container", dep["persistence_warning"])

    def test_windows_docker_wsl2_linux_shell_fallback(self):
        """If SSH lands in a Linux/WSL2 shell (no powershell.exe), gracefully delegate to Linux Docker discovery."""
        class FakeWslSSH:
            def __init__(self, host, username, password, port=22, timeout=20):
                self.host = host

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def exec(self, command, stdin_data=None, get_pty=False):
                return 127, "", "sh: 1: powershell: not found"

        fake_linux_result = {
            "ok": True,
            "deployment_type": "docker",
            "target_kind": "docker_mount",
            "dir_exists": True,
            "remote_hostname": "wsl2-ubuntu",
            "remote_clinical_dir": "/mnt/c/bahmni-config/openmrs/apps/clinical",
            "message": "Found via WSL2 fallback",
        }
        with patch.object(Ssh, "_SSHClient", FakeWslSSH), \
             patch.object(Ssh, "_test_ssh_connection_docker", return_value=dict(fake_linux_result)) as mock_linux:
            res = Ssh.test_ssh_connection(
                host="10.0.0.27",
                username="ubuntu",
                password="pw",
                remote_clinical_dir="/auto",
                deployment_type="windows_docker",
            )
            mock_linux.assert_called_once()
            self.assertEqual(res["deployment_type"], "windows_docker")
            self.assertTrue(res["dir_exists"])

    def test_windows_docker_e2e_export_bulk_import_and_skip_rules(self):
        """Full E2E for Windows Docker: CM-11 Export -> CM-13 Bulk Import -> Node.js skip-rule verification."""
        existing_concept_uuid = "11111111-1111-4111-8111-111111111111"
        obs_tpl_uuid = "22222222-2222-4222-8222-222222222222"

        def fake_export_get(url, auth=None, headers=None, params=None, verify=False, timeout=10):
            if url.startswith("https://"):
                raise requests.exceptions.ConnectionError("Windows Docker HTTP-only port")
            resp = MagicMock()
            resp.status_code = 200
            resp.url = url
            resp.text = "{}"
            if "/session" in url:
                resp.json.return_value = {"authenticated": True, "user": {"display": "superman"}}
            elif "/concept" in url:
                resp.json.return_value = {
                    "results": [
                        {
                            "uuid": existing_concept_uuid,
                            "conceptId": 1001,
                            "datatype": {"name": "Text"},
                            "names": [{"display": "Hospital Legacy Note", "conceptNameType": "FULLY_SPECIFIED"}],
                            "answers": [],
                        },
                        {
                            "uuid": obs_tpl_uuid,
                            "conceptId": 1002,
                            "datatype": {"name": "N/A"},
                            "names": [{"display": "All Observation Templates", "conceptNameType": "FULLY_SPECIFIED"}],
                            "answers": [],
                        },
                    ]
                }
            else:
                resp.json.return_value = {"results": []}
            return resp

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ctx_exp = JobContext("test-cm11-win-docker", "concepts", "legacy21_export")
            with patch.object(Exp.requests, "get", side_effect=fake_export_get), \
                 patch.object(concepts_svc, "get_server_connection", return_value=None):
                concepts_svc.run_legacy21_export_worker(
                    ctx_exp,
                    output_dir=str(td_path / "exp"),
                    filename="win_docker_concepts.csv",
                    deployment_type="windows_docker",
                    base_url="https://10.0.0.60:8080/bahmni",
                    username="superman",
                    password="secret",
                )
            self.assertNotEqual(ctx_exp.status, "failed", msg=f"CM-11 failed: {ctx_exp.errors}")
            exported_csv = td_path / "exp" / "win_docker_concepts.csv"
            self.assertTrue(exported_csv.is_file())
            with exported_csv.open("r", encoding="utf-8-sig") as fh:
                self.assertEqual(len(list(csv.DictReader(fh))), 2)

            # Minimal realistic IMNID package with skip-rule trigger/target + multi-select + repeatable form
            pkg = td_path / "imnid_pkg" / "Maternal"
            pkg.mkdir(parents=True)
            with (pkg / "concepts.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["Name", "Short name", "Synonyms", "Description", "Class", "Datatype", "Version", "Retired", "UUID", "Answer.1", "Answer.2", "Answer.3"])
                w.writerow(["Yes", "", "", "", "Misc", "N/A", "", "", "aaaa0001-0000-4000-8000-000000000001", "", "", ""])
                w.writerow(["No", "", "", "", "Misc", "N/A", "", "", "aaaa0002-0000-4000-8000-000000000002", "", "", ""])
                w.writerow(["None", "", "", "", "Misc", "N/A", "", "", "aaaa0003-0000-4000-8000-000000000003", "", "", ""])
                w.writerow(["Hypertension", "", "", "", "Misc", "N/A", "", "", "aaaa0004-0000-4000-8000-000000000004", "", "", ""])
                w.writerow(["LNMP known", "", "", "", "Question", "Coded", "", "", "bbbb0001-0000-4000-8000-000000000001", "aaaa0001-0000-4000-8000-000000000001", "aaaa0002-0000-4000-8000-000000000002", ""])
                w.writerow(["LNMP Date", "", "", "", "Question", "Date", "", "", "bbbb0002-0000-4000-8000-000000000002", "", "", ""])
                w.writerow(["Maternal Chronic Conditions:", "", "", "", "Question", "Coded", "", "", "bbbb0003-0000-4000-8000-000000000003", "aaaa0003-0000-4000-8000-000000000003", "aaaa0004-0000-4000-8000-000000000004", ""])
                w.writerow(["Type of Hypertension", "", "", "", "Question", "Text", "", "", "bbbb0004-0000-4000-8000-000000000004", "", "", ""])
            with (pkg / "concept_sets.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["Name", "Short name", "Synonyms", "Description", "Class", "Datatype", "Version", "Retired", "UUID", "Child.1", "Child.2", "Child.3", "Child.4"])
                w.writerow([
                    "APH CHART", "", "", "", "ConvSet", "N/A", "", "",
                    "cccc0001-0000-4000-8000-000000000001",
                    "bbbb0001-0000-4000-8000-000000000001",
                    "bbbb0002-0000-4000-8000-000000000002",
                    "bbbb0003-0000-4000-8000-000000000003",
                    "bbbb0004-0000-4000-8000-000000000004",
                ])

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
                        r.json.return_value = {"results": [
                            {"uuid": "dt-na", "name": "N/A"},
                            {"uuid": "dt-coded", "name": "Coded"},
                            {"uuid": "dt-date", "name": "Date"},
                            {"uuid": "dt-text", "name": "Text"},
                        ]}
                    elif method == "GET" and "/conceptclass" in url:
                        r.json.return_value = {"results": [
                            {"uuid": "cl-misc", "name": "Misc"},
                            {"uuid": "cl-q", "name": "Question"},
                            {"uuid": "cl-set", "name": "ConvSet"},
                        ]}
                    elif method == "GET" and f"/concept/{obs_tpl_uuid}" in url:
                        r.json.return_value = {"uuid": obs_tpl_uuid, "display": "All Observation Templates", "set": True, "setMembers": []}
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
                "config": {"conceptSetUI": {"Hospital Existing Form": {"allowAddMore": True}}},
            })
            deployed_capture = {}

            def fake_fetch_ssh(**kw):
                self.assertEqual(kw["deployment_type"], "windows_docker")
                # Fresh Windows Docker server: app.json exists, no formConditions.js yet
                return hospital_app_json, None, ["formConditions.js not found"]

            def fake_deploy_ssh(**kw):
                self.assertEqual(kw["deployment_type"], "windows_docker")
                if kw.get("merged_app_path"):
                    deployed_capture["app.json"] = Path(kw["merged_app_path"]).read_text(encoding="utf-8")
                if kw.get("merged_fc_path"):
                    deployed_capture["formConditions.js"] = Path(kw["merged_fc_path"]).read_text(encoding="utf-8")
                return {
                    "ok": True,
                    "deployment_type": "windows_docker",
                    "target_kind": "windows_bind_mount",
                    "host": kw["host"],
                    "remote_clinical_dir": "C:\\bahmni-docker\\bahmni-config\\openmrs\\apps\\clinical",
                    "remote_backup_dir": "C:\\Users\\Administrator\\bahmni_config_backup_ts",
                    "deployed_files": list(deployed_capture.keys()),
                    "json_valid": True,
                    "http_app_status": "200",
                    "http_fc_status": "200",
                }

            def fake_get_conn(sys_name):
                if sys_name == "bahmni_ssh":
                    return {
                        "base_url": "ssh://10.0.0.60:22/auto?mode=windows_docker",
                        "username": "Administrator",
                        "secret": "win_pw",
                    }
                return {"base_url": "http://10.0.0.60:8080/openmrs", "username": "superman", "secret": "secret"}

            ctx_imp = JobContext("test-cm13-win-docker", "concepts", "legacy21_bulk_import")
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
                    deployment_type="windows_docker",
                    base_url="https://10.0.0.60:8080/bahmni",
                    username="superman",
                    password="secret",
                    deploy_configs_ssh=True,
                    delay_ms=0,
                )

            self.assertEqual(ctx_imp.status, "completed", msg=f"CM-13 failed: {ctx_imp.message} {ctx_imp.errors}")
            self.assertGreaterEqual(len(created_concepts), 9)
            self.assertIn("app.json", deployed_capture)
            self.assertIn("formConditions.js", deployed_capture)

            merged_app = json.loads(deployed_capture["app.json"])
            self.assertIn("Hospital Existing Form", merged_app["config"]["conceptSetUI"])
            self.assertTrue(merged_app["config"]["conceptSetUI"].get("APH CHART Section", {}).get("allowAddMore"))

            fc_path = td_path / "win_deployed_formConditions.js"
            fc_path.write_text(deployed_capture["formConditions.js"], encoding="utf-8")
            node_verify = f"""
const fs = require('fs');
const vm = require('vm');
const sandbox = {{ Bahmni: {{ ConceptSet: {{ FormConditions: {{ rules: {{}} }} }} }}, console }};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(fc_path))}, 'utf8'), sandbox);
const rules = sandbox.Bahmni.ConceptSet.FormConditions.rules;
const rNo = rules['LNMP known']('APH CHART', {{ 'LNMP known': 'No', 'LNMP Date': null }});
if (!rNo.hide.includes('LNMP Date')) throw new Error('Skip hide failed: ' + JSON.stringify(rNo));
const rBoth = rules['Maternal Chronic Conditions:']('APH CHART', {{ 'Maternal Chronic Conditions:': ['None', 'Hypertension'], 'Type of Hypertension': null }});
if (!rBoth.error || !rBoth.error.toLowerCase().includes('none')) throw new Error('None exclusivity failed: ' + JSON.stringify(rBoth));
console.log('WIN_DOCKER_SKIP_RULES_OK');
"""
            proc = subprocess.run(["node", "-e", node_verify], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, msg=f"Node verify failed: {proc.stderr}\n{proc.stdout}")
            self.assertIn("WIN_DOCKER_SKIP_RULES_OK", proc.stdout)

    def test_is_local_windows_docker_detection(self):
        """Local Windows Docker direct mode activates ONLY on Windows host + windows_docker + loopback."""
        with patch.object(Ssh, "_is_windows_host", return_value=True):
            self.assertTrue(Ssh.is_local_windows_docker("ssh://127.0.0.1:22/auto?mode=windows_docker"))
            self.assertTrue(Ssh.is_local_windows_docker("ssh://localhost:22/auto?mode=windows_docker"))
            self.assertTrue(Ssh.is_local_windows_docker("ssh://[::1]:22/auto?mode=windows_docker"))
            self.assertTrue(Ssh.is_local_windows_docker("127.0.0.1", "windows_docker"))
            # Remote Windows IP -> SSH required
            self.assertFalse(Ssh.is_local_windows_docker("ssh://10.0.0.25:22/auto?mode=windows_docker"))
            # CentOS / Ubuntu Docker -> never local Windows Docker
            self.assertFalse(Ssh.is_local_windows_docker("ssh://127.0.0.1:22/var/www/bahmni_config/openmrs/apps/clinical"))
            self.assertFalse(Ssh.is_local_windows_docker("ssh://127.0.0.1:22/auto?mode=docker"))

        # On Linux/macOS host -> always False even for localhost windows_docker
        with patch.object(Ssh, "_is_windows_host", return_value=False):
            self.assertFalse(Ssh.is_local_windows_docker("ssh://127.0.0.1:22/auto?mode=windows_docker"))
            self.assertFalse(Ssh.is_local_windows_docker("localhost", "windows_docker"))

    def test_local_windows_docker_passwordless_test_fetch_and_deploy(self):
        """On Windows host targeting 127.0.0.1/localhost, Windows Docker works via local PowerShell without SSH or password."""
        app_sample = '{"id":"bahmni.clinical","config":{"conceptSetUI":{}}}'
        fc_sample = "Bahmni.ConceptSet.FormConditions.rules = {};\n"
        uploaded = {}

        class FakeLocalWinClient:
            def __init__(self, host="127.0.0.1", username="", timeout=25):
                self.host = host
                self.username = username or "Plan"
                self.timeout = timeout

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def exec(self, command, get_pty=False):
                ps = _decode_ps_cmd(command)
                if "ps --format" in ps:
                    return 0, json.dumps({
                        "hostname": "WIN-LOCAL-PC",
                        "user": "Plan",
                        "home": "C:\\Users\\Plan",
                        "docker_ok": True,
                        "containers": ["bahmni-standard-proxy-1|bahmni/proxy:latest|0.0.0.0:8186->80/tcp"],
                    }), ""
                if "inspect 'bahmni-standard-proxy-1'" in ps:
                    return 0, json.dumps({
                        "mounts": [
                            {
                                "type": "bind",
                                "source": "/run/desktop/mnt/host/c/bahmni-docker/bahmni-config",
                                "dest": "/usr/local/apache2/htdocs/bahmni_config",
                                "rw": True,
                                "name": "",
                            }
                        ]
                    }), ""
                if ".imnid_wtest_" in ps:
                    return 0, json.dumps({
                        "found": True,
                        "dir": "C:\\bahmni-docker\\bahmni-config\\openmrs\\apps\\clinical",
                        "app_bytes": len(app_sample),
                        "fc_bytes": len(fc_sample),
                        "writable": True,
                    }), ""
                if "IMNID_B64:" in ps and "app.json" in ps:
                    return 0, "IMNID_B64:" + base64.b64encode(app_sample.encode("utf-8")).decode("ascii"), ""
                if "IMNID_B64:" in ps and "formConditions.js" in ps:
                    return 0, "IMNID_B64:" + base64.b64encode(fc_sample.encode("utf-8")).decode("ascii"), ""
                if "bahmni_config_backup_" in ps:
                    return 0, (
                        "BACKUP_DIR=C:\\Users\\Plan\\bahmni_config_backup_20261204_060000\n"
                        "JSON_VALID=1\n"
                        "HTTP_APP=200\n"
                        "HTTP_FC=200\n"
                    ), ""
                return 0, "", ""

            def upload_file(self, local_path, remote_path):
                uploaded[remote_path] = Path(local_path).read_text(encoding="utf-8")

        def fail_if_ssh_called(*a, **kw):
            raise AssertionError("_SSHClient must NOT be called in local Windows Docker mode")

        with patch.object(Ssh, "_is_windows_host", return_value=True), \
             patch.object(Ssh, "_LocalWindowsClient", FakeLocalWinClient), \
             patch.object(Ssh, "_SSHClient", side_effect=fail_if_ssh_called):
            info = Ssh.test_ssh_connection(
                host="127.0.0.1",
                username="",
                password="",
                port=22,
                remote_clinical_dir="/auto",
                deployment_type="windows_docker",
            )
            self.assertTrue(info["ok"])
            self.assertTrue(info["dir_exists"])
            self.assertEqual(info["transport"], "local_windows")
            self.assertEqual(info["target_kind"], "windows_bind_mount")
            self.assertIn("direct local mode", info["message"].lower())
            self.assertEqual(info["remote_clinical_dir"], "C:\\bahmni-docker\\bahmni-config\\openmrs\\apps\\clinical")

            app_txt, fc_txt, warns = Ssh.fetch_configs_via_ssh(
                host="localhost",
                username="",
                password="",
                remote_clinical_dir="/auto",
                deployment_type="windows_docker",
            )
            self.assertEqual(app_txt, app_sample)
            self.assertEqual(fc_txt, fc_sample)
            self.assertEqual(warns, [])

            with tempfile.TemporaryDirectory() as td:
                p_app = Path(td) / "app.json"
                p_fc = Path(td) / "formConditions.js"
                p_app.write_text('{"id":"bahmni.clinical","merged":true}', encoding="utf-8")
                p_fc.write_text(fc_sample, encoding="utf-8")
                dep = Ssh.deploy_configs_via_ssh(
                    host="127.0.0.1",
                    username="",
                    password="",
                    merged_app_path=str(p_app),
                    merged_fc_path=str(p_fc),
                    remote_clinical_dir="/auto",
                    deployment_type="windows_docker",
                    verify_base_url="http://localhost:8186/openmrs",
                )
                self.assertTrue(dep["ok"])
                self.assertEqual(dep["transport"], "local_windows")
                self.assertTrue(dep["json_valid"])
                self.assertEqual(dep["http_app_status"], "200")
                self.assertEqual(len(uploaded), 2)

    def test_connections_router_error_messages_and_local_windows_passwordless(self):
        """Missing SSH password gives a clear message (not 'placeholder URL'), while local Windows Docker allows blank password."""
        from backend.routers import connections as conn_router
        from backend.routers import settings as settings_router

        saved_remote = {
            "system": "bahmni_ssh",
            "name": "Bahmni Server (SSH)",
            "base_url": "ssh://10.0.0.50:22/auto?mode=windows_docker",
            "username": "Administrator",
            "secret": "",  # missing password
        }
        with patch.object(conn_router, "get_server_connection", return_value=saved_remote), \
             patch.object(Ssh, "_is_windows_host", return_value=True):
            res = conn_router.test_single_connection(
                conn_router.TestConnectionRequest(
                    system="bahmni_ssh",
                    base_url="ssh://10.0.0.50:22/auto?mode=windows_docker",
                    username="Administrator",
                    secret="",
                )
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "not_configured")
            self.assertIn("SSH password is required", res["error"])
            self.assertNotIn("placeholder URL", res["error"])
            self.assertFalse(settings_router._is_configured(saved_remote["base_url"], "", "bahmni_ssh"))
            # Space-only SSH password (e.g. ' ' on Ubuntu/Linux hosts) IS treated as configured
            self.assertTrue(settings_router._is_configured(saved_remote["base_url"], " ", "bahmni_ssh"))

        saved_local = {
            "system": "bahmni_ssh",
            "name": "Bahmni Server (SSH)",
            "base_url": "ssh://127.0.0.1:22/auto?mode=windows_docker",
            "username": "Plan",
            "secret": "",
        }
        fake_ok = {
            "ok": True,
            "status": "connected",
            "latency_ms": 12.3,
            "details": {"platform": "Windows (Docker)", "transport": "Local Windows (no SSH)"},
        }
        with patch.object(conn_router, "get_server_connection", return_value=saved_local), \
             patch.object(conn_router, "test_system_connection", return_value=fake_ok) as mock_test, \
             patch.object(Ssh, "_is_windows_host", return_value=True):
            self.assertTrue(settings_router._is_configured(saved_local["base_url"], "", "bahmni_ssh"))
            res_local = conn_router.test_single_connection(
                conn_router.TestConnectionRequest(
                    system="bahmni_ssh",
                    base_url="ssh://127.0.0.1:22/auto?mode=windows_docker",
                    username="Plan",
                    secret="",
                )
            )
            mock_test.assert_called_once()
            self.assertTrue(res_local["ok"])
            self.assertEqual(res_local["details"]["transport"], "Local Windows (no SSH)")

    def test_windows_powershell_scripts_probe_order_no_parser_error_and_auto_rollback(self):
        """Regression suite for real Windows PowerShell 5.1 / 7+ and WSL2 safety:
        - _probe_win_host_dir puts openmrs\\apps\\clinical BEFORE parent mount dir and never exits early on empty parent
        - _probe_win_container_dir has ZERO unescaped `$(wc -c < ...)` inside PowerShell double quotes
        - WSL2 UNC & ext4 bind-mount translation and Linux `pwsh` fallback work cleanly
        - Deploy scripts validate via Test-ImnidJson, resolve staging via Resolve-ImnidStage,
          set Continue around native docker.exe, stay under cmd.exe 8191-char limit, and include auto-rollback."""
        # 1. WSL2 UNC path normalization
        self.assertEqual(
            Ssh._normalize_windows_host_path("/run/desktop/mnt/host/wsl/Ubuntu/home/bahmni/bahmni-config"),
            r"\\wsl.localhost\Ubuntu\home\bahmni\bahmni-config",
        )
        self.assertEqual(
            Ssh._normalize_windows_host_path(r"\\wsl.localhost\Ubuntu\home\bahmni"),
            r"\\wsl.localhost\Ubuntu\home\bahmni",
        )

        # 2. Capture real PowerShell scripts emitted during bind-mount & container discovery + deploy
        captured_ps = []

        class InspectClient:
            def __init__(self, *a, **kw):
                self.host = "10.0.0.88"
                self.username = "Administrator"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def exec(self, command, get_pty=False):
                # Enforce cmd.exe 8191-char ceiling on all generated PowerShell commands
                assert len(command) < 8000, f"PowerShell command too long for cmd.exe: {len(command)} chars"
                ps = _decode_ps_cmd(command)
                captured_ps.append(ps)
                if "ps --format" in ps:
                    return 0, json.dumps({
                        "is_windows": True,
                        "hostname": "WIN-BAHMNI",
                        "user": "Administrator",
                        "home": r"C:\Users\Administrator",
                        "docker_ok": True,
                        "containers": ["bahmni-proxy|bahmni/proxy:latest|0.0.0.0:443->443/tcp"],
                    }), ""
                if "inspect 'bahmni-proxy'" in ps:
                    return 0, json.dumps({
                        "mounts": [
                            {
                                "type": "bind",
                                "source": "/home/ubuntu/bahmni-docker/bahmni-config",
                                "dest": "/usr/local/apache2/htdocs/bahmni_config",
                                "rw": True,
                                "name": "",
                            },
                            {
                                "type": "bind",
                                "source": "/run/desktop/mnt/host/c/bahmni-docker/bahmni-config",
                                "dest": "/srv/other",
                                "rw": True,
                                "name": "",
                            },
                        ]
                    }), ""
                if "Test-Path -LiteralPath $d -PathType Container" in ps:
                    # Simulate Windows host mount having no configs -> falls through to WSL2 bind mount Step 2b
                    return 0, json.dumps({"found": False}), ""
                if "HIT=" in ps:
                    return 0, json.dumps({
                        "hit": "/usr/local/apache2/htdocs/bahmni_config/openmrs/apps/clinical",
                        "app_bytes": 120,
                        "fc_bytes": -1,
                    }), ""
                if "bahmni_config_backup_" in ps or "imnid_ps_" in ps:
                    return 0, (
                        "BACKUP_DIR=C:\\Users\\Administrator\\bahmni_config_backup_ts\n"
                        "JSON_VALID=1\n"
                        "HTTP_APP=200\n"
                        "HTTP_FC=200\n"
                    ), ""
                return 0, "", ""

            def upload_file(self, lp, rp):
                if rp.endswith(".ps1"):
                    captured_ps.append(Path(lp).read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as td:
            app_p = str(Path(td) / "app.json")
            fc_p = str(Path(td) / "formConditions.js")
            Path(app_p).write_text('{"id":"bahmni.clinical","config":{"conceptSetUI":{"Temperature":{},"temperature":{}}}}', encoding="utf-8")
            Path(fc_p).write_text("Bahmni.ConceptSet.FormConditions.rules = {};\n", encoding="utf-8")

            with patch.object(Ssh, "_SSHClient", InspectClient), \
                 patch.object(Ssh, "_is_windows_host", return_value=False):
                dep = Ssh.deploy_configs_via_ssh(
                    host="10.0.0.88",
                    username="Administrator",
                    password="pw",
                    merged_app_path=app_p,
                    merged_fc_path=fc_p,
                    remote_clinical_dir="/auto",
                    deployment_type="windows_docker",
                )
        self.assertTrue(dep["ok"])
        # WSL2 bind mount discovered cleanly as persistent!
        self.assertTrue(dep["persistent"])
        self.assertEqual(dep["target_kind"], "windows_docker_volume")

        host_probe_ps = next(p for p in captured_ps if "Test-Path -LiteralPath $d -PathType Container" in p)
        # Specific clinical subpath MUST come before bare parent mount path
        self.assertLess(
            host_probe_ps.index(r"\openmrs\apps\clinical'"),
            host_probe_ps.index(r"'C:\bahmni-docker\bahmni-config'"),
        )
        self.assertNotIn("exit 0", host_probe_ps)

        cont_probe_ps = next(p for p in captured_ps if "HIT=" in p)
        # Must NOT have PowerShell double-quoted `$(wc -c < ...)` syntax error!
        self.assertIn("$tpl='", cont_probe_ps)
        self.assertIn("$tpl.Replace('__DIR__',$d)", cont_probe_ps)
        self.assertIn("-path \"*/openmrs/apps/clinical/app.json\"", cont_probe_ps)

        deploy_ps = next(p for p in captured_ps if "bahmni_config_backup_" in p)
        self.assertIn("Resolve-ImnidStage", deploy_ps)
        self.assertIn("Test-ImnidJson", deploy_ps)
        self.assertIn("ROLLED_BACK=1", deploy_ps)
        self.assertIn("$ErrorActionPreference='Continue'", deploy_ps)
        self.assertIn("DEx -u 0", deploy_ps)

        # 3. Linux pwsh installed inside WSL2 triggers linux_fallback cleanly
        class LinuxPwshClient:
            host = "10.0.0.99"
            username = "ubuntu"
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def exec(self, command, get_pty=False):
                return 0, json.dumps({"is_windows": False, "hostname": "", "user": "", "home": "", "docker_ok": False, "containers": []}), ""

        tgt_linux = Ssh._discover_windows_docker_target(LinuxPwshClient())
        self.assertTrue(tgt_linux.get("linux_fallback"))


if __name__ == "__main__":
    unittest.main()
