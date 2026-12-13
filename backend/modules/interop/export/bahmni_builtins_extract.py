from __future__ import annotations

import json
import re
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple


BAHMNI_MED_ORDERS_COL = "_bahmni_med_orders_json"
BAHMNI_DIAGNOSES_COL = "_bahmni_diagnoses_json"
BAHMNI_LAB_RESULTS_COL = "_bahmni_lab_results_json"
BAHMNI_PARTOGRAPH_ENTRIES_COL = "_bahmni_partograph_entries_json"

_OPENELIS_NOISE_CONCEPTS = frozenset({
    "lab_minnormal",
    "lab_maxnormal",
    "lab_abnormal",
    "lab_report",
    "lab_start_date",
    "lab_end_date",
    "referred_out",
})

_NON_LAB_FORM_EXCLUDES = (
    "delivery summary",
    "delivery summery",
    "delivery monitoring",
    "partograph",
    "lcg ",
    "labour care guide",
    "labour follow",
    "labor follow",
    "nicu admission",
    "admission careform",
    "admission care form",
    "discharge",
    "nurse followup",
    "nurse follow up",
    "nursing",
    "cpap",
    "history",
    "physical exam",
    "vital",
    "antenatal",
    "anc contact",
    "postpartum",
    "postnatal",
    "obstetric",
    "medication administration",
    "medication and intervention",
    "order sheet",
    "blood transfusion",
    "visit diagnoses",
    "feeding",
    "fluid",
    "procedure",
    "consultation",
)

_LAB_PANEL_AND_TEST_MARKERS = (
    "cbc",
    "complete blood count",
    "hemogram",
    "haemogram",
    "anaemia panel",
    "anemia panel",
    "kidney function",
    "renal function",
    "rft",
    "liver function",
    "lft",
    "coagulation",
    "urine chemical",
    "urine microscopic",
    "urinalysis",
    "urine routine",
    "anc (blood)",
    "blood group",
    "rh factor",
    "hbsag",
    "hepatitis",
    "vdrl",
    "rpr",
    "syphilis",
    "pihct",
    "pitc",
    "hiv rapid",
    "serum electrolyte",
    "electrolyte",
    "bilirubin",
    "esr",
    "crp",
    "c-reactive",
    "c reactive",
    "rbs",
    "fbs",
    "random blood sugar",
    "blood glucose",
    "blood sugar",
    "creatinine",
    "urea",
    "bun",
    "sgot",
    "sgpt",
    "alkaline phosphat",
    "alp",
    "ldh",
    "blood film",
    "peripheral morphology",
    "stool",
    "blood culture",
    "csf culture",
    "csf analysis",
    "culture",
    "sensitivity",
    "susceptibility",
    "chest; ",
    "chest x",
    "cxr",
    "x-ray",
    "xray",
    "radiograph",
    "ultrasound",
    "usg",
    "echo",
    "haemoglobin",
    "hemoglobin",
    "leucocyte",
    "leukocyte",
    "platelet",
    "haematocrit",
    "hematocrit",
    "pcv",
    "granulocyte",
    "neutrophil",
    "prothrombin",
    "inr",
    "aptt",
    "ptt",
)

_IMNID_PARTOGRAPH_TEMPLATES = (
    "delivery monitoring partograph",
    "mch delivery monitoring partograph",
    "delivery monitoring partograph section",
)

_IMNID_SPLIT_DMP_TEMPLATES = frozenset({
    "admission details",
    "fetal heart rate",
    "amniotic fliud and moulding",
    "amniotic fluid and moulding",
    "cervix",
    "contraction",
    "pulse and bp",
    "urine dmp",
    "temperature dmp",
})

_HOSPITAL_PARTOGRAPH_MARKERS = (
    "partograph",
    "partogram",
    "labour follow up",
    "labour follow-up",
    "labour followup",
    "labor follow up",
    "labor follow-up",
    "labor followup",
    "labour chart",
    "labor chart",
    "intrapartum follow",
    "intrapartum monitoring",
    "delivery follow up",
    "delivery follow-up",
)

