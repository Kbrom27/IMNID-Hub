# -*- coding: utf-8 -*-
"""
bahmni_config_merger.py
-----------------------
Fetches (over HTTPS, no SSH required) or reads a hospital's existing Bahmni 0.93
clinical configuration files (`app.json` and `formConditions.js`) and safely,
idempotently merges IMNID-adapted `conceptSetUI.json` and `formConditions.js`
into them.

Key safety guarantees:
  1. Preserves all existing hospital settings in `app.json` (`program`,
     `patientContext`, `obsIgnoreList`, `defaults`, existing `conceptSetUI`
     entries, etc.). Overlapping `conceptSetUI` keys merge properties instead
     of overwriting existing flags.
  2. Preserves all existing hospital rules in `formConditions.js` verbatim.
     If a hospital already defines a rule on the same trigger concept name,
     both functions are chained so neither rule is overwritten.
  3. Idempotent re-runs: IMNID rules are delimited by clear start/end markers
     (`IMNID_FORM_CONDITIONS_START` / `IMNID_FORM_CONDITIONS_END`), so running
     the merger again replaces only the previous IMNID block without
     duplicating rules.
  4. Saves untouched backups of the original hospital files (`backup/app.json`,
     `backup/formConditions.js`) and a detailed `merge_report.csv`.

Standard library only (Python 3.9+).
"""
from __future__ import annotations

import csv
import dataclasses
import json
import os
import re
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def resolve_user_output_dir(
    output_dir: Optional[str],
    exports_dir: Path,
) -> Tuple[Optional[Path], Optional[str]]:
    """Safely resolve a user-chosen filesystem output directory.

    - Returns `(None, None)` when blank or `[Local Folder] ...` (handled in browser).
    - Remaps `/data/exports/...` to `exports_dir` when `/data` is not mounted.
    - Resolves relative paths under `exports_dir` (never under app install dir).
    """
    raw = str(output_dir or "").strip()
    if not raw or raw.lower().startswith("[local"):
        return None, None
    expanded = os.path.expanduser(raw)
    norm_slash = expanded.replace("\\", "/")
    if norm_slash == "/data/exports" or norm_slash.startswith("/data/exports/"):
        if not Path("/data").exists():
            sub = norm_slash[len("/data/exports"):].lstrip("/")
            p = (exports_dir / sub) if sub else exports_dir
        else:
            p = Path(expanded)
    else:
        p = Path(expanded)
        if not p.is_absolute():
            p = exports_dir / p
    try:
        p.mkdir(parents=True, exist_ok=True)
        return p, None
    except Exception as exc:  # noqa: BLE001
        return None, f"Could not create/write output directory '{p}': {exc}"


IMNID_START_MARKER = "// === IMNID_FORM_CONDITIONS_START ==="
IMNID_END_MARKER = "// === IMNID_FORM_CONDITIONS_END ==="
IMNID_SKIP_LOGIC_TAG = "imnid_managed"
_IMNID_FORM_NAMES_RE = re.compile(r"^//\s*IMNID_FORM_NAMES:\s*(\[.*?\])\s*$", re.M)
_IMNID_CROSS_SECTION_RE = re.compile(r"^//\s*IMNID_CROSS_SECTION_PARENTS:\s*(\{.*?\})\s*$", re.M)
_IMNID_REPEATABLE_SECTIONS_RE = re.compile(r"^//\s*IMNID_REPEATABLE_SECTIONS:\s*(\{.*?\})\s*$", re.M)
_IMNID_REUSED_TARGETS_RE = re.compile(r"^//\s*IMNID_REUSED_TARGETS:\s*(\[.*?\])\s*$", re.M)
_IMNID_NOT_IN_IMPORT_TARGETS_RE = re.compile(r"^//\s*IMNID_NOT_IN_IMPORT_TARGETS:\s*(\[.*?\])\s*$", re.M)
_OLD_AP_FN_RE = re.compile(
    r"function\s+ap\s*\(\s*c\s*,\s*fn\s*,\s*f\s*,\s*name\s*,\s*pred\s*\)\s*\{\s*if\s*\(\s*pred\s*\(\s*f\s*,\s*fn\s*\)\s*\)"
)
_DEFAULT_CROSS_SECTION_PARENTS: Dict[str, str] = {
    "Delivery": "Instrumental Delivery form",
    "Newborn Information": "Delivery summary",
}


def extract_repeatable_sections(fc_text: Optional[str]) -> Dict[str, str]:
    """Parse `// IMNID_REPEATABLE_SECTIONS: {"<Form> Section": "<Form>", ...}` metadata from formConditions.js."""
    if not fc_text:
        return {}
    m = _IMNID_REPEATABLE_SECTIONS_RE.search(fc_text)
    if not m:
        return {}
    try:
        parsed = json.loads(m.group(1))
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {
        str(k): str(v)
        for k, v in parsed.items()
        if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
    }


def extract_cross_section_parents(fc_text: Optional[str]) -> Dict[str, str]:
    """Parse `// IMNID_CROSS_SECTION_PARENTS: {"<Section>": "<TopLevelForm>", ...}` metadata from formConditions.js.

    Falls back to `_DEFAULT_CROSS_SECTION_PARENTS` entries when given an unadapted bundled IMNID
    `formConditions.js` that contains the corresponding IMNID rules without the banner header.
    """
    if not fc_text:
        return {}
    m = _IMNID_CROSS_SECTION_RE.search(fc_text)
    if m:
        try:
            parsed = json.loads(m.group(1))
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            return {
                str(k): str(v)
                for k, v in parsed.items()
                if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
            }
    fallback: Dict[str, str] = {}
    if '"Newborn 2 Information"' in fc_text or "'Newborn 2 Information'" in fc_text:
        fallback["Newborn Information"] = _DEFAULT_CROSS_SECTION_PARENTS["Newborn Information"]
    if '"Instrument Used"' in fc_text or "'Instrument Used'" in fc_text:
        fallback["Delivery"] = _DEFAULT_CROSS_SECTION_PARENTS["Delivery"]
    return fallback
# Fallback list of distinctly-IMNID form names used only when merging an unadapted/legacy
# formConditions.js that lacks an `// IMNID_FORM_NAMES: [...]` metadata header.
_DEFAULT_IMNID_FORM_NAMES: Tuple[str, ...] = (
    "APH CHART",
    "CPAP Followup sheet",
    "DM followup chart",
    "Delivery Monitoring partograph",
    "Delivery summary",
    "Discharge care form",
    "Induction and augmentation chart",
    "Instrumental Delivery form",
    "Investigation sheet",
    "KMC ward follow up sheet",
    "Laboratory",
    "Labour Management",
    "Latent Phase followup",
    "MGSO4 follow up",
    "Maternal History",
    "Medication Administration record",
    "Medication and Intervention",
    "NICU Admission Careform",
    "NICU Progress Care Form",
    "Neonatal referral form",
    "Nurse followup Sheet",
    "PREECLAMPSIA CHART",
    "PROM chart",
    "Pain Management",
    "Physical Examination",
    "Physicians Medication Order",
    "Postpartum care",
    "Progress care form for Referral Hospitals",
    "Stillbirth Evaluation",
    "TOLAC CHART",
    "kick chart",
)

# Also recognize the earlier manual merge block format so re-merging is idempotent
_LEGACY_MANUAL_MERGE_RE = re.compile(
    r"\n*// =+\r?\n// Merged IMNID Form Conditions \(generated by CM-13 Legacy 2\.1 Bulk Importer\)\r?\n// =+\r?\n.*\Z",
    re.S,
)
_MARKER_BLOCK_RE = re.compile(
    r"(?:\r?\n)*" + re.escape(IMNID_START_MARKER) + r".*?" + re.escape(IMNID_END_MARKER) + r"\r?\n?",
    re.S,
)

_IIFE_MARKER = "Bahmni.ConceptSet.FormConditions.rules = (function () {"
_IIFE_START_RE = re.compile(
    r"Bahmni\.ConceptSet\.FormConditions\.rules\s*=\s*\(\s*function\s*\(\s*\)\s*\{",
    re.S,
)
_OBJ_ASSIGN_RE = re.compile(
    r"Bahmni\.ConceptSet\.FormConditions\.rules\s*=\s*(\{.*\})\s*;?\s*(?://[^\n]*\s*|/\*.*?\*/\s*)*$",
    re.S,
)
_TOP_LEVEL_RULE_KEY_RE = re.compile(
    r"""^\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')\s*:\s*function\s*\(""",
    re.M,
)

MERGE_REPORT_HEADER = ["file", "key", "action", "detail"]


@dataclasses.dataclass
class MergeEntry:
    file: str
    key: str
    action: str  # ADDED | MERGED_EXISTING | CHAINED_EXISTING_RULE | UNCHANGED
    detail: str = ""


