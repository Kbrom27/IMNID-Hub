# -*- coding: utf-8 -*-
"""
bahmni_tabular_importer.py
==========================

Dedicated Bahmni 0.93 / OpenMRS 2.1 Tabular Form & Dashboard Importer (CM-17).

Accepts a ZIP archive or folder tree (such as `LCG_bahmni_import.zip` containing
the WHO Labour Care Guide / tabular partograph or any similar Bahmni tabular form
package) and performs an isolated, non-destructive end-to-end import:

  1. Scans `concepts.csv` and `concept_sets.csv` using `bahmni_concept_importer`
     (non-destructive: never modifies existing hospital concepts).
  2. Automatically enables `Allow Decimal` on Numeric concepts with decimal normal
     ranges (e.g., `LCG Temperature` 35.0–37.4 °C) when omitted in CSV.
  3. On Live Apply (`apply=True`), creates concepts/sets via REST API and adds
     detected top-level forms to Bahmni's `All Observation Templates`.
  4. Discovers package-bundled `config/` files (`app_conceptSetUI_snippet.json` /
     `conceptSetUI.json`, `dashboard_snippet.json` / `dashboard.json`, and
     optional `formConditions.js`) — or auto-synthesizes `allowAddMore` and
     `obsToObsFlowSheet`/`flowSheet` table definitions from the imported forms
     when no `config/` snippets are bundled.
  5. Rewrites concept/form references inside the JSON snippets if any concept
     was renamed due to a server clash, then safely and idempotently merges them
     into the hospital's existing `clinical/app.json` and `clinical/dashboard.json`
     (with timestamped backups and strict JSON validation) — without injecting
     unrelated IMNID Maternal/Neonatal configs.

Standard library only (reuses existing `bahmni_concept_importer` and
`bahmni_config_merger` primitives).
"""
from __future__ import annotations

import collections
import copy
import csv
import datetime
import json
import os
import re
import uuid as uuidlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from backend.modules.concepts import bahmni_concept_importer as bci
from backend.modules.concepts.bahmni_config_merger import (
    MERGE_REPORT_HEADER,
    MergeEntry,
    _atomic_write_text,
    _http_get_text,
    _looks_like_html,
    derive_bahmni_config_urls,
    merge_app_json,
    merge_form_conditions_js,
    validate_js_syntax,
)


# ---------------------------------------------------------------------------
# Package config discovery
# ---------------------------------------------------------------------------
@dataclass
class PackageConfigs:
    """Discovered (or synthesized) clinical config payloads from a tabular form package."""

    concept_set_ui: Dict[str, Any] = field(default_factory=dict)
    concept_set_ui_source: str = ""
    dashboard_raw: Optional[Dict[str, Any]] = None
    dashboard_source: str = ""
    form_conditions_text: Optional[str] = None
    form_conditions_source: str = ""
    synthesized_ui: bool = False
    synthesized_dashboard: bool = False