_PARTOGRAPH_CORE_CONCEPT_HINTS = (
    "fetal heart",
    "foetal heart",
    "fhr",
    "fhb",
    "cervix",
    "cervical dilatation",
    "cervical dilation",
    "dilatation",
    "contraction",
    "amniotic fluid",
    "liquor",
    "moulding",
    "molding",
    "ruptured membrane",
    "membrane rupture",
)


def _safe_dict(val: Any) -> Dict[str, Any]:
    return val if isinstance(val, dict) else {}


def _concept_name(obs: Dict[str, Any]) -> str:
    concept = _safe_dict(obs.get("concept"))
    name_obj = concept.get("name")
    if isinstance(name_obj, dict):
        name = str(name_obj.get("display") or name_obj.get("name") or "").strip()
        if name:
            return name
    if isinstance(name_obj, str) and name_obj.strip():
        return name_obj.strip()
    disp = str(concept.get("display") or "").strip()
    if disp:
        return disp
    raw_disp = str(obs.get("display") or "").strip()
    if ":" in raw_disp:
        return raw_disp.split(":", 1)[0].strip()
    return ""


def _obs_value(obs: Dict[str, Any]) -> str:
    val = obs.get("value")
    if val is None:
        raw_disp = str(obs.get("display") or "").strip()
        if ":" in raw_disp:
            return raw_disp.split(":", 1)[1].strip()
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, dict):
        name_obj = val.get("name")
        if isinstance(name_obj, dict):
            n = str(name_obj.get("display") or name_obj.get("name") or "").strip()
            if n:
                return n
        if isinstance(name_obj, str) and name_obj.strip():
            return name_obj.strip()
        return str(val.get("display") or val.get("shortName") or val.get("uuid") or "").strip()
    return str(val).strip()


def parse_bahmni_datetime(raw: Any) -> Tuple[str, str, str]:
    """Parse ISO string or epoch milliseconds/seconds into (YYYY-MM-DD, HH:MM, iso_str)."""
    if raw is None or raw == "":
        return "", "", ""
    if isinstance(raw, (int, float)):
        try:
            ts = float(raw)
            if ts > 1e12:
                ts /= 1000.0
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M"), dt.strftime("%Y-%m-%dT%H:%M:%S")
        except Exception:
            return "", "", ""
    text = str(raw).strip()
    if not text:
        return "", "", ""
    if re.fullmatch(r"\d{10,13}", text):
        return parse_bahmni_datetime(int(text))
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T\s](\d{2}:\d{2})(?::(\d{2}))?)?", text)
    if m:
        ymd = m.group(1)
        hm = m.group(2) or ""
        sec = m.group(3) or "00"
        iso = f"{ymd}T{hm}:{sec}" if hm else ymd
        return ymd, hm, iso
    return "", "", ""


def _in_windows(date_ymd: str, windows: Optional[Sequence[Tuple[str, str]]]) -> bool:
    if not windows or not date_ymd:
        return True
    for ws, we in windows:
        if ws and date_ymd < ws[:10]:
            continue
        if we and date_ymd > we[:10]:
            continue
        return True
    return False


def _is_voided(item: Dict[str, Any]) -> bool:
    return bool(item.get("voided") is True or str(item.get("voided") or "").strip().lower() == "true")


def _extract_orderer_name(order: Dict[str, Any]) -> str:
    for key in ("orderer", "provider"):
        p = order.get(key)
        if isinstance(p, dict):
            person = _safe_dict(p.get("person"))
            name = (
                str(person.get("display") or "").strip()
                or str(p.get("name") or "").strip()
                or str(p.get("display") or "").strip()
            )
            if name:
                # Strip OpenMRS provider identifier prefix like "doctor - Dr. Abebe"
                if " - " in name:
                    name = name.split(" - ", 1)[1].strip()
                return name
        elif isinstance(p, str) and p.strip():
            return p.strip()
    return ""