@dataclasses.dataclass
class MergeResult:
    output_dir: str
    merged_app_path: Optional[str] = None
    merged_fc_path: Optional[str] = None
    merged_skip_logics_path: Optional[str] = None
    backup_app_path: Optional[str] = None
    backup_fc_path: Optional[str] = None
    backup_skip_logics_path: Optional[str] = None
    report_path: Optional[str] = None
    summary_path: Optional[str] = None
    source_description: str = ""
    warnings: List[str] = dataclasses.field(default_factory=list)
    entries: List[MergeEntry] = dataclasses.field(default_factory=list)
    ui_added: int = 0
    ui_merged: int = 0
    ui_unchanged: int = 0
    ui_existing_total: int = 0
    ui_final_total: int = 0
    rules_existing_count: int = 0
    rules_imnid_count: int = 0
    rules_chained_count: int = 0
    previous_imnid_replaced: bool = False
    skip_existing_count: int = 0
    skip_imnid_count: int = 0
    skip_previous_replaced: bool = False

    def summary_line(self) -> str:
        parts = []
        if self.merged_app_path:
            parts.append(
                f"app.json (conceptSetUI: {self.ui_existing_total} existing -> {self.ui_final_total} total; "
                f"added={self.ui_added}, merged={self.ui_merged}, unchanged={self.ui_unchanged})"
            )
        if self.merged_fc_path:
            repl = ", replaced previous IMNID block" if self.previous_imnid_replaced else ""
            parts.append(
                f"formConditions.js ({self.rules_existing_count} existing + {self.rules_imnid_count} IMNID rules, "
                f"chained_collisions={self.rules_chained_count}{repl})"
            )
        if self.merged_skip_logics_path:
            srepl = ", replaced previous IMNID rules" if self.skip_previous_replaced else ""
            parts.append(
                f"skipLogics.json ({self.skip_existing_count} existing + {self.skip_imnid_count} IMNID rules{srepl})"
            )
        return f"Merged Bahmni clinical configs written to {self.output_dir}: " + "; ".join(parts)


def _atomic_write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Fetching existing hospital configs over HTTPS (no SSH required)
# ---------------------------------------------------------------------------
def derive_bahmni_config_urls(base_url: str) -> List[str]:
    """Derive candidate Bahmni clinical config base URLs from a Bahmni/OpenMRS server URL.

    Examples:
      https://172.16.75.128/openmrs -> ['https://172.16.75.128/bahmni_config/openmrs/apps/clinical']
      http://172.16.75.128/openmrs/ws/rest/v1 ->
        ['https://172.16.75.128/bahmni_config/openmrs/apps/clinical',
         'http://172.16.75.128/bahmni_config/openmrs/apps/clinical']
      https://172.16.75.128/bahmni_config/openmrs/apps/clinical -> as-is
    """
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        return []
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urllib.parse.urlparse(raw)
    if not parsed.netloc:
        return []

    path = parsed.path.rstrip("/")
    if "/bahmni_config" in path:
        if path.endswith("/apps/clinical"):
            cfg_path = path
        elif path.endswith("/bahmni_config"):
            cfg_path = path + "/openmrs/apps/clinical"
        else:
            cfg_path = path
    else:
        cfg_path = "/bahmni_config/openmrs/apps/clinical"

    candidates: List[str] = []
    # Prefer HTTPS first (Bahmni 0.93 serves /bahmni_config over Apache SSL by default),
    # then fall back to original scheme if different.
    schemes = ["https", "http"] if parsed.scheme.lower() == "http" else [parsed.scheme.lower()]
    for sc in schemes:
        url = urllib.parse.urlunparse((sc, parsed.netloc, cfg_path, "", "", ""))
        if url not in candidates:
            candidates.append(url)
    return candidates


def _http_get_text(url: str, timeout: int = 15, insecure: bool = True) -> Tuple[Optional[str], Optional[str]]:
    # Always pass unverified SSL context when insecure=True so HTTP -> HTTPS redirects also succeed on self-signed certs
    ctx = ssl._create_unverified_context() if insecure else None
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "IMNID-Hub-Config-Merger/1.0",
            "Accept": "application/json, application/javascript, text/plain, */*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            status = getattr(resp, "status", 200)
            if status != 200:
                return None, f"HTTP {status} from {url}"
            body = resp.read().decode("utf-8-sig", errors="replace")
            return body, None
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code} from {url}"
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc} ({url})"


def _looks_like_html(text: str) -> bool:
    head = (text or "").lstrip()[:200].lower()
    return head.startswith("<!doctype") or head.startswith("<html")


def fetch_live_bahmni_configs(
    base_url: str,
    timeout: int = 15,
    insecure: bool = True,
) -> Tuple[Optional[str], Optional[str], Optional[str], List[str]]:
    """Fetch existing `app.json` and `formConditions.js` from a live Bahmni server over HTTP(S).

    Returns `(app_json_text, form_conditions_text, resolved_base_url, warnings)`.
    """
    candidates = derive_bahmni_config_urls(base_url)
    if not candidates:
        return None, None, None, ["No valid Bahmni server URL provided for config fetch."]
    # Also fall back to plain HTTP if only HTTPS was derived (e.g., Docker containers serving HTTP
    # when user entered a bare IP or https:// without an explicit non-default HTTPS port).
    for c_url in list(candidates):
        if c_url.lower().startswith("https://"):
            p_c = urllib.parse.urlparse(c_url)
            if p_c.port is None:
                http_alt = urllib.parse.urlunparse(("http", p_c.netloc, p_c.path, "", "", ""))
                if http_alt not in candidates:
                    candidates.append(http_alt)

    warnings: List[str] = []
    last_errors: List[str] = []

    for cfg_base in candidates:
        app_url = f"{cfg_base}/app.json"
        fc_url = f"{cfg_base}/formConditions.js"

        app_text, app_err = _http_get_text(app_url, timeout=timeout, insecure=insecure)
        if app_text is not None:
            if _looks_like_html(app_text):
                app_err = f"Received HTML instead of JSON from {app_url}"
                app_text = None
            else:
                try:
                    parsed = json.loads(app_text)
                    if not isinstance(parsed, dict):
                        app_err = f"Unexpected non-object JSON in {app_url}"
                        app_text = None
                except json.JSONDecodeError as exc:
                    app_err = f"Invalid JSON in {app_url}: {exc}"
                    app_text = None

        fc_text, fc_err = _http_get_text(fc_url, timeout=timeout, insecure=insecure)
        if fc_text is not None and _looks_like_html(fc_text):
            fc_err = f"Received HTML instead of JS from {fc_url}"
            fc_text = None

        if app_text is not None or fc_text is not None:
            if app_err:
                warnings.append(f"Could not fetch app.json: {app_err}")
            if fc_err:
                warnings.append(f"Could not fetch formConditions.js: {fc_err}")
            return app_text, fc_text, cfg_base, warnings

        if app_err:
            last_errors.append(app_err)
        if fc_err:
            last_errors.append(fc_err)

    warnings.extend(last_errors or [f"Unable to reach Bahmni clinical configs from {base_url}"])
    return None, None, None, warnings


def derive_skip_logics_urls(base_url: str) -> List[str]:
    """Derive candidate Ethiopia MoH `logicsAndConditions/skipLogics.json` URLs from a Bahmni server URL."""
    clinical_urls = derive_bahmni_config_urls(base_url)
    for c_url in list(clinical_urls):
        if c_url.lower().startswith("https://"):
            p_c = urllib.parse.urlparse(c_url)
            if p_c.port is None:
                http_alt = urllib.parse.urlunparse(("http", p_c.netloc, p_c.path, "", "", ""))
                if http_alt not in clinical_urls:
                    clinical_urls.append(http_alt)
    out: List[str] = []
    for c_url in clinical_urls:
        clean = c_url.rstrip("/")
        if clean.lower().endswith("/clinical"):
            cand = clean[: -len("/clinical")] + "/logicsAndConditions/skipLogics.json"
        else:
            cand = clean + "/../logicsAndConditions/skipLogics.json"
        if cand not in out:
            out.append(cand)
    return out


