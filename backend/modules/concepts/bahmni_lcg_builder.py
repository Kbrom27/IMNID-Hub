# -*- coding: utf-8 -*-
"""
bahmni_lcg_builder.py
=====================

Interactive WHO Labour Care Guide (LCG) Builder for Bahmni 0.93 (CM-17 ONLY).

Generates BOTH:
  1. **Interactive HTML + AngularJS Custom Display Control** (`customDisplayControl`):
     - `views/whoLabourCareGuide.html`: Authentic WHO Labour Care Guide visual grid
       matching the official 7-section WHO sheet (Active First Stage Hr 1-12, Second
       Stage Hr 1-3, ALERT threshold column, Cervix [Plot X] with lag-time alerts +
       Second Stage [P] pushing marker, Descent [Plot O], automatic red alert circling,
       inline Add/Edit Hourly Entry modal, inline Header editor, and 1-click Print).
     - `js/customControl.js`: Idempotently merged `whoLabourCareGuide` directive under
       `bahmni.common.displaycontrol.custom` that reads AND writes real OpenMRS
       observations via `/openmrs/ws/rest/v1/obs` and `/openmrs/ws/rest/v1/encounter`
       under the exact LCG concept hierarchy (100% interoperable with Forms 1.0,
       Forms 2.0, HMIS, and DHIS2 Tracker sync).
     - `dashboard.json` `"type": "custom"` Full-Page section config.
     Works on CentOS 7 Bare-Metal, Standard Ubuntu Docker, Ethiopia MoH Docker, and
     Windows Docker — with zero dependency on Form Builder.

  2. **Native Bahmni Forms 2.0 (Form Builder) Tabular JSON**:
     - `forms2/WHO_Labour_Care_Guide_Form2.json` + English translation JSON using
       Bahmni Forms 2.0 multi-column `section` grid rows (`location: {row, column}`)
       and repeatable `obsGroupControl` (`addMore: true`) mapped to exact server
       concept UUIDs, datatypes, answers, and normal ranges — ready for 1-click import
       inside Bahmni's `/implementer-interface` Form Builder.

Completely isolated from CM-13 / CM-16 bulk concept importer.
"""
from __future__ import annotations

import copy
import datetime
import json
import re
import uuid as uuidlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

LCG_CONTROL_START_MARKER = "// === IMNID_LCG_CONTROL_START ==="
LCG_CONTROL_END_MARKER = "// === IMNID_LCG_CONTROL_END ==="

# Canonical LCG concept names & deterministic fallback UUIDs (from LCG_bahmni_import.zip)
LCG_CONCEPT_DEFAULTS: Dict[str, Dict[str, str]] = {
    "root_form": {"name": "LCG WHO Labour Care Guide", "uuid": "9c815d18-8d6a-56b6-babf-72a5b8458b91"},
    "obs_group": {"name": "LCG Observation", "uuid": "51f41913-50e5-5ec4-8a19-8e50c39e9fa7"},
    "sec_supportive": {"name": "LCG Supportive Care", "uuid": "4b4789b1-0368-5006-8c65-df6d85237e78"},
    "sec_baby": {"name": "LCG Baby", "uuid": "bc16f938-5b2f-5582-a270-37caa12b158d"},
    "sec_woman": {"name": "LCG Woman", "uuid": "84f00f39-a020-5976-b500-454df9e783d6"},
    "sec_progress": {"name": "LCG Labour Progress", "uuid": "18783ef2-0ab4-5244-acba-1359ec791451"},
    "sec_medication": {"name": "LCG Medication", "uuid": "2eadb660-57db-53bb-9fb5-7f4dfd8334ff"},
    "sec_sdm": {"name": "LCG Shared Decision-Making", "uuid": "3265ebae-6b51-53ea-a306-873ce176dd71"},
    # Header concepts
    "parity": {"name": "LCG Parity", "uuid": "9a810b24-cf07-55a9-975c-7ea97dd6d3f0"},
    "labour_onset": {"name": "LCG Labour onset", "uuid": "7c0930ec-40e2-55f1-bca0-be0c2a24e645"},
    "active_diagnosis": {"name": "LCG Active labour diagnosis", "uuid": "c1a8df19-99e2-5139-bf7e-87858282c336"},
    "ruptured_membranes": {"name": "LCG Ruptured membranes", "uuid": "ca5f501e-3628-5c68-993f-fc7e4d93912c"},
    "risk_factors": {"name": "LCG Risk factors", "uuid": "c0ce0e99-8593-525c-acf0-b01b7dc0dc21"},
    # Time / Stage
    "obs_time": {"name": "LCG Time of observation", "uuid": "c3f2ac07-1b30-5324-8c5a-54b40b8258c4"},
    "hours_active": {"name": "LCG Hours in active first stage", "uuid": "192e7dad-5b7b-5819-aec3-3227d15b606d"},
    "stage_of_labour": {"name": "LCG Stage of labour", "uuid": "1a74576f-c36f-53d1-8cc9-df4493065b1c"},
    # Supportive care
    "companion": {"name": "LCG Companion", "uuid": "f8431002-2562-59af-ba0e-62cd22d5bf8e"},
    "pain_relief": {"name": "LCG Pain relief", "uuid": "a653845c-1ef1-52a7-9c7d-7d0be7d4cd7e"},
    "oral_fluid": {"name": "LCG Oral fluid", "uuid": "5a7a7ce1-5242-5a73-98d3-5f06758f0083"},
    "posture": {"name": "LCG Posture", "uuid": "984d781b-2b5b-5516-bd17-2a14b3856eb9"},
    # Baby
    "fhr_baseline": {"name": "LCG FHR baseline", "uuid": "2f1ff2df-380d-5bdf-8175-d8690c05bf66"},
    "fhr_decel": {"name": "LCG FHR deceleration", "uuid": "1625c409-5c93-52e1-b686-27e9884ed133"},
    "amniotic_fluid": {"name": "LCG Amniotic fluid", "uuid": "949fd2d9-a188-5cf7-989b-4244d9572cc8"},
    "fetal_position": {"name": "LCG Fetal position", "uuid": "b57e9c19-d7e0-52dc-8ca9-b6f965975596"},
    "caput": {"name": "LCG Caput", "uuid": "68085322-e8b2-5eaa-8870-2a0f12905b49"},
    "moulding": {"name": "LCG Moulding", "uuid": "60224671-4fec-5c08-866a-235f2bb2f335"},
    # Woman
    "pulse": {"name": "LCG Pulse", "uuid": "7ffdf3bf-4676-52c6-8cd6-02ba5b741af1"},
    "systolic_bp": {"name": "LCG Systolic BP", "uuid": "c8c105b9-cdc9-5af8-8344-2b0829414b61"},
    "diastolic_bp": {"name": "LCG Diastolic BP", "uuid": "5f943b61-667a-5c8b-b175-a948738c0921"},
    "temperature": {"name": "LCG Temperature", "uuid": "4ac3993e-e9dc-5b95-9e41-a2e9a5231f9a"},
    "urine_protein": {"name": "LCG Urine protein", "uuid": "87c3a02e-8a3d-56c3-a61d-f2614fc03996"},
    "urine_acetone": {"name": "LCG Urine acetone", "uuid": "89abf10f-7ef9-5bbb-bd84-72d385c6c9a4"},
    # Labour progress
    "contractions_per_10": {"name": "LCG Contractions per 10 min", "uuid": "818734ca-00cd-5f1a-86b7-5ee594fc1774"},
    "contraction_duration": {"name": "LCG Duration of contractions", "uuid": "064da3ce-c4f2-58fd-afd6-44837bcce685"},
    "cervix": {"name": "LCG Cervix dilatation", "uuid": "ea92a64b-1161-5c4a-97a2-4b19b8febf32"},
    "descent": {"name": "LCG Descent of head", "uuid": "d1947d19-a29a-5105-8294-9860887d261e"},
    "pushing": {"name": "LCG Pushing began", "uuid": "af2fa7d9-4e32-5287-8fee-731f90ab2193"},
    # Medication
    "oxytocin_conc": {"name": "LCG Oxytocin concentration", "uuid": "c0342ca1-4da8-545b-9e63-0be1059c33bb"},
    "oxytocin_rate": {"name": "LCG Oxytocin rate", "uuid": "740e12c9-d958-500a-9e94-0439195a02d1"},
    "medicine": {"name": "LCG Medicine", "uuid": "9cc30ebb-c4ba-568e-a6b7-34b537b035ee"},
    "iv_fluids": {"name": "LCG IV fluids", "uuid": "9379de1c-0e84-584d-a868-27b9f8e4a8ed"},
    # Shared decision-making
    "assessment": {"name": "LCG Assessment", "uuid": "10f86cb2-59fb-5a14-9347-5aa7b6818c38"},
    "plan": {"name": "LCG Plan", "uuid": "790bc08f-0c5d-5fbb-b541-7fdf0965b19e"},
    "initials": {"name": "LCG Initials", "uuid": "ebc9b7c1-47b7-5676-8dc3-5232a8850b39"},
    # Coded answers
    "ans_yes": {"name": "LCG Yes", "uuid": "0f89179a-d3a2-54f4-99ed-27fe6cc5e6dc"},
    "ans_no": {"name": "LCG No", "uuid": "7e67c5ea-9231-523e-8233-e920da8e2942"},
    "ans_declined": {"name": "LCG Declined", "uuid": "21d4a937-5b5e-54d2-b9ac-1e57a6cd6cd8"},
    "ans_supine": {"name": "LCG Supine", "uuid": "fa4df411-421c-5f0f-9d8d-7eb254cd90eb"},
    "ans_mobile": {"name": "LCG Mobile", "uuid": "eda58c37-1215-58e4-9cd5-38c7bce8c56d"},
    "ans_decel_none": {"name": "LCG No deceleration", "uuid": "b725d4a9-6c9e-5395-aef8-4945653ebc0b"},
    "ans_decel_early": {"name": "LCG Early deceleration", "uuid": "43af1fcf-4308-5aa1-984b-cc45e347c192"},
    "ans_decel_late": {"name": "LCG Late deceleration", "uuid": "13682b34-ed2b-5699-87ff-2ba99b4f9187"},
    "ans_decel_variable": {"name": "LCG Variable deceleration", "uuid": "be2c7a30-f9e6-569d-8647-9ed757ceb03c"},
    "ans_af_intact": {"name": "LCG Membranes intact", "uuid": "df4dd616-3238-54a1-b146-41e3d4e1fcc0"},
    "ans_af_clear": {"name": "LCG Clear liquor", "uuid": "bbe3349d-21b3-563f-a74b-fa756255a726"},
    "ans_af_meconium": {"name": "LCG Meconium liquor", "uuid": "f921dd6a-3892-5ac3-9322-4bb2f44627e8"},
    "ans_af_blood": {"name": "LCG Blood-stained liquor", "uuid": "50060f50-94cb-5e0d-89c5-036269f7b405"},
    "ans_pos_anterior": {"name": "LCG Anterior", "uuid": "0e9c997d-2d1a-5559-a6b1-46906d2a26f7"},
    "ans_pos_posterior": {"name": "LCG Posterior", "uuid": "2d06d560-7dff-582d-a6ea-c2d8dd009e19"},
    "ans_pos_transverse": {"name": "LCG Transverse", "uuid": "6c6057cc-be68-577f-94ab-3e0a66d4320d"},
    "ans_grade_0": {"name": "LCG Grade 0", "uuid": "d1ccd070-8f8b-543b-a06c-66b7338a7ad4"},
    "ans_grade_1": {"name": "LCG Grade 1+", "uuid": "3580a5e7-2256-5db8-b9b1-08acf4f6e99d"},
    "ans_grade_2": {"name": "LCG Grade 2+", "uuid": "eec71bf3-25c2-5495-85f3-ed5169bc050a"},
    "ans_grade_3": {"name": "LCG Grade 3+", "uuid": "9f8e4122-ea25-5886-9ebe-a5767b3d8f7f"},
    "ans_negative": {"name": "LCG Negative", "uuid": "6f7ea274-6aff-5c68-853b-a784d10f7361"},
    "ans_stage_1": {"name": "LCG Active first stage", "uuid": "e307ca11-0406-59bd-a2f9-ed73b789817b"},
    "ans_stage_2": {"name": "LCG Second stage", "uuid": "07c0f7af-3cce-5e9a-95d8-aab73f1ae588"},
}


def _norm_key(text: Optional[str]) -> str:
    return " ".join(str(text or "").strip().split()).casefold()


def is_lcg_package(
    plan: Any = None,
    concept_names: Optional[Sequence[str]] = None,
) -> bool:
    """Return True if the imported tabular package contains the WHO Labour Care Guide (LCG) concepts."""
    names: List[str] = []
    if plan is not None and getattr(plan, "recs", None):
        for r in plan.recs:
            for cand in (getattr(r, "name", None), getattr(r, "final_name", None)):
                if cand:
                    names.append(str(cand))
    if concept_names:
        names.extend(str(n) for n in concept_names if n)
    normed = {_norm_key(n) for n in names}
    markers = {
        "lcg who labour care guide",
        "lcg who labor care guide",
        "who labour care guide",
        "who labor care guide",
        "labour care guide",
        "labor care guide",
        "lcg observation",
        "lcg fhr baseline",
        "lcg cervix dilatation",
        "lcg contractions per 10 min",
    }
    return len(normed & markers) >= 2


def resolve_lcg_concept_map(
    plan: Any = None,
    rename_map: Optional[Dict[str, str]] = None,
    live_uuid_map: Optional[Dict[str, Tuple[str, str]]] = None,
) -> Dict[str, Dict[str, str]]:
    """Build exact server-adapted `{key: {name, uuid}}` map for the WHO LCG HTML control & Forms 2.0 JSON."""
    by_orig_norm: Dict[str, Tuple[str, str]] = {}
    if plan is not None and getattr(plan, "recs", None):
        for r in plan.recs:
            canon = plan.canon(r) if hasattr(plan, "canon") else r
            final_name = getattr(canon, "final_name", None) or getattr(canon, "name", "")
            final_uuid = getattr(canon, "created_uuid", None) or getattr(canon, "final_uuid", "") or ""
            for nm in (getattr(r, "name", ""), final_name):
                if nm:
                    by_orig_norm[_norm_key(nm)] = (str(final_name), str(final_uuid))

    rm_norm = {_norm_key(k): v for k, v in (rename_map or {}).items()}
    live_norm = {_norm_key(k): v for k, v in (live_uuid_map or {}).items()}

    resolved: Dict[str, Dict[str, str]] = {}
    for key, default_meta in LCG_CONCEPT_DEFAULTS.items():
        orig_name = default_meta["name"]
        orig_uuid = default_meta["uuid"]
        nk = _norm_key(orig_name)
        if nk in by_orig_norm:
            fname, fuuid = by_orig_norm[nk]
            live_hit = live_norm.get(_norm_key(fname)) or live_norm.get(nk)
            eff_uuid = (live_hit[1] if live_hit and live_hit[1] else "") or fuuid or orig_uuid
            resolved[key] = {"name": fname or orig_name, "uuid": eff_uuid}
        elif nk in rm_norm:
            fname = rm_norm[nk]
            live_hit = live_norm.get(_norm_key(fname)) or live_norm.get(nk)
            eff_uuid = (live_hit[1] if live_hit and live_hit[1] else "") or orig_uuid
            resolved[key] = {"name": fname, "uuid": eff_uuid}
        elif nk in live_norm and live_norm[nk][1]:
            resolved[key] = {"name": live_norm[nk][0] or orig_name, "uuid": live_norm[nk][1]}
        else:
            resolved[key] = {"name": orig_name, "uuid": orig_uuid}
    return resolved