def _parse_single_drug_order(order: Dict[str, Any]) -> Optional[Dict[str, str]]:
    if not isinstance(order, dict) or _is_voided(order):
        return None
    action = str(order.get("action") or "").strip().upper()
    if action == "DISCONTINUE":
        return None

    order_type = str(
        _safe_dict(order.get("orderType")).get("display")
        or _safe_dict(order.get("orderType")).get("name")
        or order.get("type")
        or order.get("typeOfOrder")
        or ""
    ).strip()
    drug_dict = _safe_dict(order.get("drug"))
    drug_name = str(
        drug_dict.get("display")
        or drug_dict.get("name")
        or order.get("drugNonCoded")
        or ""
    ).strip()
    concept_dict = _safe_dict(order.get("concept"))
    concept_name = str(concept_dict.get("display") or concept_dict.get("name") or "").strip()

    is_drug = bool(drug_name) or "drug" in order_type.lower() or "drugorder" in order_type.lower()
    if not is_drug:
        return None

    med_name = drug_name or concept_name or str(order.get("display") or "").strip()
    if not med_name:
        return None

    # BahmniCore /drugOrders stores dosing fields inside dosingInstructions dict; OpenMRS /order stores top-level
    di = order.get("dosingInstructions") if isinstance(order.get("dosingInstructions"), dict) else {}

    def _pick_disp(primary: Any, fallback: Any = None) -> str:
        for cand in (primary, fallback):
            if isinstance(cand, dict):
                v = str(cand.get("display") or cand.get("name") or "").strip()
                if v:
                    return v
            elif cand is not None and str(cand).strip():
                return str(cand).strip()
        return ""

    dose_num = _pick_disp(order.get("dose"), di.get("dose"))
    dose_units = _pick_disp(order.get("doseUnits"), di.get("doseUnits"))
    dose_text = " ".join(p for p in (dose_num, dose_units) if p).strip()
    if not dose_text and drug_dict.get("strength"):
        dose_text = str(drug_dict.get("strength")).strip()

    frequency = _pick_disp(order.get("frequency"), di.get("frequency"))
    as_needed = bool(order.get("asNeeded") or di.get("asNeeded"))
    if as_needed and not frequency:
        frequency = "PRN"
    route = _pick_disp(order.get("route"), di.get("route"))
    duration = _pick_disp(order.get("duration"), di.get("duration"))
    duration_units = _pick_disp(order.get("durationUnits"), di.get("durationUnits"))
    duration_text = " ".join(p for p in (duration, duration_units) if p).strip()
    instructions = str(
        order.get("instructions")
        or (di.get("administrationInstructions") if isinstance(di, dict) else "")
        or (order.get("dosingInstructions") if isinstance(order.get("dosingInstructions"), str) else "")
        or ""
    ).strip()

    raw_dt = (
        order.get("dateActivated")
        or order.get("effectiveStartDate")
        or order.get("scheduledDate")
        or order.get("dateCreated")
        or ""
    )
    ymd, hm, _iso = parse_bahmni_datetime(raw_dt)
    ordered_by = _extract_orderer_name(order)

    return {
        "uuid": str(order.get("uuid") or "").strip(),
        "date": ymd,
        "time": hm,
        "name": med_name,
        "dose": dose_text,
        "frequency": frequency,
        "ordered_by": ordered_by,
        "route": route,
        "duration": duration_text,
        "instructions": instructions,
    }


def extract_structured_drug_orders(
    direct_orders: Sequence[Dict[str, Any]],
    encounters: Sequence[Dict[str, Any]],
    bahmni_drug_orders: Optional[Sequence[Dict[str, Any]]] = None,
    windows: Optional[Sequence[Tuple[str, str]]] = None,
) -> List[Dict[str, str]]:
    """Extract deduplicated structured medication orders from Bahmni 0.93 built-in drug orders."""
    raw_orders: List[Dict[str, Any]] = []
    for o in direct_orders or []:
        if isinstance(o, dict):
            raw_orders.append(o)
    for enc in encounters or []:
        if not isinstance(enc, dict):
            continue
        enc_dt = enc.get("encounterDatetime") or enc.get("encounterDate")
        for o in enc.get("orders") or []:
            if isinstance(o, dict):
                if not (o.get("dateActivated") or o.get("dateCreated")) and enc_dt:
                    o = {**o, "dateActivated": enc_dt}
                raw_orders.append(o)
    for o in bahmni_drug_orders or []:
        if isinstance(o, dict):
            raw_orders.append(o)

    entries: List[Dict[str, str]] = []
    seen_uuids: set[str] = set()
    seen_sigs: set[Tuple[str, str, str, str]] = set()
    for o in raw_orders:
        parsed = _parse_single_drug_order(o)
        if not parsed:
            continue
        if parsed["date"] and not _in_windows(parsed["date"], windows):
            continue
        uid = parsed["uuid"]
        sig = (
            parsed["name"].casefold(),
            parsed["date"],
            parsed["time"],
            parsed["dose"].casefold(),
        )
        if uid and uid in seen_uuids:
            continue
        if sig in seen_sigs:
            continue
        if uid:
            seen_uuids.add(uid)
        seen_sigs.add(sig)
        entries.append(parsed)

    entries.sort(key=lambda e: (e["date"], e["time"], e["name"].casefold()))
    return entries