def fetch_live_skip_logics_json(
    base_url: str,
    timeout: int = 10,
    insecure: bool = True,
) -> Optional[str]:
    """Optionally fetch Ethiopia MoH `openmrs/apps/logicsAndConditions/skipLogics.json` over HTTP(S).

    Returns the raw JSON text only when the endpoint responds HTTP 200 with a valid JSON array.
    Silently returns `None` on standard Bahmni servers (HTTP 404 or non-list body).
    """
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        return None
    # When given an already-resolved clinical config URL (e.g. https://host/bahmni_config/openmrs/apps/clinical),
    # probe ONLY that exact working scheme/host instead of retrying alternate schemes.
    if "/bahmni_config/" in raw and raw.lower().endswith("/clinical"):
        urls = [raw[: -len("/clinical")] + "/logicsAndConditions/skipLogics.json"]
    else:
        urls = derive_skip_logics_urls(raw)
    for sl_url in urls:
        text, _ = _http_get_text(sl_url, timeout=timeout, insecure=insecure)
        if text is None or _looks_like_html(text):
            continue
        try:
            parsed = json.loads(text.lstrip("\ufeff"))
            if isinstance(parsed, list):
                return text
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Merging `conceptSetUI.json` -> `app.json`
# ---------------------------------------------------------------------------
def merge_app_json(
    existing_app_text: str,
    new_ui_text: str,
    *,
    imnid_form_names: Optional[List[str]] = None,
) -> Tuple[str, List[MergeEntry], Dict[str, int]]:
    """Merge `conceptSetUI.json` entries into `app.json['config']['conceptSetUI']`."""
    app_data = json.loads(existing_app_text.lstrip("\ufeff"))
    if not isinstance(app_data, dict):
        raise ValueError("Existing app.json must be a JSON object.")

    new_ui = json.loads(new_ui_text.lstrip("\ufeff"))
    if not isinstance(new_ui, dict):
        raise ValueError("Generated conceptSetUI.json must be a JSON object.")
    # Also support passing a full app.json as the source of conceptSetUI
    if "config" in new_ui and isinstance(new_ui.get("config"), dict) and "conceptSetUI" in new_ui["config"]:
        new_ui = new_ui["config"]["conceptSetUI"]

    cfg = app_data.setdefault("config", {})
    if not isinstance(cfg, dict):
        raise ValueError("Existing app.json 'config' field is not a JSON object.")

    existing_ui = cfg.get("conceptSetUI")
    if existing_ui is None:
        existing_ui = {}
    elif not isinstance(existing_ui, dict):
        raise ValueError("Existing app.json 'config.conceptSetUI' field is not a JSON object.")

    existing_count = len(existing_ui)
    merged_ui: Dict[str, Any] = dict(existing_ui)
    entries: List[MergeEntry] = []
    added = 0
    merged = 0
    unchanged = 0

    for key, val in new_ui.items():
        if key not in merged_ui:
            merged_ui[key] = val
            added += 1
            entries.append(MergeEntry(
                file="app.json",
                key=key,
                action="ADDED",
                detail=json.dumps(val, ensure_ascii=False),
            ))
        else:
            prev = merged_ui[key]
            if prev == val:
                unchanged += 1
                entries.append(MergeEntry(
                    file="app.json",
                    key=key,
                    action="UNCHANGED",
                    detail="Already identical in existing app.json",
                ))
            elif isinstance(prev, dict) and isinstance(val, dict):
                combined = {**prev, **val}
                # If the new IMNID entry switches a coded field to dropdown or plain multiSelect
                # (without autocomplete), clear any stale autocomplete/mutually-exclusive control
                # flags from an earlier merge so Bahmni 0.93 renders the requested UI widget cleanly.
                if (
                    (val.get("dropdown") is True or val.get("multiSelect") is True)
                    and not val.get("autocomplete")
                    and combined.get("autocomplete") is True
                ):
                    combined.pop("autocomplete", None)
                if val.get("dropdown") is True and not val.get("multiSelect") and combined.get("multiSelect") is True:
                    combined.pop("multiSelect", None)
                if val.get("multiSelect") is True and not val.get("dropdown") and combined.get("dropdown") is True:
                    combined.pop("dropdown", None)
                if combined == prev:
                    unchanged += 1
                    entries.append(MergeEntry(
                        file="app.json",
                        key=key,
                        action="UNCHANGED",
                        detail="All IMNID flags already present in existing app.json",
                    ))
                else:
                    merged_ui[key] = combined
                    merged += 1
                    entries.append(MergeEntry(
                        file="app.json",
                        key=key,
                        action="MERGED_EXISTING",
                        detail=f"existing={json.dumps(prev, ensure_ascii=False)} -> merged={json.dumps(combined, ensure_ascii=False)}",
                    ))
            else:
                merged_ui[key] = val
                merged += 1
                entries.append(MergeEntry(
                    file="app.json",
                    key=key,
                    action="MERGED_EXISTING",
                    detail=f"replaced non-dict value with {json.dumps(val, ensure_ascii=False)}",
                ))

    # Clean up stale outer-form `allowAddMore: true` (e.g. from v1.1.18) whenever the new config
    # moves `allowAddMore` onto the inner `<Form> Section` wrapper concept set, so the `+` icon
    # moves off the left-panel form tab and into `[+ Add Section]` inside the form.
    inner_section_bases: Set[str] = set()
    for k, v in new_ui.items():
        if isinstance(v, dict) and v.get("allowAddMore") is True:
            kl = k.strip().lower()
            for suf in (" section set 2", " section set", " section"):
                if kl.endswith(suf):
                    base = k.strip()[: len(k.strip()) - len(suf)].strip().lower()
                    if base:
                        inner_section_bases.add(base)
                        inner_section_bases.add(base + " form")
                    break
    if inner_section_bases:
        new_ui_lower = {k.strip().lower() for k in new_ui}
        imnid_form_exact = {n.strip() for n in (imnid_form_names or []) if isinstance(n, str) and n.strip()}
        for existing_k in list(merged_ui.keys()):
            ek_low = existing_k.strip().lower()
            if ek_low in inner_section_bases and ek_low not in new_ui_lower:
                # If we know the exact IMNID form names for this deployment, never strip
                # `allowAddMore` from a pre-existing hospital form that IMNID renamed around
                # (e.g. hospital's "Medication Administration Record" vs IMNID's
                # "Medication Administration record form").
                if imnid_form_exact and existing_k.strip() not in imnid_form_exact:
                    continue
                ev = merged_ui.get(existing_k)
                if isinstance(ev, dict) and ev.get("allowAddMore") is True:
                    updated = {fk: fv for fk, fv in ev.items() if fk != "allowAddMore"}
                    if updated:
                        merged_ui[existing_k] = updated
                    else:
                        merged_ui.pop(existing_k, None)
                    merged += 1
                    entries.append(MergeEntry(
                        file="app.json",
                        key=existing_k,
                        action="MERGED_EXISTING",
                        detail="Moved allowAddMore from outer form tab to inner repeatable Section set",
                    ))

    cfg["conceptSetUI"] = merged_ui
    out_text = json.dumps(app_data, indent=4, ensure_ascii=False) + "\n"
    # Re-validate JSON output
    json.loads(out_text)

    stats = {
        "existing_total": existing_count,
        "final_total": len(merged_ui),
        "added": added,
        "merged": merged,
        "unchanged": unchanged,
    }
    return out_text, entries, stats


# ---------------------------------------------------------------------------
# Merging `formConditions.js` (idempotent + rule chaining)
# ---------------------------------------------------------------------------
def strip_previous_imnid_block(existing_fc_text: str) -> Tuple[str, bool]:
    """Remove any previously merged IMNID block so re-merging is 100% idempotent."""
    text = (existing_fc_text or "").lstrip("\ufeff")
    replaced = False

    if IMNID_START_MARKER in text and IMNID_END_MARKER in text:
        new_text, n = _MARKER_BLOCK_RE.subn("\n", text)
        if n > 0:
            text = new_text
            replaced = True

    if _LEGACY_MANUAL_MERGE_RE.search(text):
        text = _LEGACY_MANUAL_MERGE_RE.sub("", text)
        replaced = True

    return text.rstrip(), replaced


def _extract_rule_keys(js_text: str) -> List[str]:
    """Extract top-level rule keys declared in a Bahmni formConditions.js file."""
    keys: List[str] = []
    seen: Set[str] = set()
    for m in _TOP_LEVEL_RULE_KEY_RE.finditer(js_text or ""):
        raw_dq, raw_sq = m.group(1), m.group(2)
        if raw_dq is not None:
            try:
                k = json.loads(f'"{raw_dq}"')
            except json.JSONDecodeError:
                k = raw_dq
        else:
            k = raw_sq.replace("\\'", "'").replace("\\\\", "\\")
        if k not in seen:
            seen.add(k)
            keys.append(k)
    return keys


def _extract_imnid_rules_expr(new_fc_text: str) -> Tuple[str, str]:
    """Extract `(header_comments, js_expr_evaluating_to_rules_object)` from IMNID formConditions.js."""
    text = (new_fc_text or "").lstrip("\ufeff").strip()

    # If someone passes a previously merged file as the "new" file, extract just the IMNID inner block
    # while preserving any embedded IMNID metadata comment headers.
    if IMNID_START_MARKER in text and IMNID_END_MARKER in text:
        m = _MARKER_BLOCK_RE.search(text)
        if m:
            inner = m.group(0)
            im = re.search(r"var _imnidRules = (\(\s*function\s*\(\)\s*\{.*?\}\s*\)\(\));", inner, re.S)
            if im:
                meta_lines = [
                    ln for ln in inner.splitlines()
                    if ln.lstrip().startswith((
                        "// IMNID_FORM_NAMES:",
                        "// IMNID_CROSS_SECTION_PARENTS:",
                        "// IMNID_CROSS_SECTIONS:",
                        "// IMNID_REPEATABLE_SECTIONS:",
                        "// IMNID_REUSED_TARGETS:",
                        "// IMNID_NOT_IN_IMPORT_TARGETS:",
                    ))
                ]
                hdr = "\n".join(meta_lines) if meta_lines else "// Extracted IMNID rules block"
                return hdr, im.group(1)

    m_iife = _IIFE_START_RE.search(text)
    if m_iife:
        header = text[:m_iife.start()].rstrip()
        tail = text[m_iife.end():].rstrip()
        # Strip trailing single-line or block comments after the IIFE closing
        tail_clean = re.sub(r"(?:\s*(?://[^\n]*|/\*.*?\*/))+\s*$", "", tail, flags=re.S).rstrip()
        if tail_clean.endswith("})();"):
            body = tail_clean[:-5]
        elif tail_clean.endswith("}());"):
            body = tail_clean[:-5]
        elif tail_clean.endswith("})()"):
            body = tail_clean[:-4]
        elif tail_clean.endswith("}())"):
            body = tail_clean[:-4]
        else:
            raise ValueError("Unsupported IIFE closing in generated formConditions.js.")
        return header, "(function () {" + body + "})()"

    m_obj = _OBJ_ASSIGN_RE.search(text)
    if m_obj:
        header = text[:m_obj.start()].rstrip()
        return header, "(" + m_obj.group(1) + ")"

    raise ValueError(
        "Could not recognize generated formConditions.js format "
        "(expected 'Bahmni.ConceptSet.FormConditions.rules = (function () { ... })();' or object literal)."
    )