# ---------------------------------------------------------------------------
# 1. Interactive WHO Labour Care Guide HTML Template + AngularJS Directive
# ---------------------------------------------------------------------------
def build_lcg_custom_dashboard_section(
    concept_map: Dict[str, Dict[str, str]],
    title: str = "WHO Labour Care Guide",
    display_order: int = 3,
) -> Dict[str, Dict[str, Any]]:
    """Build the Bahmni `clinical/dashboard.json` `type: "custom"` section for the interactive WHO LCG grid."""
    return {
        "labourCareGuideInteractive": {
            "title": title,
            "type": "custom",
            "displayType": "Full-Page",
            "displayOrder": display_order,
            "config": {
                "title": title,
                "template": "<who-labour-care-guide patient='patient' config='config' visit-uuid='visitUuid'></who-labour-care-guide>",
                "conceptMap": copy.deepcopy(concept_map),
            },
        }
    }


def render_lcg_html_template() -> str:
    """Return the complete HTML + scoped CSS view for Bahmni `customDisplayControl/views/whoLabourCareGuide.html`."""
    return """<div class="imnid-lcg-root" ng-class="{'imnid-lcg-busy': lcg.loading || lcg.saving}">
  <style>
    .imnid-lcg-root {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
      color: #1e293b;
      background: #ffffff;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      padding: 12px 14px;
      font-size: 12px;
      line-height: 1.35;
    }
    .imnid-lcg-topbar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      border-bottom: 2px solid #0f766e;
      padding-bottom: 8px;
      margin-bottom: 10px;
    }
    .imnid-lcg-title {
      font-size: 16px;
      font-weight: 700;
      color: #0f4c5c;
      letter-spacing: 0.3px;
      margin: 0;
    }
    .imnid-lcg-subtitle {
      font-size: 11px;
      color: #475569;
      margin-top: 2px;
    }
    .imnid-lcg-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      align-items: center;
    }
    .imnid-lcg-btn {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 5px 11px;
      border-radius: 4px;
      border: 1px solid #cbd5e1;
      background: #f8fafc;
      color: #0f172a;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    .imnid-lcg-btn:hover { background: #e2e8f0; }
    .imnid-lcg-btn-primary {
      background: #0f766e;
      border-color: #0f766e;
      color: #ffffff;
    }
    .imnid-lcg-btn-primary:hover { background: #115e59; }
    .imnid-lcg-btn-danger {
      background: #fff1f2;
      border-color: #fda4af;
      color: #be123c;
    }
    .imnid-lcg-btn[disabled] { opacity: 0.55; cursor: not-allowed; }

    .imnid-lcg-banner {
      padding: 7px 10px;
      border-radius: 4px;
      margin-bottom: 8px;
      font-size: 12px;
      font-weight: 600;
    }
    .imnid-lcg-banner-ok { background: #ecfdf5; border: 1px solid #6ee7b7; color: #065f46; }
    .imnid-lcg-banner-err { background: #fef2f2; border: 1px solid #fca5a5; color: #991b1b; }
    .imnid-lcg-banner-alert { background: #fff1f2; border: 1px solid #f43f5e; color: #9f1239; }

    .imnid-lcg-header-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 6px 12px;
      padding: 8px 10px;
      background: #f8fafc;
      border: 1px solid #cbd5e1;
      border-radius: 4px;
      margin-bottom: 10px;
    }
    .imnid-lcg-hf-label {
      font-size: 10px;
      font-weight: 700;
      text-transform: uppercase;
      color: #475569;
    }
    .imnid-lcg-hf-val {
      font-size: 12px;
      font-weight: 600;
      color: #0f172a;
      margin-top: 1px;
    }

    .imnid-lcg-table-wrap {
      width: 100%;
      overflow-x: auto;
      border: 1px solid #64748b;
    }
    table.imnid-lcg-table {
      width: 100%;
      min-width: 860px;
      border-collapse: collapse;
      table-layout: fixed;
      background: #ffffff;
    }
    .imnid-lcg-root table.imnid-lcg-table th,
    .imnid-lcg-root table.imnid-lcg-table td {
      border: 1px solid #94a3b8 !important;
      padding: 3px 4px !important;
      text-align: center !important;
      vertical-align: middle !important;
      font-size: 11px !important;
      word-wrap: break-word;
    }
    .imnid-lcg-root table.imnid-lcg-table thead tr th {
      background: #f1f5f9 !important;
      color: #0f172a !important;
      font-weight: 700 !important;
    }
    .imnid-lcg-root table.imnid-lcg-table td.imnid-lcg-sec-col {
      width: 26px !important;
      background: #f1f5f9 !important;
      font-weight: 800 !important;
      font-size: 9px !important;
      color: #0f4c5c !important;
      writing-mode: vertical-rl;
      transform: rotate(180deg);
      letter-spacing: 0.5px;
      padding: 6px 2px !important;
      white-space: nowrap;
    }
    .imnid-lcg-root table.imnid-lcg-table th.imnid-lcg-param-col,
    .imnid-lcg-root table.imnid-lcg-table td.imnid-lcg-param-col {
      width: 134px;
      text-align: left !important;
      font-weight: 600 !important;
      background: #f8fafc !important;
      color: #0f172a !important;
      padding-left: 7px !important;
      word-break: normal !important;
      overflow-wrap: normal !important;
    }
    .imnid-lcg-root table.imnid-lcg-table th.imnid-lcg-alert-col,
    .imnid-lcg-root table.imnid-lcg-table td.imnid-lcg-alert-col {
      width: 72px;
      background: #fef2f2 !important;
      color: #991b1b !important;
      font-weight: 700 !important;
      font-size: 9.5px !important;
    }
    .imnid-lcg-root table.imnid-lcg-table th.imnid-lcg-hr-col,
    .imnid-lcg-root table.imnid-lcg-table td.imnid-lcg-hr-col {
      width: 42px;
      cursor: pointer;
    }
    .imnid-lcg-root table.imnid-lcg-table td.imnid-lcg-hr-col:hover,
    .imnid-lcg-root table.imnid-lcg-table th.imnid-lcg-hr-col:hover {
      background: #f0fdfa !important;
    }
    .imnid-lcg-root table.imnid-lcg-table thead tr th.imnid-lcg-stage-hdr-1 {
      background: #0f766e !important;
      color: #ffffff !important;
      font-weight: 700 !important;
      letter-spacing: 0.5px;
    }
    .imnid-lcg-root table.imnid-lcg-table thead tr th.imnid-lcg-stage-hdr-2 {
      background: #0369a1 !important;
      color: #ffffff !important;
      font-weight: 700 !important;
      letter-spacing: 0.5px;
    }
    .imnid-lcg-stage-sep {
      border-left: 3px solid #0f172a !important;
    }
    .imnid-lcg-cell-alert {
      background: #fee2e2 !important;
      color: #991b1b !important;
      font-weight: 800 !important;
    }
    .imnid-lcg-alert-circle {
      display: inline-block;
      min-width: 22px;
      padding: 1px 4px;
      border: 2px solid #dc2626;
      border-radius: 999px;
      background: #ffffff;
      color: #b91c1c;
      font-weight: 800;
    }
    .imnid-lcg-plot-x {
      display: inline-block;
      font-size: 14px;
      font-weight: 900;
      color: #0f4c5c;
    }
    .imnid-lcg-plot-o {
      display: inline-block;
      font-size: 14px;
      font-weight: 900;
      color: #0369a1;
    }
    .imnid-lcg-plot-p {
      display: inline-block;
      font-size: 13px;
      font-weight: 900;
      color: #7c3aed;
      margin-left: 2px;
    }
    .imnid-lcg-sec-divider td {
      border-top: 2px solid #334155 !important;
    }
    .imnid-lcg-subcell {
      font-size: 10px;
      text-align: left !important;
      vertical-align: top !important;
      min-height: 28px;
    }
    .imnid-lcg-legend {
      margin-top: 8px;
      font-size: 10.5px;
      color: #475569;
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 4px;
      padding: 6px 8px;
    }

    /* Inline Modal / Drawer for Entry & Header Editing */
    .imnid-lcg-modal-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.55);
      z-index: 9999;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 16px;
    }
    .imnid-lcg-modal {
      background: #ffffff;
      border-radius: 8px;
      box-shadow: 0 20px 50px rgba(0, 0, 0, 0.28);
      width: 100%;
      max-width: 920px;
      max-height: 90vh;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .imnid-lcg-root .imnid-lcg-modal-hdr {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 10px 16px;
      background: #0f766e;
      color: #ffffff;
    }
    .imnid-lcg-root .imnid-lcg-modal-hdr h4 { margin: 0; font-size: 14px; font-weight: 700; color: #ffffff !important; }
    .imnid-lcg-modal-body {
      padding: 14px 16px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .imnid-lcg-modal-ftr {
      display: flex;
      justify-content: flex-end;
      gap: 8px;
      padding: 10px 16px;
      border-top: 1px solid #e2e8f0;
      background: #f8fafc;
    }
    .imnid-lcg-fsec {
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      padding: 8px 10px;
      background: #ffffff;
    }
    .imnid-lcg-fsec-title {
      font-size: 11px;
      font-weight: 800;
      text-transform: uppercase;
      color: #0f766e;
      margin-bottom: 8px;
      border-bottom: 1px solid #e2e8f0;
      padding-bottom: 4px;
    }
    .imnid-lcg-fgrid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 8px 10px;
    }
    .imnid-lcg-field label {
      display: block;
      font-size: 11px;
      font-weight: 600;
      color: #334155;
      margin-bottom: 3px;
    }
    .imnid-lcg-field input,
    .imnid-lcg-field select,
    .imnid-lcg-field textarea {
      width: 100%;
      box-sizing: border-box;
      padding: 5px 7px;
      border: 1px solid #94a3b8;
      border-radius: 4px;
      font-size: 12px;
      background: #ffffff;
      color: #0f172a;
    }
    .imnid-lcg-field-alert input,
    .imnid-lcg-field-alert select {
      border-color: #dc2626;
      background: #fef2f2;
    }
    .imnid-lcg-alert-hint {
      font-size: 10px;
      color: #dc2626;
      font-weight: 700;
      margin-top: 2px;
    }
    @media print {
      .imnid-lcg-actions,
      .imnid-lcg-modal-backdrop,
      .imnid-lcg-no-print { display: none !important; }
      .imnid-lcg-root { border: none; padding: 0; }
      table.imnid-lcg-table { min-width: 0; font-size: 9px; }
    }
  </style>

  <!-- Top Bar -->
  <div class="imnid-lcg-topbar">
    <div>
      <h3 class="imnid-lcg-title">WHO LABOUR CARE GUIDE (LCG)</h3>
      <div class="imnid-lcg-subtitle">
        <span ng-if="lcg.isEmbedded" style="display:inline-block;padding:1px 6px;border-radius:999px;background:#ccfbf1;color:#0f766e;font-weight:700;margin-right:4px;">Live in Form</span>
        Interactive Partograph Grid &bull; {{lcg.entries.length}} observation(s) recorded
        <span ng-if="lcg.alertSummary.length > 0" style="color:#dc2626;font-weight:700;">
          &bull; {{lcg.alertSummary.length}} ACTIVE WHO ALERT(S)
        </span>
      </div>
    </div>
    <div class="imnid-lcg-actions">
      <button type="button" class="imnid-lcg-btn imnid-lcg-btn-primary" ng-if="lcg.isEmbedded" ng-click="lcg.triggerAddSection()">
        + Add Hour
      </button>
      <button type="button" class="imnid-lcg-btn imnid-lcg-btn-primary" ng-if="!lcg.isEmbedded" ng-click="lcg.openEntryModal(null)" ng-disabled="lcg.loading || lcg.saving">
        + Add Hourly Entry
      </button>
      <button type="button" class="imnid-lcg-btn" ng-if="!lcg.isEmbedded" ng-click="lcg.openHeaderModal()" ng-disabled="lcg.loading || lcg.saving">
        Edit Section 1 Header
      </button>
      <button type="button" class="imnid-lcg-btn" ng-if="!lcg.isEmbedded" ng-click="lcg.reload()" ng-disabled="lcg.loading">
        Refresh
      </button>
      <button type="button" class="imnid-lcg-btn" ng-click="lcg.printChart()">
        Print LCG
      </button>
      <button type="button" class="imnid-lcg-btn" ng-if="lcg.isEmbedded" ng-click="lcg.collapsed = !lcg.collapsed">
        {{lcg.collapsed ? 'Show Table' : 'Hide Table'}}
      </button>
    </div>
  </div>

  <!-- Status / Alert Banners -->
  <div class="imnid-lcg-banner imnid-lcg-banner-ok" ng-if="lcg.statusMessage">{{lcg.statusMessage}}</div>
  <div class="imnid-lcg-banner imnid-lcg-banner-err" ng-if="lcg.errorMessage">{{lcg.errorMessage}}</div>
  <div class="imnid-lcg-banner imnid-lcg-banner-alert" ng-if="lcg.alertSummary.length > 0">
    WHO ALERT TRIGGERED: {{lcg.alertSummary.join(' | ')}} &mdash; Circle observation, alert senior midwife/doctor, document Assessment &amp; Plan.
  </div>

  <div ng-show="!lcg.collapsed">
  <!-- Section 1: Identifying Information & Labour Characteristics -->
  <div class="imnid-lcg-header-grid">
    <div>
      <div class="imnid-lcg-hf-label">Patient Name</div>
      <div class="imnid-lcg-hf-val">{{lcg.patientName || '-'}}</div>
    </div>
    <div>
      <div class="imnid-lcg-hf-label">Parity</div>
      <div class="imnid-lcg-hf-val">{{lcg.header.parity !== '' && lcg.header.parity !== null && lcg.header.parity !== undefined ? lcg.header.parity : '-'}}</div>
    </div>
    <div>
      <div class="imnid-lcg-hf-label">Labour Onset</div>
      <div class="imnid-lcg-hf-val">{{lcg.formatDateTime(lcg.header.labour_onset) || '-'}}</div>
    </div>
    <div>
      <div class="imnid-lcg-hf-label">Active Labour Diagnosis</div>
      <div class="imnid-lcg-hf-val">{{lcg.formatDateTime(lcg.header.active_diagnosis) || '-'}}</div>
    </div>
    <div>
      <div class="imnid-lcg-hf-label">Ruptured Membranes</div>
      <div class="imnid-lcg-hf-val">{{lcg.formatDateTime(lcg.header.ruptured_membranes) || '-'}}</div>
    </div>
    <div>
      <div class="imnid-lcg-hf-label">Risk Factors</div>
      <div class="imnid-lcg-hf-val">{{lcg.header.risk_factors || 'None recorded'}}</div>
    </div>
  </div>

  <!-- Main WHO LCG Grid -->
  <div class="imnid-lcg-table-wrap">
    <table class="imnid-lcg-table">
      <colgroup>
        <col style="width:26px;" />
        <col style="width:134px;" />
        <col style="width:72px;" />
        <col ng-repeat="slot in lcg.allSlots track by slot.uid" style="width:42px;" />
      </colgroup>
      <thead>
        <tr>
          <th colspan="2" class="imnid-lcg-param-col">Time</th>
          <th class="imnid-lcg-alert-col">HH:MM</th>
          <th ng-repeat="slot in lcg.stage1Slots track by slot.slotIndex"
              class="imnid-lcg-hr-col"
              title="{{slot.entry ? 'Click to edit Hr ' + slot.hour : 'Click to record Hr ' + slot.hour}}"
              ng-click="lcg.handleSlotClick(slot)">
            {{slot.entry ? lcg.formatTimeOnly(slot.entry.obs_time) : ':'}}
          </th>
          <th ng-repeat="slot in lcg.stage2Slots track by slot.slotIndex"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': $first}"
              title="{{slot.entry ? 'Click to edit 2nd Stage Hr ' + slot.hour : 'Click to record 2nd Stage Hr ' + slot.hour}}"
              ng-click="lcg.handleSlotClick(slot)">
            {{slot.entry ? lcg.formatTimeOnly(slot.entry.obs_time) : ':'}}
          </th>
        </tr>
        <tr>
          <th colspan="2" class="imnid-lcg-param-col">Hours</th>
          <th class="imnid-lcg-alert-col">Hr</th>
          <th ng-repeat="slot in lcg.stage1Slots track by slot.slotIndex"
              class="imnid-lcg-hr-col"
              ng-click="lcg.handleSlotClick(slot)">
            {{slot.hour}}
          </th>
          <th ng-repeat="slot in lcg.stage2Slots track by slot.slotIndex"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': $first}"
              ng-click="lcg.handleSlotClick(slot)">
            {{slot.hour}}
          </th>
        </tr>
        <tr>
          <th colspan="2" class="imnid-lcg-param-col">Parameter</th>
          <th class="imnid-lcg-alert-col">ALERT</th>
          <th colspan="12" class="imnid-lcg-stage-hdr-1">ACTIVE FIRST STAGE</th>
          <th colspan="3" class="imnid-lcg-stage-hdr-2 imnid-lcg-stage-sep">SECOND STAGE</th>
        </tr>
      </thead>
      <tbody>
        <!-- SECTION 2: SUPPORTIVE CARE -->
        <tr ng-repeat="row in lcg.supportiveRows track by row.key" ng-class="{'imnid-lcg-sec-divider': $first}">
          <td ng-if="$first" rowspan="{{lcg.supportiveRows.length}}" class="imnid-lcg-sec-col">SUPPORTIVE CARE</td>
          <td class="imnid-lcg-param-col">{{row.label}}</td>
          <td class="imnid-lcg-alert-col">{{row.alertLabel}}</td>
          <td ng-repeat="slot in lcg.allSlots track by slot.uid"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': slot.isStage2Start, 'imnid-lcg-cell-alert': slot.entry && slot.entry.alerts[row.key]}"
              title="{{slot.entry && slot.entry.alerts[row.key] ? slot.entry.alerts[row.key] : ''}}"
              ng-click="lcg.handleSlotClick(slot)">
            <span ng-if="slot.entry && slot.entry.display[row.key]"
                  ng-class="{'imnid-lcg-alert-circle': slot.entry.alerts[row.key]}">
              {{slot.entry.display[row.key]}}
            </span>
          </td>
        </tr>

        <!-- SECTION 3: BABY -->
        <tr ng-repeat="row in lcg.babyRows track by row.key" ng-class="{'imnid-lcg-sec-divider': $first}">
          <td ng-if="$first" rowspan="{{lcg.babyRows.length}}" class="imnid-lcg-sec-col">BABY</td>
          <td class="imnid-lcg-param-col">{{row.label}}</td>
          <td class="imnid-lcg-alert-col">{{row.alertLabel}}</td>
          <td ng-repeat="slot in lcg.allSlots track by slot.uid"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': slot.isStage2Start, 'imnid-lcg-cell-alert': slot.entry && slot.entry.alerts[row.key]}"
              title="{{slot.entry && slot.entry.alerts[row.key] ? slot.entry.alerts[row.key] : ''}}"
              ng-click="lcg.handleSlotClick(slot)">
            <span ng-if="slot.entry && slot.entry.display[row.key]"
                  ng-class="{'imnid-lcg-alert-circle': slot.entry.alerts[row.key]}">
              {{slot.entry.display[row.key]}}
            </span>
          </td>
        </tr>

        <!-- SECTION 4: WOMAN -->
        <tr ng-repeat="row in lcg.womanRows track by row.key" ng-class="{'imnid-lcg-sec-divider': $first}">
          <td ng-if="$first" rowspan="{{lcg.womanRows.length}}" class="imnid-lcg-sec-col">WOMAN</td>
          <td class="imnid-lcg-param-col">{{row.label}}</td>
          <td class="imnid-lcg-alert-col">{{row.alertLabel}}</td>
          <td ng-repeat="slot in lcg.allSlots track by slot.uid"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': slot.isStage2Start, 'imnid-lcg-cell-alert': slot.entry && slot.entry.alerts[row.key]}"
              title="{{slot.entry && slot.entry.alerts[row.key] ? slot.entry.alerts[row.key] : ''}}"
              ng-click="lcg.handleSlotClick(slot)">
            <span ng-if="slot.entry && slot.entry.display[row.key]"
                  ng-class="{'imnid-lcg-alert-circle': slot.entry.alerts[row.key]}">
              {{slot.entry.display[row.key]}}
            </span>
          </td>
        </tr>

        <!-- SECTION 5: LABOUR PROGRESS (Contractions + Cervix [Plot X] + Descent [Plot O]) -->
        <tr ng-repeat="row in lcg.contractionRows track by row.key" ng-class="{'imnid-lcg-sec-divider': $first}">
          <td ng-if="$first" rowspan="14" class="imnid-lcg-sec-col">LABOUR PROGRESS</td>
          <td class="imnid-lcg-param-col">{{row.label}}</td>
          <td class="imnid-lcg-alert-col">{{row.alertLabel}}</td>
          <td ng-repeat="slot in lcg.allSlots track by slot.uid"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': slot.isStage2Start, 'imnid-lcg-cell-alert': slot.entry && slot.entry.alerts[row.key]}"
              title="{{slot.entry && slot.entry.alerts[row.key] ? slot.entry.alerts[row.key] : ''}}"
              ng-click="lcg.handleSlotClick(slot)">
            <span ng-if="slot.entry && slot.entry.display[row.key]"
                  ng-class="{'imnid-lcg-alert-circle': slot.entry.alerts[row.key]}">
              {{slot.entry.display[row.key]}}
            </span>
          </td>
        </tr>

        <!-- Cervix [Plot X]: 10 down to 5 cm -->
        <tr ng-repeat="cm in lcg.cervixScale track by cm.val">
          <td class="imnid-lcg-param-col">
            <span ng-if="$first"><strong>Cervix [Plot X]</strong> &mdash; </span>{{cm.val}} cm
          </td>
          <td class="imnid-lcg-alert-col">{{cm.alertLabel}}</td>
          <td ng-repeat="slot in lcg.allSlots track by slot.uid"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': slot.isStage2Start, 'imnid-lcg-cell-alert': slot.entry && lcg.matchesCervixRow(slot.entry, cm.val) && slot.entry.alerts.cervix}"
              title="{{slot.entry && lcg.matchesCervixRow(slot.entry, cm.val) && slot.entry.alerts.cervix ? slot.entry.alerts.cervix : ''}}"
              ng-click="lcg.handleSlotClick(slot)">
            <span ng-if="slot.entry && lcg.matchesCervixRow(slot.entry, cm.val)"
                  ng-class="{'imnid-lcg-alert-circle': slot.entry.alerts.cervix, 'imnid-lcg-plot-x': !slot.entry.alerts.cervix}">
              X
            </span>
            <span ng-if="slot.entry && cm.val === 10 && slot.entry.pushingYes" class="imnid-lcg-plot-p" title="Pushing began">P</span>
          </td>
        </tr>

        <!-- Descent [Plot O]: 5 down to 0 fifths -->
        <tr ng-repeat="d in lcg.descentScale track by d">
          <td class="imnid-lcg-param-col">
            <span ng-if="$first"><strong>Descent [Plot O]</strong> &mdash; </span>{{d}}/5
          </td>
          <td class="imnid-lcg-alert-col" style="background:#f8fafc;color:#64748b;">&mdash;</td>
          <td ng-repeat="slot in lcg.allSlots track by slot.uid"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': slot.isStage2Start}"
              ng-click="lcg.handleSlotClick(slot)">
            <span ng-if="slot.entry && lcg.matchesDescentRow(slot.entry, d)" class="imnid-lcg-plot-o">O</span>
          </td>
        </tr>

        <!-- SECTION 6: MEDICATION -->
        <tr ng-repeat="row in lcg.medicationRows track by row.key" ng-class="{'imnid-lcg-sec-divider': $first}">
          <td ng-if="$first" rowspan="{{lcg.medicationRows.length}}" class="imnid-lcg-sec-col">MEDICATION</td>
          <td class="imnid-lcg-param-col">{{row.label}}</td>
          <td class="imnid-lcg-alert-col" style="background:#f8fafc;color:#64748b;">&mdash;</td>
          <td ng-repeat="slot in lcg.allSlots track by slot.uid"
              class="imnid-lcg-hr-col"
              ng-class="{'imnid-lcg-stage-sep': slot.isStage2Start}"
              ng-click="lcg.handleSlotClick(slot)">
            {{slot.entry ? slot.entry.display[row.key] : ''}}
          </td>
        </tr>

        <!-- SECTION 7: SHARED DECISION-MAKING -->
        <tr ng-repeat="row in lcg.sdmRows track by row.key" ng-class="{'imnid-lcg-sec-divider': $first}">
          <td ng-if="$first" rowspan="{{lcg.sdmRows.length}}" class="imnid-lcg-sec-col">SHARED DECISION</td>
          <td class="imnid-lcg-param-col">{{row.label}}</td>
          <td class="imnid-lcg-alert-col" style="background:#f8fafc;color:#64748b;">&mdash;</td>
          <td ng-repeat="slot in lcg.allSlots track by slot.uid"
              class="imnid-lcg-hr-col imnid-lcg-subcell"
              ng-class="{'imnid-lcg-stage-sep': slot.isStage2Start}"
              ng-click="lcg.handleSlotClick(slot)">
            {{slot.entry ? slot.entry.display[row.key] : ''}}
          </td>
        </tr>
      </tbody>
    </table>
  </div>

  <div class="imnid-lcg-legend">
    <span ng-if="lcg.isEmbedded">
      <strong>LIVE MODE:</strong> Values entered in the form fields below update this WHO Labour Care Guide table immediately. Click <em>+ Add Hour</em> (or <em>+ Add Section</em>) for the next hour, then click <strong>Save</strong> at the top right. Any WHO <strong>ALERT</strong> value is automatically circled in red.
    </span>
    <span ng-if="!lcg.isEmbedded">
      <strong>INSTRUCTIONS:</strong> Click any hour column (or <em>+ Add Hourly Entry</em>) to record or edit observations. Any observation meeting WHO <strong>ALERT</strong> criteria is automatically circled in red.
    </span>
    <br/>
    <strong>Abbreviations:</strong> Y = Yes, N = No, D = Declined, SP = Supine, MO = Mobile, N/E/L/V = None/Early/Late/Variable decel, I/C/M/B = Intact/Clear/Meconium/Blood, A/P/T = Anterior/Posterior/Transverse, P+/A+ = Urine Protein/Acetone, X = Cervix, O = Descent, P = Pushing began.
  </div>
  </div>

  <!-- Hourly Observation Entry / Edit Modal -->
  <div class="imnid-lcg-modal-backdrop" ng-if="lcg.showEntryModal">
    <div class="imnid-lcg-modal">
      <div class="imnid-lcg-modal-hdr">
        <h4>{{lcg.draft.editingObsUuid ? 'Edit Hourly LCG Observation' : 'Record Hourly LCG Observation'}}</h4>
        <button type="button" class="imnid-lcg-btn" ng-click="lcg.closeModals()">Close</button>
      </div>
      <div class="imnid-lcg-modal-body">
        <!-- Time & Stage -->
        <div class="imnid-lcg-fsec">
          <div class="imnid-lcg-fsec-title">Observation Time &amp; Stage</div>
          <div class="imnid-lcg-fgrid">
            <div class="imnid-lcg-field">
              <label>Time of Observation *</label>
              <input type="datetime-local" ng-model="lcg.draft.obs_time_input" required />
            </div>
            <div class="imnid-lcg-field">
              <label>Stage of Labour</label>
              <select ng-model="lcg.draft.stage_of_labour">
                <option value="ans_stage_1">Active first stage</option>
                <option value="ans_stage_2">Second stage</option>
              </select>
            </div>
            <div class="imnid-lcg-field">
              <label>Hours in Active Stage</label>
              <input type="number" step="0.5" min="0" max="24" ng-model="lcg.draft.hours_active" placeholder="e.g. 1" />
            </div>
          </div>
        </div>

        <!-- Supportive Care -->
        <div class="imnid-lcg-fsec">
          <div class="imnid-lcg-fsec-title">Supportive Care</div>
          <div class="imnid-lcg-fgrid">
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.companion === 'ans_no'}">
              <label>Companion (Alert: N)</label>
              <select ng-model="lcg.draft.companion">
                <option value="">--</option>
                <option value="ans_yes">Yes (Y)</option>
                <option value="ans_no">No (N)</option>
                <option value="ans_declined">Declined (D)</option>
              </select>
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.pain_relief === 'ans_no'}">
              <label>Pain Relief (Alert: N)</label>
              <select ng-model="lcg.draft.pain_relief">
                <option value="">--</option>
                <option value="ans_yes">Yes (Y)</option>
                <option value="ans_no">No (N)</option>
                <option value="ans_declined">Declined (D)</option>
              </select>
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.oral_fluid === 'ans_no'}">
              <label>Oral Fluid (Alert: N)</label>
              <select ng-model="lcg.draft.oral_fluid">
                <option value="">--</option>
                <option value="ans_yes">Yes (Y)</option>
                <option value="ans_no">No (N)</option>
                <option value="ans_declined">Declined (D)</option>
              </select>
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.posture === 'ans_supine'}">
              <label>Posture (Alert: SP)</label>
              <select ng-model="lcg.draft.posture">
                <option value="">--</option>
                <option value="ans_mobile">Mobile (MO)</option>
                <option value="ans_supine">Supine (SP)</option>
              </select>
            </div>
          </div>
        </div>

        <!-- Baby -->
        <div class="imnid-lcg-fsec">
          <div class="imnid-lcg-fsec-title">Baby</div>
          <div class="imnid-lcg-fgrid">
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.isNumericAlert('fhr_baseline', lcg.draft.fhr_baseline)}">
              <label>Baseline FHR (bpm) * (&lt;110, &ge;160)</label>
              <input type="number" min="40" max="240" ng-model="lcg.draft.fhr_baseline" placeholder="110-159" />
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.fhr_decel === 'ans_decel_late'}">
              <label>FHR Deceleration (Alert: L)</label>
              <select ng-model="lcg.draft.fhr_decel">
                <option value="">--</option>
                <option value="ans_decel_none">None (N)</option>
                <option value="ans_decel_early">Early (E)</option>
                <option value="ans_decel_late">Late (L)</option>
                <option value="ans_decel_variable">Variable (V)</option>
              </select>
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.amniotic_fluid === 'ans_af_meconium' || lcg.draft.amniotic_fluid === 'ans_af_blood'}">
              <label>Amniotic Fluid (Alert: M, B)</label>
              <select ng-model="lcg.draft.amniotic_fluid">
                <option value="">--</option>
                <option value="ans_af_intact">Intact (I)</option>
                <option value="ans_af_clear">Clear (C)</option>
                <option value="ans_af_meconium">Meconium (M)</option>
                <option value="ans_af_blood">Blood-stained (B)</option>
              </select>
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.fetal_position === 'ans_pos_posterior' || lcg.draft.fetal_position === 'ans_pos_transverse'}">
              <label>Fetal Position (Alert: P, T)</label>
              <select ng-model="lcg.draft.fetal_position">
                <option value="">--</option>
                <option value="ans_pos_anterior">Anterior (A)</option>
                <option value="ans_pos_posterior">Posterior (P)</option>
                <option value="ans_pos_transverse">Transverse (T)</option>
              </select>
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.caput === 'ans_grade_3'}">
              <label>Caput (Alert: +++)</label>
              <select ng-model="lcg.draft.caput">
                <option value="">--</option>
                <option value="ans_grade_0">0</option>
                <option value="ans_grade_1">+</option>
                <option value="ans_grade_2">++</option>
                <option value="ans_grade_3">+++</option>
              </select>
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.moulding === 'ans_grade_3'}">
              <label>Moulding (Alert: +++)</label>
              <select ng-model="lcg.draft.moulding">
                <option value="">--</option>
                <option value="ans_grade_0">0</option>
                <option value="ans_grade_1">+</option>
                <option value="ans_grade_2">++</option>
                <option value="ans_grade_3">+++</option>
              </select>
            </div>
          </div>
        </div>

        <!-- Woman -->
        <div class="imnid-lcg-fsec">
          <div class="imnid-lcg-fsec-title">Woman</div>
          <div class="imnid-lcg-fgrid">
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.isNumericAlert('pulse', lcg.draft.pulse)}">
              <label>Pulse (bpm) * (&lt;60, &ge;120)</label>
              <input type="number" min="30" max="220" ng-model="lcg.draft.pulse" placeholder="60-119" />
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.isNumericAlert('systolic_bp', lcg.draft.systolic_bp)}">
              <label>Systolic BP (mmHg) * (&lt;80, &ge;140)</label>
              <input type="number" min="40" max="260" ng-model="lcg.draft.systolic_bp" placeholder="80-139" />
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.isNumericAlert('diastolic_bp', lcg.draft.diastolic_bp)}">
              <label>Diastolic BP (mmHg) * (&ge;90)</label>
              <input type="number" min="20" max="180" ng-model="lcg.draft.diastolic_bp" placeholder="&lt;90" />
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.isNumericAlert('temperature', lcg.draft.temperature)}">
              <label>Temperature (&deg;C) (&lt;35.0, &ge;37.5)</label>
              <input type="number" step="0.1" min="32" max="43" ng-model="lcg.draft.temperature" placeholder="36.5" />
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.urine_protein === 'ans_grade_2' || lcg.draft.urine_protein === 'ans_grade_3'}">
              <label>Urine Protein (Alert: P++)</label>
              <select ng-model="lcg.draft.urine_protein">
                <option value="">--</option>
                <option value="ans_negative">Negative</option>
                <option value="ans_grade_1">+</option>
                <option value="ans_grade_2">++</option>
                <option value="ans_grade_3">+++</option>
              </select>
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.draft.urine_acetone === 'ans_grade_2' || lcg.draft.urine_acetone === 'ans_grade_3'}">
              <label>Urine Acetone (Alert: A++)</label>
              <select ng-model="lcg.draft.urine_acetone">
                <option value="">--</option>
                <option value="ans_negative">Negative</option>
                <option value="ans_grade_1">+</option>
                <option value="ans_grade_2">++</option>
                <option value="ans_grade_3">+++</option>
              </select>
            </div>
          </div>
        </div>

        <!-- Labour Progress -->
        <div class="imnid-lcg-fsec">
          <div class="imnid-lcg-fsec-title">Labour Progress</div>
          <div class="imnid-lcg-fgrid">
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.isNumericAlert('contractions_per_10', lcg.draft.contractions_per_10)}">
              <label>Contractions / 10 min (&le;2, &gt;5)</label>
              <input type="number" min="0" max="10" ng-model="lcg.draft.contractions_per_10" placeholder="3-5" />
            </div>
            <div class="imnid-lcg-field" ng-class="{'imnid-lcg-field-alert': lcg.isNumericAlert('contraction_duration', lcg.draft.contraction_duration)}">
              <label>Duration (sec) (&lt;20, &gt;60)</label>
              <input type="number" min="0" max="180" ng-model="lcg.draft.contraction_duration" placeholder="20-60" />
            </div>
            <div class="imnid-lcg-field">
              <label>Cervix Dilatation (cm, 0-10) *</label>
              <input type="number" min="0" max="10" step="1" ng-model="lcg.draft.cervix" placeholder="5-10" />
            </div>
            <div class="imnid-lcg-field">
              <label>Descent of Head (fifths, 0-5)</label>
              <input type="number" min="0" max="5" step="1" ng-model="lcg.draft.descent" placeholder="0-5" />
            </div>
            <div class="imnid-lcg-field">
              <label>Pushing Began (2nd Stage)</label>
              <select ng-model="lcg.draft.pushing">
                <option value="">--</option>
                <option value="ans_yes">Yes (P)</option>
                <option value="ans_no">No</option>
              </select>
            </div>
          </div>
        </div>

        <!-- Medication & Shared Decision-Making -->
        <div class="imnid-lcg-fsec">
          <div class="imnid-lcg-fsec-title">Medication &amp; Shared Decision-Making</div>
          <div class="imnid-lcg-fgrid">
            <div class="imnid-lcg-field">
              <label>Oxytocin (U/L)</label>
              <input type="number" step="0.5" min="0" ng-model="lcg.draft.oxytocin_conc" />
            </div>
            <div class="imnid-lcg-field">
              <label>Oxytocin Rate (drops/min)</label>
              <input type="number" step="1" min="0" ng-model="lcg.draft.oxytocin_rate" />
            </div>
            <div class="imnid-lcg-field">
              <label>Medicine</label>
              <input type="text" ng-model="lcg.draft.medicine" />
            </div>
            <div class="imnid-lcg-field">
              <label>IV Fluids</label>
              <input type="text" ng-model="lcg.draft.iv_fluids" />
            </div>
            <div class="imnid-lcg-field">
              <label>Assessment</label>
              <input type="text" ng-model="lcg.draft.assessment" />
            </div>
            <div class="imnid-lcg-field">
              <label>Plan</label>
              <input type="text" ng-model="lcg.draft.plan" />
            </div>
            <div class="imnid-lcg-field">
              <label>Initials</label>
              <input type="text" ng-model="lcg.draft.initials" placeholder="e.g. K.B." />
            </div>
          </div>
        </div>
      </div>
      <div class="imnid-lcg-modal-ftr">
        <button type="button" class="imnid-lcg-btn imnid-lcg-btn-danger" ng-if="lcg.draft.editingObsUuid" ng-click="lcg.deleteEntry(lcg.draft.editingObsUuid)" ng-disabled="lcg.saving">
          Void Entry
        </button>
        <button type="button" class="imnid-lcg-btn" ng-click="lcg.closeModals()" ng-disabled="lcg.saving">Cancel</button>
        <button type="button" class="imnid-lcg-btn imnid-lcg-btn-primary" ng-click="lcg.saveEntry()" ng-disabled="lcg.saving">
          {{lcg.saving ? 'Saving...' : 'Save Observation'}}
        </button>
      </div>
    </div>
  </div>

  <!-- Section 1 Header Modal -->
  <div class="imnid-lcg-modal-backdrop" ng-if="lcg.showHeaderModal">
    <div class="imnid-lcg-modal" style="max-width:640px;">
      <div class="imnid-lcg-modal-hdr">
        <h4>Section 1: Identifying Information &amp; Labour Characteristics</h4>
        <button type="button" class="imnid-lcg-btn" ng-click="lcg.closeModals()">Close</button>
      </div>
      <div class="imnid-lcg-modal-body">
        <div class="imnid-lcg-fgrid">
          <div class="imnid-lcg-field">
            <label>Parity</label>
            <input type="number" min="0" max="20" ng-model="lcg.headerDraft.parity" />
          </div>
          <div class="imnid-lcg-field">
            <label>Labour Onset</label>
            <input type="datetime-local" ng-model="lcg.headerDraft.labour_onset_input" />
          </div>
          <div class="imnid-lcg-field">
            <label>Active Labour Diagnosis</label>
            <input type="datetime-local" ng-model="lcg.headerDraft.active_diagnosis_input" />
          </div>
          <div class="imnid-lcg-field">
            <label>Ruptured Membranes</label>
            <input type="datetime-local" ng-model="lcg.headerDraft.ruptured_membranes_input" />
          </div>
          <div class="imnid-lcg-field" style="grid-column:1 / -1;">
            <label>Risk Factors</label>
            <input type="text" ng-model="lcg.headerDraft.risk_factors" placeholder="e.g. Previous CS, Pre-eclampsia, None" />
          </div>
        </div>
      </div>
      <div class="imnid-lcg-modal-ftr">
        <button type="button" class="imnid-lcg-btn" ng-click="lcg.closeModals()" ng-disabled="lcg.saving">Cancel</button>
        <button type="button" class="imnid-lcg-btn imnid-lcg-btn-primary" ng-click="lcg.saveHeader()" ng-disabled="lcg.saving">
          {{lcg.saving ? 'Saving...' : 'Save Header'}}
        </button>
      </div>
    </div>
  </div>
</div>
"""