def extract_structured_diagnoses(
    encounters: Sequence[Dict[str, Any]],
    obs_list: Sequence[Dict[str, Any]],
    bahmni_diagnoses: Optional[Sequence[Dict[str, Any]]] = None,
    windows: Optional[Sequence[Tuple[str, str]]] = None,
) -> List[Dict[str, str]]:
    """Extract non-revised, non-voided Bahmni 0.93 built-in diagnoses."""
    results: List[Dict[str, str]] = []
    seen: set[Tuple[str, str]] = set()

    def _add(name: str, date_ymd: str, order_val: str, certainty: str, source: str) -> None:
        cleaned = str(name or "").strip()
        if not cleaned:
            return
        if date_ymd and not _in_windows(date_ymd, windows):
            return
        key = (cleaned.casefold(), date_ymd)
        if key in seen:
            return
        seen.add(key)
        results.append({
            "date": date_ymd,
            "name": cleaned,
            "order": str(order_val or "").strip().upper(),
            "certainty": str(certainty or "").strip().upper(),
            "source": source,
        })

    # 1. Bahmni Core /bahmnicore/diagnosis API (structured & authoritative)
    for diag in bahmni_diagnoses or []:
        if not isinstance(diag, dict) or _is_voided(diag):
            continue
        if diag.get("revised") is True or str(diag.get("revised") or "").strip().lower() == "true":
            continue
        coded = _safe_dict(diag.get("codedAnswer"))
        name = (
            str(coded.get("name") or coded.get("display") or "").strip()
            or str(diag.get("freeTextAnswer") or "").strip()
        )
        if not name:
            continue
        raw_dt = diag.get("diagnosisDateTime") or diag.get("obsDateTime") or diag.get("dateCreated")
        ymd, _, _ = parse_bahmni_datetime(raw_dt)
        _add(name, ymd, str(diag.get("order") or ""), str(diag.get("certainty") or ""), "bahmni_api")

    # 2. Structured Visit Diagnoses obsGroups inside encounters & obs_list
    def _inspect_obs_group(obs: Dict[str, Any], default_dt: Any) -> None:
        if not isinstance(obs, dict) or _is_voided(obs):
            return
        cname = _concept_name(obs).casefold()
        members = obs.get("groupMembers") if isinstance(obs.get("groupMembers"), list) else []
        if "visit diagnoses" in cname and members:
            diag_name = ""
            order_val = ""
            certainty = ""
            revised = False
            obs_dt = obs.get("obsDatetime") or default_dt
            for m in members:
                if not isinstance(m, dict) or _is_voided(m):
                    continue
                mc = _concept_name(m).casefold()
                mv = _obs_value(m)
                if not mv:
                    continue
                if "revised" in mc:
                    if mv.strip().lower() in ("true", "yes", "1"):
                        revised = True
                elif "coded diagnosis" in mc or "non-coded diagnosis" in mc or "non coded diagnosis" in mc:
                    diag_name = mv
                elif "diagnosis order" in mc:
                    order_val = mv
                elif "diagnosis certainty" in mc:
                    certainty = mv
                if not obs_dt and m.get("obsDatetime"):
                    obs_dt = m.get("obsDatetime")
            if not revised and diag_name:
                ymd, _, _ = parse_bahmni_datetime(obs_dt)
                _add(diag_name, ymd, order_val, certainty, "visit_diagnoses")
            return
        for m in members:
            _inspect_obs_group(m, default_dt)

    for enc in encounters or []:
        if not isinstance(enc, dict):
            continue
        enc_dt = enc.get("encounterDatetime") or enc.get("encounterDate")
        for obs in enc.get("obs") or []:
            _inspect_obs_group(obs, enc_dt)
    for obs in obs_list or []:
        if not isinstance(obs, dict):
            continue
        enc_dt = _safe_dict(obs.get("encounter")).get("encounterDatetime") or obs.get("obsDatetime")
        _inspect_obs_group(obs, enc_dt)

    results.sort(key=lambda d: (d["date"], d["order"] != "PRIMARY", d["name"].casefold()))
    return results