def _read_json_file(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def unwrap_concept_set_ui(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Accept flat `{Concept: {...}}`, `{"conceptSetUI": {...}}`, or `{"config": {"conceptSetUI": {...}}}`."""
    if not isinstance(raw, dict):
        return {}
    if isinstance(raw.get("config"), dict) and isinstance(raw["config"].get("conceptSetUI"), dict):
        return copy.deepcopy(raw["config"]["conceptSetUI"])
    if isinstance(raw.get("conceptSetUI"), dict):
        return copy.deepcopy(raw["conceptSetUI"])
    # Strip top-level metadata keys like "_note"
    return {k: copy.deepcopy(v) for k, v in raw.items() if not str(k).startswith("_") and isinstance(v, dict)}


def _is_dashboard_section_dict(obj: Any) -> bool:
    if not isinstance(obj, dict):
        return False
    return bool(obj.get("type")) and (
        isinstance(obj.get("dashboardConfig"), dict) or isinstance(obj.get("expandedViewConfig"), dict)
    )


def extract_dashboard_sections(
    raw_dashboard: Dict[str, Any],
    table_widget_mode: str = "primary",
) -> Dict[str, Dict[str, Any]]:
    """Extract Bahmni dashboard `sections` entries from a package `dashboard_snippet.json` or `dashboard.json`.

    Supports:
      1. Dual-variant snippet format (like `LCG/config/dashboard_snippet.json`):
         `{"primary_obsToObsFlowSheet": {...}, "fallback_flowSheet_obstime": {...}}`
      2. Direct sections mapping:
         `{"labourCareGuideTable": {"type": "obsToObsFlowSheet", ...}}`
      3. Full Bahmni `dashboard.json`:
         `{"general": {"sections": {"labourCareGuideTable": {...}}}}`
    """
    if not isinstance(raw_dashboard, dict):
        return {}

    mode = (table_widget_mode or "primary").strip().lower()
    if mode not in ("primary", "fallback", "both"):
        mode = "primary"

    # Pattern 1: primary_* / fallback_* variant snippet
    primary_keys = [k for k in raw_dashboard if str(k).lower().startswith("primary") and isinstance(raw_dashboard[k], dict)]
    fallback_keys = [k for k in raw_dashboard if str(k).lower().startswith("fallback") and isinstance(raw_dashboard[k], dict)]

    if primary_keys or fallback_keys:
        selected_blocks: List[Dict[str, Any]] = []
        if mode in ("primary", "both"):
            selected_blocks.extend(raw_dashboard[k] for k in primary_keys)
        if mode in ("fallback", "both"):
            selected_blocks.extend(raw_dashboard[k] for k in fallback_keys)
        if not selected_blocks:
            # Fallback to whichever variant exists
            selected_blocks.extend(raw_dashboard[k] for k in (primary_keys or fallback_keys))

        out: Dict[str, Dict[str, Any]] = {}
        for block in selected_blocks:
            if _is_dashboard_section_dict(block):
                sec_key = _slugify_key(str(block.get("title") or "tabularForm"))
                out[sec_key] = _normalize_dashboard_section(copy.deepcopy(block))
            else:
                for sk, sv in block.items():
                    if not str(sk).startswith("_") and _is_dashboard_section_dict(sv):
                        out[str(sk)] = _normalize_dashboard_section(copy.deepcopy(sv))
        return out

    # Pattern 2: Direct sections dict (or wrapped in {"sections": {...}})
    if isinstance(raw_dashboard.get("sections"), dict):
        direct_from_sections = {
            str(sk): _normalize_dashboard_section(copy.deepcopy(sv))
            for sk, sv in raw_dashboard["sections"].items()
            if not str(sk).startswith("_") and _is_dashboard_section_dict(sv)
        }
        if direct_from_sections:
            return direct_from_sections

    direct: Dict[str, Dict[str, Any]] = {}
    for k, v in raw_dashboard.items():
        if str(k).startswith("_"):
            continue
        if _is_dashboard_section_dict(v):
            direct[str(k)] = _normalize_dashboard_section(copy.deepcopy(v))
    if direct:
        return direct

    # Pattern 3: Full dashboard.json containing tabs -> sections (extract tabular flowsheet widgets)
    extracted: Dict[str, Dict[str, Any]] = {}
    for tab_k, tab_v in raw_dashboard.items():
        if str(tab_k).startswith("_") or not isinstance(tab_v, dict):
            continue
        secs = tab_v.get("sections")
        if not isinstance(secs, dict):
            continue
        for sk, sv in secs.items():
            if _is_dashboard_section_dict(sv):
                stype = str(sv.get("type") or "").lower()
                if stype in ("obstobsflowsheet", "obstoobsflowsheet", "flowsheet", "observationgraph"):
                    extracted[str(sk)] = _normalize_dashboard_section(copy.deepcopy(sv))
    return extracted


def _normalize_dashboard_section(sec: Dict[str, Any]) -> Dict[str, Any]:
    """Fix known Bahmni 0.93 schema incompatibilities on extracted/synthesized flowsheet sections.

    - `flowSheet` (`pivotTable.js`) ONLY accepts `groupBy: "encounters"` or `"visits"`;
      legacy `"obstime"` causes backend 400/broken headers.
    - `obsToObsFlowSheet` defaults `isEditable: true` and ensures `displayType: "Full-Page"`.
    """
    stype = str(sec.get("type") or "").strip()
    stype_low = stype.lower()
    if stype_low == "flowsheet":
        sec.setdefault("displayType", "Full-Page")
        for cfg_k in ("dashboardConfig", "expandedViewConfig"):
            cfg = sec.get(cfg_k)
            if isinstance(cfg, dict):
                gb = str(cfg.get("groupBy") or "").strip().lower()
                if not gb or gb not in ("encounters", "visits"):
                    cfg["groupBy"] = "encounters"
    elif stype_low == "obstoobsflowsheet":
        sec.setdefault("displayType", "Full-Page")
        dcfg = sec.get("dashboardConfig")
        if isinstance(dcfg, dict):
            dcfg.setdefault("isEditable", True)
            if isinstance(dcfg.get("conceptNames"), list) and dcfg.get("groupByConcept"):
                gb_norm = bci.norm(str(dcfg["groupByConcept"]))
                dcfg["conceptNames"] = [
                    cn for cn in dcfg["conceptNames"]
                    if not (isinstance(cn, str) and bci.norm(cn) == gb_norm)
                ]
        ecfg = sec.get("expandedViewConfig")
        if isinstance(ecfg, dict) and isinstance(dcfg, dict):
            if "pivotOn" in dcfg and "pivotOn" not in ecfg:
                ecfg["pivotOn"] = dcfg["pivotOn"]
            ecfg.setdefault("isEditable", True)
            if "conceptNames" not in ecfg and isinstance(dcfg.get("conceptNames"), list):
                ecfg["conceptNames"] = list(dcfg["conceptNames"])
    return sec


def discover_package_configs(folder_root: Path) -> PackageConfigs:
    """Recursively locate `conceptSetUI`, `dashboard`, and `formConditions.js` files inside a package folder."""
    pkgs = PackageConfigs()
    if not folder_root.is_dir():
        return pkgs

    json_files = sorted(folder_root.rglob("*.json"), key=lambda p: (len(p.parts), p.name.lower()))
    js_files = sorted(folder_root.rglob("*.js"), key=lambda p: (len(p.parts), p.name.lower()))

    ui_candidates: List[Path] = []
    dash_candidates: List[Path] = []

    for jf in json_files:
        low = jf.name.lower()
        if "conceptsetui" in low or low == "app.json":
            ui_candidates.append(jf)
        elif "dashboard" in low or "flowsheet" in low:
            dash_candidates.append(jf)

    # Prefer explicit snippet/conceptSetUI over full app.json
    ui_candidates.sort(key=lambda p: (0 if "conceptsetui" in p.name.lower() else 1, len(p.parts)))
    for cand in ui_candidates:
        data = _read_json_file(cand)
        if data:
            unwrapped = unwrap_concept_set_ui(data)
            if unwrapped:
                pkgs.concept_set_ui = unwrapped
                pkgs.concept_set_ui_source = str(cand.relative_to(folder_root)).replace(os.sep, "/")
                break

    dash_candidates.sort(key=lambda p: (0 if "snippet" in p.name.lower() else 1, len(p.parts)))
    for cand in dash_candidates:
        data = _read_json_file(cand)
        if data:
            # Verify it contains at least one dashboard section under primary/fallback/direct/tab
            if extract_dashboard_sections(data, "both"):
                pkgs.dashboard_raw = data
                pkgs.dashboard_source = str(cand.relative_to(folder_root)).replace(os.sep, "/")
                break

    for jsf in js_files:
        if jsf.name.lower() == "formconditions.js":
            try:
                pkgs.form_conditions_text = jsf.read_text(encoding="utf-8-sig")
                pkgs.form_conditions_source = str(jsf.relative_to(folder_root)).replace(os.sep, "/")
                break
            except Exception:
                pass

    return pkgs


# ---------------------------------------------------------------------------
# Auto-inference for decimal numerics & fallback synthesis when config/ absent
# ---------------------------------------------------------------------------
_DECIMAL_NAME_HINTS = (
    "temperature",
    "temp",
    "hours in active",
    "oxytocin",
    "weight",
    "height",
    "bmi",
    "hemoglobin",
    "bilirubin",
    "creatinine",
)


def infer_decimal_numerics(rows: Sequence[bci.Row]) -> List[str]:
    """Set `row.allow_decimal = 'true'` on Numeric concepts that clearly need decimal input when omitted."""
    updated: List[str] = []
    for row in rows:
        if row.kind != "concept" or row.dtype != "Numeric" or row.error:
            continue
        if (row.allow_decimal or "").strip():
            continue
        has_decimal_bound = ("." in (row.high or "")) or ("." in (row.low or ""))
        name_low = (row.name or "").lower()
        has_name_hint = any(h in name_low for h in _DECIMAL_NAME_HINTS)
        if has_decimal_bound or has_name_hint:
            row.allow_decimal = "true"
            updated.append(row.name)
    return updated


def _slugify_key(title: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9]+", title or "")
    if not tokens:
        return "tabularFormTable"
    first = tokens[0].lower()
    rest = "".join(t.capitalize() for t in tokens[1:])
    return (first + rest)[:48]


def _collect_leaf_concepts_in_order(rec: bci.Rec, plan: bci.Plan, visited: Optional[Set[int]] = None) -> List[bci.Rec]:
    if visited is None:
        visited = set()
    c = plan.canon(rec)
    if c.rid in visited:
        return []
    visited.add(c.rid)
    leaves: List[bci.Rec] = []
    for f in c.final_refs:
        if f.rec is None:
            continue
        child = plan.canon(f.rec)
        if child.kind == "set":
            leaves.extend(_collect_leaf_concepts_in_order(child, plan, visited))
        else:
            leaves.append(child)
    return leaves


_TABULAR_WRAP_NS = uuidlib.UUID("c4b18290-6d2f-4e3a-9d12-3f7a8b4c9e02")


def ensure_tabular_row_sets(rows: List[bci.Row]) -> List[str]:
    """Ensure every top-level 1-level flat tabular form in `rows` has an inner repeating
    `<Form> Section` ConvSet so Bahmni 0.93's native `isTabular: true` (`mapTabularObs`)
    can render it as an HTML table inside Consultation -> Observations.

    - Leaves multi-level forms (such as WHO LCG -> LCG Observation, Induction -> Monitoring
      Parameters, PROM chart -> PROM, or any form already wrapped by CM-13 into `<Form> Section`)
      100% untouched.
    - Isolated to CM-17 (does not modify `bahmni_concept_importer.py`).
    """
    set_rows = [r for r in rows if r.kind == "set" and not r.error]
    if not set_rows:
        return []

    set_names_norm = {bci.norm(r.name) for r in set_rows if r.name}
    referenced_as_child: Set[str] = set()
    for sr in set_rows:
        sr_norm = bci.norm(sr.name)
        for ref in sr.refs:
            rn = bci.norm(ref)
            if rn and rn != sr_norm and rn in set_names_norm:
                referenced_as_child.add(rn)

    wrapped_names: List[str] = []
    # Map norm_name -> last index in `rows`
    set_indices_by_norm: Dict[str, List[int]] = collections.defaultdict(list)
    for idx, r in enumerate(rows):
        if r.kind == "set" and not r.error and r.name:
            set_indices_by_norm[bci.norm(r.name)].append(idx)

    insertions: List[Tuple[int, bci.Row]] = []
    for norm_name, idxs in set_indices_by_norm.items():
        if norm_name in referenced_as_child:
            continue
        # Only wrap when this top-level set has NO child set rows
        if len(idxs) > 1:
            # Duplicate-named set (e.g. kick chart -> kick chart): already multi-level
            continue
        form_idx = idxs[0]
        form_row = rows[form_idx]
        if not form_row.refs:
            continue
        has_child_set = any(bci.norm(ref) in set_names_norm and bci.norm(ref) != norm_name for ref in form_row.refs)
        if has_child_set:
            continue

        sec_name = f"{form_row.name} Section"
        sec_norm = bci.norm(sec_name)
        if sec_norm in set_names_norm:
            continue

        sec_uuid = str(uuidlib.uuid5(_TABULAR_WRAP_NS, f"{form_row.uuid or form_row.name}::section"))
        sec_row = bci.Row(
            kind="set",
            folder=form_row.folder,
            file=form_row.file,
            rownum=form_row.rownum,
            order=form_row.order,
            uuid=sec_uuid,
            name=sec_name,
            description=form_row.description,
            cls=form_row.cls or "ConvSet",
            short=(form_row.short or form_row.name),
            dtype="N/A",
            refs=list(form_row.refs),
            is_repeatable_wrapper=True,
        )
        form_row.refs = [sec_name]
        insertions.append((form_idx, sec_row))
        set_names_norm.add(sec_norm)
        wrapped_names.append(sec_name)

    # Insert inner Section rows right before their outer form rows so topological order is preserved
    for offset, (idx, sec_row) in enumerate(sorted(insertions, key=lambda pair: pair[0])):
        rows.insert(idx + offset, sec_row)

    return wrapped_names


def _direct_child_sets(rec: bci.Rec, plan: bci.Plan) -> List[bci.Rec]:
    """Return direct child ConvSets of `rec` (excluding self-references)."""
    c = plan.canon(rec)
    out: List[bci.Rec] = []
    seen: Set[int] = {c.rid}
    for ref in c.final_refs:
        if ref.rec is None:
            continue
        ch = plan.canon(ref.rec)
        if ch.kind == "set" and ch.rid not in seen:
            seen.add(ch.rid)
            out.append(ch)
    return out


def _collect_flat_leaf_child_sets(rec: bci.Rec, plan: bci.Plan, visited: Optional[Set[int]] = None) -> List[bci.Rec]:
    """Return all descendant ConvSets under `rec` whose direct children are ONLY leaf concepts
    (so Bahmni 0.93's native `isTabular: true` renders each as a clean 1-level horizontal table
    instead of stacking multi-field sub-sections inside narrow columns)."""
    if visited is None:
        visited = set()
    c = plan.canon(rec)
    if c.rid in visited:
        return []
    visited.add(c.rid)
    sub_sets = _direct_child_sets(c, plan)
    if not sub_sets:
        return [c]
    flat_sets: List[bci.Rec] = []
    for sub in sub_sets:
        flat_sets.extend(_collect_flat_leaf_child_sets(sub, plan, visited))
    return flat_sets


def _find_repeating_obs_set(form_rec: bci.Rec, plan: bci.Plan) -> Optional[bci.Rec]:
    """Identify the repeating observation child set inside a top-level form (if any)."""
    form_c = plan.canon(form_rec)
    child_sets: List[bci.Rec] = []
    for f in form_c.final_refs:
        if f.rec is not None:
            ch = plan.canon(f.rec)
            if ch.kind == "set" and ch.rid != form_c.rid:
                child_sets.append(ch)
    if not child_sets:
        return None
    # Prefer a child set whose name hints section/observation/monitoring/entry/record OR which contains a Datetime/Date concept
    for ch in child_sets:
        if any(k in ch.final_name.lower() for k in ("section", "observation", "monitoring", "record", "entry", "followup", "follow up", "row")):
            return ch
    for ch in child_sets:
        leaves = _collect_leaf_concepts_in_order(ch, plan)
        if any(lf.dtype in ("Datetime", "Date") for lf in leaves):
            return ch
    return child_sets[-1]


def synthesize_tabular_configs_from_plan(
    plan: bci.Plan,
    need_ui: bool,
    need_dashboard: bool,
    table_widget_mode: str = "primary",
    enable_native_tabular_obs: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """Auto-generate Bahmni `conceptSetUI` (`isTabular` + `allowAddMore` + compact cell `dropdown`)
    and `obsToObsFlowSheet`/`flowSheet` table widgets from imported top-level forms."""
    synth_ui: Dict[str, Any] = {}
    synth_dash: Dict[str, Dict[str, Any]] = {}

    form_recs: List[bci.Rec] = []
    seen_rids: Set[int] = set()
    for r in plan.recs:
        if not r.is_form:
            continue
        c = plan.canon(r)
        if c.rid in seen_rids or c.kind != "set" or c.action not in ("CREATE", "CREATE_RENAMED", "REUSE"):
            continue
        seen_rids.add(c.rid)
        form_recs.append(c)

    mode = (table_widget_mode or "primary").strip().lower()
    if mode not in ("primary", "fallback", "both"):
        mode = "primary"

    for idx, form_rec in enumerate(form_recs):
        rep_set = _find_repeating_obs_set(form_rec, plan)
        target_set = rep_set or form_rec
        leaves = _collect_leaf_concepts_in_order(target_set, plan)
        if not leaves:
            leaves = _collect_leaf_concepts_in_order(form_rec, plan)

        # Deduplicate leaf final names in order
        leaf_names: List[str] = []
        seen_names: Set[str] = set()
        group_by_concept: Optional[str] = None
        for lf in leaves:
            if not lf.final_name:
                continue
            nk = bci.norm(lf.final_name)
            if group_by_concept is None and lf.dtype in ("Datetime", "Date"):
                group_by_concept = lf.final_name
                continue
            if nk not in seen_names:
                seen_names.add(nk)
                leaf_names.append(lf.final_name)

        if need_ui:
            is_child_set = (rep_set is not None and rep_set.rid != form_rec.rid)
            if enable_native_tabular_obs and is_child_set:
                nested_children = _direct_child_sets(target_set, plan)
                if not nested_children:
                    # Flat repeating row set (e.g. PREECLAMPSIA CHART Section, Fluid Balance Chart Section)
                    synth_ui[target_set.final_name] = {"isTabular": True, "allowAddMore": True}
                    tabular_targets = [target_set]
                else:
                    # Hierarchical repeating block (e.g. LCG Observation -> 6 sub-sections):
                    # keep outer block as repeatable `+ Add Section` and make each flat sub-section tabular!
                    synth_ui[target_set.final_name] = {"allowAddMore": True, "isTabular": False}
                    tabular_targets = _collect_flat_leaf_child_sets(target_set, plan)
                    for ft in tabular_targets:
                        if ft.rid != target_set.rid:
                            synth_ui[ft.final_name] = {"isTabular": True}
                for tt in tabular_targets:
                    for lf in _collect_leaf_concepts_in_order(tt, plan):
                        if not lf.final_name:
                            continue
                        cfg_lf = synth_ui.setdefault(lf.final_name, {})
                        cfg_lf["disableAddNotes"] = True
                        if lf.dtype == "Coded" and not any(
                            cfg_lf.get(fl) for fl in ("multiSelect", "autocomplete", "buttonSelect", "dropdown")
                        ):
                            cfg_lf["dropdown"] = True
            else:
                synth_ui[target_set.final_name] = {"allowAddMore": True}
            if group_by_concept:
                synth_ui.setdefault(group_by_concept, {})["required"] = True

        if need_dashboard and leaf_names:
            title = form_rec.row.short or form_rec.final_name
            base_key = _slugify_key(title)
            if mode in ("primary", "both") and group_by_concept:
                synth_dash[f"{base_key}Table"] = _normalize_dashboard_section({
                    "title": title,
                    "type": "obsToObsFlowSheet",
                    "displayType": "Full-Page",
                    "displayOrder": 3 + idx,
                    "dashboardConfig": {
                        "numberOfVisits": 5,
                        "initialCount": 12,
                        "latestCount": 12,
                        "pivotOn": "column",
                        "isEditable": True,
                        "templateName": form_rec.final_name,
                        "groupByConcept": group_by_concept,
                        "conceptNames": leaf_names,
                    },
                    "expandedViewConfig": {
                        "numberOfVisits": 10,
                        "pivotOn": "column",
                        "isEditable": True,
                        "templateName": form_rec.final_name,
                        "groupByConcept": group_by_concept,
                        "conceptNames": leaf_names,
                    },
                })
            if mode in ("fallback", "both") or not group_by_concept:
                synth_dash[f"{base_key}FlowSheet"] = _normalize_dashboard_section({
                    "title": f"{title} (flowsheet)" if mode == "both" and group_by_concept else title,
                    "type": "flowSheet",
                    "displayType": "Full-Page",
                    "displayOrder": 4 + idx,
                    "dashboardConfig": {
                        "numberOfVisits": "5",
                        "latestCount": "12",
                        "groupBy": "encounters",
                        "rowHeading": "Encounter",
                        "obsConcepts": leaf_names,
                    },
                    "expandedViewConfig": {
                        "numberOfVisits": "10",
                        "latestCount": "20",
                        "groupBy": "encounters",
                        "rowHeading": "Encounter",
                        "obsConcepts": leaf_names,
                    },
                })

    return synth_ui, synth_dash


# ---------------------------------------------------------------------------
# Rename-aware config adaptation
# ---------------------------------------------------------------------------
def build_plan_rename_map(plan: Optional[bci.Plan]) -> Dict[str, str]:
    """Map normalized original concept/set name -> final imported/reused name."""
    if plan is None:
        return {}
    mapping: Dict[str, str] = {}
    for r in plan.recs:
        c = plan.canon(r)
        if c.action not in ("CREATE", "CREATE_RENAMED", "REUSE") or not c.final_name:
            continue
        for row in r.rows:
            if row.name:
                mapping.setdefault(bci.norm(row.name), c.final_name)
        mapping[bci.norm(c.name)] = c.final_name
        mapping[bci.norm(c.final_name)] = c.final_name
    return mapping


def _remap_name(name: str, rename_map: Dict[str, str], report: List[List[str]], context: str) -> str:
    if not name or not rename_map:
        return name
    mapped = rename_map.get(bci.norm(name))
    if mapped and mapped != name:
        report.append([context, name, mapped, "RENAMED"])
        return mapped
    if mapped:
        report.append([context, name, mapped, "UNCHANGED"])
    return name


def adapt_concept_set_ui(
    ui_map: Dict[str, Any],
    rename_map: Dict[str, str],
    report: List[List[str]],
) -> Dict[str, Any]:
    adapted: Dict[str, Any] = {}
    for k, v in ui_map.items():
        new_k = _remap_name(str(k), rename_map, report, "conceptSetUI")
        adapted[new_k] = copy.deepcopy(v)
    return adapted


def adapt_dashboard_sections(
    sections: Dict[str, Dict[str, Any]],
    rename_map: Dict[str, str],
    report: List[List[str]],
) -> Dict[str, Dict[str, Any]]:
    adapted: Dict[str, Dict[str, Any]] = {}
    for sec_key, sec_val in sections.items():
        sec = copy.deepcopy(sec_val)
        for cfg_key in ("dashboardConfig", "expandedViewConfig"):
            cfg = sec.get(cfg_key)
            if not isinstance(cfg, dict):
                continue
            for single_field in ("templateName", "groupByConcept"):
                if isinstance(cfg.get(single_field), str) and cfg[single_field].strip():
                    cfg[single_field] = _remap_name(
                        cfg[single_field], rename_map, report, f"dashboard.{sec_key}.{cfg_key}.{single_field}"
                    )
            for list_field in ("conceptNames", "obsConcepts"):
                if isinstance(cfg.get(list_field), list):
                    cfg[list_field] = [
                        _remap_name(str(item), rename_map, report, f"dashboard.{sec_key}.{cfg_key}.{list_field}")
                        if isinstance(item, str)
                        else item
                        for item in cfg[list_field]
                    ]
        adapted[sec_key] = sec
    return adapted


# ---------------------------------------------------------------------------
# Fetching & merging Bahmni `clinical/dashboard.json`
# ---------------------------------------------------------------------------
def fetch_live_bahmni_dashboard(
    base_url: str,
    timeout: int = 15,
    insecure: bool = True,
) -> Tuple[Optional[str], Optional[str], List[str]]:
    """Fetch existing `clinical/dashboard.json` over HTTP(S) from a Bahmni server."""
    candidates = derive_bahmni_config_urls(base_url)
    if not candidates:
        return None, None, ["No valid Bahmni server URL provided for dashboard.json fetch."]

    warnings: List[str] = []
    last_errors: List[str] = []
    for cfg_base in candidates:
        dash_url = f"{cfg_base}/dashboard.json"
        dash_text, err = _http_get_text(dash_url, timeout=timeout, insecure=insecure)
        if dash_text is not None:
            if _looks_like_html(dash_text):
                err = f"Received HTML instead of JSON from {dash_url}"
                dash_text = None
            else:
                try:
                    parsed = json.loads(dash_text)
                    if not isinstance(parsed, dict):
                        err = f"Unexpected non-object JSON in {dash_url}"
                        dash_text = None
                except json.JSONDecodeError as exc:
                    err = f"Invalid JSON in {dash_url}: {exc}"
                    dash_text = None
        if dash_text is not None:
            return dash_text, cfg_base, warnings
        if err:
            last_errors.append(err)

    warnings.extend(last_errors or [f"Unable to fetch dashboard.json from {base_url}"])
    return None, None, warnings


def _find_default_dashboard_tab_key(dash_data: Dict[str, Any]) -> str:
    """Locate Bahmni's default Patient Dashboard tab (usually 'general')."""
    if isinstance(dash_data.get("general"), dict):
        return "general"
    for k, v in dash_data.items():
        if isinstance(v, dict) and v.get("displayByDefault") is True:
            return str(k)
    for k, v in dash_data.items():
        if isinstance(v, dict) and isinstance(v.get("sections"), dict):
            return str(k)
    return "general"


def remove_dashboard_sections(
    existing_dashboard_text: str,
    section_keys: Sequence[str],
) -> Tuple[Optional[str], List[MergeEntry], int]:
    """Remove previously injected CM-17 sections from `dashboard.json` when switching to
    `observations` (inside Consultation -> Observations only) mode.

    Returns `(updated_json_or_None_if_unchanged, entries, removed_count)`.
    Removes any non-general tab whose `sections` becomes completely empty.
    """
    dash_data = json.loads((existing_dashboard_text or "{}").lstrip("\ufeff"))
    if not isinstance(dash_data, dict):
        return None, [], 0
    targets = {str(k) for k in (section_keys or []) if k}
    if not targets:
        return None, [], 0

    removed = 0
    entries: List[MergeEntry] = []
    empty_tabs: List[str] = []
    default_tab = _find_default_dashboard_tab_key(dash_data)

    for tab_k, tab_v in list(dash_data.items()):
        if not isinstance(tab_v, dict):
            continue
        secs = tab_v.get("sections")
        if not isinstance(secs, dict):
            continue
        for sk in list(secs.keys()):
            if sk in targets:
                del secs[sk]
                removed += 1
                entries.append(
                    MergeEntry(
                        file="dashboard.json",
                        key=f"{tab_k}.sections.{sk}",
                        action="REMOVED",
                        detail="Moved inside Consultation -> Observations only",
                    )
                )
        if removed > 0 and tab_k != default_tab and len(secs) == 0:
            empty_tabs.append(tab_k)

    for etk in empty_tabs:
        del dash_data[etk]
        entries.append(
            MergeEntry(
                file="dashboard.json",
                key=etk,
                action="REMOVED",
                detail="Removed empty external dashboard tab",
            )
        )

    if removed == 0:
        return None, [], 0

    out_text = json.dumps(dash_data, indent=4, ensure_ascii=False) + "\n"
    json.loads(out_text)
    return out_text, entries, removed


def merge_dashboard_json(
    existing_dashboard_text: str,
    new_sections: Dict[str, Dict[str, Any]],
    tab_placement: str = "general",
    dedicated_tab_key: Optional[str] = None,
    dedicated_tab_title: Optional[str] = None,
) -> Tuple[str, List[MergeEntry], Dict[str, int]]:
    """Safely and idempotently merge tabular dashboard sections into Bahmni `clinical/dashboard.json`.

    `tab_placement`:
      - `"general"` (default): adds/updates sections inside the default Patient Dashboard tab (`general.sections`).
      - `"dedicated"`: creates/updates a dedicated Patient Dashboard tab containing the tabular section(s).
      - `"both"`: adds/updates in BOTH the default General tab and a dedicated tab.
    """
    dash_data = json.loads((existing_dashboard_text or "{}").lstrip("\ufeff"))
    if not isinstance(dash_data, dict):
        raise ValueError("Existing dashboard.json must be a JSON object.")
    if not isinstance(new_sections, dict) or not new_sections:
        raise ValueError("No dashboard sections to merge.")

    placement = (tab_placement or "general").strip().lower()
    if placement not in ("general", "dedicated", "both"):
        placement = "general"

    entries: List[MergeEntry] = []
    added = 0
    updated = 0
    unchanged = 0
    tabs_touched: List[str] = []

    def _apply_to_tab(tab_key: str, ensure_title: Optional[str] = None, make_visible_by_default: bool = False) -> None:
        nonlocal added, updated, unchanged
        if tab_key not in dash_data or not isinstance(dash_data.get(tab_key), dict):
            max_order = max(
                (
                    int(v["displayOrder"])
                    for v in dash_data.values()
                    if isinstance(v, dict) and isinstance(v.get("displayOrder"), (int, float))
                ),
                default=0,
            )
            title = ensure_title or tab_key
            dash_data[tab_key] = {
                "dashboardName": title,
                "translationKey": title,
                "title": title,
                "displayByDefault": True if make_visible_by_default else True,
                "displayOrder": max_order + 1,
                "maxRecentlyViewedPatients": 10,
                "sections": {},
            }
        tab_obj = dash_data[tab_key]
        if make_visible_by_default and not tab_obj.get("displayByDefault"):
            tab_obj["displayByDefault"] = True
        sections = tab_obj.setdefault("sections", {})
        if not isinstance(sections, dict):
            raise ValueError(f"dashboard.json tab '{tab_key}.sections' is not a JSON object.")
        tabs_touched.append(tab_key)

        for sec_key, sec_val in new_sections.items():
            if sec_key not in sections:
                sections[sec_key] = copy.deepcopy(sec_val)
                added += 1
                entries.append(
                    MergeEntry(
                        file="dashboard.json",
                        key=f"{tab_key}.sections.{sec_key}",
                        action="ADDED",
                        detail=f"type={sec_val.get('type', '')}, title={sec_val.get('title', '')}",
                    )
                )
            elif sections[sec_key] == sec_val:
                unchanged += 1
                entries.append(
                    MergeEntry(
                        file="dashboard.json",
                        key=f"{tab_key}.sections.{sec_key}",
                        action="UNCHANGED",
                        detail="Already identical in existing dashboard.json",
                    )
                )
            else:
                sections[sec_key] = copy.deepcopy(sec_val)
                updated += 1
                entries.append(
                    MergeEntry(
                        file="dashboard.json",
                        key=f"{tab_key}.sections.{sec_key}",
                        action="MERGED_EXISTING",
                        detail=f"Updated section definition (type={sec_val.get('type', '')})",
                    )
                )

    if placement in ("general", "both"):
        default_tab = _find_default_dashboard_tab_key(dash_data)
        _apply_to_tab(default_tab)

    if placement in ("dedicated", "both"):
        first_sec = next(iter(new_sections.values()))
        eff_title = (dedicated_tab_title or "").strip() or str(first_sec.get("title") or "Tabular Form")
        eff_key = (dedicated_tab_key or "").strip() or _slugify_key(eff_title)
        # Avoid colliding with default tab when placement == "both"
        if placement == "both" and eff_key == _find_default_dashboard_tab_key(dash_data):
            eff_key = f"{eff_key}Tab"
        _apply_to_tab(eff_key, ensure_title=eff_title, make_visible_by_default=True)

    out_text = json.dumps(dash_data, indent=4, ensure_ascii=False) + "\n"
    json.loads(out_text)  # strict re-validation

    stats = {
        "added": added,
        "updated": updated,
        "unchanged": unchanged,
        "tabs_count": len(set(tabs_touched)),
        "sections_applied": len(new_sections),
    }
    return out_text, entries, stats


# ---------------------------------------------------------------------------
# End-to-end Tabular Importer Execution (CM-17)
# ---------------------------------------------------------------------------
@dataclass
class TabularImportResult:
    exit_code: int = 0
    stop_msg: str = ""
    counts: Dict[str, int] = field(default_factory=dict)
    created: int = 0
    already: int = 0
    failed: int = 0
    skipped: int = 0
    obs_tpl_summary: Optional[str] = None
    decimal_inferred: List[str] = field(default_factory=list)
    adapted_ui_path: Optional[str] = None
    adapted_dashboard_path: Optional[str] = None
    adapted_fc_path: Optional[str] = None
    merged_app_path: Optional[str] = None
    merged_dashboard_path: Optional[str] = None
    merged_fc_path: Optional[str] = None
    backup_app_path: Optional[str] = None
    backup_dashboard_path: Optional[str] = None
    backup_fc_path: Optional[str] = None
    lcg_html_path: Optional[str] = None
    lcg_custom_js_path: Optional[str] = None
    lcg_custom_js_backup_path: Optional[str] = None
    tabular_html_path: Optional[str] = None
    custom_control_js_path: Optional[str] = None
    forms2_json_path: Optional[str] = None
    forms2_translations_path: Optional[str] = None
    forms2_import_paths: List[str] = field(default_factory=list)
    forms2_publish_results: List[Dict[str, Any]] = field(default_factory=list)
    wrapped_row_sets: List[str] = field(default_factory=list)
    merge_report_path: Optional[str] = None
    summary_path: Optional[str] = None
    warnings: List[str] = field(default_factory=list)


def run_tabular_import(
    folder: str,
    out_dir: str,
    export_csv: Optional[str] = None,
    url: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
    apply: bool = False,
    config_only: bool = False,
    add_to_obs_templates: bool = True,
    auto_allow_decimal: bool = True,
    strict_set_check: bool = False,
    table_widget_mode: str = "primary",
    dashboard_tab_placement: str = "general",
    dedicated_tab_title: Optional[str] = None,
    enable_native_tabular_obs: bool = True,
    publish_forms2: bool = True,
    delay_ms: int = 200,
    batch_size: int = 100,
    batch_pause_s: float = 5.0,
    max_latency_ms: Optional[int] = None,
    insecure: bool = True,
    existing_app_text: Optional[str] = None,
    existing_dashboard_text: Optional[str] = None,
    existing_fc_text: Optional[str] = None,
    existing_custom_control_js: Optional[str] = None,
    config_source_description: str = "",
    state_file: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
    cancel_fn: Optional[Callable[[], bool]] = None,
) -> TabularImportResult:
    """Execute the isolated CM-17 Tabular Form & Dashboard Import pipeline."""

    def _log(msg: str) -> None:
        if log_fn:
            log_fn(msg)

    res = TabularImportResult()
    os.makedirs(out_dir, exist_ok=True)
    config_dir = os.path.join(out_dir, "config")
    merged_dir = os.path.join(config_dir, "merged")
    backup_dir = os.path.join(config_dir, "backup")
    os.makedirs(config_dir, exist_ok=True)

    folder_path = Path(folder)
    if not folder_path.is_dir():
        raise ValueError(f"Tabular import folder not found: {folder}")

    # 1. Discover package-bundled config snippets (if any)
    _log(f"Scanning tabular package: {folder_path} ...")
    pkg_cfgs = discover_package_configs(folder_path)
    if pkg_cfgs.concept_set_ui:
        _log(
            f"  Found package conceptSetUI config: {pkg_cfgs.concept_set_ui_source} "
            f"({len(pkg_cfgs.concept_set_ui)} entry/entries)"
        )
    if pkg_cfgs.dashboard_raw:
        _log(f"  Found package dashboard table config: {pkg_cfgs.dashboard_source}")
    if pkg_cfgs.form_conditions_text:
        _log(f"  Found package formConditions.js: {pkg_cfgs.form_conditions_source}")

    # 2. Concept Planning & REST Creation (skipped when config_only=True)
    plan: Optional[bci.Plan] = None
    exec_res: Optional[bci.ExecResult] = None
    exec_logs: List[Dict[str, str]] = []
    api: Optional[bci.ApiClient] = None
    export: Optional[bci.ServerExport] = None
    state_path = state_file or os.path.join(out_dir, "import_state.jsonl")
    state = bci.State(state_path)

    prev_say = bci.SAY_HOOK
    prev_cancel = bci.CANCEL_HOOK
    bci.SAY_HOOK = _log
    bci.CANCEL_HOOK = cancel_fn
    try:
        if not config_only:
            if export_csv and os.path.isfile(export_csv):
                _log(f"Reading server concept snapshot: {export_csv} ...")
                export = bci.ServerExport.load(export_csv)
                _log(
                    f"  Loaded {len(export.entries)} server concepts "
                    f"({export.duplicate_uuid_rows} duplicate-UUID rows ignored)"
                )
            else:
                export = bci.ServerExport()
                warn = (
                    "No Server Concepts Snapshot CSV was supplied — planning against an empty snapshot "
                    "(any existing server name collisions will auto-replan on Live Apply)."
                )
                _log(f"  WARNING: {warn}")
                res.warnings.append(warn)

            notes: List[Dict[str, str]] = []
            rows = bci.scan_folder(str(folder_path), notes)
            _log(f"  Scanned {len(rows)} concept/set row(s) across {len({r.file for r in rows})} CSV file(s)")
            for n in notes:
                if n.get("kind") != "blank_row":
                    _log(f"  WARNING: {n.get('kind')}: {n.get('file')} {n.get('detail', '')}")

            if not rows:
                raise ValueError(
                    "No concepts.csv or concept_sets.csv files were found inside the uploaded ZIP/folder."
                )

            wrapped = ensure_tabular_row_sets(rows)
            if wrapped:
                res.wrapped_row_sets = wrapped
                _log(
                    f"  Auto-wrapped {len(wrapped)} flat tabular form(s) into inner repeating row set(s) "
                    f"for native Bahmni table entry: {', '.join(wrapped)}"
                )

            if auto_allow_decimal:
                inferred = infer_decimal_numerics(rows)
                if inferred:
                    res.decimal_inferred = inferred
                    _log(
                        f"  Auto-enabled Allow Decimal on {len(inferred)} numeric concept(s): "
                        + ", ".join(inferred[:10])
                        + (f" (+{len(inferred) - 10} more)" if len(inferred) > 10 else "")
                    )

            maps: Dict[str, Dict[str, str]] = {}
            if url:
                eff_max_latency_ms = bci.resolve_max_latency_ms(max_latency_ms, len(export.entries))
                _log(
                    f"Adaptive latency brake: {eff_max_latency_ms} ms "
                    f"({'custom' if (max_latency_ms and max_latency_ms > 0) else 'auto-scaled'} "
                    f"for {len(export.entries):,} server concepts; base delay {delay_ms} ms)"
                )
                api = bci.ApiClient(
                    url,
                    user or "",
                    password or "",
                    delay_ms=delay_ms,
                    max_latency_ms=eff_max_latency_ms,
                    insecure=insecure,
                )
                try:
                    _log("Running OpenMRS pre-flight check ...")
                    maps = api.preflight()
                    _log(
                        f"  Server reachable ({api.base}); "
                        f"{len(maps['datatypes'])} datatypes, {len(maps['classes'])} classes cached"
                    )
                except (bci.StopRun, bci.RequestFailed) as exc:
                    res.stop_msg = str(exc)
                    res.exit_code = 2
                    _log(f"ERROR: {res.stop_msg}")
                    return res

            live = bci.LiveReads(api.fetch_concept if api else None, 1000)
            extra_taken: Set[str] = set()

            for _attempt in range(bci.MAX_REPLANS):
                if cancel_fn and cancel_fn():
                    res.stop_msg = "Job canceled by user."
                    res.exit_code = 2
                    break
                _log("Planning tabular concepts & sets ...")
                plan = bci.Plan(rows, export, live, strict_set_check, extra_taken)
                bci.write_reports(plan, out_dir, exec_logs)
                if not apply:
                    break
                if api is None:
                    res.stop_msg = "Live Apply requires a valid Bahmni/OpenMRS server URL and credentials."
                    res.exit_code = 2
                    break
                _log(f"Creating {len(plan.execution_order())} concept(s)/set(s) via REST API ...")
                try:
                    exec_res = bci.execute_api(plan, api, state, maps, batch_size, batch_pause_s)
                except bci.StopRun as exc:
                    res.stop_msg = str(exc)
                    res.exit_code = 2
                    _log(f"STOPPED: {res.stop_msg}")
                    break
                exec_logs.extend(exec_res.logs)
                if exec_res.replan_name:
                    extra_taken.add(exec_res.replan_name)
                    continue
                break

            if plan is not None:
                res.counts = plan.counts()
                if exec_res is not None:
                    res.created = exec_res.created
                    res.already = exec_res.already
                    res.failed = len(exec_res.failed)
                    res.skipped = len(exec_res.skipped)

                if add_to_obs_templates and not res.stop_msg:
                    try:
                        res.obs_tpl_summary = bci.register_forms_in_obs_templates(
                            plan=plan,
                            export=export,
                            api=api,
                            apply=apply,
                            mode="api",
                            exec_logs=exec_logs,
                        )
                        if res.obs_tpl_summary:
                            _log(res.obs_tpl_summary)
                    except Exception as obs_exc:  # noqa: BLE001
                        res.obs_tpl_summary = f"WARNING: could not update 'All Observation Templates': {obs_exc}"
                        _log(res.obs_tpl_summary)

                bci.write_reports(plan, out_dir, exec_logs)
        else:
            _log("Config / Table View Only mode: skipping concept creation and All Observation Templates.")
    finally:
        if api is not None:
            api.close()
        bci.SAY_HOOK = prev_say
        bci.CANCEL_HOOK = prev_cancel

    # 3. Extract / synthesize & rename-adapt tabular config snippets
    mode_norm = (table_widget_mode or "primary").strip().lower()
    want_interactive_html = mode_norm in ("interactive_html", "interactive_both")
    std_widget_mode = "primary" if mode_norm == "interactive_both" else (
        "primary" if mode_norm == "interactive_html" else mode_norm
    )

    from backend.modules.concepts.bahmni_lcg_builder import (
        LCG_CONCEPT_DEFAULTS,
        build_lcg_custom_dashboard_section,
        build_lcg_forms2_import_bundle,
        build_lcg_forms2_json,
        is_lcg_package,
        merge_custom_control_js,
        render_lcg_html_template,
        resolve_lcg_concept_map,
    )
    from backend.modules.concepts.bahmni_tabular_builder import (
        build_generic_forms2_bundle,
        build_generic_tabular_dashboard_section,
        build_generic_tabular_schema_from_live_tree,
        build_generic_tabular_schema_from_plan,
        fetch_live_concept_uuid_map,
        fetch_live_form_tree,
        merge_tabular_custom_control_js,
        publish_forms2_to_bahmni,
        render_generic_tabular_html_template,
        sanitize_forms2_name,
    )

    # Detect structure in BOTH Full Import and Config-Only modes (build lightweight offline struct_plan if config_only)
    pkg_concept_names: List[str] = list(pkg_cfgs.concept_set_ui.keys())
    struct_plan: Optional[bci.Plan] = plan
    if struct_plan is None:
        try:
            scan_notes: List[Dict[str, str]] = []
            scanned_rows = bci.scan_folder(str(folder_path), scan_notes)
            if scanned_rows:
                ensure_tabular_row_sets(scanned_rows)
                if auto_allow_decimal:
                    infer_decimal_numerics(scanned_rows)
                pkg_concept_names.extend(r.name for r in scanned_rows if getattr(r, "name", None))
                prev_s2 = bci.SAY_HOOK
                bci.SAY_HOOK = None
                try:
                    struct_plan = bci.Plan(scanned_rows, bci.ServerExport(), bci.LiveReads(None, 0), False, set())
                finally:
                    bci.SAY_HOOK = prev_s2
        except Exception:
            struct_plan = None

    lcg_detected = is_lcg_package(plan=struct_plan, concept_names=pkg_concept_names)

    dashboard_sections: Dict[str, Dict[str, Any]] = {}
    if not want_interactive_html or mode_norm == "interactive_both":
        if pkg_cfgs.dashboard_raw:
            dashboard_sections = extract_dashboard_sections(pkg_cfgs.dashboard_raw, std_widget_mode)

    concept_set_ui: Dict[str, Any] = dict(pkg_cfgs.concept_set_ui)

    if struct_plan is not None and (not concept_set_ui or (not dashboard_sections and (not want_interactive_html or mode_norm == "interactive_both"))):
        synth_ui, synth_dash = synthesize_tabular_configs_from_plan(
            struct_plan,
            need_ui=not concept_set_ui,
            need_dashboard=not dashboard_sections and (not want_interactive_html or mode_norm == "interactive_both"),
            table_widget_mode=std_widget_mode,
            enable_native_tabular_obs=enable_native_tabular_obs,
        )
        if not concept_set_ui and synth_ui:
            concept_set_ui = synth_ui
            pkg_cfgs.synthesized_ui = True
            _log(f"Auto-synthesized conceptSetUI ({len(concept_set_ui)} entries) from form structure.")
        if not dashboard_sections and synth_dash:
            dashboard_sections = synth_dash
            pkg_cfgs.synthesized_dashboard = True
            _log(
                f"Auto-synthesized {len(dashboard_sections)} dashboard table section(s) "
                f"({', '.join(dashboard_sections.keys())}) from form structure."
            )

    rename_map = build_plan_rename_map(plan)
    rewrite_report_rows: List[List[str]] = []

    adapted_ui = adapt_concept_set_ui(concept_set_ui, rename_map, rewrite_report_rows) if concept_set_ui else {}
    adapted_dashboard = (
        adapt_dashboard_sections(dashboard_sections, rename_map, rewrite_report_rows)
        if dashboard_sections
        else {}
    )

    # Upgrade child repeating sets in conceptSetUI with Bahmni 0.93's native `isTabular: true`
    # - Flat repeating child sets (only leaf children) get `isTabular: True, allowAddMore: True`.
    # - Nested repeating child sets (like LCG Observation -> 6 sub-sections) keep `allowAddMore: True, isTabular: False`
    #   and place `isTabular: True` on each flat leaf sub-section instead so sub-forms never stack in skinny columns!
    # - All leaf cells inside tabular rows get `disableAddNotes: True` (+ compact `dropdown: True` on Coded leaves).
    if enable_native_tabular_obs and struct_plan is not None:
        flat_repeating_names: Set[str] = set()
        nested_repeating_names: Set[str] = set()
        flat_subsection_names: Set[str] = set()
        tabular_leaf_entries: List[Tuple[str, str]] = []  # (final_name, dtype)
        seen_fids: Set[int] = set()
        for r in struct_plan.recs:
            if not r.is_form:
                continue
            fc = struct_plan.canon(r)
            if fc.rid in seen_fids or fc.kind != "set":
                continue
            seen_fids.add(fc.rid)
            rep_s = _find_repeating_obs_set(fc, struct_plan)
            if rep_s is not None and rep_s.rid != fc.rid:
                final_rep = rename_map.get(bci.norm(rep_s.final_name), rep_s.final_name)
                nested_kids = _direct_child_sets(rep_s, struct_plan)
                if not nested_kids:
                    flat_repeating_names.add(final_rep)
                    tab_targets = [rep_s]
                else:
                    nested_repeating_names.add(final_rep)
                    tab_targets = [
                        ft for ft in _collect_flat_leaf_child_sets(rep_s, struct_plan)
                        if ft.rid != rep_s.rid
                    ]
                    for ft in tab_targets:
                        flat_subsection_names.add(rename_map.get(bci.norm(ft.final_name), ft.final_name))
                for tt in tab_targets:
                    for lf in _collect_leaf_concepts_in_order(tt, struct_plan):
                        if lf.final_name:
                            tabular_leaf_entries.append((
                                rename_map.get(bci.norm(lf.final_name), lf.final_name),
                                str(lf.dtype or ""),
                            ))

        for rep_nm in flat_repeating_names:
            cur_cfg = adapted_ui.get(rep_nm)
            if isinstance(cur_cfg, dict):
                cur_cfg["isTabular"] = True
                cur_cfg.setdefault("allowAddMore", True)
            else:
                adapted_ui[rep_nm] = {"isTabular": True, "allowAddMore": True}

        for nested_nm in nested_repeating_names:
            cur_cfg = adapted_ui.get(nested_nm)
            if isinstance(cur_cfg, dict):
                cur_cfg["allowAddMore"] = True
                cur_cfg["isTabular"] = False
            else:
                adapted_ui[nested_nm] = {"allowAddMore": True, "isTabular": False}

        for sub_nm in flat_subsection_names:
            cur_sub = adapted_ui.get(sub_nm)
            if isinstance(cur_sub, dict):
                cur_sub["isTabular"] = True
            else:
                adapted_ui[sub_nm] = {"isTabular": True}

        for leaf_nm, leaf_dt in tabular_leaf_entries:
            cur_c = adapted_ui.get(leaf_nm)
            if cur_c is None:
                cur_c = {}
                adapted_ui[leaf_nm] = cur_c
            if isinstance(cur_c, dict):
                cur_c["disableAddNotes"] = True
                if leaf_dt == "Coded" and not any(
                    cur_c.get(flag) for flag in ("multiSelect", "autocomplete", "buttonSelect", "dropdown")
                ):
                    cur_c["dropdown"] = True

    # 3b. Generate Interactive HTML/JS Custom Display Control + Valid Forms 2.0 Bundles (for BOTH WHO LCG & ALL Other Tabular Forms!)
    cdc_dir = os.path.join(config_dir, "customDisplayControl")
    cdc_views_dir = os.path.join(cdc_dir, "views")
    cdc_js_dir = os.path.join(cdc_dir, "js")
    forms2_dir = os.path.join(config_dir, "forms2")
    running_cdc_js = existing_custom_control_js

    def _backup_existing_cdc_once() -> None:
        if existing_custom_control_js is not None and not res.lcg_custom_js_backup_path:
            os.makedirs(backup_dir, exist_ok=True)
            b_cdc = os.path.join(backup_dir, "customControl.js")
            _atomic_write_text(b_cdc, existing_custom_control_js)
            res.lcg_custom_js_backup_path = b_cdc

    lcg_concept_map: Optional[Dict[str, Dict[str, str]]] = None
    if lcg_detected:
        live_lcg_uuids: Dict[str, Tuple[str, str]] = {}
        if url:
            try:
                root_nm = rename_map.get(bci.norm(LCG_CONCEPT_DEFAULTS["root_form"]["name"]), LCG_CONCEPT_DEFAULTS["root_form"]["name"])
                live_lcg_uuids = fetch_live_concept_uuid_map(
                    url,
                    user or "",
                    password or "",
                    [m["name"] for m in LCG_CONCEPT_DEFAULTS.values()],
                    root_form_name=root_nm,
                    insecure=insecure,
                )
                if live_lcg_uuids:
                    _log(f"Resolved {len(live_lcg_uuids)} live OpenMRS concept UUID(s) for WHO Labour Care Guide.")
            except Exception as lu_exc:  # noqa: BLE001
                _log(f"NOTE: Could not resolve live LCG UUIDs ({lu_exc}); using package/plan UUIDs + runtime fallback.")

        lcg_concept_map = resolve_lcg_concept_map(plan=plan or struct_plan, rename_map=rename_map, live_uuid_map=live_lcg_uuids)

        # Generate valid Bahmni Forms 2.0 JSON (both inner schema & Form Builder import envelope)
        os.makedirs(forms2_dir, exist_ok=True)
        f2_json, f2_trans = build_lcg_forms2_json(lcg_concept_map)
        f2_envelope, _, _ = build_lcg_forms2_import_bundle(lcg_concept_map)
        f2_path = os.path.join(forms2_dir, "WHO_Labour_Care_Guide_Form2.json")
        f2_imp_path = os.path.join(forms2_dir, "WHO_Labour_Care_Guide_Form2_Import.json")
        f2_tr_path = os.path.join(forms2_dir, "WHO_Labour_Care_Guide_translations_en.json")
        _atomic_write_text(f2_path, json.dumps(f2_json, indent=2, ensure_ascii=False) + "\n")
        _atomic_write_text(f2_imp_path, json.dumps(f2_envelope, indent=2, ensure_ascii=False) + "\n")
        _atomic_write_text(f2_tr_path, json.dumps(f2_trans, indent=2, ensure_ascii=False) + "\n")
        res.forms2_json_path = f2_path
        res.forms2_translations_path = f2_tr_path
        res.forms2_import_paths.append(f2_imp_path)
        _log(
            "Generated Bahmni Forms 2.0 bundle (config/forms2/WHO_Labour_Care_Guide_Form2_Import.json) "
            "— directly importable in /implementer-interface Form Builder."
        )

        if apply and publish_forms2 and url and res.exit_code != 2:
            pub = publish_forms2_to_bahmni(url, user or "", password or "", f2_envelope, insecure=insecure, log_fn=_log)
            res.forms2_publish_results.append(pub)
            if not pub.get("published") and pub.get("reason"):
                _log(f"NOTE (Forms 2.0 auto-publish): {pub['reason']}")

        if want_interactive_html:
            os.makedirs(cdc_views_dir, exist_ok=True)
            os.makedirs(cdc_js_dir, exist_ok=True)

            html_path = os.path.join(cdc_views_dir, "whoLabourCareGuide.html")
            _atomic_write_text(html_path, render_lcg_html_template())
            res.lcg_html_path = html_path

            _backup_existing_cdc_once()
            merged_cdc_js, cdc_action = merge_custom_control_js(running_cdc_js, lcg_concept_map)
            running_cdc_js = merged_cdc_js
            js_path = os.path.join(cdc_js_dir, "customControl.js")
            _atomic_write_text(js_path, merged_cdc_js)
            js_err = validate_js_syntax(js_path)
            if js_err:
                raise ValueError(f"Generated customControl.js failed JS syntax validation: {js_err}")
            res.lcg_custom_js_path = js_path
            res.custom_control_js_path = js_path
            _log(
                f"Prepared Interactive WHO LCG Custom Display Control "
                f"(embedded template + views/whoLabourCareGuide.html + js/customControl.js [{cdc_action}])."
            )

            custom_sec = build_lcg_custom_dashboard_section(
                lcg_concept_map,
                title=(dedicated_tab_title or "").strip() or "WHO Labour Care Guide",
                display_order=3,
            )
            # Place Interactive HTML section first (plus obsToObsFlowSheet if interactive_both)
            combined_dash = dict(custom_sec)
            combined_dash.update(adapted_dashboard)
            adapted_dashboard = combined_dash
    else:
        # Generalized Tabular Form pipeline for ALL other tabular forms (Preeclampsia, APH, DM, TOLAC, CPAP, etc.)
        generic_schemas: List[Dict[str, Any]] = []
        if struct_plan is not None:
            req_names = {k for k, v in adapted_ui.items() if isinstance(v, dict) and v.get("required")}
            seen_gids: Set[int] = set()
            for r in struct_plan.recs:
                if not r.is_form:
                    continue
                fc = struct_plan.canon(r)
                if fc.rid in seen_gids or fc.kind != "set" or fc.action not in ("CREATE", "CREATE_RENAMED", "REUSE"):
                    continue
                seen_gids.add(fc.rid)
                rep_s = _find_repeating_obs_set(fc, struct_plan) or fc
                final_form_name = rename_map.get(bci.norm(fc.final_name), fc.final_name)

                schema: Optional[Dict[str, Any]] = None
                if config_only and url:
                    try:
                        live_tree = fetch_live_form_tree(url, user or "", password or "", final_form_name, insecure=insecure)
                        if live_tree:
                            schema = build_generic_tabular_schema_from_live_tree(
                                live_tree,
                                preferred_row_set_name=rename_map.get(bci.norm(rep_s.final_name), rep_s.final_name),
                                required_names=req_names,
                            )
                            _log(
                                f"Resolved live OpenMRS hierarchy for '{final_form_name}' "
                                f"(row set='{schema.get('rowSetName')}', {len(schema.get('columns') or [])} columns)."
                            )
                    except Exception as lt_exc:  # noqa: BLE001
                        _log(f"NOTE: Could not fetch live hierarchy for '{final_form_name}' ({lt_exc}); using package CSV schema.")

                if schema is None:
                    live_uuids: Dict[str, Tuple[str, str]] = {}
                    if url:
                        try:
                            leaf_nms = [lf.final_name for lf in _collect_leaf_concepts_in_order(fc, struct_plan) if lf.final_name]
                            live_uuids = fetch_live_concept_uuid_map(
                                url,
                                user or "",
                                password or "",
                                [final_form_name, rep_s.final_name] + leaf_nms,
                                root_form_name=final_form_name,
                                insecure=insecure,
                            )
                        except Exception:
                            live_uuids = {}
                    schema = build_generic_tabular_schema_from_plan(
                        fc,
                        rep_s,
                        struct_plan,
                        required_names=req_names,
                        live_uuid_map=live_uuids,
                    )

                if schema and (schema.get("columns") or []):
                    generic_schemas.append(schema)
                    # Ensure conceptSetUI targets the exact live row set name when resolved from OpenMRS
                    live_row_nm = str(schema.get("rowSetName") or "").strip()
                    live_form_nm = str(schema.get("formName") or "").strip()
                    if enable_native_tabular_obs and live_row_nm and bci.norm(live_row_nm) != bci.norm(live_form_nm):
                        nested_sec_names = [
                            str(col["section"]).strip()
                            for col in (schema.get("columns") or [])
                            if col.get("section") and str(col["section"]).strip()
                        ]
                        if nested_sec_names:
                            cur_r = adapted_ui.get(live_row_nm)
                            if isinstance(cur_r, dict):
                                cur_r["allowAddMore"] = True
                                cur_r["isTabular"] = False
                            else:
                                adapted_ui[live_row_nm] = {"allowAddMore": True, "isTabular": False}
                            for snm in dict.fromkeys(nested_sec_names):
                                cur_s = adapted_ui.get(snm)
                                if isinstance(cur_s, dict):
                                    cur_s["isTabular"] = True
                                else:
                                    adapted_ui[snm] = {"isTabular": True}
                        else:
                            cur_r = adapted_ui.get(live_row_nm)
                            if isinstance(cur_r, dict):
                                cur_r["isTabular"] = True
                                cur_r.setdefault("allowAddMore", True)
                            else:
                                adapted_ui[live_row_nm] = {"isTabular": True, "allowAddMore": True}
                        for col in (schema.get("columns") or []):
                            if col.get("name"):
                                cname = str(col["name"])
                                cur_cc = adapted_ui.get(cname)
                                if cur_cc is None:
                                    cur_cc = {}
                                    adapted_ui[cname] = cur_cc
                                if isinstance(cur_cc, dict):
                                    cur_cc["disableAddNotes"] = True
                                    if col.get("datatype") == "Coded" and not any(
                                        cur_cc.get(fl) for fl in ("multiSelect", "autocomplete", "buttonSelect", "dropdown")
                                    ):
                                        cur_cc["dropdown"] = True

        if generic_schemas:
            os.makedirs(forms2_dir, exist_ok=True)
            for sc_idx, schema in enumerate(generic_schemas):
                safe_fname = re.sub(r"[^A-Za-z0-9]+", "_", sanitize_forms2_name(schema.get("title") or schema.get("formName") or f"Tabular_{sc_idx + 1}")).strip("_") or f"Tabular_{sc_idx + 1}"
                f2_env, f2_inner, f2_tr = build_generic_forms2_bundle(schema)
                f2_imp_p = os.path.join(forms2_dir, f"{safe_fname}_Form2_Import.json")
                f2_tr_p = os.path.join(forms2_dir, f"{safe_fname}_translations_en.json")
                _atomic_write_text(f2_imp_p, json.dumps(f2_env, indent=2, ensure_ascii=False) + "\n")
                _atomic_write_text(f2_tr_p, json.dumps(f2_tr, indent=2, ensure_ascii=False) + "\n")
                res.forms2_import_paths.append(f2_imp_p)
                if not res.forms2_json_path:
                    res.forms2_json_path = f2_imp_p
                    res.forms2_translations_path = f2_tr_p
                _log(f"Generated Bahmni Forms 2.0 bundle (config/forms2/{safe_fname}_Form2_Import.json).")

                if apply and publish_forms2 and url and res.exit_code != 2:
                    pub = publish_forms2_to_bahmni(url, user or "", password or "", f2_env, insecure=insecure, log_fn=_log)
                    res.forms2_publish_results.append(pub)
                    if not pub.get("published") and pub.get("reason"):
                        _log(f"NOTE (Forms 2.0 auto-publish for {schema.get('formName')}): {pub['reason']}")

        if want_interactive_html and generic_schemas:
            os.makedirs(cdc_views_dir, exist_ok=True)
            os.makedirs(cdc_js_dir, exist_ok=True)

            tab_html_path = os.path.join(cdc_views_dir, "imnidTabularForm.html")
            _atomic_write_text(tab_html_path, render_generic_tabular_html_template())
            res.tabular_html_path = tab_html_path

            _backup_existing_cdc_once()
            merged_cdc_js, cdc_action = merge_tabular_custom_control_js(
                running_cdc_js,
                schemas=generic_schemas,
            )
            running_cdc_js = merged_cdc_js
            js_path = os.path.join(cdc_js_dir, "customControl.js")
            _atomic_write_text(js_path, merged_cdc_js)
            js_err = validate_js_syntax(js_path)
            if js_err:
                raise ValueError(f"Generated customControl.js failed JS syntax validation: {js_err}")
            res.custom_control_js_path = js_path
            _log(
                f"Prepared Live Consultation -> Observations Interactive Table Control for {len(generic_schemas)} form(s) "
                f"(embedded template + views/imnidTabularForm.html + js/customControl.js [{cdc_action}])."
            )

            interactive_secs: Dict[str, Dict[str, Any]] = {}
            for sc_idx, schema in enumerate(generic_schemas):
                sec_title = (
                    (dedicated_tab_title or "").strip()
                    if (len(generic_schemas) == 1 and (dedicated_tab_title or "").strip())
                    else str(schema.get("title") or schema.get("formName") or "Tabular Form")
                )
                sec_dict = build_generic_tabular_dashboard_section(
                    schema,
                    title=sec_title,
                    display_order=3 + sc_idx,
                )
                interactive_secs.update(sec_dict)

            combined_dash = dict(interactive_secs)
            combined_dash.update(adapted_dashboard)
            adapted_dashboard = combined_dash
        elif want_interactive_html and not generic_schemas:
            res.warnings.append(
                "Interactive HTML table mode was selected, but no tabular form structure was detected in the package; "
                "kept standard dashboard snippet if present."
            )

    if adapted_ui:
        ui_out = os.path.join(config_dir, "conceptSetUI.json")
        _atomic_write_text(ui_out, json.dumps(adapted_ui, indent=2, ensure_ascii=False) + "\n")
        res.adapted_ui_path = ui_out

    if adapted_dashboard:
        dash_out = os.path.join(config_dir, "dashboard_sections.json")
        _atomic_write_text(dash_out, json.dumps(adapted_dashboard, indent=2, ensure_ascii=False) + "\n")
        res.adapted_dashboard_path = dash_out

    adapted_fc_text: Optional[str] = None
    if pkg_cfgs.form_conditions_text:
        adapted_fc_text = pkg_cfgs.form_conditions_text.lstrip("\ufeff")
        if rename_map:
            # Apply exact quoted concept-name rewrites safely without mutating JS syntax
            for orig_k, final_k in sorted(rename_map.items(), key=lambda kv: len(kv[0]), reverse=True):
                if orig_k and final_k and orig_k != final_k:
                    dq_old = json.dumps(orig_k, ensure_ascii=False)
                    dq_new = json.dumps(final_k, ensure_ascii=False)
                    if dq_old in adapted_fc_text:
                        adapted_fc_text = adapted_fc_text.replace(dq_old, dq_new)
                        rewrite_report_rows.append(["formConditions.js", orig_k, final_k, "RENAMED"])
                    sq_old = "'" + orig_k.replace("\\", "\\\\").replace("'", "\\'") + "'"
                    sq_new = "'" + final_k.replace("\\", "\\\\").replace("'", "\\'") + "'"
                    if sq_old in adapted_fc_text:
                        adapted_fc_text = adapted_fc_text.replace(sq_old, sq_new)
                        rewrite_report_rows.append(["formConditions.js", orig_k, final_k, "RENAMED"])
        fc_out = os.path.join(config_dir, "formConditions.js")
        _atomic_write_text(fc_out, adapted_fc_text)
        res.adapted_fc_path = fc_out

    if rewrite_report_rows:
        rw_path = os.path.join(config_dir, "tabular_config_rewrite_report.csv")
        bci.write_csv(rw_path, ["context", "original_name", "final_name", "status"], rewrite_report_rows)

    # 4. Fetch missing existing hospital configs over HTTP(S) if not provided by caller (e.g. SSH)
    need_app = bool(adapted_ui) and existing_app_text is None
    need_dash = bool(adapted_dashboard) and existing_dashboard_text is None
    need_fc = bool(pkg_cfgs.form_conditions_text) and existing_fc_text is None

    if url and (need_app or need_fc):
        from backend.modules.concepts.bahmni_config_merger import fetch_live_bahmni_configs

        f_app, f_fc, resolved_u, f_warns = fetch_live_bahmni_configs(url, insecure=insecure)
        if resolved_u and not config_source_description:
            config_source_description = f"Fetched live over HTTP(S) from {resolved_u}"
        if need_app and f_app is not None:
            existing_app_text = f_app
        if need_fc and f_fc is not None:
            existing_fc_text = f_fc
        elif (
            need_fc
            and f_fc is None
            and (f_app is not None or existing_app_text is not None)
            and any("HTTP 404" in str(w) and "formConditions.js" in str(w) for w in f_warns)
        ):
            existing_fc_text = "Bahmni.ConceptSet.FormConditions.rules = {};\n"
            res.warnings.append(
                "Server confirmed no existing formConditions.js (HTTP 404); initialized an empty "
                "rules stub so tabular package formConditions.js can be merged safely."
            )
        for w in f_warns:
            if (need_app and f_app is None) or (need_fc and f_fc is None):
                res.warnings.append(w)

    if url and need_dash:
        f_dash, resolved_d, d_warns = fetch_live_bahmni_dashboard(url, insecure=insecure)
        if resolved_d and not config_source_description:
            config_source_description = f"Fetched live over HTTP(S) from {resolved_d}"
        if f_dash is not None:
            existing_dashboard_text = f_dash
        elif (dashboard_tab_placement or "observations").strip().lower() != "observations":
            res.warnings.extend(d_warns)

    # 5. Merge into hospital app.json, dashboard.json, and optional formConditions.js
    merge_entries: List[MergeEntry] = []
    ui_stats: Optional[Dict[str, int]] = None
    dash_stats: Optional[Dict[str, int]] = None
    fc_stats: Optional[Dict[str, Any]] = None

    if adapted_ui:
        if existing_app_text is not None:
            b_app = os.path.join(backup_dir, "app.json")
            _atomic_write_text(b_app, existing_app_text)
            res.backup_app_path = b_app

            merged_app_text, ui_e, ui_stats = merge_app_json(
                existing_app_text, json.dumps(adapted_ui, ensure_ascii=False)
            )
            m_app = os.path.join(merged_dir, "app.json")
            _atomic_write_text(m_app, merged_app_text)
            res.merged_app_path = m_app
            merge_entries.extend(ui_e)
            _log(
                f"Merged conceptSetUI into app.json "
                f"({ui_stats['existing_total']} -> {ui_stats['final_total']} entries; "
                f"added={ui_stats['added']}, merged={ui_stats['merged']}, unchanged={ui_stats['unchanged']})"
            )
        else:
            w = "Existing hospital app.json was not reachable; standalone config/conceptSetUI.json saved for manual merge."
            res.warnings.append(w)
            _log(f"WARNING: {w}")

    placement_norm = (dashboard_tab_placement or "observations").strip().lower()
    if placement_norm not in ("observations", "general", "dedicated", "both"):
        placement_norm = "observations"

    if adapted_dashboard:
        if placement_norm == "observations":
            # Table renders live directly inside Consultation -> Observations; never add external dashboard tab.
            # If an earlier run previously added these sections to dashboard.json, cleanly remove them.
            if existing_dashboard_text is not None:
                cleaned_dash, rm_entries, rm_cnt = remove_dashboard_sections(
                    existing_dashboard_text,
                    list(adapted_dashboard.keys()) + (["labourCareGuideInteractive", "labourCareGuideTable"] if lcg_detected else []),
                )
                if cleaned_dash is not None and rm_cnt > 0:
                    b_dash = os.path.join(backup_dir, "dashboard.json")
                    _atomic_write_text(b_dash, existing_dashboard_text)
                    res.backup_dashboard_path = b_dash
                    m_dash = os.path.join(merged_dir, "dashboard.json")
                    _atomic_write_text(m_dash, cleaned_dash)
                    res.merged_dashboard_path = m_dash
                    merge_entries.extend(rm_entries)
                    _log(
                        f"Table placement=observations: removed {rm_cnt} old external dashboard section(s) from dashboard.json; "
                        "live table now displays directly inside Consultation -> Observations."
                    )
                else:
                    _log(
                        "Table placement=observations: live table displays directly inside Consultation -> Observations "
                        "(dashboard.json untouched — no external Patient Dashboard tab added)."
                    )
            else:
                _log(
                    "Table placement=observations: live table displays directly inside Consultation -> Observations "
                    "(no external Patient Dashboard tab added)."
                )
        elif existing_dashboard_text is not None:
            b_dash = os.path.join(backup_dir, "dashboard.json")
            _atomic_write_text(b_dash, existing_dashboard_text)
            res.backup_dashboard_path = b_dash

            merged_dash_text, dash_e, dash_stats = merge_dashboard_json(
                existing_dashboard_text,
                adapted_dashboard,
                tab_placement=placement_norm,
                dedicated_tab_title=dedicated_tab_title,
            )
            m_dash = os.path.join(merged_dir, "dashboard.json")
            _atomic_write_text(m_dash, merged_dash_text)
            res.merged_dashboard_path = m_dash
            merge_entries.extend(dash_e)
            _log(
                f"Merged tabular widget(s) into dashboard.json "
                f"(placement={placement_norm}, added={dash_stats['added']}, "
                f"updated={dash_stats['updated']}, unchanged={dash_stats['unchanged']})"
            )
        else:
            w = (
                "Existing hospital dashboard.json was not reachable; standalone "
                "config/dashboard_sections.json saved for manual merge."
            )
            res.warnings.append(w)
            _log(f"WARNING: {w}")

    if adapted_fc_text:
        if existing_fc_text is None and existing_app_text is not None and not url:
            # Caller supplied existing_app_text (e.g. from SSH clinical dir where formConditions.js was confirmed absent)
            existing_fc_text = "Bahmni.ConceptSet.FormConditions.rules = {};\n"
            res.warnings.append(
                "No existing formConditions.js on server; initialized an empty rules stub so "
                "package formConditions.js can be merged safely."
            )
        if existing_fc_text is not None:
            b_fc = os.path.join(backup_dir, "formConditions.js")
            _atomic_write_text(b_fc, existing_fc_text)
            res.backup_fc_path = b_fc

            merged_fc_text, fc_e, fc_stats = merge_form_conditions_js(
                existing_fc_text, adapted_fc_text
            )
            m_fc = os.path.join(merged_dir, "formConditions.js")
            _atomic_write_text(m_fc, merged_fc_text)
            js_err = validate_js_syntax(m_fc)
            if js_err:
                try:
                    os.unlink(m_fc)
                except OSError:
                    pass
                raise ValueError(f"Merged formConditions.js failed syntax validation: {js_err}")
            res.merged_fc_path = m_fc
            merge_entries.extend(fc_e)
        else:
            w = (
                "Existing hospital formConditions.js was not reachable; standalone "
                "config/formConditions.js saved for manual merge."
            )
            res.warnings.append(w)
            _log(f"WARNING: {w}")

    if merge_entries:
        mr_path = os.path.join(config_dir, "merge_report.csv")
        bci.write_csv(
            mr_path,
            MERGE_REPORT_HEADER,
            [[e.file, e.key, e.action, e.detail] for e in merge_entries],
        )
        res.merge_report_path = mr_path

    # 6. Write comprehensive summary.txt
    summary_lines = [
        "Bahmni 0.93 Tabular Form & Dashboard Importer (CM-17) - Summary",
        "===============================================================",
        f"Generated: {datetime.datetime.now().isoformat(timespec='seconds')}",
        f"Mode: {'APPLY (writes enabled)' if apply else 'DRY RUN (no server writes)'} | "
        f"Scope: {'Config / Table View Only' if config_only else 'Full Import (Concepts + Table Configs)'}",
        f"Package Folder: {folder_path}",
        f"Server: {bci.normalize_base_url(url) if url else '(none - offline)'}",
        f"Dashboard Widget Mode: {table_widget_mode} | Tab Placement: {dashboard_tab_placement}",
        f"Existing Config Source: {config_source_description or '(none)'}",
        "",
    ]

    if plan is not None:
        c = res.counts
        summary_lines.extend([
            "Concept Plan Counts:",
            f"  CREATE={c.get('CREATE', 0)}  CREATE_RENAMED={c.get('CREATE_RENAMED', 0)}  "
            f"REUSE={c.get('REUSE', 0)}  ERROR={c.get('ERROR', 0)}",
        ])
        if exec_res is not None:
            summary_lines.append(
                f"Execution: created={res.created}, already_in_state={res.already}, "
                f"failed={res.failed}, skipped={res.skipped}"
            )
        if res.decimal_inferred:
            summary_lines.append(
                f"Auto-Enabled Allow Decimal ({len(res.decimal_inferred)}): {', '.join(res.decimal_inferred)}"
            )
        if res.obs_tpl_summary:
            summary_lines.append(res.obs_tpl_summary)
        summary_lines.append("")

    summary_lines.append("Tabular Clinical Configs:")
    if adapted_ui:
        src_note = "synthesized" if pkg_cfgs.synthesized_ui else pkg_cfgs.concept_set_ui_source
        summary_lines.append(f"  conceptSetUI ({src_note}): {len(adapted_ui)} entry/entries")
    if ui_stats:
        summary_lines.append(
            f"  merged app.json: {ui_stats['existing_total']} -> {ui_stats['final_total']} conceptSetUI entries "
            f"(added={ui_stats['added']}, merged={ui_stats['merged']}, unchanged={ui_stats['unchanged']})"
        )
    if adapted_dashboard:
        src_note = "synthesized" if pkg_cfgs.synthesized_dashboard else pkg_cfgs.dashboard_source
        summary_lines.append(
            f"  dashboard sections ({src_note}): {', '.join(adapted_dashboard.keys())}"
        )
    if dash_stats:
        summary_lines.append(
            f"  merged dashboard.json: added={dash_stats['added']}, updated={dash_stats['updated']}, "
            f"unchanged={dash_stats['unchanged']} across {dash_stats['tabs_count']} tab(s)"
        )
    if fc_stats:
        summary_lines.append(
            f"  merged formConditions.js: {fc_stats['existing_count']} existing + {fc_stats['imnid_count']} package rules"
        )
    if res.lcg_html_path and res.lcg_custom_js_path:
        summary_lines.append(
            "  Interactive WHO LCG Custom Display Control: config/customDisplayControl/views/whoLabourCareGuide.html "
            "+ config/customDisplayControl/js/customControl.js"
        )
    if res.tabular_html_path and res.custom_control_js_path:
        summary_lines.append(
            "  Interactive Tabular Form Custom Display Control: config/customDisplayControl/views/imnidTabularForm.html "
            "+ config/customDisplayControl/js/customControl.js"
        )
    if res.forms2_import_paths:
        summary_lines.append(
            f"  Bahmni Forms 2.0 (Form Builder) Import Bundle(s): "
            f"{', '.join(os.path.basename(p) for p in res.forms2_import_paths)}"
        )
    if res.forms2_publish_results:
        for pr in res.forms2_publish_results:
            st_lbl = "PUBLISHED" if pr.get("published") else f"LOCAL ONLY ({pr.get('reason', 'not published')})"
            summary_lines.append(f"  Forms 2.0 Publish [{pr.get('form_name', 'form')}]: {st_lbl}")

    if res.warnings:
        summary_lines.append("")
        summary_lines.append("Warnings:")
        for w in res.warnings:
            summary_lines.append(f"  - {w}")

    if not apply:
        summary_lines.extend([
            "",
            "DRY RUN: no concepts were created and no files were deployed to the server.",
            "Enable Live Apply to create concepts and deploy app.json + dashboard.json.",
        ])
    if res.stop_msg:
        summary_lines.append("")
        summary_lines.append(f"STOPPED EARLY: {res.stop_msg}")

    summary_path = os.path.join(out_dir, "summary.txt")
    _atomic_write_text(summary_path, "\n".join(summary_lines) + "\n")
    res.summary_path = summary_path

    if res.exit_code == 0:
        bad = res.counts.get("ERROR", 0) or res.failed or res.skipped
        res.exit_code = 1 if bad else 0

    return res