def render_lcg_custom_control_block(
    concept_map: Dict[str, Dict[str, str]],
    template_version: Optional[str] = None,
) -> str:
    """Return the self-contained, marker-wrapped AngularJS directive JS block for `customControl.js`."""
    from backend.modules.concepts.bahmni_tabular_builder import (
        NATIVE_TABULAR_OBS_CSS,
        render_obs_inline_runtime_js,
    )

    ver = template_version or datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    cmap_json = json.dumps(concept_map, indent=2, ensure_ascii=False)
    tpl_json = json.dumps(render_lcg_html_template(), ensure_ascii=False)
    obs_css_json = json.dumps(NATIVE_TABULAR_OBS_CSS, ensure_ascii=False)
    inline_runtime_js = render_obs_inline_runtime_js()
    return f"""{LCG_CONTROL_START_MARKER}
;(function () {{
    'use strict';

    var IMNID_LCG_CONCEPTS = {cmap_json};
    var IMNID_LCG_TEMPLATE_URL = '/bahmni_config/openmrs/apps/customDisplayControl/views/whoLabourCareGuide.html?v={ver}';
    var IMNID_LCG_TEMPLATE_HTML = {tpl_json};
    var IMNID_LCG_OBS_TABLE_CSS = {obs_css_json};

    // Inject crisp horizontal-scroll styling once for Bahmni native Observations isTabular tables
    if (typeof document !== 'undefined' && document.head) {{
        var existingSt = document.getElementById('imnid-tabular-obs-css');
        if (existingSt) {{
            existingSt.textContent = IMNID_LCG_OBS_TABLE_CSS;
        }} else {{
            var stEl = document.createElement('style');
            stEl.id = 'imnid-tabular-obs-css';
            stEl.type = 'text/css';
            stEl.appendChild(document.createTextNode(IMNID_LCG_OBS_TABLE_CSS));
            document.head.appendChild(stEl);
        }}
    }}

    {inline_runtime_js}

    var SHORT_CODES = {{
        ans_yes: 'Y',
        ans_no: 'N',
        ans_declined: 'D',
        ans_supine: 'SP',
        ans_mobile: 'MO',
        ans_decel_none: 'N',
        ans_decel_early: 'E',
        ans_decel_late: 'L',
        ans_decel_variable: 'V',
        ans_af_intact: 'I',
        ans_af_clear: 'C',
        ans_af_meconium: 'M',
        ans_af_blood: 'B',
        ans_pos_anterior: 'A',
        ans_pos_posterior: 'P',
        ans_pos_transverse: 'T',
        ans_grade_0: '0',
        ans_grade_1: '+',
        ans_grade_2: '++',
        ans_grade_3: '+++',
        ans_negative: 'Neg',
        ans_stage_1: '1st',
        ans_stage_2: '2nd'
    }};

    var CERVIX_LAG_HOURS = {{
        5: 6.0,
        6: 5.0,
        7: 3.0,
        8: 2.5,
        9: 2.0
    }};

    function normStr(s) {{
        return String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
    }}

    function buildLookupMaps(cmap) {{
        var byUuid = {{}};
        var byName = {{}};
        Object.keys(cmap || {{}}).forEach(function (k) {{
            var item = cmap[k];
            if (!item) return;
            if (item.uuid) byUuid[String(item.uuid).trim().toLowerCase()] = k;
            if (item.name) byName[normStr(item.name)] = k;
        }});
        return {{ byUuid: byUuid, byName: byName }};
    }}

    var CODED_FIELD_KEYS = {{
        companion: true,
        pain_relief: true,
        oral_fluid: true,
        posture: true,
        fhr_decel: true,
        amniotic_fluid: true,
        fetal_position: true,
        caput: true,
        moulding: true,
        urine_protein: true,
        urine_acetone: true,
        stage_of_labour: true,
        pushing: true
    }};

    var ANSWER_SHORT_ALIASES = {{
        'yes': 'ans_yes',
        'no': 'ans_no',
        'declined': 'ans_declined',
        'supine': 'ans_supine',
        'mobile': 'ans_mobile',
        'none': 'ans_decel_none',
        'no deceleration': 'ans_decel_none',
        'early': 'ans_decel_early',
        'early deceleration': 'ans_decel_early',
        'late': 'ans_decel_late',
        'late deceleration': 'ans_decel_late',
        'variable': 'ans_decel_variable',
        'variable deceleration': 'ans_decel_variable',
        'intact': 'ans_af_intact',
        'membranes intact': 'ans_af_intact',
        'clear': 'ans_af_clear',
        'clear liquor': 'ans_af_clear',
        'meconium': 'ans_af_meconium',
        'meconium liquor': 'ans_af_meconium',
        'blood': 'ans_af_blood',
        'blood-stained': 'ans_af_blood',
        'blood-stained liquor': 'ans_af_blood',
        'anterior': 'ans_pos_anterior',
        'posterior': 'ans_pos_posterior',
        'transverse': 'ans_pos_transverse',
        '0': 'ans_grade_0',
        'grade 0': 'ans_grade_0',
        '1+': 'ans_grade_1',
        '+': 'ans_grade_1',
        'grade 1+': 'ans_grade_1',
        '2+': 'ans_grade_2',
        '++': 'ans_grade_2',
        'grade 2+': 'ans_grade_2',
        '3+': 'ans_grade_3',
        '+++': 'ans_grade_3',
        'grade 3+': 'ans_grade_3',
        'negative': 'ans_negative',
        'active first stage': 'ans_stage_1',
        'second stage': 'ans_stage_2'
    }};

    function parseDateSafe(v) {{
        if (!v) return null;
        if (v instanceof Date) return isNaN(v.getTime()) ? null : v;
        var s = String(v).trim();
        if (!s) return null;
        if (/^\\d{{4}}-\\d{{2}}-\\d{{2}} \\d{{2}}:\\d{{2}}/.test(s)) {{
            s = s.replace(' ', 'T');
        }}
        var d = new Date(s);
        return isNaN(d.getTime()) ? null : d;
    }}

    function conceptKeyOf(obj, maps, allowAnswerAlias) {{
        if (!obj && obj !== 0) return null;
        if (typeof obj === 'string' || typeof obj === 'number') {{
            var rawStr = String(obj);
            var low = rawStr.trim().toLowerCase();
            var hit = maps.byUuid[low] || maps.byName[normStr(rawStr)] || null;
            if (!hit && allowAnswerAlias) {{
                hit = ANSWER_SHORT_ALIASES[normStr(rawStr)] || null;
            }}
            return hit;
        }}
        if (obj.uuid && maps.byUuid[String(obj.uuid).trim().toLowerCase()]) {{
            return maps.byUuid[String(obj.uuid).trim().toLowerCase()];
        }}
        var cands = [];
        if (obj.name && typeof obj.name === 'object' && obj.name.name) cands.push(obj.name.name);
        else if (typeof obj.name === 'string' && obj.name) cands.push(obj.name);
        if (obj.display) cands.push(obj.display);
        if (obj.shortName) cands.push(typeof obj.shortName === 'object' ? obj.shortName.name : obj.shortName);
        if (obj.displayString) cands.push(obj.displayString);
        for (var i = 0; i < cands.length; i++) {{
            var n = normStr(cands[i]);
            if (n && maps.byName[n]) return maps.byName[n];
            if (allowAnswerAlias && n && ANSWER_SHORT_ALIASES[n]) return ANSWER_SHORT_ALIASES[n];
        }}
        return null;
    }}

    function extractObsKeyValue(obs, maps, fieldKey) {{
        var raw = obs.value;
        if (raw === undefined || raw === null || raw === '') return null;
        var isCodedField = Boolean(fieldKey && CODED_FIELD_KEYS[fieldKey]);
        if (typeof raw === 'object' && !(raw instanceof Date)) {{
            var ansKey = conceptKeyOf(raw, maps, true);
            if (ansKey) return {{ kind: 'coded', key: ansKey, label: SHORT_CODES[ansKey] || raw.display || ansKey }};
            return {{ kind: 'text', value: raw.display || raw.displayString || (raw.name && raw.name.name) || (typeof raw.name === 'string' ? raw.name : '') || '' }};
        }}
        if (isCodedField) {{
            var ansKeyStr = conceptKeyOf(raw, maps, true);
            if (ansKeyStr) return {{ kind: 'coded', key: ansKeyStr, label: SHORT_CODES[ansKeyStr] || String(raw) }};
        }}
        return {{ kind: 'primitive', value: raw }};
    }}

    function evaluateWhoAlerts(entry, allEntriesSorted) {{
        var alerts = {{}};
        var v = entry.values || {{}};
        var num = function (k) {{
            var x = v[k];
            if (x === undefined || x === null || x === '') return null;
            var n = Number(x);
            return isNaN(n) ? null : n;
        }};

        if (v.companion === 'ans_no') alerts.companion = 'Supportive care alert: No companion';
        if (v.pain_relief === 'ans_no') alerts.pain_relief = 'Supportive care alert: No pain relief';
        if (v.oral_fluid === 'ans_no') alerts.oral_fluid = 'Supportive care alert: No oral fluid';
        if (v.posture === 'ans_supine') alerts.posture = 'Supportive care alert: Supine posture';

        var fhr = num('fhr_baseline');
        if (fhr !== null && (fhr < 110 || fhr >= 160)) alerts.fhr_baseline = 'Baseline FHR alert (<110 or >=160 bpm): ' + fhr;
        if (v.fhr_decel === 'ans_decel_late') alerts.fhr_decel = 'FHR deceleration alert: Late deceleration';
        if (v.amniotic_fluid === 'ans_af_meconium' || v.amniotic_fluid === 'ans_af_blood') {{
            alerts.amniotic_fluid = 'Amniotic fluid alert: ' + (v.amniotic_fluid === 'ans_af_blood' ? 'Blood-stained' : 'Meconium');
        }}
        if (v.fetal_position === 'ans_pos_posterior' || v.fetal_position === 'ans_pos_transverse') {{
            alerts.fetal_position = 'Fetal position alert: ' + (v.fetal_position === 'ans_pos_posterior' ? 'Posterior' : 'Transverse');
        }}
        if (v.caput === 'ans_grade_3') alerts.caput = 'Caput alert: +++';
        if (v.moulding === 'ans_grade_3') alerts.moulding = 'Moulding alert: +++';

        var pulse = num('pulse');
        if (pulse !== null && (pulse < 60 || pulse >= 120)) alerts.pulse = 'Maternal pulse alert (<60 or >=120 bpm): ' + pulse;
        var sbp = num('systolic_bp');
        if (sbp !== null && (sbp < 80 || sbp >= 140)) alerts.systolic_bp = 'Systolic BP alert (<80 or >=140 mmHg): ' + sbp;
        var dbp = num('diastolic_bp');
        if (dbp !== null && dbp >= 90) alerts.diastolic_bp = 'Diastolic BP alert (>=90 mmHg): ' + dbp;
        var temp = num('temperature');
        if (temp !== null && (temp < 35.0 || temp >= 37.5)) alerts.temperature = 'Temperature alert (<35.0 or >=37.5 C): ' + temp;

        if (v.urine_protein === 'ans_grade_2' || v.urine_protein === 'ans_grade_3' ||
            v.urine_acetone === 'ans_grade_2' || v.urine_acetone === 'ans_grade_3') {{
            alerts.urine = 'Urine alert (P++ / A++)';
        }}

        var c10 = num('contractions_per_10');
        if (c10 !== null && (c10 <= 2 || c10 > 5)) alerts.contractions_per_10 = 'Contractions alert (<=2 or >5 per 10 min): ' + c10;
        var dur = num('contraction_duration');
        if (dur !== null && (dur < 20 || dur > 60)) alerts.contraction_duration = 'Contraction duration alert (<20 or >60 sec): ' + dur;

        // WHO Cervix lag-time alert: compare time spent at same cm (5..9) across observations
        var cx = num('cervix');
        if (cx !== null) {{
            var rCx = Math.round(cx);
            var limitH = CERVIX_LAG_HOURS[rCx];
            if (limitH && entry.obsTimeMs && Array.isArray(allEntriesSorted)) {{
                var earliestSameMs = entry.obsTimeMs;
                for (var i = 0; i < allEntriesSorted.length; i++) {{
                    var other = allEntriesSorted[i];
                    if (!other || !other.obsTimeMs || other.obsTimeMs > entry.obsTimeMs) continue;
                    var oCx = other.values && other.values.cervix !== undefined && other.values.cervix !== '' ? Math.round(Number(other.values.cervix)) : null;
                    if (oCx === rCx && other.obsTimeMs < earliestSameMs) {{
                        earliestSameMs = other.obsTimeMs;
                    }} else if (oCx !== null && oCx < rCx) {{
                        earliestSameMs = entry.obsTimeMs;
                    }}
                }}
                var elapsedH = (entry.obsTimeMs - earliestSameMs) / 3600000.0;
                if (elapsedH >= limitH) {{
                    alerts.cervix = 'Cervix lag alert: ' + rCx + ' cm for ' + elapsedH.toFixed(1) + 'h (WHO limit >=' + limitH + 'h)';
                }}
            }}
        }}

        return alerts;
    }}

    function buildEntryDisplay(entry) {{
        var v = entry.values || {{}};
        var d = {{}};
        ['companion', 'pain_relief', 'oral_fluid', 'posture', 'fhr_decel', 'amniotic_fluid', 'fetal_position', 'caput', 'moulding'].forEach(function (k) {{
            if (v[k]) d[k] = SHORT_CODES[v[k]] || v[k];
        }});
        ['fhr_baseline', 'pulse', 'systolic_bp', 'diastolic_bp', 'temperature', 'contractions_per_10', 'contraction_duration', 'medicine', 'iv_fluids', 'assessment', 'plan', 'initials'].forEach(function (k) {{
            if (v[k] !== undefined && v[k] !== null && v[k] !== '') d[k] = String(v[k]);
        }});

        var uParts = [];
        if (v.urine_protein && v.urine_protein !== 'ans_negative') uParts.push('P' + (SHORT_CODES[v.urine_protein] || v.urine_protein));
        else if (v.urine_protein === 'ans_negative') uParts.push('P-');
        if (v.urine_acetone && v.urine_acetone !== 'ans_negative') uParts.push('A' + (SHORT_CODES[v.urine_acetone] || v.urine_acetone));
        else if (v.urine_acetone === 'ans_negative') uParts.push('A-');
        if (uParts.length) d.urine = uParts.join(' ');

        var oParts = [];
        if (v.oxytocin_conc !== undefined && v.oxytocin_conc !== null && v.oxytocin_conc !== '') oParts.push(v.oxytocin_conc + 'U/L');
        if (v.oxytocin_rate !== undefined && v.oxytocin_rate !== null && v.oxytocin_rate !== '') oParts.push(v.oxytocin_rate + 'd/m');
        if (oParts.length) d.oxytocin = oParts.join(' / ');

        return d;
    }}

    function toLocalInputValue(dateObj) {{
        // AngularJS 1.4.x <input type="datetime-local"> strictly requires a Date object (with seconds/ms = 0), NOT a string!
        if (dateObj === null || dateObj === undefined || dateObj === '') return null;
        var dt = (dateObj instanceof Date) ? new Date(dateObj.getTime()) : new Date(dateObj);
        if (isNaN(dt.getTime())) return null;
        dt.setSeconds(0, 0);
        return dt;
    }}

    function fromLocalInputToOpenmrs(val) {{
        if (!val) return null;
        var dt = (val instanceof Date) ? val : new Date(val);
        if (isNaN(dt.getTime())) return null;
        return dt.toISOString().replace('Z', '+0000');
    }}

    function parseObsTreeToLcgData(obsList, cmap) {{
        var maps = buildLookupMaps(cmap);
        var header = {{
            parity: '',
            labour_onset: '',
            active_diagnosis: '',
            ruptured_membranes: '',
            risk_factors: ''
        }};
        var headerObsUuids = {{}};
        var entries = [];
        var rootEncounterUuid = null;
        var rootObsUuid = null;

        function collectIntoEntry(node, targetValues) {{
            if (!node || node.voided) return;
            var members = node.groupMembers || [];
            if (members.length > 0) {{
                for (var i = 0; i < members.length; i++) collectIntoEntry(members[i], targetValues);
                return;
            }}
            var k = conceptKeyOf(node.concept, maps, false);
            if (!k) return;
            var kv = extractObsKeyValue(node, maps, k);
            if (!kv) return;
            if (kv.kind === 'coded') targetValues[k] = kv.key;
            else targetValues[k] = kv.value;
        }}

        function visitNode(node) {{
            if (!node || node.voided) return;
            var k = conceptKeyOf(node.concept, maps, false);
            if (node.encounter && node.encounter.uuid && !rootEncounterUuid) {{
                rootEncounterUuid = node.encounter.uuid;
            }}
            if (k === 'root_form') {{
                if (!rootObsUuid && node.uuid) rootObsUuid = node.uuid;
                var children = node.groupMembers || [];
                for (var i = 0; i < children.length; i++) visitNode(children[i]);
                return;
            }}
            if (k === 'obs_group') {{
                var vals = {{}};
                collectIntoEntry(node, vals);
                // Ignore completely empty live sections until the user enters at least one value
                if (node._isLive && Object.keys(vals).length === 0) {{
                    return;
                }}
                var tsStr = vals.obs_time || node.obsDatetime || '';
                var dt = parseDateSafe(tsStr);
                var ms = dt ? dt.getTime() : 0;
                entries.push({{
                    origIndex: entries.length,
                    obsUuid: node.uuid || null,
                    encounterUuid: (node.encounter && node.encounter.uuid) || rootEncounterUuid || null,
                    obs_time: tsStr,
                    obsTimeMs: ms,
                    stage: vals.stage_of_labour === 'ans_stage_2' ? 2 : 1,
                    pushingYes: vals.pushing === 'ans_yes',
                    values: vals,
                    display: {{}},
                    alerts: {{}}
                }});
                return;
            }}
            if (k === 'parity' || k === 'labour_onset' || k === 'active_diagnosis' || k === 'ruptured_membranes' || k === 'risk_factors') {{
                var hkv = extractObsKeyValue(node, maps, k);
                if (hkv && hkv.value !== undefined && hkv.value !== null && hkv.value !== '') {{
                    header[k] = hkv.value;
                    if (node.uuid) headerObsUuids[k] = node.uuid;
                }}
            }}
        }}

        (obsList || []).forEach(visitNode);
        entries.sort(function (a, b) {{
            var am = a.obsTimeMs || Number.MAX_SAFE_INTEGER;
            var bm = b.obsTimeMs || Number.MAX_SAFE_INTEGER;
            if (am !== bm) return am - bm;
            return (a.origIndex || 0) - (b.origIndex || 0);
        }});

        var alertSummary = [];
        for (var j = 0; j < entries.length; j++) {{
            entries[j].display = buildEntryDisplay(entries[j]);
            entries[j].alerts = evaluateWhoAlerts(entries[j], entries);
            var ak = Object.keys(entries[j].alerts);
            for (var m = 0; m < ak.length; m++) {{
                if (alertSummary.indexOf(entries[j].alerts[ak[m]]) === -1) {{
                    alertSummary.push(entries[j].alerts[ak[m]]);
                }}
            }}
        }}

        return {{
            header: header,
            headerObsUuids: headerObsUuids,
            entries: entries,
            alertSummary: alertSummary,
            rootEncounterUuid: rootEncounterUuid,
            rootObsUuid: rootObsUuid
        }};
    }}

    // Expose pure helpers on globalThis / window for automated Node.js verification
    var _g = typeof globalThis !== 'undefined' ? globalThis : (typeof window !== 'undefined' ? window : null);
    if (_g) {{
        _g.__IMNID_LCG_ENGINE__ = {{
            concepts: IMNID_LCG_CONCEPTS,
            evaluateWhoAlerts: evaluateWhoAlerts,
            parseObsTreeToLcgData: parseObsTreeToLcgData,
            buildEntryDisplay: buildEntryDisplay,
            convertLiveObs: _g.__IMNID_CONVERT_LIVE_OBS__
        }};
        if (_g.__IMNID_REGISTER_OBS_TABLE__) {{
            var lcgNames = ['LCG WHO Labour Care Guide', 'WHO Labour Care Guide'];
            var lcgUuids = [];
            if (IMNID_LCG_CONCEPTS.root_form && IMNID_LCG_CONCEPTS.root_form.name) {{
                lcgNames.push(IMNID_LCG_CONCEPTS.root_form.name);
            }}
            if (IMNID_LCG_CONCEPTS.root_form && IMNID_LCG_CONCEPTS.root_form.uuid) {{
                lcgUuids.push(IMNID_LCG_CONCEPTS.root_form.uuid);
            }}
            _g.__IMNID_REGISTER_OBS_TABLE__({{
                kind: 'lcg',
                title: 'WHO Labour Care Guide',
                names: lcgNames,
                uuids: lcgUuids,
                conceptMap: IMNID_LCG_CONCEPTS
            }});
        }}
        if (_g.__IMNID_ENSURE_CONCEPT_SET_DECORATOR__) {{
            _g.__IMNID_ENSURE_CONCEPT_SET_DECORATOR__();
        }}
    }}

    if (typeof angular === 'undefined') return;

    var mod;
    try {{
        mod = angular.module('bahmni.common.displaycontrol.custom');
    }} catch (e) {{
        mod = angular.module('bahmni.common.displaycontrol.custom', []);
    }}

    mod.directive('whoLabourCareGuide', ['$http', '$q', '$window', '$location', '$rootScope', '$timeout', '$interval', function ($http, $q, $window, $location, $rootScope, $timeout, $interval) {{
        return {{
            restrict: 'E',
            scope: {{
                patient: '=?',
                config: '=?',
                visitUuid: '=?',
                liveRootObs: '=?',
                liveObsList: '=?',
                formElement: '=?',
                onAddSection: '&?',
                onFocusSection: '&?'
            }},
            template: IMNID_LCG_TEMPLATE_HTML,
            link: function (scope) {{
                var rawCfg = scope.config || (scope.$parent && scope.$parent.config) ||
                    (scope.$parent && scope.$parent.section && scope.$parent.section.config) || {{}};
                var activeConceptMap = angular.copy(rawCfg.conceptMap || IMNID_LCG_CONCEPTS);
                var isEmbedded = rawCfg.embedMode === 'observations';
                var liveConceptsSynced = false;
                var savedServerObs = [];
                var lastLiveFingerprint = '';
                var syncTimer = null;

                var ctrl = {{
                    isEmbedded: isEmbedded,
                    collapsed: false,
                    loading: false,
                    saving: false,
                    statusMessage: '',
                    errorMessage: '',
                    patientName: '',
                    header: {{ parity: '', labour_onset: '', active_diagnosis: '', ruptured_membranes: '', risk_factors: '' }},
                    headerObsUuids: {{}},
                    entries: [],
                    alertSummary: [],
                    rootEncounterUuid: null,
                    rootObsUuid: null,
                    stage1Slots: [],
                    stage2Slots: [],
                    allSlots: [],
                    showEntryModal: false,
                    showHeaderModal: false,
                    draft: {{}},
                    headerDraft: {{}},

                    supportiveRows: [
                        {{ key: 'companion', label: 'Companion', alertLabel: 'N' }},
                        {{ key: 'pain_relief', label: 'Pain relief', alertLabel: 'N' }},
                        {{ key: 'oral_fluid', label: 'Oral fluid', alertLabel: 'N' }},
                        {{ key: 'posture', label: 'Posture', alertLabel: 'SP' }}
                    ],
                    babyRows: [
                        {{ key: 'fhr_baseline', label: 'Baseline FHR', alertLabel: '<110, >=160' }},
                        {{ key: 'fhr_decel', label: 'FHR deceleration', alertLabel: 'L' }},
                        {{ key: 'amniotic_fluid', label: 'Amniotic fluid', alertLabel: 'M+++, B' }},
                        {{ key: 'fetal_position', label: 'Fetal position', alertLabel: 'P, T' }},
                        {{ key: 'caput', label: 'Caput', alertLabel: '+++' }},
                        {{ key: 'moulding', label: 'Moulding', alertLabel: '+++' }}
                    ],
                    womanRows: [
                        {{ key: 'pulse', label: 'Pulse', alertLabel: '<60, >=120' }},
                        {{ key: 'systolic_bp', label: 'Systolic BP', alertLabel: '<80, >=140' }},
                        {{ key: 'diastolic_bp', label: 'Diastolic BP', alertLabel: '>=90' }},
                        {{ key: 'temperature', label: 'Temperature C', alertLabel: '<35.0, >=37.5' }},
                        {{ key: 'urine', label: 'Urine', alertLabel: 'P++, A++' }}
                    ],
                    contractionRows: [
                        {{ key: 'contractions_per_10', label: 'Contractions / 10 min', alertLabel: '<=2, >5' }},
                        {{ key: 'contraction_duration', label: 'Duration (sec)', alertLabel: '<20, >60' }}
                    ],
                    cervixScale: [
                        {{ val: 10, alertLabel: '' }},
                        {{ val: 9, alertLabel: '>= 2h' }},
                        {{ val: 8, alertLabel: '>= 2.5h' }},
                        {{ val: 7, alertLabel: '>= 3h' }},
                        {{ val: 6, alertLabel: '>= 5h' }},
                        {{ val: 5, alertLabel: '>= 6h' }}
                    ],
                    descentScale: [5, 4, 3, 2, 1, 0],
                    medicationRows: [
                        {{ key: 'oxytocin', label: 'Oxytocin (U/L, drops/min)' }},
                        {{ key: 'medicine', label: 'Medicine' }},
                        {{ key: 'iv_fluids', label: 'IV fluids' }}
                    ],
                    sdmRows: [
                        {{ key: 'assessment', label: 'ASSESSMENT' }},
                        {{ key: 'plan', label: 'PLAN' }},
                        {{ key: 'initials', label: 'INITIALS' }}
                    ]
                }};

                function getPatientUuid() {{
                    if (scope.patient && scope.patient.uuid) return scope.patient.uuid;
                    if (scope.$parent && scope.$parent.patient && scope.$parent.patient.uuid) return scope.$parent.patient.uuid;
                    var path = ($location && $location.path ? $location.path() : '') || ($window.location && $window.location.hash) || '';
                    var m = path.match(/patient\\/([0-9a-f-]{{36}})/i);
                    return m ? m[1] : null;
                }}

                function getPatientDisplay() {{
                    var p = scope.patient || (scope.$parent && scope.$parent.patient);
                    if (!p) return '';
                    return p.name || p.fullName || ((p.givenName || '') + ' ' + (p.familyName || '')).trim() || p.identifier || '';
                }}

                function getVisitUuid() {{
                    return scope.visitUuid || (scope.$parent && scope.$parent.visitUuid) || null;
                }}

                function rebuildSlots() {{
                    var s1Entries = ctrl.entries.filter(function (e) {{ return e.stage !== 2; }});
                    var s2Entries = ctrl.entries.filter(function (e) {{ return e.stage === 2; }});
                    ctrl.stage1Slots = [];
                    ctrl.stage2Slots = [];
                    for (var i = 0; i < 12; i++) {{
                        ctrl.stage1Slots.push({{
                            uid: 's1_' + i,
                            stage: 1,
                            slotIndex: i,
                            hour: i + 1,
                            isStage2Start: false,
                            entry: s1Entries[i] || null
                        }});
                    }}
                    for (var j = 0; j < 3; j++) {{
                        ctrl.stage2Slots.push({{
                            uid: 's2_' + j,
                            stage: 2,
                            slotIndex: j,
                            hour: j + 1,
                            isStage2Start: j === 0,
                            entry: s2Entries[j] || null
                        }});
                    }}
                    ctrl.allSlots = ctrl.stage1Slots.concat(ctrl.stage2Slots);
                }}

                ctrl.formatDateTime = function (v) {{
                    if (!v) return '';
                    var d = parseDateSafe(v);
                    if (!d) return String(v);
                    var pad = function (n) {{ return (n < 10 ? '0' : '') + n; }};
                    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
                }};

                ctrl.formatTimeOnly = function (v) {{
                    if (!v) return ':';
                    var d = parseDateSafe(v);
                    if (!d) return ':';
                    var pad = function (n) {{ return (n < 10 ? '0' : '') + n; }};
                    return pad(d.getHours()) + ':' + pad(d.getMinutes());
                }};

                ctrl.matchesCervixRow = function (entry, cmVal) {{
                    if (!entry || !entry.values || entry.values.cervix === undefined || entry.values.cervix === '') return false;
                    return Math.round(Number(entry.values.cervix)) === cmVal;
                }};

                ctrl.matchesDescentRow = function (entry, dVal) {{
                    if (!entry || !entry.values || entry.values.descent === undefined || entry.values.descent === '') return false;
                    return Math.round(Number(entry.values.descent)) === dVal;
                }};

                ctrl.isNumericAlert = function (key, rawVal) {{
                    if (rawVal === undefined || rawVal === null || rawVal === '') return false;
                    var dummy = {{ values: {{}} }};
                    dummy.values[key] = rawVal;
                    var a = evaluateWhoAlerts(dummy, []);
                    return Boolean(a[key]);
                }};

                function syncLiveConceptUuids() {{
                    if (liveConceptsSynced) return $q.when(false);
                    liveConceptsSynced = true;
                    var rootName = (activeConceptMap.root_form && activeConceptMap.root_form.name) || 'LCG WHO Labour Care Guide';
                    var treeRep = 'custom:(uuid,display,name:(name),names:(name,conceptNameType),answers:(uuid,display,name:(name),names:(name,conceptNameType)),setMembers:(uuid,display,name:(name),names:(name,conceptNameType),answers:(uuid,display,name:(name),names:(name,conceptNameType)),setMembers:(uuid,display,name:(name),names:(name,conceptNameType),answers:(uuid,display,name:(name),names:(name,conceptNameType)),setMembers:(uuid,display,name:(name),names:(name,conceptNameType),answers:(uuid,display,name:(name),names:(name,conceptNameType))))))';
                    return $http.get('/openmrs/ws/rest/v1/concept', {{ params: {{ q: rootName, v: treeRep }} }}).then(function (res) {{
                        var list = (res && res.data && res.data.results) || [];
                        var byName = {{}};
                        function walk(n) {{
                            if (!n || typeof n !== 'object') return;
                            var nm = (n.name && n.name.name) || n.display || '';
                            if (nm && n.uuid) byName[normStr(nm)] = n.uuid;
                            (n.names || []).forEach(function (x) {{ if (x && x.name && n.uuid) byName[normStr(x.name)] = n.uuid; }});
                            (n.answers || []).forEach(walk);
                            (n.setMembers || []).forEach(walk);
                        }}
                        list.forEach(walk);
                        var changed = false;
                        Object.keys(activeConceptMap).forEach(function (k) {{
                            var item = activeConceptMap[k];
                            if (item && item.name && byName[normStr(item.name)] && byName[normStr(item.name)] !== item.uuid) {{
                                item.uuid = byName[normStr(item.name)];
                                changed = true;
                            }}
                        }});
                        return changed;
                    }}, function () {{ return false; }});
                }}

                ctrl.reload = function (retried) {{
                    var patUuid = getPatientUuid();
                    ctrl.patientName = getPatientDisplay();
                    if (!patUuid) {{
                        ctrl.errorMessage = 'Patient context not available yet.';
                        rebuildSlots();
                        return;
                    }}
                    ctrl.loading = true;
                    ctrl.errorMessage = '';
                    var rootUuid = activeConceptMap.root_form && activeConceptMap.root_form.uuid;
                    var obsGroupUuid = activeConceptMap.obs_group && activeConceptMap.obs_group.uuid;
                    var customRep = 'custom:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value,encounter:(uuid,encounterDatetime),groupMembers:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value,groupMembers:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value,groupMembers:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value))))';
                    var reqs = [];
                    if (rootUuid) {{
                        reqs.push($http.get('/openmrs/ws/rest/v1/obs', {{ params: {{ patient: patUuid, concept: rootUuid, v: customRep }} }}));
                    }}
                    if (obsGroupUuid) {{
                        reqs.push($http.get('/openmrs/ws/rest/v1/obs', {{ params: {{ patient: patUuid, concept: obsGroupUuid, v: customRep }} }}));
                    }}
                    if (!reqs.length) {{
                        if (!retried) {{
                            syncLiveConceptUuids().then(function (ok) {{
                                if (ok) ctrl.reload(true);
                                else {{ ctrl.loading = false; rebuildSlots(); }}
                            }});
                            return;
                        }}
                        ctrl.loading = false;
                        rebuildSlots();
                        return;
                    }}
                    $q.all(reqs).then(function (responses) {{
                        var combined = [];
                        var seen = {{}};
                        var rootList = (responses[0] && responses[0].data && responses[0].data.results) || [];
                        rootList.forEach(function (o) {{
                            if (o && o.uuid && !seen[o.uuid]) {{ seen[o.uuid] = true; combined.push(o); }}
                            (o.groupMembers || []).forEach(function (gm) {{ if (gm && gm.uuid) seen[gm.uuid] = true; }});
                        }});
                        var grpList = (responses[1] && responses[1].data && responses[1].data.results) || [];
                        grpList.forEach(function (o) {{
                            if (o && o.uuid && !seen[o.uuid]) {{ seen[o.uuid] = true; combined.push(o); }}
                        }});
                        savedServerObs = combined;
                        applyCombinedObs(true);
                        if (!retried && combined.length === 0) {{
                            syncLiveConceptUuids().then(function (changed) {{
                                if (changed) ctrl.reload(true);
                            }});
                        }}
                    }}, function (err) {{
                        if (!retried) {{
                            syncLiveConceptUuids().then(function (changed) {{
                                if (changed) {{
                                    ctrl.reload(true);
                                }} else {{
                                    if (!isEmbedded) {{
                                        ctrl.errorMessage = 'Failed to load Labour Care Guide observations: ' + ((err && err.data && err.data.error && err.data.error.message) || (err && err.statusText) || 'HTTP error');
                                    }}
                                    applyCombinedObs(true);
                                }}
                            }});
                            return;
                        }}
                        if (!isEmbedded) {{
                            ctrl.errorMessage = 'Failed to load Labour Care Guide observations: ' + ((err && err.data && err.data.error && err.data.error.message) || (err && err.statusText) || 'HTTP error');
                        }}
                        applyCombinedObs(true);
                    }}).finally(function () {{
                        ctrl.loading = false;
                    }});
                }};

                function applyCombinedObs(force) {{
                    var combined = [];
                    var liveConverted = null;
                    var liveUuids = {{}};
                    if (isEmbedded && scope.liveRootObs && _g && _g.__IMNID_CONVERT_LIVE_OBS__) {{
                        liveConverted = _g.__IMNID_CONVERT_LIVE_OBS__(scope.liveRootObs);
                        if (liveConverted && _g.__IMNID_COLLECT_OBS_UUIDS__) {{
                            _g.__IMNID_COLLECT_OBS_UUIDS__(liveConverted, liveUuids);
                        }}
                    }}
                    (savedServerObs || []).forEach(function (so) {{
                        if (!so) return;
                        var su = so.uuid ? String(so.uuid).trim().toLowerCase() : '';
                        if (su && liveUuids[su]) return;
                        if (Array.isArray(so.groupMembers) && so.groupMembers.length) {{
                            var filteredGms = so.groupMembers.filter(function (gm) {{
                                var gmu = gm && gm.uuid ? String(gm.uuid).trim().toLowerCase() : '';
                                return !(gmu && liveUuids[gmu]);
                            }});
                            if (filteredGms.length !== so.groupMembers.length) {{
                                if (filteredGms.length === 0) return;
                                var copySo = angular.extend({{}}, so, {{ groupMembers: filteredGms }});
                                combined.push(copySo);
                                return;
                            }}
                        }}
                        combined.push(so);
                    }});
                    if (liveConverted) combined.push(liveConverted);

                    var parsed = parseObsTreeToLcgData(combined, activeConceptMap);
                    var fp = '';
                    try {{
                        fp = JSON.stringify({{
                            h: parsed.header,
                            e: parsed.entries.map(function (x) {{ return [x.stage, x.obs_time, x.pushingYes, x.values]; }})
                        }});
                    }} catch (e) {{
                        fp = String(Date.now());
                    }}
                    if (!force && fp === lastLiveFingerprint) return;
                    lastLiveFingerprint = fp;
                    ctrl.patientName = getPatientDisplay();
                    ctrl.header = parsed.header;
                    ctrl.headerObsUuids = parsed.headerObsUuids;
                    ctrl.entries = parsed.entries;
                    ctrl.alertSummary = parsed.alertSummary;
                    ctrl.rootEncounterUuid = parsed.rootEncounterUuid;
                    ctrl.rootObsUuid = parsed.rootObsUuid;
                    rebuildSlots();
                }}

                function scheduleLiveSync() {{
                    if (!isEmbedded) return;
                    if (syncTimer) $timeout.cancel(syncTimer);
                    syncTimer = $timeout(function () {{
                        syncTimer = null;
                        applyCombinedObs(false);
                    }}, 110);
                }}

                ctrl.triggerAddSection = function () {{
                    if (scope.onAddSection) scope.onAddSection();
                }};

                ctrl.handleSlotClick = function (slot) {{
                    if (isEmbedded) {{
                        if (slot && slot.entry) {{
                            if (scope.onFocusSection) scope.onFocusSection({{ idx: slot.slotIndex || 0 }});
                        }} else {{
                            if (scope.onFocusSection) scope.onFocusSection({{ idx: 0 }});
                        }}
                        return;
                    }}
                    ctrl.openEntryModal(slot);
                }};

                ctrl.openEntryModal = function (slot) {{
                    ctrl.statusMessage = '';
                    ctrl.errorMessage = '';
                    if (slot && slot.entry) {{
                        var ev = slot.entry.values || {{}};
                        ctrl.draft = angular.extend({{}}, ev, {{
                            editingObsUuid: slot.entry.obsUuid,
                            obs_time_input: toLocalInputValue(slot.entry.obs_time ? new Date(slot.entry.obs_time) : new Date()),
                            stage_of_labour: ev.stage_of_labour || (slot.stage === 2 ? 'ans_stage_2' : 'ans_stage_1')
                        }});
                    }} else {{
                        var isS2 = slot && slot.stage === 2;
                        var nextHour = slot ? slot.hour : (ctrl.entries.filter(function (e) {{ return e.stage !== 2; }}).length + 1);
                        ctrl.draft = {{
                            editingObsUuid: null,
                            obs_time_input: toLocalInputValue(new Date()),
                            stage_of_labour: isS2 ? 'ans_stage_2' : 'ans_stage_1',
                            hours_active: isS2 ? '' : nextHour
                        }};
                    }}
                    ctrl.showEntryModal = true;
                }};

                ctrl.openHeaderModal = function () {{
                    ctrl.statusMessage = '';
                    ctrl.errorMessage = '';
                    ctrl.headerDraft = {{
                        parity: ctrl.header.parity !== '' ? Number(ctrl.header.parity) : '',
                        labour_onset_input: ctrl.header.labour_onset ? toLocalInputValue(ctrl.header.labour_onset) : null,
                        active_diagnosis_input: ctrl.header.active_diagnosis ? toLocalInputValue(ctrl.header.active_diagnosis) : null,
                        ruptured_membranes_input: ctrl.header.ruptured_membranes ? toLocalInputValue(ctrl.header.ruptured_membranes) : null,
                        risk_factors: ctrl.header.risk_factors || ''
                    }};
                    ctrl.showHeaderModal = true;
                }};

                ctrl.closeModals = function () {{
                    ctrl.showEntryModal = false;
                    ctrl.showHeaderModal = false;
                }};

                function resolveEncounterContext(patUuid) {{
                    return $q.all([
                        $http.get('/openmrs/ws/rest/v1/session'),
                        $http.get('/openmrs/ws/rest/v1/encountertype'),
                        $http.get('/openmrs/ws/rest/v1/visit', {{ params: {{ patient: patUuid, includeInactive: false, v: 'custom:(uuid,location:(uuid),encounters:(uuid,encounterType:(uuid,display)))' }} }})
                    ]).then(function (res) {{
                        var sess = (res[0] && res[0].data) || {{}};
                        var etList = (res[1] && res[1].data && res[1].data.results) || [];
                        var vList = (res[2] && res[2].data && res[2].data.results) || [];
                        var activeVisit = vList[0] || null;
                        var locUuid = (sess.sessionLocation && sess.sessionLocation.uuid) ||
                            (activeVisit && activeVisit.location && activeVisit.location.uuid) || null;
                        var etUuid = null;
                        for (var i = 0; i < etList.length; i++) {{
                            if (/consultation/i.test(etList[i].display || etList[i].name || '')) {{
                                etUuid = etList[i].uuid;
                                break;
                            }}
                        }}
                        if (!etUuid && etList.length) etUuid = etList[0].uuid;
                        var existingEncUuid = null;
                        if (activeVisit && activeVisit.encounters && activeVisit.encounters.length) {{
                            for (var j = 0; j < activeVisit.encounters.length; j++) {{
                                if (ctrl.rootEncounterUuid && activeVisit.encounters[j].uuid === ctrl.rootEncounterUuid) {{
                                    existingEncUuid = ctrl.rootEncounterUuid;
                                    break;
                                }}
                            }}
                            if (!existingEncUuid) {{
                                for (var k = 0; k < activeVisit.encounters.length; k++) {{
                                    var enc = activeVisit.encounters[k];
                                    if (enc.encounterType && enc.encounterType.uuid === etUuid) {{
                                        existingEncUuid = enc.uuid;
                                        break;
                                    }}
                                }}
                            }}
                            if (!existingEncUuid) existingEncUuid = activeVisit.encounters[0].uuid;
                        }}
                        return {{
                            visitUuid: getVisitUuid() || (activeVisit && activeVisit.uuid) || null,
                            locationUuid: locUuid,
                            encounterTypeUuid: etUuid,
                            existingEncounterUuid: existingEncUuid
                        }};
                    }});
                }}

                function makeLeafObs(patUuid, obsDatetime, key, val, isCoded) {{
                    if (val === undefined || val === null || val === '') return null;
                    var c = activeConceptMap[key];
                    if (!c || !c.uuid) return null;
                    var actualVal = val;
                    if (isCoded) {{
                        var ans = activeConceptMap[val];
                        if (!ans || !ans.uuid) return null;
                        actualVal = ans.uuid;
                    }}
                    return {{
                        person: patUuid,
                        obsDatetime: obsDatetime,
                        concept: c.uuid,
                        value: actualVal
                    }};
                }}

                function makeSectionGroup(patUuid, obsDatetime, secKey, members) {{
                    var clean = (members || []).filter(Boolean);
                    if (!clean.length) return null;
                    var sc = activeConceptMap[secKey];
                    if (!sc || !sc.uuid) return null;
                    return {{
                        person: patUuid,
                        obsDatetime: obsDatetime,
                        concept: sc.uuid,
                        groupMembers: clean
                    }};
                }}

                ctrl.saveEntry = function () {{
                    var patUuid = getPatientUuid();
                    if (!patUuid) return;
                    var obsDt = fromLocalInputToOpenmrs(ctrl.draft.obs_time_input) || new Date().toISOString().replace('Z', '+0000');

                    var supportive = makeSectionGroup(patUuid, obsDt, 'sec_supportive', [
                        makeLeafObs(patUuid, obsDt, 'companion', ctrl.draft.companion, true),
                        makeLeafObs(patUuid, obsDt, 'pain_relief', ctrl.draft.pain_relief, true),
                        makeLeafObs(patUuid, obsDt, 'oral_fluid', ctrl.draft.oral_fluid, true),
                        makeLeafObs(patUuid, obsDt, 'posture', ctrl.draft.posture, true)
                    ]);
                    var baby = makeSectionGroup(patUuid, obsDt, 'sec_baby', [
                        makeLeafObs(patUuid, obsDt, 'fhr_baseline', ctrl.draft.fhr_baseline, false),
                        makeLeafObs(patUuid, obsDt, 'fhr_decel', ctrl.draft.fhr_decel, true),
                        makeLeafObs(patUuid, obsDt, 'amniotic_fluid', ctrl.draft.amniotic_fluid, true),
                        makeLeafObs(patUuid, obsDt, 'fetal_position', ctrl.draft.fetal_position, true),
                        makeLeafObs(patUuid, obsDt, 'caput', ctrl.draft.caput, true),
                        makeLeafObs(patUuid, obsDt, 'moulding', ctrl.draft.moulding, true)
                    ]);
                    var woman = makeSectionGroup(patUuid, obsDt, 'sec_woman', [
                        makeLeafObs(patUuid, obsDt, 'pulse', ctrl.draft.pulse, false),
                        makeLeafObs(patUuid, obsDt, 'systolic_bp', ctrl.draft.systolic_bp, false),
                        makeLeafObs(patUuid, obsDt, 'diastolic_bp', ctrl.draft.diastolic_bp, false),
                        makeLeafObs(patUuid, obsDt, 'temperature', ctrl.draft.temperature, false),
                        makeLeafObs(patUuid, obsDt, 'urine_protein', ctrl.draft.urine_protein, true),
                        makeLeafObs(patUuid, obsDt, 'urine_acetone', ctrl.draft.urine_acetone, true)
                    ]);
                    var progress = makeSectionGroup(patUuid, obsDt, 'sec_progress', [
                        makeLeafObs(patUuid, obsDt, 'contractions_per_10', ctrl.draft.contractions_per_10, false),
                        makeLeafObs(patUuid, obsDt, 'contraction_duration', ctrl.draft.contraction_duration, false),
                        makeLeafObs(patUuid, obsDt, 'cervix', ctrl.draft.cervix, false),
                        makeLeafObs(patUuid, obsDt, 'descent', ctrl.draft.descent, false),
                        makeLeafObs(patUuid, obsDt, 'pushing', ctrl.draft.pushing, true)
                    ]);
                    var med = makeSectionGroup(patUuid, obsDt, 'sec_medication', [
                        makeLeafObs(patUuid, obsDt, 'oxytocin_conc', ctrl.draft.oxytocin_conc, false),
                        makeLeafObs(patUuid, obsDt, 'oxytocin_rate', ctrl.draft.oxytocin_rate, false),
                        makeLeafObs(patUuid, obsDt, 'medicine', ctrl.draft.medicine, false),
                        makeLeafObs(patUuid, obsDt, 'iv_fluids', ctrl.draft.iv_fluids, false)
                    ]);
                    var sdm = makeSectionGroup(patUuid, obsDt, 'sec_sdm', [
                        makeLeafObs(patUuid, obsDt, 'assessment', ctrl.draft.assessment, false),
                        makeLeafObs(patUuid, obsDt, 'plan', ctrl.draft.plan, false),
                        makeLeafObs(patUuid, obsDt, 'initials', ctrl.draft.initials, false)
                    ]);

                    var obsGroupMembers = [
                        makeLeafObs(patUuid, obsDt, 'obs_time', obsDt, false),
                        makeLeafObs(patUuid, obsDt, 'hours_active', ctrl.draft.hours_active, false),
                        makeLeafObs(patUuid, obsDt, 'stage_of_labour', ctrl.draft.stage_of_labour, true),
                        supportive, baby, woman, progress, med, sdm
                    ].filter(Boolean);

                    var obsGroupPayload = makeSectionGroup(patUuid, obsDt, 'obs_group', obsGroupMembers);
                    if (!obsGroupPayload) {{
                        ctrl.errorMessage = 'Please enter at least one observation value.';
                        return;
                    }}

                    ctrl.saving = true;
                    ctrl.errorMessage = '';
                    var voidPromise = ctrl.draft.editingObsUuid
                        ? $http.delete('/openmrs/ws/rest/v1/obs/' + ctrl.draft.editingObsUuid + '?reason=Updated+in+WHO+LCG')
                        : $q.when(null);

                    voidPromise.then(function () {{
                        return resolveEncounterContext(patUuid);
                    }}).then(function (ectx) {{
                        var rootGroup = makeSectionGroup(patUuid, obsDt, 'root_form', [obsGroupPayload]);
                        if (ectx.existingEncounterUuid) {{
                            rootGroup.encounter = ectx.existingEncounterUuid;
                            return $http.post('/openmrs/ws/rest/v1/obs', rootGroup);
                        }}
                        var encPayload = {{
                            patient: patUuid,
                            encounterDatetime: obsDt,
                            obs: [rootGroup]
                        }};
                        if (ectx.encounterTypeUuid) encPayload.encounterType = ectx.encounterTypeUuid;
                        if (ectx.locationUuid) encPayload.location = ectx.locationUuid;
                        if (ectx.visitUuid) encPayload.visit = ectx.visitUuid;
                        return $http.post('/openmrs/ws/rest/v1/encounter', encPayload);
                    }}).then(function () {{
                        ctrl.showEntryModal = false;
                        ctrl.statusMessage = 'WHO Labour Care Guide observation saved to OpenMRS.';
                        ctrl.reload();
                    }}, function (err) {{
                        ctrl.errorMessage = 'Could not save observation: ' + ((err && err.data && err.data.error && err.data.error.message) || (err && err.statusText) || 'HTTP error');
                    }}).finally(function () {{
                        ctrl.saving = false;
                    }});
                }};

                ctrl.deleteEntry = function (obsUuid) {{
                    if (!obsUuid) return;
                    ctrl.saving = true;
                    ctrl.errorMessage = '';
                    $http.delete('/openmrs/ws/rest/v1/obs/' + obsUuid + '?reason=Removed+in+WHO+LCG').then(function () {{
                        ctrl.showEntryModal = false;
                        ctrl.statusMessage = 'Observation voided.';
                        ctrl.reload();
                    }}, function (err) {{
                        ctrl.errorMessage = 'Could not void observation: ' + ((err && err.data && err.data.error && err.data.error.message) || 'HTTP error');
                    }}).finally(function () {{
                        ctrl.saving = false;
                    }});
                }};

                ctrl.saveHeader = function () {{
                    var patUuid = getPatientUuid();
                    if (!patUuid) return;
                    var obsDt = new Date().toISOString().replace('Z', '+0000');
                    var headerObs = [
                        makeLeafObs(patUuid, obsDt, 'parity', ctrl.headerDraft.parity, false),
                        makeLeafObs(patUuid, obsDt, 'labour_onset', fromLocalInputToOpenmrs(ctrl.headerDraft.labour_onset_input), false),
                        makeLeafObs(patUuid, obsDt, 'active_diagnosis', fromLocalInputToOpenmrs(ctrl.headerDraft.active_diagnosis_input), false),
                        makeLeafObs(patUuid, obsDt, 'ruptured_membranes', fromLocalInputToOpenmrs(ctrl.headerDraft.ruptured_membranes_input), false),
                        makeLeafObs(patUuid, obsDt, 'risk_factors', ctrl.headerDraft.risk_factors, false)
                    ].filter(Boolean);
                    if (!headerObs.length) {{
                        ctrl.showHeaderModal = false;
                        return;
                    }}
                    ctrl.saving = true;
                    ctrl.errorMessage = '';
                    var voidReqs = Object.keys(ctrl.headerObsUuids || {{}}).map(function (hk) {{
                        return $http.delete('/openmrs/ws/rest/v1/obs/' + ctrl.headerObsUuids[hk] + '?reason=Updated+LCG+Header');
                    }});
                    $q.all(voidReqs).then(function () {{
                        return resolveEncounterContext(patUuid);
                    }}).then(function (ectx) {{
                        var rootGroup = makeSectionGroup(patUuid, obsDt, 'root_form', headerObs);
                        if (ectx.existingEncounterUuid) {{
                            rootGroup.encounter = ectx.existingEncounterUuid;
                            return $http.post('/openmrs/ws/rest/v1/obs', rootGroup);
                        }}
                        var encPayload = {{
                            patient: patUuid,
                            encounterDatetime: obsDt,
                            obs: [rootGroup]
                        }};
                        if (ectx.encounterTypeUuid) encPayload.encounterType = ectx.encounterTypeUuid;
                        if (ectx.locationUuid) encPayload.location = ectx.locationUuid;
                        if (ectx.visitUuid) encPayload.visit = ectx.visitUuid;
                        return $http.post('/openmrs/ws/rest/v1/encounter', encPayload);
                    }}).then(function () {{
                        ctrl.showHeaderModal = false;
                        ctrl.statusMessage = 'Section 1 header saved.';
                        ctrl.reload();
                    }}, function (err) {{
                        ctrl.errorMessage = 'Could not save header: ' + ((err && err.data && err.data.error && err.data.error.message) || 'HTTP error');
                    }}).finally(function () {{
                        ctrl.saving = false;
                    }});
                }};

                ctrl.printChart = function () {{
                    $window.print();
                }};

                scope.lcg = ctrl;
                rebuildSlots();
                if (isEmbedded) {{
                    applyCombinedObs(true);
                    var rootFormNm = (activeConceptMap.root_form && activeConceptMap.root_form.name) || 'LCG WHO Labour Care Guide';
                    var unsubObs = $rootScope.$on('event:observationUpdated-' + rootFormNm, scheduleLiveSync);
                    var unsubAdd = $rootScope.$on('event:addMore', scheduleLiveSync);
                    var unwatchLive = scope.$watch('liveRootObs', function () {{ scheduleLiveSync(); }});
                    var domEl = scope.formElement && scope.formElement[0];
                    var domHandler = function () {{ scheduleLiveSync(); }};
                    if (domEl && domEl.addEventListener) {{
                        domEl.addEventListener('input', domHandler, true);
                        domEl.addEventListener('change', domHandler, true);
                        domEl.addEventListener('click', domHandler, true);
                    }}
                    var pollId = $interval(function () {{ applyCombinedObs(false); }}, 450);
                    scope.$on('$destroy', function () {{
                        if (syncTimer) $timeout.cancel(syncTimer);
                        if (unsubObs) unsubObs();
                        if (unsubAdd) unsubAdd();
                        if (unwatchLive) unwatchLive();
                        if (pollId) $interval.cancel(pollId);
                        if (domEl && domEl.removeEventListener) {{
                            domEl.removeEventListener('input', domHandler, true);
                            domEl.removeEventListener('change', domHandler, true);
                            domEl.removeEventListener('click', domHandler, true);
                        }}
                    }});
                }}
                ctrl.reload();
            }}
        }};
    }}]);
}})();
{LCG_CONTROL_END_MARKER}
"""