def _is_lab_or_imaging_panel(label: str) -> bool:
    low = str(label or "").strip().casefold()
    if not low:
        return False
    if any(excl in low for excl in _NON_LAB_FORM_EXCLUDES):
        return False
    return any(marker in low for marker in _LAB_PANEL_AND_TEST_MARKERS)


def _is_lab_encounter(enc: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(enc, dict):
        return False
    et = str(_safe_dict(enc.get("encounterType")).get("display") or "").casefold()
    form = str(_safe_dict(enc.get("form")).get("name") or _safe_dict(enc.get("form")).get("display") or "").casefold()
    combined = f"{et} {form}"
    return any(tok in combined for tok in ("lab", "elis", "radiology", "imaging", "pathology", "microbiology", "investigation"))


def _is_non_drug_order(order_obj: Any) -> bool:
    if not isinstance(order_obj, dict) or not order_obj:
        return False
    ot = str(_safe_dict(order_obj.get("orderType")).get("display") or "").casefold()
    if "drug" in ot:
        return False
    return bool(order_obj.get("uuid") or ot or _safe_dict(order_obj.get("concept")).get("display"))


def _looks_like_image_attachment(val: str) -> bool:
    low = str(val or "").strip().lower()
    return bool(re.search(r"\.(jpg|jpeg|png|gif|bmp|tif|tiff|pdf)$", low))


def extract_structured_lab_results(
    encounters: Sequence[Dict[str, Any]],
    obs_list: Sequence[Dict[str, Any]],
    bahmni_lab_results: Optional[Sequence[Dict[str, Any]]] = None,
    windows: Optional[Sequence[Tuple[str, str]]] = None,
) -> List[Dict[str, str]]:
    """Extract structured laboratory & imaging results from Bahmni 0.93 built-in Lab/OpenELIS obs and API."""
    results: List[Dict[str, str]] = []
    seen: set[Tuple[str, str, str, str]] = set()

    def _add(date_ymd: str, dt_iso: str, panel: str, test: str, value: str, notes: str = "") -> None:
        t_clean = str(test or "").strip()
        v_clean = str(value or "").strip()
        if not t_clean or not v_clean:
            return
        if t_clean.casefold() in _OPENELIS_NOISE_CONCEPTS:
            return
        if _looks_like_image_attachment(v_clean):
            return
        if date_ymd and not _in_windows(date_ymd, windows):
            return
        sig = (date_ymd, panel.casefold(), t_clean.casefold(), v_clean.casefold())
        if sig in seen:
            return
        seen.add(sig)
        results.append({
            "date": date_ymd,
            "datetime": dt_iso or date_ymd,
            "panel": panel.strip(),
            "test": t_clean,
            "value": v_clean,
            "notes": notes.strip(),
        })

    # 1. Optional BahmniCore /bahmnicore/labOrderResults endpoint
    def _walk_bahmni_lab_node(node: Dict[str, Any], panel_name: str, fallback_dt: Any) -> None:
        if not isinstance(node, dict):
            return
        raw_dt = node.get("accessionDateTime") or node.get("obsDateTime") or node.get("resultDateTime") or fallback_dt
        ymd, _, iso = parse_bahmni_datetime(raw_dt)
        node_name = str(node.get("testName") or node.get("panelName") or node.get("name") or "").strip()
        next_panel = panel_name or (node_name if node.get("isPanel") or node.get("tests") or node.get("results") else "")
        children = node.get("tests") or node.get("results") or node.get("accessions") or []
        if isinstance(children, list) and children:
            for ch in children:
                if isinstance(ch, dict):
                    _walk_bahmni_lab_node(ch, next_panel or node_name, raw_dt)
            return
        val = node.get("result") if node.get("result") is not None else node.get("value")
        notes = str(node.get("notes") or node.get("comments") or "").strip()
        if node_name and val is not None and str(val).strip():
            _add(ymd, iso, next_panel or node_name, node_name, str(val).strip(), notes)

    for item in bahmni_lab_results or []:
        if isinstance(item, dict):
            _walk_bahmni_lab_node(item, "", None)

    # 2. OpenMRS / OpenELIS lab observations from encounters & obs_list
    def _walk_obs(
        obs: Dict[str, Any],
        enc: Optional[Dict[str, Any]],
        panel: str,
        in_lab_context: bool,
    ) -> None:
        if not isinstance(obs, dict) or _is_voided(obs):
            return
        cur_enc = obs.get("encounter") if isinstance(obs.get("encounter"), dict) and obs.get("encounter") else enc
        cname = _concept_name(obs)
        members = obs.get("groupMembers") if isinstance(obs.get("groupMembers"), list) else []
        has_order = _is_non_drug_order(obs.get("order"))
        order_concept = str(_safe_dict(_safe_dict(obs.get("order")).get("concept")).get("display") or "").strip()

        next_panel = panel
        if not next_panel and (members or order_concept):
            next_panel = order_concept or cname

        next_in_lab = (
            in_lab_context
            or has_order
            or _is_lab_encounter(cur_enc)
            or _is_lab_or_imaging_panel(next_panel)
            or _is_lab_or_imaging_panel(cname)
        )
        # Never treat explicitly excluded clinical forms as lab panels unless directly linked to a lab order
        if not has_order and not _is_lab_encounter(cur_enc):
            low_panel = (next_panel or cname).casefold()
            if any(excl in low_panel for excl in _NON_LAB_FORM_EXCLUDES):
                return

        if members:
            # Check if this group wraps a single OpenELIS test + LAB_NOTES/LAB_MINNORMAL metadata
            leaf_values: List[Tuple[str, str, Any]] = []
            notes_parts: List[str] = []
            sub_groups: List[Dict[str, Any]] = []
            for m in members:
                if not isinstance(m, dict) or _is_voided(m):
                    continue
                mc = _concept_name(m)
                m_members = m.get("groupMembers") if isinstance(m.get("groupMembers"), list) else []
                if m_members:
                    sub_groups.append(m)
                    continue
                mv = _obs_value(m)
                if not mv:
                    continue
                mc_low = mc.casefold()
                if mc_low == "lab_notes":
                    notes_parts.append(mv)
                elif mc_low in _OPENELIS_NOISE_CONCEPTS:
                    continue
                else:
                    m_dt = m.get("obsDatetime") or obs.get("obsDatetime") or _safe_dict(cur_enc).get("encounterDatetime")
                    leaf_values.append((mc, mv, m_dt))

            notes_str = "; ".join(dict.fromkeys(notes_parts))
            if next_in_lab:
                if leaf_values:
                    for lc, lv, ldt in leaf_values:
                        ymd, _, iso = parse_bahmni_datetime(ldt)
                        _add(ymd, iso, next_panel or cname, lc, lv, notes_str)
                elif notes_str and cname:
                    # Lab group with only LAB_NOTES (e.g. Urine Microscopic Examination: "Many RBC& WBC Seen")
                    ldt = obs.get("obsDatetime") or _safe_dict(cur_enc).get("encounterDatetime")
                    ymd, _, iso = parse_bahmni_datetime(ldt)
                    _add(ymd, iso, next_panel or cname, cname, notes_str, "")

            for sg in sub_groups:
                _walk_obs(sg, cur_enc, next_panel or cname, next_in_lab)
            return

        # Leaf obs directly (not inside a group)
        if next_in_lab:
            val = _obs_value(obs)
            if val:
                ldt = obs.get("obsDatetime") or _safe_dict(cur_enc).get("encounterDatetime")
                ymd, _, iso = parse_bahmni_datetime(ldt)
                _add(ymd, iso, next_panel or cname, cname, val, "")

    for enc in encounters or []:
        if not isinstance(enc, dict):
            continue
        for obs in enc.get("obs") or []:
            _walk_obs(obs, enc, "", _is_lab_encounter(enc))
    for obs in obs_list or []:
        if isinstance(obs, dict):
            _walk_obs(obs, obs.get("encounter") if isinstance(obs.get("encounter"), dict) else None, "", False)

    results.sort(key=lambda r: (r["date"], r["panel"].casefold(), r["test"].casefold()))
    return results


def _flatten_group_leaves(node: Dict[str, Any], out: Dict[str, str]) -> None:
    if not isinstance(node, dict) or _is_voided(node):
        return
    members = node.get("groupMembers") if isinstance(node.get("groupMembers"), list) else []
    if members:
        for m in members:
            _flatten_group_leaves(m, out)
        return
    c = _concept_name(node)
    v = _obs_value(node)
    if c and v:
        if c not in out:
            out[c] = v
        elif v not in out[c].split(" | "):
            out[c] = f"{out[c]} | {v}"


def _classify_partograph_source(label: str, fields: Dict[str, str]) -> str:
    low = str(label or "").strip().casefold()
    if "lcg who labour care guide" in low or "labour care guide" in low or low == "lcg observation":
        return "imnid_lcg"
    if any(m in low for m in _IMNID_PARTOGRAPH_TEMPLATES) or low in _IMNID_SPLIT_DMP_TEMPLATES:
        return "imnid_partograph"
    if any(m in low for m in _HOSPITAL_PARTOGRAPH_MARKERS):
        return "hospital_tabular"
    # Heuristic fallback: custom hospital tabular form with >= 2 intrapartum partograph concepts (never Delivery Summary)
    if "delivery summary" not in low and "delivery summery" not in low and "admission" not in low and "discharge" not in low:
        hits = 0
        for fk in fields:
            fkl = fk.casefold()
            if any(h in fkl for h in _PARTOGRAPH_CORE_CONCEPT_HINTS):
                hits += 1
        if hits >= 2:
            return "hospital_tabular"
    return ""


def extract_structured_partograph_entries(
    encounters: Sequence[Dict[str, Any]],
    obs_list: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Extract per-observation Delivery Monitoring Partograph rows from IMNID Partograph,
    IMNID WHO LCG, and hospital custom/tabular partographs while keeping paired readings together."""
    entries: List[Dict[str, Any]] = []
    seen_uuids: set[str] = set()
    seen_sigs: set[str] = set()

    def _record_entry(source_kind: str, form_name: str, raw_dt: Any, fields: Dict[str, str]) -> None:
        cleaned = {k: str(v).strip() for k, v in fields.items() if str(k).strip() and str(v).strip()}
        if not cleaned:
            return
        ymd, hm, iso = parse_bahmni_datetime(raw_dt)
        sig = json.dumps([source_kind, ymd, hm, sorted(cleaned.items())], ensure_ascii=False)
        if sig in seen_sigs:
            return
        seen_sigs.add(sig)
        entries.append({
            "source_kind": source_kind,
            "form": form_name,
            "date": ymd,
            "time": hm,
            "datetime": iso or ymd,
            "fields": cleaned,
        })

    def _inspect_root(obs: Dict[str, Any], enc: Optional[Dict[str, Any]]) -> None:
        if not isinstance(obs, dict) or _is_voided(obs):
            return
        uid = str(obs.get("uuid") or "").strip()
        if uid and uid in seen_uuids:
            return
        cname = _concept_name(obs)
        enc_form = str(_safe_dict(_safe_dict(enc).get("form")).get("name") or _safe_dict(_safe_dict(enc).get("form")).get("display") or "").strip()
        label = cname or enc_form
        members = obs.get("groupMembers") if isinstance(obs.get("groupMembers"), list) else []
        obs_dt = obs.get("obsDatetime") or _safe_dict(enc).get("encounterDatetime")

        # 1. IMNID WHO Labour Care Guide (LCG WHO Labour Care Guide -> repeatable LCG Observation groups)
        low_label = label.casefold()
        if "lcg who labour care guide" in low_label or "labour care guide" in low_label:
            if uid:
                seen_uuids.add(uid)
            header_fields: Dict[str, str] = OrderedDict()
            lcg_obs_groups: List[Dict[str, Any]] = []
            for m in members:
                if not isinstance(m, dict) or _is_voided(m):
                    continue
                mc = _concept_name(m).casefold()
                if "lcg observation" in mc:
                    lcg_obs_groups.append(m)
                else:
                    _flatten_group_leaves(m, header_fields)
            if lcg_obs_groups:
                for grp in lcg_obs_groups:
                    grp_fields: Dict[str, str] = OrderedDict(header_fields)
                    _flatten_group_leaves(grp, grp_fields)
                    grp_dt = grp_fields.get("LCG Time of observation") or grp.get("obsDatetime") or obs_dt
                    _record_entry("imnid_lcg", label, grp_dt, grp_fields)
            elif header_fields:
                _record_entry("imnid_lcg", label, obs_dt, header_fields)
            return

        if not members:
            return

        # 2. Check if this root obsGroup has repeated child rows (tabular flowsheet / repeatable section)
        flat_all: Dict[str, str] = OrderedDict()
        _flatten_group_leaves(obs, flat_all)
        kind = _classify_partograph_source(label, flat_all)
        if not kind:
            # Also check enc_form label
            kind = _classify_partograph_source(enc_form, flat_all)
        if not kind:
            return

        if uid:
            seen_uuids.add(uid)

        # If root has multiple child obsGroups with the SAME concept name (e.g. repeatable tabular rows),
        # emit one entry per repeated row group while inheriting non-repeated sibling header fields!
        child_groups = [m for m in members if isinstance(m, dict) and not _is_voided(m) and isinstance(m.get("groupMembers"), list) and m.get("groupMembers")]
        group_name_counts: Dict[str, int] = {}
        for cg in child_groups:
            cn = _concept_name(cg).casefold()
            group_name_counts[cn] = group_name_counts.get(cn, 0) + 1
        repeated_names = {cn for cn, cnt in group_name_counts.items() if cnt > 1}

        if repeated_names:
            shared_header: Dict[str, str] = OrderedDict()
            for m in members:
                if not isinstance(m, dict) or _is_voided(m):
                    continue
                if isinstance(m.get("groupMembers"), list) and m.get("groupMembers"):
                    if _concept_name(m).casefold() not in repeated_names:
                        _flatten_group_leaves(m, shared_header)
                else:
                    _flatten_group_leaves(m, shared_header)
            for cg in child_groups:
                if _concept_name(cg).casefold() not in repeated_names:
                    continue
                row_fields: Dict[str, str] = OrderedDict(shared_header)
                _flatten_group_leaves(cg, row_fields)
                row_dt = (
                    row_fields.get("Date & Time")
                    or row_fields.get("Date and Time")
                    or row_fields.get("Time of observation")
                    or cg.get("obsDatetime")
                    or obs_dt
                )
                _record_entry(kind, label, row_dt, row_fields)
            return

        # Standard single-snapshot obsGroup (or split IMNID DMP sub-template): record it directly
        row_dt = (
            flat_all.get("Date & Time")
            or flat_all.get("Date and Time")
            or flat_all.get("Date of admission DMP")
            or obs_dt
        )
        _record_entry(kind, label, row_dt, flat_all)

    # First pass: inspect encounter obs
    # Also handle split IMNID DMP sub-templates inside the same encounter by grouping them by encounter UUID
    for enc in encounters or []:
        if not isinstance(enc, dict):
            continue
        enc_obs = [o for o in (enc.get("obs") or []) if isinstance(o, dict) and not _is_voided(o)]
        split_dmp_combined: Dict[str, str] = OrderedDict()
        for obs in enc_obs:
            cname_low = _concept_name(obs).casefold()
            if cname_low in _IMNID_SPLIT_DMP_TEMPLATES:
                uid = str(obs.get("uuid") or "").strip()
                if uid:
                    seen_uuids.add(uid)
                _flatten_group_leaves(obs, split_dmp_combined)
            else:
                _inspect_root(obs, enc)
        if split_dmp_combined:
            enc_dt = split_dmp_combined.get("Date of admission DMP") or enc.get("encounterDatetime")
            _record_entry("imnid_partograph", "Delivery Monitoring partograph", enc_dt, split_dmp_combined)

    # Second pass: inspect standalone root obs_list
    for obs in obs_list or []:
        if isinstance(obs, dict):
            enc = obs.get("encounter") if isinstance(obs.get("encounter"), dict) else None
            _inspect_root(obs, enc)

    entries.sort(key=lambda e: (e["datetime"], e["source_kind"]))
    return entries