def merge_form_conditions_js(
    existing_fc_text: str,
    new_fc_text: str,
) -> Tuple[str, List[MergeEntry], Dict[str, Any]]:
    """Idempotently merge IMNID formConditions.js into a hospital's existing formConditions.js.

    Existing hospital rules are preserved verbatim; any rule key that already exists
    on the hospital server is chained with the IMNID rule so both execute and combine
    their `{ show, hide, enable, disable }` results.
    """
    base_fc, replaced_prev = strip_previous_imnid_block(existing_fc_text)
    header_comments, imnid_expr = _extract_imnid_rules_expr(new_fc_text)

    # Upgrade legacy IMNID `ap()` helper so targets missing from the current Bahmni scope
    # are skipped silently instead of raising "No element found with name : ...".
    if _OLD_AP_FN_RE.search(imnid_expr):
        imnid_expr = _OLD_AP_FN_RE.sub(
            "function ap(c, fn, f, name, pred) { if (!f || !Object.prototype.hasOwnProperty.call(f, name)) return; if (pred(f, fn))",
            imnid_expr,
            count=1,
        )

    # Resolve exact IMNID form names for guarding pre-existing hospital rules (e.g. Maternal Status -> ART)
    exact_imnid_forms: List[str] = []
    m_fnames = _IMNID_FORM_NAMES_RE.search(new_fc_text or "")
    if m_fnames:
        try:
            parsed_fnames = json.loads(m_fnames.group(1))
            if isinstance(parsed_fnames, list):
                exact_imnid_forms = [str(x) for x in parsed_fnames if isinstance(x, str) and x.strip()]
        except ValueError:
            exact_imnid_forms = []

    exact_cross_sections: Dict[str, str] = {}
    m_cs = _IMNID_CROSS_SECTION_RE.search(new_fc_text or "")
    if m_cs:
        try:
            parsed_cs = json.loads(m_cs.group(1))
            if isinstance(parsed_cs, dict):
                exact_cross_sections = {
                    str(k): str(v)
                    for k, v in parsed_cs.items()
                    if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
                }
        except ValueError:
            exact_cross_sections = {}

    repeatable_sections = extract_repeatable_sections(new_fc_text)

    use_prefix_fallback = not exact_imnid_forms
    use_cs_prefix_fallback = not exact_cross_sections
    imnid_form_map_json = json.dumps(
        {name: True for name in (exact_imnid_forms or list(_DEFAULT_IMNID_FORM_NAMES))},
        ensure_ascii=False,
    )
    imnid_prefixes_json = json.dumps(
        list(_DEFAULT_IMNID_FORM_NAMES) if use_prefix_fallback else [],
        ensure_ascii=False,
    )
    cross_sections_json = json.dumps(
        exact_cross_sections or _DEFAULT_CROSS_SECTION_PARENTS,
        ensure_ascii=False,
        sort_keys=True,
    )
    repeatable_sections_json = json.dumps(
        repeatable_sections,
        ensure_ascii=False,
        sort_keys=True,
    )
    cs_fallback_js = "true" if use_cs_prefix_fallback else "false"

    existing_keys = _extract_rule_keys(base_fc)
    existing_key_set = set(existing_keys)
    imnid_keys = _extract_rule_keys(imnid_expr)

    entries: List[MergeEntry] = []
    chained_count = 0
    for k in imnid_keys:
        if k in existing_key_set:
            chained_count += 1
            entries.append(MergeEntry(
                file="formConditions.js",
                key=k,
                action="CHAINED_EXISTING_RULE",
                detail="Rule key already exists on server; chained existing hospital rule + IMNID rule",
            ))
        else:
            entries.append(MergeEntry(
                file="formConditions.js",
                key=k,
                action="ADDED",
                detail="Added IMNID rule",
            ))

    block_lines = [
        IMNID_START_MARKER,
        "// Merged IMNID Form Conditions (generated by IMNID Hub Legacy 2.1)",
    ]
    if header_comments:
        block_lines.append(header_comments)

    block_lines.extend([
        ";(function () {",
        "  Bahmni = typeof Bahmni !== 'undefined' ? Bahmni : {};",
        "  Bahmni.ConceptSet = Bahmni.ConceptSet || {};",
        "  Bahmni.ConceptSet.FormConditions = Bahmni.ConceptSet.FormConditions || {};",
        "  var _target = Bahmni.ConceptSet.FormConditions.rules = Bahmni.ConceptSet.FormConditions.rules || {};",
        "  var _imnidForms = " + imnid_form_map_json + ";",
        "  var _imnidPrefixes = " + imnid_prefixes_json + ";",
        "  var _crossSectionParents = " + cross_sections_json + ";",
        "  var _repeatableSections = " + repeatable_sections_json + ";",
        "  var _csPrefixFallback = " + cs_fallback_js + ";",
        "  function _isImnidForm(fn) {",
        "    if (!fn) return false;",
        "    if (_imnidForms[fn]) return true;",
        "    for (var i = 0; i < _imnidPrefixes.length; i++) {",
        "      if (fn === _imnidPrefixes[i] || fn.indexOf(_imnidPrefixes[i] + ' form') === 0) return true;",
        "    }",
        "    return false;",
        "  }",
        "  function _shouldExpandCrossSection(sectionName, rootFormName) {",
        "    if (!sectionName || !rootFormName) return false;",
        "    if (_crossSectionParents[sectionName] === rootFormName) return true;",
        "    if (!_csPrefixFallback) return false;",
        "    var keys = Object.keys(_crossSectionParents);",
        "    for (var i = 0; i < keys.length; i++) {",
        "      var sk = keys[i], fk = _crossSectionParents[sk];",
        "      var secMatch = (sectionName === sk || sectionName.indexOf(sk + ' set') === 0);",
        "      var formMatch = (rootFormName === fk || rootFormName.indexOf(fk + ' form') === 0);",
        "      if (secMatch && formMatch) return true;",
        "    }",
        "    return false;",
        "  }",
        "  function _stampFormRoot(node, rootObs) {",
        "    if (!node || typeof node !== 'object') return;",
        "    try {",
        "      Object.defineProperty(node, '__imnidFormRoot', {",
        "        value: rootObs, configurable: true, writable: true, enumerable: false",
        "      });",
        "    } catch (e) {}",
        "    if (typeof node.cloneNew === 'function' && !node.cloneNew.__imnidWrapped) {",
        "      var _origClone = node.cloneNew;",
        "      var _wrappedClone = function () {",
        "        var cloned = _origClone.apply(this, arguments);",
        "        _stampFormRoot(cloned, rootObs);",
        "        return cloned;",
        "      };",
        "      _wrappedClone.__imnidWrapped = true;",
        "      node.cloneNew = _wrappedClone;",
        "    }",
        "    if (node.groupMembers && node.groupMembers.length) {",
        "      for (var i = 0; i < node.groupMembers.length; i++) {",
        "        _stampFormRoot(node.groupMembers[i], rootObs);",
        "      }",
        "    }",
        "  }",
        "  // Bahmni 0.93 passes each field's immediate parent section (not the top-level form) as",
        "  // rootObservation on user click (observation.html). Track each IMNID form's true root so:",
        "  //  1) cross-section triggers (Number of Newborns, Instrumental delivery) can show/hide sibling sections,",
        "  //  2) form-name guards (fn === 'NICU Admission Careform', hospital rule guard) see the real top-level form.",
        "  var _currentRootName = null;",
        "  var _currentScopeName = null;",
        "  var _clearScopeTimer = null;",
        "  function _scheduleClearScope() {",
        "    if (_clearScopeTimer || typeof setTimeout !== 'function') return;",
        "    _clearScopeTimer = setTimeout(function () {",
        "      _currentRootName = null; _currentScopeName = null; _clearScopeTimer = null;",
        "    }, 0);",
        "  }",
        "  function _resolveFormName(fn) {",
        "    if (fn && _repeatableSections[fn]) {",
        "      return _repeatableSections[fn];",
        "    }",
        "    if (_currentRootName && (fn === _currentScopeName || fn === _currentRootName)) {",
        "      return _currentRootName;",
        "    }",
        "    return fn;",
        "  }",
        "  if (typeof Bahmni.ConceptSet.ObservationMapper === 'function' && !Bahmni.ConceptSet.ObservationMapper.__imnidWrapped) {",
        "    var _OrigObsMapper = Bahmni.ConceptSet.ObservationMapper;",
        "    var _WrappedObsMapper = function () {",
        "      var inst = new _OrigObsMapper();",
        "      if (inst && typeof inst.map === 'function') {",
        "        var _origMap = inst.map;",
        "        inst.map = function () {",
        "          var rootObs = _origMap.apply(inst, arguments);",
        "          if (rootObs && rootObs.concept && _isImnidForm(rootObs.concept.name)) {",
        "            _stampFormRoot(rootObs, rootObs);",
        "          }",
        "          return rootObs;",
        "        };",
        "      }",
        "      return inst;",
        "    };",
        "    _WrappedObsMapper.__imnidWrapped = true;",
        "    Bahmni.ConceptSet.ObservationMapper = _WrappedObsMapper;",
        "  }",
        "  if (Bahmni.Common && Bahmni.Common.Obs && Bahmni.Common.Obs.ObservationUtil &&",
        "      typeof Bahmni.Common.Obs.ObservationUtil.flattenObsToArray === 'function' &&",
        "      !Bahmni.Common.Obs.ObservationUtil.flattenObsToArray.__imnidWrapped) {",
        "    var _origFlatten = Bahmni.Common.Obs.ObservationUtil.flattenObsToArray;",
        "    var _wrappedFlatten = function (observations) {",
        "      if (observations && observations.length === 1 && observations[0] && observations[0].concept) {",
        "        var single = observations[0];",
        "        var sName = single.concept.name;",
        "        if (_isImnidForm(sName)) {",
        "          _stampFormRoot(single, single);",
        "          _currentRootName = sName;",
        "          _currentScopeName = sName;",
        "          _scheduleClearScope();",
        "        } else if (single.__imnidFormRoot && single.__imnidFormRoot.concept) {",
        "          var rootForm = single.__imnidFormRoot;",
        "          var rName = rootForm.concept.name;",
        "          _currentRootName = rName;",
        "          _currentScopeName = sName;",
        "          _scheduleClearScope();",
        "          if (_shouldExpandCrossSection(sName, rName)) {",
        "            return _origFlatten.call(this, [rootForm]);",
        "          }",
        "        } else if (_repeatableSections[sName]) {",
        "          var ownerForm = _repeatableSections[sName];",
        "          _stampFormRoot(single, { concept: { name: ownerForm } });",
        "          _currentRootName = ownerForm;",
        "          _currentScopeName = sName;",
        "          _scheduleClearScope();",
        "        } else {",
        "          _currentRootName = null;",
        "          _currentScopeName = null;",
        "        }",
        "      }",
        "      return _origFlatten.apply(this, arguments);",
        "    };",
        "    _wrappedFlatten.__imnidWrapped = true;",
        "    Bahmni.Common.Obs.ObservationUtil.flattenObsToArray = _wrappedFlatten;",
        "  }",
        "  // Guard pre-existing hospital rules (e.g. Maternal Status -> ART) from firing inside IMNID forms",
        "  // (both on initial load and on sub-section clicks) while keeping them 100% active on hospital forms.",
        "  Object.keys(_target).forEach(function (k) {",
        "    var origFn = _target[k];",
        "    if (typeof origFn === 'function') {",
        "      _target[k] = function (formName, formFieldValues, patient) {",
        "        if (_isImnidForm(_resolveFormName(formName))) return {};",
        "        return origFn(formName, formFieldValues, patient);",
        "      };",
        "    }",
        "  });",
        "  var _imnidRules = " + imnid_expr + ";",
        "  function _uniqConcat(a, b) {",
        "    var out = [], seen = {};",
        "    (a || []).concat(b || []).forEach(function (v) {",
        "      if (v !== undefined && v !== null && !seen[v]) { seen[v] = true; out.push(v); }",
        "    });",
        "    return out;",
        "  }",
        "  function _combineResults(r1, r2) {",
        "    var out = {};",
        "    ['show', 'hide', 'enable', 'disable'].forEach(function (prop) {",
        "      var merged = _uniqConcat(r1 && r1[prop], r2 && r2[prop]);",
        "      if (merged.length) out[prop] = merged;",
        "    });",
        "    if (!out.show && ((r1 && r1.show) || (r2 && r2.show))) out.show = [];",
        "    if (!out.hide && ((r1 && r1.hide) || (r2 && r2.hide))) out.hide = [];",
        "    var errMsg = (r2 && r2.error) || (r1 && r1.error);",
        "    if (errMsg) out.error = errMsg;",
        "    return out;",
        "  }",
        "  Object.keys(_imnidRules).forEach(function (k) {",
        "    var rawImnidFn = _imnidRules[k];",
        "    var imnidFn = function (formName, formFieldValues, patient) {",
        "      return rawImnidFn(_resolveFormName(formName), formFieldValues, patient);",
        "    };",
        "    var prevFn = _target[k];",
        "    if (typeof prevFn === 'function') {",
        "      _target[k] = function (formName, formFieldValues, patient) {",
        "        return _combineResults(",
        "          prevFn(formName, formFieldValues, patient) || {},",
        "          imnidFn(formName, formFieldValues, patient) || {}",
        "        );",
        "      };",
        "    } else {",
        "      _target[k] = imnidFn;",
        "    }",
        "  });",
        "})();",
        IMNID_END_MARKER,
    ])

    imnid_block = "\n".join(block_lines) + "\n"
    if base_fc:
        merged_text = base_fc + "\n\n" + imnid_block
    else:
        merged_text = imnid_block

    stats = {
        "existing_count": len(existing_keys),
        "imnid_count": len(imnid_keys),
        "chained_count": chained_count,
        "replaced_previous": replaced_prev,
    }
    return merged_text, entries, stats