def merge_custom_control_js(
    existing_js: Optional[str],
    concept_map: Dict[str, Dict[str, str]],
    template_version: Optional[str] = None,
) -> Tuple[str, str]:
    """Idempotently merge the WHO LCG AngularJS directive into `customDisplayControl/js/customControl.js`.

    Preserves 100% of existing hospital custom display control code outside our marker block.
    Returns `(merged_js_text, action)` where `action` is `'CREATED'`, `'ADDED'`, or `'UPDATED'`.
    """
    block = render_lcg_custom_control_block(concept_map, template_version=template_version)
    if not existing_js or not existing_js.strip():
        base = "'use strict';\n\n"
        return base + block, "CREATED"

    cleaned = existing_js.lstrip("\ufeff")
    pattern = re.compile(
        re.escape(LCG_CONTROL_START_MARKER) + r".*?" + re.escape(LCG_CONTROL_END_MARKER) + r"\s*",
        re.S,
    )
    if pattern.search(cleaned):
        updated = pattern.sub(lambda _m: block, cleaned, count=1)
        if not updated.endswith("\n"):
            updated += "\n"
        return updated, "UPDATED"

    sep = "\n\n" if cleaned.endswith("\n") else "\n\n"
    return cleaned.rstrip("\n") + sep + block, "ADDED"


