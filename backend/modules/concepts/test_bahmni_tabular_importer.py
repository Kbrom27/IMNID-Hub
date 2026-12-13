# -*- coding: utf-8 -*-
"""Unit & integration tests for CM-17 Bahmni Tabular Form & Dashboard Importer."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.modules.concepts import bahmni_concept_importer as bci
from backend.modules.concepts import bahmni_ssh_deployer as deployer
from backend.modules.concepts import bahmni_tabular_importer as bti


SAMPLE_EXISTING_APP = json.dumps(
    {
        "id": "bahmni.clinical",
        "config": {
            "conceptSetUI": {
                "Vitals": {"allowAddMore": True},
                "Existing Hospital Concept": {"dropdown": True},
            }
        },
    },
    indent=2,
)

SAMPLE_EXISTING_DASHBOARD = json.dumps(
    {
        "general": {
            "translationKey": "DASHBOARD_TAB_GENERAL_KEY",
            "displayByDefault": True,
            "displayOrder": 0,
            "sections": {
                "vitals": {
                    "title": "Vitals",
                    "type": "vitals",
                    "displayOrder": 1,
                    "dashboardConfig": {"conceptNames": ["Vitals"]},
                }
            },
        },
        "trends": {
            "translationKey": "DASHBOARD_TAB_TRENDS_KEY",
            "displayOrder": 1,
            "sections": {},
        },
    },
    indent=2,
)


def _write_lcg_like_package(root: Path, include_config: bool = True) -> None:
    pkg = root / "LCG"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "concepts.csv").write_text(
        "uuid,name,description,class,shortname,reference-term-source,reference-term-code,"
        "reference-term-relationship,datatype,units,High Normal,Low Normal,answer.1,answer.2\n"
        "11111111-1111-5111-8111-111111111101,LCG Yes,LCG,Misc,Yes,,,,N/A,,,,,\n"
        "11111111-1111-5111-8111-111111111102,LCG No,LCG,Misc,No,,,,N/A,,,,,\n"
        "11111111-1111-5111-8111-111111111103,LCG Parity,LCG,Misc,Parity,,,,Numeric,,,,,\n"
        "11111111-1111-5111-8111-111111111104,LCG Time of observation,LCG,Misc,Time,,,,Datetime,,,,,\n"
        "11111111-1111-5111-8111-111111111105,LCG Pulse,LCG,Misc,Pulse,,,,Numeric,bpm,119,60,,\n"
        "11111111-1111-5111-8111-111111111106,LCG Temperature,LCG,Misc,Temperature,,,,Numeric,°C,37.4,35.0,,\n"
        "11111111-1111-5111-8111-111111111107,LCG Companion,LCG,Misc,Companion,,,,Coded,,,,LCG Yes,LCG No\n",
        encoding="utf-8",
    )
    (pkg / "concept_sets.csv").write_text(
        "uuid,name,description,class,shortname,reference-term-source,reference-term-code,"
        "reference-term-relationship,child.1,child.2,child.3,child.4\n"
        "22222222-2222-5222-8222-222222222201,LCG Woman,LCG,ConvSet,Woman,,,,LCG Pulse,LCG Temperature,,\n"
        "22222222-2222-5222-8222-222222222202,LCG Observation,LCG,ConvSet,Observation,,,,LCG Time of observation,LCG Companion,LCG Woman,\n"
        "22222222-2222-5222-8222-222222222203,LCG WHO Labour Care Guide,LCG,ConvSet,WHO Labour Care Guide,,,,LCG Parity,LCG Observation,,\n",
        encoding="utf-8",
    )
    if include_config:
        cfg = pkg / "config"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "app_conceptSetUI_snippet.json").write_text(
            json.dumps(
                {
                    "conceptSetUI": {
                        "LCG Observation": {"allowAddMore": True},
                        "LCG Time of observation": {"required": True},
                        "LCG Pulse": {"required": True},
                    }
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (cfg / "dashboard_snippet.json").write_text(
            json.dumps(
                {
                    "_note": "Add one of these to clinical/dashboard.json",
                    "primary_obsToObsFlowSheet": {
                        "labourCareGuideTable": {
                            "title": "WHO Labour Care Guide",
                            "type": "obsToObsFlowSheet",
                            "displayType": "Full-Page",
                            "displayOrder": 3,
                            "dashboardConfig": {
                                "numberOfVisits": 1,
                                "initialCount": 12,
                                "latestCount": 12,
                                "pivotOn": "column",
                                "templateName": "LCG WHO Labour Care Guide",
                                "groupByConcept": "LCG Time of observation",
                                "conceptNames": ["LCG Companion", "LCG Pulse", "LCG Temperature"],
                            },
                            "expandedViewConfig": {
                                "templateName": "LCG WHO Labour Care Guide",
                                "groupByConcept": "LCG Time of observation",
                            },
                        }
                    },
                    "fallback_flowSheet_obstime": {
                        "labourCareGuideFlowSheet": {
                            "title": "WHO Labour Care Guide (flowsheet)",
                            "type": "flowSheet",
                            "dashboardConfig": {
                                "numberOfVisits": "1",
                                "latestCount": "12",
                                "groupBy": "obstime",
                                "rowHeading": "Observation time",
                                "obsConcepts": ["LCG Companion", "LCG Pulse", "LCG Temperature"],
                            },
                        }
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )


class BahmniTabularImporterTests(unittest.TestCase):
    def test_discover_unwrap_and_widget_modes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_lcg_like_package(root, include_config=True)
            pkgs = bti.discover_package_configs(root)

            # Unwrapped cleanly (NOT nested under "conceptSetUI")
            self.assertIn("LCG Observation", pkgs.concept_set_ui)
            self.assertNotIn("conceptSetUI", pkgs.concept_set_ui)
            self.assertEqual(pkgs.concept_set_ui["LCG Observation"], {"allowAddMore": True})

            primary = bti.extract_dashboard_sections(pkgs.dashboard_raw, "primary")
            self.assertEqual(list(primary.keys()), ["labourCareGuideTable"])
            self.assertEqual(primary["labourCareGuideTable"]["type"], "obsToObsFlowSheet")

            fallback = bti.extract_dashboard_sections(pkgs.dashboard_raw, "fallback")
            self.assertEqual(list(fallback.keys()), ["labourCareGuideFlowSheet"])
            self.assertEqual(fallback["labourCareGuideFlowSheet"]["type"], "flowSheet")

            both = bti.extract_dashboard_sections(pkgs.dashboard_raw, "both")
            self.assertEqual(set(both.keys()), {"labourCareGuideTable", "labourCareGuideFlowSheet"})

    def test_infer_decimal_numerics_and_merge_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            pkg_dir = Path(td) / "pkg"
            out_dir = Path(td) / "out"
            _write_lcg_like_package(pkg_dir, include_config=True)

            res = bti.run_tabular_import(
                folder=str(pkg_dir),
                out_dir=str(out_dir),
                apply=False,
                table_widget_mode="primary",
                dashboard_tab_placement="both",
                existing_app_text=SAMPLE_EXISTING_APP,
                existing_dashboard_text=SAMPLE_EXISTING_DASHBOARD,
            )

            self.assertEqual(res.exit_code, 0)
            self.assertEqual(res.counts.get("CREATE"), 10)
            self.assertIn("LCG Temperature", res.decimal_inferred)
            self.assertNotIn("LCG Parity", res.decimal_inferred)
            self.assertNotIn("LCG Pulse", res.decimal_inferred)

            # Verify merged app.json preserves existing hospital entries AND does NOT leak IMNID Maternal/Neonatal configs
            merged_app = json.loads(Path(res.merged_app_path).read_text(encoding="utf-8"))
            ui = merged_app["config"]["conceptSetUI"]
            self.assertIn("Vitals", ui)
            self.assertIn("Existing Hospital Concept", ui)
            self.assertEqual(ui["LCG Observation"], {"allowAddMore": True, "isTabular": False})
            self.assertEqual(ui["LCG Woman"], {"isTabular": True})
            self.assertEqual(ui["LCG Pulse"], {"required": True, "disableAddNotes": True})
            self.assertNotIn("conceptSetUI", ui)
            self.assertNotIn("Delivery summary", ui)

            # Verify merged dashboard.json placed table in BOTH general and dedicated tab (visible by default!)
            merged_dash = json.loads(Path(res.merged_dashboard_path).read_text(encoding="utf-8"))
            self.assertIn("vitals", merged_dash["general"]["sections"])
            self.assertIn("labourCareGuideTable", merged_dash["general"]["sections"])
            self.assertIn("trends", merged_dash)
            self.assertIn("whoLabourCareGuide", merged_dash)
            self.assertTrue(merged_dash["whoLabourCareGuide"].get("displayByDefault"))
            self.assertIn("labourCareGuideTable", merged_dash["whoLabourCareGuide"]["sections"])
            self.assertEqual(
                merged_dash["whoLabourCareGuide"]["sections"]["labourCareGuideTable"]["dashboardConfig"]["pivotOn"],
                "column",
            )

    def test_rename_awareness_rewrites_conceptSetUI_and_dashboard_names(self):
        with tempfile.TemporaryDirectory() as td:
            pkg_dir = Path(td) / "pkg"
            out_dir = Path(td) / "out"
            _write_lcg_like_package(pkg_dir, include_config=True)

            # Simulate a hospital server export where "LCG Temperature" exists as Text (clash -> renamed "LCG Temperature?")
            # and "LCG WHO Labour Care Guide" exists as Text (clash -> renamed "LCG WHO Labour Care Guide form")
            exp_csv = Path(td) / "server_export.csv"
            exp_csv.write_text(
                "EMR Concept UUID,EMR Concept Fully Specified Name,EMR Concept short name,"
                "EMR Concept ID,EMR concept Data Type,EMR Options (Answers),EMR Concept Is Set\n"
                "aaaaaaaa-aaaa-5aaa-8aaa-aaaaaaaaaaa1,LCG Temperature,Temp,100,Text,,false\n"
                "aaaaaaaa-aaaa-5aaa-8aaa-aaaaaaaaaaa2,LCG WHO Labour Care Guide,LCG,101,Text,,false\n",
                encoding="utf-8",
            )

            res = bti.run_tabular_import(
                folder=str(pkg_dir),
                out_dir=str(out_dir),
                export_csv=str(exp_csv),
                apply=False,
                table_widget_mode="primary",
                dashboard_tab_placement="general",
                existing_app_text=SAMPLE_EXISTING_APP,
                existing_dashboard_text=SAMPLE_EXISTING_DASHBOARD,
            )

            self.assertEqual(res.exit_code, 0)
            merged_dash = json.loads(Path(res.merged_dashboard_path).read_text(encoding="utf-8"))
            sec = merged_dash["general"]["sections"]["labourCareGuideTable"]
            self.assertEqual(sec["dashboardConfig"]["templateName"], "LCG WHO Labour Care Guide form")
            self.assertIn("LCG Temperature?", sec["dashboardConfig"]["conceptNames"])
            self.assertEqual(sec["expandedViewConfig"]["templateName"], "LCG WHO Labour Care Guide form")

    def test_auto_synthesis_when_package_has_no_config_folder(self):
        with tempfile.TemporaryDirectory() as td:
            pkg_dir = Path(td) / "pkg"
            out_dir = Path(td) / "out"
            _write_lcg_like_package(pkg_dir, include_config=False)

            res = bti.run_tabular_import(
                folder=str(pkg_dir),
                out_dir=str(out_dir),
                apply=False,
                table_widget_mode="primary",
                dashboard_tab_placement="general",
                existing_app_text=SAMPLE_EXISTING_APP,
                existing_dashboard_text=SAMPLE_EXISTING_DASHBOARD,
            )

            self.assertEqual(res.exit_code, 0)
            merged_app = json.loads(Path(res.merged_app_path).read_text(encoding="utf-8"))
            self.assertEqual(merged_app["config"]["conceptSetUI"]["LCG Observation"], {"allowAddMore": True, "isTabular": False})
            self.assertEqual(merged_app["config"]["conceptSetUI"]["LCG Woman"], {"isTabular": True})
            self.assertEqual(merged_app["config"]["conceptSetUI"]["LCG Time of observation"], {"required": True})
            self.assertEqual(merged_app["config"]["conceptSetUI"]["LCG Pulse"], {"disableAddNotes": True})

            merged_dash = json.loads(Path(res.merged_dashboard_path).read_text(encoding="utf-8"))
            sections = merged_dash["general"]["sections"]
            tab_key = next(k for k in sections if k != "vitals")
            self.assertEqual(sections[tab_key]["type"], "obsToObsFlowSheet")
            self.assertEqual(sections[tab_key]["dashboardConfig"]["groupByConcept"], "LCG Time of observation")
            self.assertIn("LCG Temperature", sections[tab_key]["dashboardConfig"]["conceptNames"])

    def test_merge_dashboard_json_is_idempotent(self):
        sections = {
            "labourCareGuideTable": {
                "title": "WHO Labour Care Guide",
                "type": "obsToObsFlowSheet",
                "dashboardConfig": {"templateName": "LCG WHO Labour Care Guide"},
            }
        }
        first_txt, _, s1 = bti.merge_dashboard_json(SAMPLE_EXISTING_DASHBOARD, sections, tab_placement="general")
        self.assertEqual(s1["added"], 1)
        second_txt, _, s2 = bti.merge_dashboard_json(first_txt, sections, tab_placement="general")
        self.assertEqual(s2["added"], 0)
        self.assertEqual(s2["updated"], 0)
        self.assertEqual(s2["unchanged"], 1)
        self.assertEqual(json.loads(first_txt), json.loads(second_txt))

    def test_config_only_mode_skips_concept_import(self):
        with tempfile.TemporaryDirectory() as td:
            pkg_dir = Path(td) / "pkg"
            out_dir = Path(td) / "out"
            _write_lcg_like_package(pkg_dir, include_config=True)

            res = bti.run_tabular_import(
                folder=str(pkg_dir),
                out_dir=str(out_dir),
                apply=False,
                config_only=True,
                table_widget_mode="fallback",
                dashboard_tab_placement="dedicated",
                dedicated_tab_title="Partograph Table",
                existing_app_text=SAMPLE_EXISTING_APP,
                existing_dashboard_text=SAMPLE_EXISTING_DASHBOARD,
            )

            self.assertEqual(res.exit_code, 0)
            self.assertEqual(res.counts, {})
            self.assertFalse((out_dir / "import_plan.csv").exists())
            merged_dash = json.loads(Path(res.merged_dashboard_path).read_text(encoding="utf-8"))
            self.assertIn("partographTable", merged_dash)
            self.assertTrue(merged_dash["partographTable"].get("displayByDefault"))
            fs = merged_dash["partographTable"]["sections"]["labourCareGuideFlowSheet"]
            self.assertEqual(fs["dashboardConfig"]["groupBy"], "encounters")

    def test_deploy_clinical_files_validates_filenames_and_json(self):
        with tempfile.TemporaryDirectory() as td:
            bad_json = Path(td) / "dashboard.json"
            bad_json.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(ValueError):
                deployer.deploy_clinical_files_via_ssh(
                    host="10.0.0.5",
                    username="root",
                    password="secret",
                    files={"dashboard.json": str(bad_json)},
                )
            with self.assertRaises(ValueError):
                deployer.fetch_clinical_files_via_ssh(
                    host="10.0.0.5",
                    username="root",
                    password="secret",
                    filenames=("../etc/passwd",),
                )

    def test_deploy_clinical_files_centos_mocked(self):
        with tempfile.TemporaryDirectory() as td:
            app_p = Path(td) / "app.json"
            dash_p = Path(td) / "dashboard.json"
            app_p.write_text(SAMPLE_EXISTING_APP, encoding="utf-8")
            dash_p.write_text(SAMPLE_EXISTING_DASHBOARD, encoding="utf-8")

            fake_cli = mock.MagicMock()
            fake_cli.__enter__.return_value = fake_cli
            fake_cli.exec.side_effect = [
                (0, "UID_NUM=0\nCAN_WRITE=1\nBACKUP_DIR=/root/bahmni_config_backup_20261204_150000\n", ""),
                (0, "JSON_VALID=1\nHTTP_APP=200\nHTTP_DASH=200\nHTTP_FC=200\n", ""),
            ]
            fake_cli.exec_privileged.return_value = (0, "", "")

            with mock.patch.object(deployer, "_SSHClient", return_value=fake_cli):
                out = deployer.deploy_clinical_files_via_ssh(
                    host="10.0.0.5",
                    username="root",
                    password="secret",
                    files={"app.json": str(app_p), "dashboard.json": str(dash_p)},
                    deployment_type="centos",
                )

            self.assertTrue(out["ok"])
            self.assertEqual(out["deployed_files"], ["app.json", "dashboard.json"])
            self.assertEqual(out["http_app_status"], "200")
            self.assertEqual(out["http_dashboard_status"], "200")
            self.assertEqual(fake_cli.upload_file.call_count, 2)


if __name__ == "__main__":
    unittest.main()