def validate_js_syntax(js_path: str) -> Optional[str]:
    """Run `node --check` if Node.js is available. Returns error message or None if OK/skipped."""
    try:
        proc = subprocess.run(
            ["node", "--check", js_path],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return (proc.stderr or proc.stdout or "JavaScript syntax error").strip()
    except FileNotFoundError:
        return None
    except Exception as exc:  # noqa: BLE001
        return f"JS check failed: {exc}"
    return None


# ---------------------------------------------------------------------------
# Translating IMNID `formConditions.js` -> Ethiopia MoH `skipLogics.json`
# ---------------------------------------------------------------------------
_SKIP_PRED_RE = re.compile(
    r'P\[(\"(?:[^"\\]|\\.)*\")\]\s*=\s*function\s*\([^)]*\)\s*\{(.*?)\};',
    re.S,
)
_SKIP_FORM_GUARD_RE = re.compile(
    r'^if\s*\(\s*fn\s*===\s*(\"(?:[^"\\]|\\.)*\")\s*\)\s*return\s*(.*?);\s*return\s+false;\s*$',
    re.S,
)
_SKIP_NUM_EQ_RE = re.compile(
    r'^\(?\s*gv\s*\(\s*f\s*,\s*(\"(?:[^"\\]|\\.)*\")\s*\)\s*==\s*\"?(-?\d+(?:\.\d+)?)\"?\s*\)?$'
)
_SKIP_NOT_VP_RE = re.compile(
    r'!vp\s*\(\s*gv\s*\(\s*f\s*,\s*(\"(?:[^"\\]|\\.)*\")\s*\)\s*,\s*\"\.\*\\\\b([^"\\]+)\\\\b\.\*\"\s*\)'
)
_SKIP_NEQ_TERM_RE = re.compile(
    r'gv\s*\(\s*f\s*,\s*(\"(?:[^"\\]|\\.)*\")\s*\)\s*!=\s*\"?([^"\s)&|]+)\"?'
)
_SKIP_TRAILING_NOT_HV_RE = re.compile(
    r'\s*\|\|\s*!hv\s*\(\s*gv\s*\(\s*f\s*,\s*\"(?:[^"\\]|\\.)*\"\s*\)\s*\)\s*'
)


def _extract_imnid_c_table(js_text: str) -> Dict[str, Any]:
    """Extract the `var C = { ... };` coded-answer lookup map from IMNID formConditions.js."""
    m = re.search(r"\bvar\s+C\s*=\s*\{", js_text)
    if not m:
        return {}
    brace_pos = js_text.find("{", m.start())
    if brace_pos < 0:
        return {}
    try:
        obj, _ = json.JSONDecoder().raw_decode(js_text, brace_pos)
        return obj if isinstance(obj, dict) else {}
    except ValueError:
        return {}


def _resolve_skip_code_value(c_table: Dict[str, Any], trigger: str, code_str: str) -> Any:
    meta = c_table.get(trigger)
    if not isinstance(meta, dict):
        return None
    names = meta.get("names")
    if isinstance(names, dict) and code_str in names:
        return names[code_str]
    if meta.get("t") == "b":
        low = code_str.strip().lower()
        if low in ("1", "true", "yes"):
            return True
        if low in ("0", "false", "no"):
            return False
    return None


def _resolve_skip_complement_values(c_table: Dict[str, Any], trigger: str, excluded_codes: Set[str]) -> List[Any]:
    """Return the known answer value(s) of `trigger` NOT in `excluded_codes` (for safe `action: 'hide'`)."""
    meta = c_table.get(trigger)
    if not isinstance(meta, dict):
        return []
    names = meta.get("names")
    out: List[Any] = []
    if isinstance(names, dict) and names:
        for k, v in names.items():
            if str(k) not in excluded_codes and v not in out:
                out.append(v)
        return out
    if meta.get("t") == "b":
        ex_low = {c.strip().lower() for c in excluded_codes}
        if ex_low & {"1", "true", "yes"}:
            return [False]
        if ex_low & {"0", "false", "no"}:
            return [True]
    return []


# Concepts that genuinely exist on pre-existing hospital forms (Vitals, ANC, Lab) and must NEVER
# receive global `action: "show"` in Ethiopia MoH `skipLogics.json` (because `applySkipLogicForConfig()`
# hides `action: "show"` dependents across ALL forms without checking `hasTriggerInForm`).
# Keep this list strictly to true hospital Vitals/ANC/Lab concepts — IMNID-exclusive clinical form
# fields (`LNMP Date`, `HIV Result`, `Appointment date`, `Indication`, `on HAART`, etc.) MUST use
# `action: "show"` so they start hidden by default, appear on Yes, and hide on No.
_SHARED_HOSPITAL_CONCEPTS_LOWER: Set[str] = {
    "alp",
    "alt",
    "ast",
    "bacteria",
    "blood film",
    "bun",
    "creatinine",
    "granulocyte",
    "hbsag",
    "hemoglobin",
    "inr",
    "ketone",
    "ldh",
    "leucocyte esterase",
    "nitrate",
    "parity",
    "peripheral morphology",
    "platelet",
    "protein",
    "pt",
    "ptt",
    "stool exam",
    "sugar",
    "temperature",
    "wbc",
    "wbc urinalysis",
}

# Form-guarded IMNID targets that are genuinely shared across two or more IMNID/hospital forms
# when NOT disambiguated/renamed by the importer (e.g. `Apgar Score` is in both Delivery summary
# and NICU Admission; `Delivery Details` is in both Delivery summary and Instrumental Delivery;
# `If other specify:` is in both NICU Admission and NICU Progress; `Temperature` is in Vitals/APH/NICU).
# When the importer disambiguates a target (e.g. `Delivery Details set 2`, `sensitivity?`), it is
# unique to its IMNID form and safely uses `action: "show"` (hidden by default).
_TRUE_MULTI_FORM_GUARDED_LOWER: Set[str] = {
    "apgar score 1st min",
    "apgar score 5th min",
    "apgar score 10th min",
    "delivery details",
    "if other specify:",
    "sensitivity",
    "temperature",
}
_DISAMBIGUATED_TARGET_RE = re.compile(r"(?:\s+set(?:\s+\d+)?|\?+)$", re.I)


def _extract_json_str_list_header(pattern: re.Pattern, text: str) -> Set[str]:
    m = pattern.search(text or "")
    if not m:
        return set()
    try:
        parsed = json.loads(m.group(1))
        if isinstance(parsed, list):
            return {str(x).strip() for x in parsed if isinstance(x, str) and x.strip()}
    except ValueError:
        pass
    return set()


def _find_negative_multiselect_option(c_table: Dict[str, Any], trigger: str) -> Optional[str]:
    """Return an exact 'None' / 'Not Done' answer name for a multi-select trigger, if any."""
    meta = c_table.get(trigger)
    if not isinstance(meta, dict):
        return None
    names = meta.get("names")
    if not isinstance(names, dict):
        return None
    for v in names.values():
        if isinstance(v, str) and v.strip().lower() in ("none", "not done", "no", "normal"):
            return v
    return None


def generate_skip_logics_from_form_conditions(fc_text: str) -> List[Dict[str, Any]]:
    """Translate IMNID `formConditions.js` predicates into Ethiopia MoH `skipLogics.json` rules.

    Accepts either a standalone IMNID `formConditions.js` or a merged hospital+IMNID file.
    Rules are returned without `logic_key` (assigned during `merge_skip_logics_json`) and
    tagged with `imnid_managed: true` for 100% idempotent re-merges.

    Hospital-safety guarantees (zero impact on existing hospital forms):
    - Targets listed in `// IMNID_NOT_IN_IMPORT_TARGETS: [...]` (from forms not imported into
      this hospital) are omitted completely.
    - Form-guarded predicates (`if (fn === "...")`), targets listed in `// IMNID_REUSED_TARGETS`,
      and well-known shared hospital/CIEL clinical & lab concepts (`Temperature`, `Parity`,
      `Number of previous abortions`, `Hemoglobin`, `WBC`, `ALP`, `Blood film`, `Bacteria`, etc.)
      NEVER receive `action: "show"`, because Ethiopia MoH's `skipLogicProcessor.js`
      `applySkipLogicForConfig()` unconditionally hides `action: "show"` dependents on initial
      load without checking `hasTriggerInForm`. Instead they use `action: "hide"` on complement /
      `"None"` / `"Not Done"` answers (which `skipLogicProcessor.js` scopes via `hasTriggerInForm`),
      or are omitted when no safe hospital-isolated hide rule exists.
    """
    text = (fc_text or "").lstrip("\ufeff")
    if IMNID_START_MARKER in text and IMNID_END_MARKER in text:
        m_blk = _MARKER_BLOCK_RE.search(text)
        if m_blk:
            text = m_blk.group(0)

    not_in_import_lower = {s.lower() for s in _extract_json_str_list_header(_IMNID_NOT_IN_IMPORT_TARGETS_RE, text)}

    c_table = _extract_imnid_c_table(text)
    rules: List[Dict[str, Any]] = []
    seen_targets: Set[str] = set()

    for m_pred in _SKIP_PRED_RE.finditer(text):
        try:
            target = json.loads(m_pred.group(1))
        except ValueError:
            continue
        if not isinstance(target, str) or not target.strip() or target in seen_targets:
            continue

        t_low = target.strip().lower()
        if t_low in not_in_import_lower:
            continue

        body = m_pred.group(2).strip()
        is_form_guarded = False
        m_fg = _SKIP_FORM_GUARD_RE.match(body)
        if m_fg:
            is_form_guarded = True
            expr = m_fg.group(2).strip()
        else:
            if not body.startswith("return "):
                continue
            expr = body[len("return "):].strip()
            if expr.endswith(";"):
                expr = expr[:-1].strip()

        is_shared_hospital_concept = t_low in _SHARED_HOSPITAL_CONCEPTS_LOWER
        # Only force `action: "hide"` on a form-guarded target when it genuinely shares an
        # undisambiguated name with another form (e.g. Temperature, Apgar Score, unrenamed
        # Delivery Details, If other specify:). Renamed targets (`Delivery Details set 2`,
        # `sensitivity?`) and single-form targets (`last culture date`) safely use `action: "show"`.
        is_shared_form_guarded = (
            is_form_guarded
            and not _DISAMBIGUATED_TARGET_RE.search(target.strip())
            and t_low in _TRUE_MULTI_FORM_GUARDED_LOWER
        )
        must_use_safe_hide = is_shared_form_guarded or is_shared_hospital_concept

        rule: Optional[Dict[str, Any]] = None

        # 1. Numeric equality hide: (gv(f,"Gravida")==1)
        m_num = _SKIP_NUM_EQ_RE.match(expr)
        if m_num:
            # Never hide a shared hospital concept (e.g. Parity on existing hospital ANC forms
            # that also collect Gravida = 1, Parity = 0).
            if not is_shared_hospital_concept:
                trigger = json.loads(m_num.group(1))
                raw_num = m_num.group(2)
                num_val: Any = float(raw_num) if "." in raw_num else int(raw_num)
                rule = {
                    "logics": [{"trigger": trigger, "value": num_val, "operator": "="}],
                    "action": "hide",
                    "dependent": target,
                    IMNID_SKIP_LOGIC_TAG: True,
                }

        # 2. Multi-select option: (!vp(gv(f,Q),".*\\bCODE\\b.*")) [|| none-conflict guard]
        elif "!vp(" in expr:
            pairs: List[Tuple[str, str]] = []
            for m_vp in _SKIP_NOT_VP_RE.finditer(expr):
                tr = json.loads(m_vp.group(1))
                code = m_vp.group(2)
                if (tr, code) not in pairs:
                    pairs.append((tr, code))
            triggers = {tr for tr, _ in pairs}
            if len(triggers) == 1:
                trigger = next(iter(triggers))
                if must_use_safe_hide:
                    # Never emit `action: "show"` for a form-guarded or shared hospital concept
                    # (would hide the concept on unrelated hospital forms via applySkipLogicForConfig).
                    # Only hide when the IMNID trigger explicitly selects "None" / "Not Done".
                    neg_val = _find_negative_multiselect_option(c_table, trigger)
                    if neg_val is not None:
                        rule = {
                            "logics": [{"trigger": trigger, "value": neg_val, "operator": "="}],
                            "action": "hide",
                            "dependent": target,
                            IMNID_SKIP_LOGIC_TAG: True,
                        }
                else:
                    vals: List[Any] = []
                    for _, code in pairs:
                        val = _resolve_skip_code_value(c_table, trigger, code)
                        if val is not None and val not in vals:
                            vals.append(val)
                    if len(vals) == 1:
                        rule = {
                            "logics": [{"trigger": trigger, "value": vals[0], "operator": "="}],
                            "action": "show",
                            "dependent": target,
                            IMNID_SKIP_LOGIC_TAG: True,
                        }
                    elif len(vals) > 1:
                        rule = {
                            "logics": [{"trigger": trigger, "orValues": vals, "operator": "OR"}],
                            "action": "show",
                            "dependent": target,
                            IMNID_SKIP_LOGIC_TAG: True,
                        }

        # 3. Single-choice equality or multi-value OR:
        #    (gv(f,Q)!="1") [|| !hv(gv(f,Q))]  OR  (gv(f,Q)!="1" && gv(f,Q)!="2" ...)
        elif "gv(" in expr and "!=" in expr:
            cleaned = _SKIP_TRAILING_NOT_HV_RE.sub("", expr).strip()
            while cleaned.startswith("(") and cleaned.endswith(")"):
                inner = cleaned[1:-1].strip()
                depth = 0
                balanced = True
                for ch in inner:
                    if ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                        if depth < 0:
                            balanced = False
                            break
                if balanced and depth == 0:
                    cleaned = inner
                else:
                    break
            parts = [p.strip() for p in cleaned.split("&&")]
            neq_pairs: List[Tuple[str, str]] = []
            all_valid = bool(parts)
            for part in parts:
                p_strip = part.strip("() ").strip()
                m_neq = _SKIP_NEQ_TERM_RE.fullmatch(p_strip)
                if not m_neq:
                    all_valid = False
                    break
                neq_pairs.append((json.loads(m_neq.group(1)), m_neq.group(2)))
            triggers = {tr for tr, _ in neq_pairs}
            if all_valid and len(triggers) == 1:
                trigger = next(iter(triggers))
                codes = [c for _, c in neq_pairs]
                if must_use_safe_hide:
                    comp_vals = _resolve_skip_complement_values(c_table, trigger, set(codes))
                    if len(comp_vals) == 1:
                        rule = {
                            "logics": [{"trigger": trigger, "value": comp_vals[0], "operator": "="}],
                            "action": "hide",
                            "dependent": target,
                            IMNID_SKIP_LOGIC_TAG: True,
                        }
                    elif len(comp_vals) > 1:
                        rule = {
                            "logics": [{"trigger": trigger, "orValues": comp_vals, "operator": "OR"}],
                            "action": "hide",
                            "dependent": target,
                            IMNID_SKIP_LOGIC_TAG: True,
                        }
                else:
                    vals = []
                    for code in codes:
                        val = _resolve_skip_code_value(c_table, trigger, code)
                        if val is not None and val not in vals:
                            vals.append(val)
                    if len(vals) == 1:
                        rule = {
                            "logics": [{"trigger": trigger, "value": vals[0], "operator": "="}],
                            "action": "show",
                            "dependent": target,
                            IMNID_SKIP_LOGIC_TAG: True,
                        }
                    elif len(vals) > 1:
                        rule = {
                            "logics": [{"trigger": trigger, "orValues": vals, "operator": "OR"}],
                            "action": "show",
                            "dependent": target,
                            IMNID_SKIP_LOGIC_TAG: True,
                        }

        if rule is not None:
            seen_targets.add(target)
            rules.append(rule)

    return rules


def merge_skip_logics_json(
    existing_skip_text: str,
    new_fc_text: Optional[str] = None,
    new_rules: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[str, List[MergeEntry], Dict[str, Any]]:
    """Idempotently merge IMNID skip rules into an Ethiopia MoH `skipLogics.json` array.

    - Preserves `configs[0]` (initial `hiddenFields` entry) and ALL existing hospital rules
      verbatim with their original `logic_key`s.
    - Strips any previously merged `imnid_managed: true` entries so re-running is 100% idempotent.
    - Appends fresh IMNID rules numbered sequentially from `max(existing logic_key) + 1`.
    """
    raw_list = json.loads((existing_skip_text or "").lstrip("\ufeff"))
    if not isinstance(raw_list, list):
        raise ValueError("Existing skipLogics.json must be a JSON array.")

    kept: List[Any] = []
    prev_imnid_removed = 0
    existing_dependents: Set[str] = set()
    max_key = 0

    for item in raw_list:
        if isinstance(item, dict) and item.get(IMNID_SKIP_LOGIC_TAG) is True:
            prev_imnid_removed += 1
            continue
        kept.append(item)
        if isinstance(item, dict):
            lk = item.get("logic_key")
            if isinstance(lk, int) and not isinstance(lk, bool) and lk > max_key:
                max_key = lk
            dep = item.get("dependent")
            if isinstance(dep, str) and dep.strip() and dep.strip().lower() != "none":
                existing_dependents.add(dep.strip())

    imnid_rules = (
        list(new_rules)
        if new_rules is not None
        else generate_skip_logics_from_form_conditions(new_fc_text or "")
    )

    merged: List[Any] = list(kept)
    entries: List[MergeEntry] = []
    next_key = max_key + 1

    for r in imnid_rules:
        if not isinstance(r, dict):
            continue
        dep = str(r.get("dependent") or "").strip()
        if not dep:
            continue
        # Never override or interfere with an existing hospital skip rule for the same dependent!
        if dep in existing_dependents:
            entries.append(MergeEntry(
                file="skipLogics.json",
                key=dep,
                action="SKIPPED_EXISTING_HOSPITAL_RULE",
                detail="Preserved existing hospital skipLogics.json rule without overriding dependent",
            ))
            continue
        rule_copy = dict(r)
        rule_copy["logic_key"] = next_key
        rule_copy[IMNID_SKIP_LOGIC_TAG] = True
        next_key += 1
        merged.append(rule_copy)

        trig_desc = ", ".join(
            f"{l.get('trigger')} {l.get('operator')} {l.get('value', l.get('orValues'))}"
            for l in (rule_copy.get("logics") or [])
            if isinstance(l, dict)
        )
        entries.append(MergeEntry(
            file="skipLogics.json",
            key=dep,
            action="ADDED",
            detail=f"logic_key={rule_copy['logic_key']} action={rule_copy.get('action')} when {trig_desc}",
        ))

    out_text = json.dumps(merged, indent=2, ensure_ascii=False) + "\n"
    json.loads(out_text)

    stats = {
        "existing_count": len(kept),
        "imnid_count": len(merged) - len(kept),
        "final_total": len(merged),
        "replaced_previous": prev_imnid_removed > 0,
        "previous_imnid_removed": prev_imnid_removed,
    }
    return out_text, entries, stats


# ---------------------------------------------------------------------------
# End-to-end orchestration & writing outputs
# ---------------------------------------------------------------------------
def write_merged_configs(
    out_dir: str,
    new_ui_text: Optional[str] = None,
    new_fc_text: Optional[str] = None,
    existing_app_text: Optional[str] = None,
    existing_fc_text: Optional[str] = None,
    base_url: Optional[str] = None,
    insecure: bool = True,
    timeout: int = 15,
    deployment_type: str = "centos",
    existing_skip_logics_text: Optional[str] = None,
) -> MergeResult:
    """Fetch existing hospital configs (when not supplied directly) and write merged + backup files."""
    os.makedirs(out_dir, exist_ok=True)
    merged_dir = os.path.join(out_dir, "merged")
    backup_dir = os.path.join(out_dir, "backup")

    res = MergeResult(output_dir=out_dir)

    # Fetch missing existing files over HTTPS if base_url is provided
    need_app = bool(new_ui_text) and existing_app_text is None
    need_fc = bool(new_fc_text) and existing_fc_text is None
    resolved_live_url: Optional[str] = None
    if base_url and (need_app or need_fc):
        fetched_app, fetched_fc, resolved_url, fetch_warns = fetch_live_bahmni_configs(
            base_url, timeout=timeout, insecure=insecure
        )
        res.warnings.extend(fetch_warns)
        if resolved_url:
            resolved_live_url = resolved_url
            res.source_description = f"Fetched live over HTTP(S) from {resolved_url}"
        if need_app and fetched_app is not None:
            existing_app_text = fetched_app
        if need_fc and fetched_fc is not None:
            existing_fc_text = fetched_fc
        elif (
            need_fc
            and fetched_fc is None
            and fetched_app is not None
            and any("HTTP 404" in str(w) and "formConditions.js" in str(w) for w in fetch_warns)
        ):
            # Server's clinical config endpoint is live (app.json returned 200) and confirmed
            # formConditions.js does not yet exist (HTTP 404). Initialize a clean empty rules stub
            # so fresh CentOS/Ubuntu/Windows Bahmni servers receive skip patterns safely without
            # ever risking overwriting an existing file on network/500 errors.
            existing_fc_text = "Bahmni.ConceptSet.FormConditions.rules = {};\n"
            res.warnings.append(
                "Server confirmed no existing formConditions.js (HTTP 404); initialized a fresh empty "
                "rules stub so IMNID skip patterns can be merged safely."
            )
    elif existing_app_text is not None or existing_fc_text is not None or existing_skip_logics_text is not None:
        res.source_description = "Loaded from uploaded/local existing hospital config file(s)"

    # Optional Ethiopia MoH Bahmni Docker skipLogics.json live fetch: only probe the exact
    # already-reachable `resolved_live_url` (never hang probing an unreachable host!).
    if resolved_live_url and new_fc_text and existing_skip_logics_text is None:
        fetched_skip = fetch_live_skip_logics_json(
            resolved_live_url, timeout=min(timeout, 5), insecure=insecure
        )
        if fetched_skip is not None:
            existing_skip_logics_text = fetched_skip

    all_entries: List[MergeEntry] = []

    # 1. Merge conceptSetUI.json -> app.json
    if new_ui_text is not None:
        if existing_app_text is not None:
            backup_app = os.path.join(backup_dir, "app.json")
            _atomic_write_text(backup_app, existing_app_text)
            res.backup_app_path = backup_app

            imnid_fnames_for_app: Optional[List[str]] = None
            if new_fc_text:
                m_fnames_app = _IMNID_FORM_NAMES_RE.search(new_fc_text)
                if m_fnames_app:
                    try:
                        parsed_fn = json.loads(m_fnames_app.group(1))
                        if isinstance(parsed_fn, list):
                            imnid_fnames_for_app = [str(x) for x in parsed_fn if isinstance(x, str) and x.strip()]
                    except ValueError:
                        imnid_fnames_for_app = None

            merged_app_text, ui_entries, ui_stats = merge_app_json(
                existing_app_text,
                new_ui_text,
                imnid_form_names=imnid_fnames_for_app,
            )
            merged_app = os.path.join(merged_dir, "app.json")
            _atomic_write_text(merged_app, merged_app_text)
            res.merged_app_path = merged_app
            res.ui_existing_total = ui_stats["existing_total"]
            res.ui_final_total = ui_stats["final_total"]
            res.ui_added = ui_stats["added"]
            res.ui_merged = ui_stats["merged"]
            res.ui_unchanged = ui_stats["unchanged"]
            all_entries.extend(ui_entries)
        else:
            res.warnings.append(
                "Existing hospital app.json was not available; skipped merging conceptSetUI.json into app.json."
            )

    # 2. Merge formConditions.js
    if new_fc_text is not None:
        if existing_fc_text is not None:
            backup_fc = os.path.join(backup_dir, "formConditions.js")
            _atomic_write_text(backup_fc, existing_fc_text)
            res.backup_fc_path = backup_fc

            merged_fc_text, fc_entries, fc_stats = merge_form_conditions_js(existing_fc_text, new_fc_text)
            merged_fc = os.path.join(merged_dir, "formConditions.js")
            _atomic_write_text(merged_fc, merged_fc_text)
            js_err = validate_js_syntax(merged_fc)
            if js_err:
                try:
                    os.unlink(merged_fc)
                except OSError:
                    pass
                raise ValueError(f"Merged formConditions.js failed syntax validation: {js_err}")
            res.merged_fc_path = merged_fc
            res.rules_existing_count = fc_stats["existing_count"]
            res.rules_imnid_count = fc_stats["imnid_count"]
            res.rules_chained_count = fc_stats["chained_count"]
            res.previous_imnid_replaced = fc_stats["replaced_previous"]
            all_entries.extend(fc_entries)
        else:
            res.warnings.append(
                "Existing hospital formConditions.js was not available; skipped merging formConditions.js."
            )

    # 2b. Optionally merge Ethiopia MoH `logicsAndConditions/skipLogics.json`
    #     (ONLY when the target server actually has `skipLogics.json`; standard Bahmni servers untouched)
    if new_fc_text is not None and existing_skip_logics_text is not None:
        backup_skip = os.path.join(backup_dir, "skipLogics.json")
        _atomic_write_text(backup_skip, existing_skip_logics_text)
        res.backup_skip_logics_path = backup_skip

        merged_skip_text, skip_entries, skip_stats = merge_skip_logics_json(
            existing_skip_logics_text, new_fc_text=new_fc_text
        )
        merged_skip = os.path.join(merged_dir, "skipLogics.json")
        _atomic_write_text(merged_skip, merged_skip_text)
        res.merged_skip_logics_path = merged_skip
        res.skip_existing_count = skip_stats["existing_count"]
        res.skip_imnid_count = skip_stats["imnid_count"]
        res.skip_previous_replaced = skip_stats["replaced_previous"]
        all_entries.extend(skip_entries)

    # 3. Write merge_report.csv (conflicts/merges first)
    action_rank = {
        "CHAINED_EXISTING_RULE": 0,
        "SKIPPED_EXISTING_HOSPITAL_RULE": 0,
        "MERGED_EXISTING": 1,
        "ADDED": 2,
        "UNCHANGED": 3,
    }
    all_entries.sort(key=lambda e: (action_rank.get(e.action, 9), e.file, e.key.lower()))
    res.entries = all_entries

    if all_entries:
        report_path = os.path.join(out_dir, "merge_report.csv")
        tmp_rep = report_path + ".tmp"
        with open(tmp_rep, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(MERGE_REPORT_HEADER)
            for e in all_entries:
                w.writerow([e.file, e.key, e.action, e.detail])
        os.replace(tmp_rep, report_path)
        res.report_path = report_path

    # 4. Write merge_summary.txt
    summary_lines = [
        "Bahmni 0.93 Clinical Config Merge Summary",
        "=========================================",
        f"Existing config source: {res.source_description or '(none)'}",
        "",
    ]
    if res.merged_app_path:
        summary_lines.append(
            f"app.json: {res.ui_existing_total} existing conceptSetUI entries -> "
            f"{res.ui_final_total} total (added={res.ui_added}, merged={res.ui_merged}, unchanged={res.ui_unchanged})"
        )
    if res.merged_fc_path:
        summary_lines.append(
            f"formConditions.js: {res.rules_existing_count} existing hospital rules + "
            f"{res.rules_imnid_count} IMNID rules (chained_collisions={res.rules_chained_count}, "
            f"replaced_previous_imnid_block={res.previous_imnid_replaced})"
        )
    if res.merged_skip_logics_path:
        summary_lines.append(
            f"skipLogics.json: {res.skip_existing_count} existing hospital rules + "
            f"{res.skip_imnid_count} IMNID rules "
            f"(replaced_previous_imnid_rules={res.skip_previous_replaced})"
        )
    if res.warnings:
        summary_lines.append("")
        summary_lines.append("Warnings:")
        for w_msg in res.warnings:
            summary_lines.append(f"  - {w_msg}")
    dep_norm = (deployment_type or "centos").strip().lower()
    if dep_norm == "windows_docker":
        deploy_target_hint = (
            "  2. Copy merged/app.json -> <bahmni-config>\\openmrs\\apps\\clinical\\app.json (or via docker cp)\n"
            "  3. Copy merged/formConditions.js -> <bahmni-config>\\openmrs\\apps\\clinical\\formConditions.js (or via docker cp)"
        )
    elif dep_norm == "docker":
        deploy_target_hint = (
            "  2. Copy merged/app.json -> <bahmni-config>/openmrs/apps/clinical/app.json (bind mount, named volume, or docker cp)\n"
            "  3. Copy merged/formConditions.js -> <bahmni-config>/openmrs/apps/clinical/formConditions.js (bind mount, named volume, or docker cp)"
        )
    else:
        deploy_target_hint = (
            "  2. Copy merged/app.json -> /var/www/bahmni_config/openmrs/apps/clinical/app.json\n"
            "  3. Copy merged/formConditions.js -> /var/www/bahmni_config/openmrs/apps/clinical/formConditions.js"
        )
    summary_lines.extend([
        "",
        "Deployment instructions on the hospital Bahmni server:",
        "  1. Keep backup/app.json and backup/formConditions.js safe for rollback.",
        deploy_target_hint,
        "  4. Hard-refresh browser (Ctrl+Shift+R) in Bahmni Clinical Consultation.",
    ])
    summary_path = os.path.join(out_dir, "merge_summary.txt")
    _atomic_write_text(summary_path, "\n".join(summary_lines) + "\n")
    res.summary_path = summary_path

    return res