# ---------------------------------------------------------------------------
# 2. Native Bahmni Forms 2.0 (Form Builder) Multi-Column Tabular JSON Builder
# ---------------------------------------------------------------------------
_LCG_FORMS2_NAMESPACE = uuidlib.UUID("93c284e0-7d61-4b28-a119-54be836c7701")


def _tkey(label: str, ctrl_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", (label or "FIELD").upper()).strip("_") or "FIELD"
    return f"{slug}_{ctrl_id}"


def build_lcg_forms2_json(
    concept_map: Dict[str, Dict[str, str]],
    form_name: str = "WHO Labour Care Guide (Tabular)",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Build a Bahmni Forms 2.0 (Form Builder) JSON + English translations JSON for the WHO Labour Care Guide.

    Uses multi-column grid sections (`location: {row, column}`) and a repeatable
    `obsGroupControl` (`addMore: true`) mapped to the exact LCG concepts on the server.
    """
    translations_en: Dict[str, str] = {}
    id_counter = [0]

    def next_id() -> str:
        id_counter[0] += 1
        return str(id_counter[0])

    def ans_obj(key: str, display: str) -> Dict[str, Any]:
        c = concept_map[key]
        return {
            "conceptName": c["name"],
            "name": {"display": display, "uuid": c["uuid"], "name": c["name"], "conceptNameType": "FULLY_SPECIFIED"},
            "uuid": c["uuid"],
            "displayString": display,
        }

    def obs_ctrl(
        key: str,
        label: str,
        datatype: str,
        row: int,
        col: int,
        *,
        mandatory: bool = False,
        units: Optional[str] = None,
        hi_normal: Optional[float] = None,
        low_normal: Optional[float] = None,
        allow_decimal: bool = False,
        answers: Optional[List[Tuple[str, str]]] = None,
    ) -> Dict[str, Any]:
        cid = next_id()
        tk = _tkey(label, cid)
        translations_en[tk] = label
        c = concept_map[key]
        eff_dt = "DateTime" if datatype == "Datetime" else datatype
        concept_obj: Dict[str, Any] = {
            "name": c["name"],
            "uuid": c["uuid"],
            "datatype": eff_dt,
            "conceptClass": "Misc",
            "answers": [ans_obj(ak, albl) for ak, albl in (answers or [])],
            "properties": {"allowDecimal": bool(allow_decimal)},
        }
        ctrl: Dict[str, Any] = {
            "type": "obsControl",
            "id": cid,
            "label": {
                "type": "label",
                "id": cid,
                "value": label,
                "translationKey": tk,
            },
            "properties": {
                "mandatory": bool(mandatory),
                "notes": False,
                "addMore": False,
                "hideLabel": False,
                "controlEvent": False,
                "location": {"column": col, "row": row},
            },
            "concept": concept_obj,
        }
        if units:
            ctrl["units"] = units
        if hi_normal is not None:
            ctrl["hiNormal"] = hi_normal
        if low_normal is not None:
            ctrl["lowNormal"] = low_normal
        return ctrl

    def group_ctrl(
        key: str,
        label: str,
        row: int,
        col: int,
        children: List[Dict[str, Any]],
        *,
        add_more: bool = False,
    ) -> Dict[str, Any]:
        cid = next_id()
        tk = _tkey(label, cid)
        translations_en[tk] = label
        c = concept_map[key]
        return {
            "type": "obsGroupControl",
            "id": cid,
            "label": {
                "type": "label",
                "id": cid,
                "value": label,
                "translationKey": tk,
            },
            "properties": {
                "addMore": bool(add_more),
                "location": {"column": col, "row": row},
            },
            "concept": {
                "name": c["name"],
                "uuid": c["uuid"],
                "datatype": "N/A",
                "conceptClass": "ConvSet",
                "set": True,
            },
            "controls": children,
        }

    yes_no_dec = [("ans_yes", "Yes (Y)"), ("ans_no", "No (N)"), ("ans_declined", "Declined (D)")]
    grades = [("ans_grade_0", "0"), ("ans_grade_1", "+"), ("ans_grade_2", "++"), ("ans_grade_3", "+++")]
    urine_grades = [("ans_negative", "Negative"), ("ans_grade_1", "+"), ("ans_grade_2", "++"), ("ans_grade_3", "+++")]

    # Section 1: Identifying Info & Labour Characteristics (2-column compact grid)
    header_sec_id = next_id()
    header_tk = _tkey("Section 1: Labour Characteristics", header_sec_id)
    translations_en[header_tk] = "Section 1: Labour Characteristics"
    header_section = {
        "type": "section",
        "id": header_sec_id,
        "label": {"type": "label", "id": header_sec_id, "value": "Section 1: Labour Characteristics", "translationKey": header_tk},
        "properties": {"addMore": False, "location": {"column": 0, "row": 0}},
        "controls": [
            obs_ctrl("parity", "Parity", "Numeric", 0, 0),
            obs_ctrl("labour_onset", "Labour Onset", "Datetime", 0, 1),
            obs_ctrl("active_diagnosis", "Active Labour Diagnosis", "Datetime", 1, 0),
            obs_ctrl("ruptured_membranes", "Ruptured Membranes", "Datetime", 1, 1),
            obs_ctrl("risk_factors", "Risk Factors", "Text", 2, 0),
        ],
    }

    # Repeatable Hourly Observation Group (`LCG Observation`, addMore: true) with multi-column sub-groups
    hourly_children: List[Dict[str, Any]] = [
        obs_ctrl("obs_time", "Time of Observation", "Datetime", 0, 0, mandatory=True),
        obs_ctrl("hours_active", "Hours in Active Stage", "Numeric", 0, 1, units="hours", allow_decimal=True),
        obs_ctrl(
            "stage_of_labour",
            "Stage of Labour",
            "Coded",
            0,
            2,
            answers=[("ans_stage_1", "Active first stage"), ("ans_stage_2", "Second stage")],
        ),
        group_ctrl(
            "sec_supportive",
            "2. Supportive Care",
            1,
            0,
            [
                obs_ctrl("companion", "Companion (Alert: N)", "Coded", 0, 0, answers=yes_no_dec),
                obs_ctrl("pain_relief", "Pain Relief (Alert: N)", "Coded", 0, 1, answers=yes_no_dec),
                obs_ctrl("oral_fluid", "Oral Fluid (Alert: N)", "Coded", 0, 2, answers=yes_no_dec),
                obs_ctrl("posture", "Posture (Alert: SP)", "Coded", 0, 3, answers=[("ans_mobile", "Mobile (MO)"), ("ans_supine", "Supine (SP)")]),
            ],
        ),
        group_ctrl(
            "sec_baby",
            "3. Baby",
            2,
            0,
            [
                obs_ctrl("fhr_baseline", "Baseline FHR (<110, >=160)", "Numeric", 0, 0, mandatory=True, units="bpm", low_normal=110, hi_normal=159),
                obs_ctrl("fhr_decel", "FHR Deceleration (Alert: L)", "Coded", 0, 1, answers=[("ans_decel_none", "None"), ("ans_decel_early", "Early"), ("ans_decel_late", "Late"), ("ans_decel_variable", "Variable")]),
                obs_ctrl("amniotic_fluid", "Amniotic Fluid (Alert: M, B)", "Coded", 0, 2, answers=[("ans_af_intact", "Intact"), ("ans_af_clear", "Clear"), ("ans_af_meconium", "Meconium"), ("ans_af_blood", "Blood")]),
                obs_ctrl("fetal_position", "Fetal Position (Alert: P, T)", "Coded", 1, 0, answers=[("ans_pos_anterior", "Anterior"), ("ans_pos_posterior", "Posterior"), ("ans_pos_transverse", "Transverse")]),
                obs_ctrl("caput", "Caput (Alert: +++)", "Coded", 1, 1, answers=grades),
                obs_ctrl("moulding", "Moulding (Alert: +++)", "Coded", 1, 2, answers=grades),
            ],
        ),
        group_ctrl(
            "sec_woman",
            "4. Woman",
            3,
            0,
            [
                obs_ctrl("pulse", "Pulse (<60, >=120)", "Numeric", 0, 0, mandatory=True, units="bpm", low_normal=60, hi_normal=119),
                obs_ctrl("systolic_bp", "Systolic BP (<80, >=140)", "Numeric", 0, 1, mandatory=True, units="mmHg", low_normal=80, hi_normal=139),
                obs_ctrl("diastolic_bp", "Diastolic BP (>=90)", "Numeric", 0, 2, mandatory=True, units="mmHg", hi_normal=89),
                obs_ctrl("temperature", "Temperature (<35.0, >=37.5)", "Numeric", 1, 0, units="°C", low_normal=35.0, hi_normal=37.4, allow_decimal=True),
                obs_ctrl("urine_protein", "Urine Protein (Alert: ++)", "Coded", 1, 1, answers=urine_grades),
                obs_ctrl("urine_acetone", "Urine Acetone (Alert: ++)", "Coded", 1, 2, answers=urine_grades),
            ],
        ),
        group_ctrl(
            "sec_progress",
            "5. Labour Progress",
            4,
            0,
            [
                obs_ctrl("contractions_per_10", "Contractions / 10 min (<=2, >5)", "Numeric", 0, 0, units="per 10 min", low_normal=3, hi_normal=5),
                obs_ctrl("contraction_duration", "Duration (<20, >60 sec)", "Numeric", 0, 1, units="seconds", low_normal=20, hi_normal=60),
                obs_ctrl("cervix", "Cervix Dilatation (cm)", "Numeric", 0, 2, mandatory=True, units="cm", low_normal=0, hi_normal=10),
                obs_ctrl("descent", "Descent of Head (fifths)", "Numeric", 1, 0, units="fifths", low_normal=0, hi_normal=5),
                obs_ctrl("pushing", "Pushing Began (2nd Stage)", "Coded", 1, 1, answers=[("ans_yes", "Yes (P)"), ("ans_no", "No")]),
            ],
        ),
        group_ctrl(
            "sec_medication",
            "6. Medication",
            5,
            0,
            [
                obs_ctrl("oxytocin_conc", "Oxytocin (U/L)", "Numeric", 0, 0, units="U/L", allow_decimal=True),
                obs_ctrl("oxytocin_rate", "Oxytocin Rate (drops/min)", "Numeric", 0, 1, units="drops/min", allow_decimal=True),
                obs_ctrl("medicine", "Medicine", "Text", 0, 2),
                obs_ctrl("iv_fluids", "IV Fluids", "Text", 0, 3),
            ],
        ),
        group_ctrl(
            "sec_sdm",
            "7. Shared Decision-Making",
            6,
            0,
            [
                obs_ctrl("assessment", "Assessment", "Text", 0, 0),
                obs_ctrl("plan", "Plan", "Text", 0, 1),
                obs_ctrl("initials", "Initials", "Text", 0, 2),
            ],
        ),
    ]

    obs_group_block = group_ctrl(
        "obs_group",
        "Hourly LCG Observation (+ Add Hour)",
        1,
        0,
        hourly_children,
        add_more=True,
    )

    root_group = group_ctrl(
        "root_form",
        form_name,
        0,
        0,
        [header_section, obs_group_block],
        add_more=False,
    )

    form_uuid = str(uuidlib.uuid5(_LCG_FORMS2_NAMESPACE, form_name.lower()))
    form_json: Dict[str, Any] = {
        "name": form_name,
        "uuid": form_uuid,
        "version": "1",
        "formDefVersion": 2.0,
        "defaultLocale": "en",
        "controls": [root_group],
        "translations": {"en": translations_en},
    }
    translations_bundle: Dict[str, Any] = {
        "en": {
            "concepts": {},
            "labels": translations_en,
        }
    }
    return form_json, translations_bundle


def build_lcg_forms2_import_bundle(
    concept_map: Dict[str, Dict[str, str]],
    form_name: str = "WHO Labour Care Guide Tabular",
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Build the exact Bahmni `/implementer-interface` Form Builder import envelope (`{formJson, translations}`)
    for WHO Labour Care Guide, ready for both 1-click REST publish and manual Form Builder import."""
    from backend.modules.concepts.bahmni_tabular_builder import sanitize_forms2_name, wrap_forms2_import_envelope

    safe_name = sanitize_forms2_name(form_name)
    inner_json, _ = build_lcg_forms2_json(concept_map, form_name=safe_name)
    labels_en = dict((inner_json.get("translations") or {}).get("en") or {})
    envelope, trans_bundle = wrap_forms2_import_envelope(inner_json, labels_en)
    return envelope, inner_json, trans_bundle
