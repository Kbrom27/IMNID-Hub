# -*- coding: utf-8 -*-
"""
openmrs3_careforms_importer.py
==============================

Dedicated OpenMRS 3 (O3) Careforms Bundle Importer & UUID Rewriter (CM-19).

Brings the deterministic, non-destructive safety model of Bahmni CM-13 to
OpenMRS 3.x concept + Form Builder JSON schema bundles (such as
`IMNID Careforms` containing `concepts_import.json`, `concept_sets_import.json`,
and matching `.json` / `.form.json` form schemas):

  1. Loads a target server concept snapshot exported by CM-07 (JSON preferred,
     CSV also accepted) — never mutates, renames, retires, or deletes existing
     server concepts or ConvSets.
  2. Walks the bundle folder/ZIP to discover all concept/set JSON pairs and
     matching O3 form schemas (skipping `"Placeholder — concept could not be
     fetched..."` entries unless already present on the server).
  3. Plans every concept and ConvSet deterministically:
       - REUSE             : equivalent concept already exists (same name,
                             datatype, and answer names ignoring order; or
                             matching ConvSet) -> maps source_uuid -> server_uuid
       - CREATE            : no clash -> creates with source_uuid if free,
                             otherwise deterministic uuid5
       - CREATE_RENAMED    : same name with different datatype / different
                             answer count or names / set vs non-set / N/A
                             answer vs question -> appends deterministic suffix
                             (`?`, `??`, `.`, `..`, ` set`, ` set 2`), leaves
                             the existing hospital concept untouched, and maps
                             source_uuid -> new_uuid
       - SKIP_PLACEHOLDER  : skips broken source placeholders
     Also verifies every external/CIEL concept UUID referenced by the forms
     against the CM-07 snapshot and logs any genuinely missing UUIDs.
  4. Copies and rewrites every form schema (`rewritten_forms/`) using the
     resolved `source_uuid -> final_uuid` map — updating `questionOptions.concept`,
     `answers[].concept`, nested `"concept"` refs, AND embedded UUID literals
     inside expressions (`hideWhenExpression`, `failsWhenExpression`,
     `warnsWhenExpression`, `calculateExpression`, etc.) while keeping human-
     readable `label`s intact. Also remaps Maternal / Neonatal `encounterType`
     UUIDs to target server encounter types.
  5. Compares each rewritten schema against existing live O3 forms and applies
     the chosen `existing_form_policy` (`side_by_side`, `update_draft`, or
     `skip`). Forms are created/updated as **unpublished drafts** unless the
     form is explicitly selected in the **Publish Checklist** (`publish_forms`).

Completely isolated from CM-01 through CM-18.
"""
from __future__ import annotations

import copy
import csv
import datetime
import json
import os
import re
import unicodedata
import uuid as uuidlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from backend.core.jobs.resume import get_active_checkpoint
from backend.modules.concepts.import_form_schemas import (
    RESOURCE_NAME,
    create_form,
    create_form_resource,
    delete_form_resource,
    get_form_resources,
    is_form_schema,
    save_form,
    upload_clobdata,
)
from backend.modules.concepts.openmrs_importer import OpenMRSClient, error_detail

VERSION = "1.0.0"

# Fixed namespace for deterministic UUID generation across runs & machines.
CAREFORMS_NAMESPACE = uuidlib.UUID("c8e1a420-3b7d-4f1e-9a2d-7b5e3c1f8a90")

NAME_MAX = 255

_DEFAULT_CONCEPT_DATATYPE_UUIDS: Dict[str, str] = {
    "numeric": "8d4a4488-c2cc-11de-8d13-0010c6dffd0f",
    "coded": "8d4a48b6-c2cc-11de-8d13-0010c6dffd0f",
    "text": "8d4a4ab4-c2cc-11de-8d13-0010c6dffd0f",
    "n/a": "8d4a4c94-c2cc-11de-8d13-0010c6dffd0f",
    "date": "8d4a505e-c2cc-11de-8d13-0010c6dffd0f",
    "time": "8d4a591e-c2cc-11de-8d13-0010c6dffd0f",
    "datetime": "8d4a5af4-c2cc-11de-8d13-0010c6dffd0f",
    "boolean": "8d4a5cca-c2cc-11de-8d13-0010c6dffd0f",
    "complex": "8d4a6242-c2cc-11de-8d13-0010c6dffd0f",
}

_NUMERIC_ATTR_KEYS: Tuple[str, ...] = (
    "units",
    "allowDecimal",
    "lowAbsolute",
    "hiAbsolute",
    "lowNormal",
    "hiNormal",
    "lowCritical",
    "hiCritical",
)

_CANONICAL_DATATYPES: Dict[str, str] = {
    "n/a": "N/A",
    "na": "N/A",
    "none": "N/A",
    "coded": "Coded",
    "text": "Text",
    "numeric": "Numeric",
    "boolean": "Boolean",
    "date": "Date",
    "datetime": "Datetime",
    "time": "Time",
    "complex": "Complex",
}

# Standard UUIDs plus CIEL padded UUIDs (e.g. 1065AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA)
_CONCEPT_UUID_TOKEN_RE = re.compile(
    r"\b([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9]{1,8}A{20,35})\b"
)
_STRICT_UUID_RE = re.compile(
    r"^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9]{1,8}A{20,35})$"
)

_CONCEPT_FILENAMES = ("concepts_import.json", "concepts.json", "concepts_export.json")
_SET_FILENAMES = ("concept_sets_import.json", "concept_sets.json", "concept_sets_export.json")

_MATERNAL_HINTS = ("maternal", "delivery", "labour", "labor", "anc", "postpartum", "preeclampsia", "aph", "prom", "tolac", "mgso4", "stillbirth", "kick", "instrumental", "latent")
_NEONATAL_HINTS = ("neonat", "nicu", "newborn", "cpap", "kmc", "infant", "baby")


def _norm(s: Any) -> str:
    return unicodedata.normalize("NFC", str(s or "")).strip().lower()


def _canon_dt(raw: Any) -> str:
    val = str(raw or "").strip()
    if not val:
        return "N/A"
    return _CANONICAL_DATATYPES.get(val.lower(), val)


def _is_uuid_like(val: Any) -> bool:
    return bool(_STRICT_UUID_RE.match(str(val or "").strip()))


def _truncate_name(base: str, suffix: str) -> str:
    if len(base) + len(suffix) <= NAME_MAX:
        return base + suffix
    return base[: max(1, NAME_MAX - len(suffix))].rstrip() + suffix


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _strip_ciel_answer_display(raw: str) -> str:
    return str(raw or "").strip()


def _is_placeholder_entry(entry: Dict[str, Any]) -> bool:
    desc = str(entry.get("description") or "").strip().lower()
    name = str(entry.get("fully_specified_name") or entry.get("name") or "").strip()
    uid = str(entry.get("uuid") or "").strip()
    if "placeholder" in desc and ("could not be fetched" in desc or "source server" in desc):
        return True
    if uid and name.lower() == f"concept {uid.lower()}":
        return True
    return False


def _infer_form_category(rel_path: str, form_name: str) -> str:
    hay = f"{rel_path} {form_name}".lower()
    if any(tok in hay for tok in _NEONATAL_HINTS):
        return "neonatal"
    if any(tok in hay for tok in _MATERNAL_HINTS):
        return "maternal"
    return "general"


def _make_form_key(rel_path: str, form_name: str) -> str:
    rel_clean = rel_path.replace("\\", "/").strip("/")
    return rel_clean or form_name.strip()


def _extract_entry_names(entry: Dict[str, Any]) -> Tuple[str, str, List[str]]:
    fsn = str(entry.get("fully_specified_name") or entry.get("fullySpecifiedName") or entry.get("name") or "").strip()
    short_n = str(entry.get("short_name") or entry.get("shortName") or "").strip()
    syns: List[str] = []
    if isinstance(entry.get("names"), list):
        for n in entry["names"]:
            if not isinstance(n, dict):
                continue
            ntype = str(n.get("conceptNameType") or n.get("type") or "").upper()
            nval = str(n.get("name") or n.get("display") or "").strip()
            if not nval:
                continue
            if ntype == "FULLY_SPECIFIED" and not fsn:
                fsn = nval
            elif ntype == "SHORT" and not short_n:
                short_n = nval
            elif ntype == "" and nval not in syns:
                syns.append(nval)
    for s in entry.get("synonyms") or []:
        sv = str(s or "").strip()
        if sv and sv not in syns and sv != fsn:
            syns.append(sv)
    return fsn, short_n, syns


def _extract_answer_names(raw_answers: Any) -> List[str]:
    out: List[str] = []
    if not raw_answers:
        return out
    if isinstance(raw_answers, str):
        for part in raw_answers.split(";"):
            p = part.strip()
            if p:
                out.append(p)
        return out
    if isinstance(raw_answers, list):
        for a in raw_answers:
            if isinstance(a, dict):
                val = str(a.get("fully_specified_name") or a.get("name") or a.get("display") or "").strip()
            else:
                val = str(a or "").strip()
            if val:
                out.append(val)
    return out


def _extract_member_names(raw_members: Any) -> List[str]:
    out: List[str] = []
    if not raw_members or not isinstance(raw_members, list):
        return out
    for m in raw_members:
        if isinstance(m, dict):
            val = str(m.get("fully_specified_name") or m.get("name") or m.get("display") or "").strip()
        else:
            val = str(m or "").strip()
        if val:
            out.append(val)
    return out


# ---------------------------------------------------------------------------
# Server Snapshot (CM-07 JSON preferred, CSV also supported)
# ---------------------------------------------------------------------------
@dataclass
class SnapshotConcept:
    uuid: str
    name: str
    datatype: str
    concept_class: str
    answers: Set[str] = field(default_factory=set)  # normalized answer names
    answer_uuids: Set[str] = field(default_factory=set)
    is_set: Optional[bool] = None
    members: Set[str] = field(default_factory=set)
    all_names: Set[str] = field(default_factory=set)
    en_fsn_names: Set[str] = field(default_factory=set)
    en_taken_names: Set[str] = field(default_factory=set)


class ServerSnapshot:
    def __init__(self, concepts: Sequence[SnapshotConcept] = ()) -> None:
        self.concepts: List[SnapshotConcept] = list(concepts)
        self.by_uuid: Dict[str, SnapshotConcept] = {}
        self.by_name: Dict[str, List[SnapshotConcept]] = {}
        self.en_taken_names: Set[str] = set()
        for c in self.concepts:
            if c.uuid:
                self.by_uuid[c.uuid.lower()] = c
            idx_names = set(c.en_fsn_names)
            nkey = _norm(c.name)
            if nkey:
                idx_names.add(nkey)
            for k in idx_names:
                bucket = self.by_name.setdefault(k, [])
                if all(existing.uuid != c.uuid for existing in bucket):
                    bucket.append(c)
            self.en_taken_names.update(c.en_taken_names)
            if nkey:
                self.en_taken_names.add(nkey)

    @property
    def count(self) -> int:
        return len(self.concepts)

    def lookup_uuid(self, uid: str) -> Optional[SnapshotConcept]:
        if not uid:
            return None
        return self.by_uuid.get(uid.strip().lower())

    def lookup_name(self, name: str) -> List[SnapshotConcept]:
        return list(self.by_name.get(_norm(name), []))

    @classmethod
    def from_file(cls, path: str | Path) -> "ServerSnapshot":
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"Server concept snapshot not found: {p}")
        suffix = p.suffix.lower()
        if suffix == ".json":
            return cls.from_json_data(json.loads(p.read_text(encoding="utf-8-sig")))
        if suffix == ".csv":
            with p.open("r", encoding="utf-8-sig", newline="") as fh:
                return cls.from_csv_rows(list(csv.DictReader(fh)))
        raise ValueError(f"Unsupported snapshot format '{p.suffix}'. Use a CM-07 .json (recommended) or .csv export.")

    @classmethod
    def from_json_data(cls, raw: Any) -> "ServerSnapshot":
        items = raw.get("results", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        parsed: List[SnapshotConcept] = []
        for obj in items:
            if not isinstance(obj, dict):
                continue
            uid = str(obj.get("uuid") or "").strip()
            if not uid:
                continue
            en_fsn_display = ""
            en_fsn_names: Set[str] = set()
            en_taken_names: Set[str] = set()
            raw_names = obj.get("names")
            if isinstance(raw_names, list):
                for n in raw_names:
                    if not isinstance(n, dict):
                        continue
                    loc = str(n.get("locale") or "").strip().lower()
                    ntype = str(n.get("conceptNameType") or n.get("type") or "").strip().upper()
                    nval = str(n.get("name") or n.get("display") or "").strip()
                    if not nval:
                        continue
                    is_en = loc == "en" or loc.startswith("en_") or loc.startswith("en-")
                    if is_en and ntype == "FULLY_SPECIFIED":
                        if not en_fsn_display:
                            en_fsn_display = nval
                        en_fsn_names.add(_norm(nval))
                        en_taken_names.add(_norm(nval))
                    elif is_en and ntype in ("", "SYNONYM"):
                        en_taken_names.add(_norm(nval))
                    elif not loc and ntype == "FULLY_SPECIFIED":
                        en_fsn_names.add(_norm(nval))
                        en_taken_names.add(_norm(nval))
            fsn, _, syns = _extract_entry_names(obj)
            if en_fsn_display:
                fsn = en_fsn_display
            if not fsn:
                fsn = str(obj.get("display") or "").strip()
            dt_raw = obj.get("datatype")
            if isinstance(dt_raw, dict):
                dt_raw = dt_raw.get("display") or dt_raw.get("name") or ""
            cc_raw = obj.get("conceptClass") or obj.get("concept_class") or ""
            if isinstance(cc_raw, dict):
                cc_raw = cc_raw.get("display") or cc_raw.get("name") or ""
            ans_names: Set[str] = set()
            ans_uuids: Set[str] = set()
            for a in obj.get("answers") or []:
                if isinstance(a, dict):
                    au = str(a.get("uuid") or "").strip().lower()
                    an = str(a.get("display") or a.get("name") or "").strip()
                    if au:
                        ans_uuids.add(au)
                    if an:
                        ans_names.add(_norm(an))
                elif isinstance(a, str) and a.strip():
                    if _is_uuid_like(a):
                        ans_uuids.add(a.strip().lower())
                    else:
                        ans_names.add(_norm(a))
            mem_names: Set[str] = set()
            raw_mems = obj.get("setMembers") or obj.get("members") or []
            for m in raw_mems:
                if isinstance(m, dict):
                    mn = str(m.get("display") or m.get("name") or "").strip()
                    if mn:
                        mem_names.add(_norm(mn))
                elif isinstance(m, str) and m.strip():
                    mem_names.add(_norm(m))
            is_set: Optional[bool]
            if "set" in obj:
                is_set = bool(obj.get("set"))
            elif str(cc_raw).strip().lower() == "convset" or len(mem_names) > 0:
                is_set = True
            else:
                is_set = False
            all_n = {_norm(fsn)} if fsn else set()
            all_n.update(en_fsn_names)
            all_n.update(en_taken_names)
            all_n.update(_norm(s) for s in syns if s)
            parsed.append(
                SnapshotConcept(
                    uuid=uid,
                    name=fsn,
                    datatype=_canon_dt(dt_raw),
                    concept_class=str(cc_raw or "").strip(),
                    answers=ans_names,
                    answer_uuids=ans_uuids,
                    is_set=is_set,
                    members=mem_names,
                    all_names=all_n,
                    en_fsn_names=en_fsn_names,
                    en_taken_names=en_taken_names,
                )
            )
        return cls(parsed)

    @classmethod
    def from_csv_rows(cls, rows: Sequence[Dict[str, Any]]) -> "ServerSnapshot":
        parsed: List[SnapshotConcept] = []
        for row in rows:
            uid = str(
                row.get("UUID")
                or row.get("uuid")
                or row.get("EMR Concept UUID")
                or ""
            ).strip()
            name = str(
                row.get("Fully Specified Name")
                or row.get("EMR Concept Fully Specified Name")
                or row.get("name")
                or row.get("Name")
                or ""
            ).strip()
            if not uid or not name:
                continue
            dt_raw = row.get("Datatype") or row.get("EMR concept Data Type") or row.get("datatype") or ""
            cc_raw = row.get("Concept Class") or row.get("EMR Concept Class") or row.get("concept_class") or ""
            ans_raw = row.get("Answers") or row.get("EMR Options (Answers)") or row.get("answers") or ""
            ans_names = {_norm(a) for a in _extract_answer_names(ans_raw)}
            is_set: Optional[bool]
            if str(cc_raw).strip().lower() == "convset":
                is_set = True
            elif str(cc_raw).strip():
                is_set = False
            else:
                is_set = None
            parsed.append(
                SnapshotConcept(
                    uuid=uid,
                    name=name,
                    datatype=_canon_dt(dt_raw),
                    concept_class=str(cc_raw or "").strip(),
                    answers=ans_names,
                    is_set=is_set,
                    all_names={_norm(name)},
                )
            )
        return cls(parsed)


# ---------------------------------------------------------------------------
# Bundle Discovery
# ---------------------------------------------------------------------------
@dataclass
class BundleConcept:
    source_uuid: str
    name: str
    short_name: str
    description: str
    concept_class: str
    datatype: str
    synonyms: List[str]
    answers: List[str]
    members: List[str]
    is_set: bool
    is_placeholder: bool
    raw_entry: Dict[str, Any]
    source_files: List[str] = field(default_factory=list)
    used_as_answer: bool = False
    used_as_question: bool = False


@dataclass
class BundleForm:
    key: str
    name: str
    source_uuid: str
    encounter_type_uuid: str
    category: str  # 'maternal' | 'neonatal' | 'general'
    rel_path: str
    file_path: Path
    schema: Dict[str, Any]


@dataclass
class CareformsBundle:
    root_dir: Path
    concepts: List[BundleConcept]
    concept_sets: List[BundleConcept]
    forms: List[BundleForm]
    encounter_type_groups: List[Dict[str, Any]]
    concept_files_count: int
    set_files_count: int


def _merge_bundle_concept(dst: BundleConcept, src: BundleConcept) -> None:
    if not dst.short_name and src.short_name:
        dst.short_name = src.short_name
    if not dst.description and src.description:
        dst.description = src.description
    for s in src.synonyms:
        if s not in dst.synonyms:
            dst.synonyms.append(s)
    for a in src.answers:
        if _norm(a) not in {_norm(x) for x in dst.answers}:
            dst.answers.append(a)
    for m in src.members:
        if _norm(m) not in {_norm(x) for x in dst.members}:
            dst.members.append(m)
    for sf in src.source_files:
        if sf not in dst.source_files:
            dst.source_files.append(sf)
    dst.used_as_answer = dst.used_as_answer or src.used_as_answer
    dst.used_as_question = dst.used_as_question or src.used_as_question


def scan_careforms_bundle(root_dir: str | Path) -> CareformsBundle:
    """Recursively scan a Careforms root folder (concepts + form schemas) safely."""
    root = Path(root_dir)
    if not root.is_dir():
        raise ValueError(f"Careforms directory not found: {root}")

    concept_files: List[Path] = []
    set_files: List[Path] = []
    form_files: List[Path] = []

    for fpath in sorted(root.rglob("*.json")):
        fname_low = fpath.name.lower()
        if fname_low in _CONCEPT_FILENAMES:
            concept_files.append(fpath)
            continue
        if fname_low in _SET_FILENAMES:
            set_files.append(fpath)
            continue
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and is_form_schema(data):
            form_files.append(fpath)

    concepts_by_key: Dict[Tuple[str, str], BundleConcept] = {}
    sets_by_key: Dict[Tuple[str, str], BundleConcept] = {}

    def _rel(p: Path) -> str:
        try:
            return p.relative_to(root).as_posix()
        except Exception:
            return p.name

    for cp in concept_files:
        try:
            raw_list = json.loads(cp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(raw_list, list):
            continue
        rel_c = _rel(cp)
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            fsn, short_n, syns = _extract_entry_names(entry)
            if not fsn:
                continue
            uid = str(entry.get("uuid") or "").strip()
            dt = _canon_dt(entry.get("datatype"))
            ccls = str(entry.get("concept_class") or entry.get("conceptClass") or "Misc").strip() or "Misc"
            bc = BundleConcept(
                source_uuid=uid,
                name=fsn,
                short_name=short_n,
                description=str(entry.get("description") or "").strip(),
                concept_class=ccls,
                datatype=dt,
                synonyms=syns,
                answers=_extract_answer_names(entry.get("answers")),
                members=[],
                is_set=False,
                is_placeholder=_is_placeholder_entry(entry),
                raw_entry=dict(entry),
                source_files=[rel_c],
            )
            key = (uid.lower() if uid else f"name:{_norm(fsn)}", dt.lower())
            if key in concepts_by_key:
                _merge_bundle_concept(concepts_by_key[key], bc)
            else:
                concepts_by_key[key] = bc

    for sp in set_files:
        try:
            raw_list = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(raw_list, list):
            continue
        rel_s = _rel(sp)
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            fsn, short_n, syns = _extract_entry_names(entry)
            if not fsn:
                continue
            uid = str(entry.get("uuid") or "").strip()
            ccls = str(entry.get("concept_class") or entry.get("conceptClass") or "ConvSet").strip() or "ConvSet"
            bs = BundleConcept(
                source_uuid=uid,
                name=fsn,
                short_name=short_n,
                description=str(entry.get("description") or "").strip(),
                concept_class=ccls,
                datatype="N/A",
                synonyms=syns,
                answers=[],
                members=_extract_member_names(entry.get("members") or entry.get("setMembers")),
                is_set=True,
                is_placeholder=_is_placeholder_entry(entry),
                raw_entry=dict(entry),
                source_files=[rel_s],
            )
            key = (uid.lower() if uid else f"name:{_norm(fsn)}", "set")
            if key in sets_by_key:
                _merge_bundle_concept(sets_by_key[key], bs)
            else:
                sets_by_key[key] = bs

    # Mark answer vs question roles from coded answer references
    concepts_list = list(concepts_by_key.values())
    sets_list = list(sets_by_key.values())
    all_answer_names: Set[str] = set()
    for c in concepts_list:
        if c.datatype.lower() == "coded" and c.answers:
            c.used_as_question = True
            all_answer_names.update(_norm(a) for a in c.answers)
        elif c.datatype.lower() != "n/a":
            c.used_as_question = True
    for c in concepts_list:
        if _norm(c.name) in all_answer_names and c.datatype.lower() == "n/a":
            c.used_as_answer = True

    forms: List[BundleForm] = []
    enc_groups: Dict[str, Dict[str, Any]] = {}
    for fp in form_files:
        try:
            schema = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(schema, dict) or not is_form_schema(schema):
            continue
        rel_f = _rel(fp)
        fname = str(schema.get("name") or fp.stem.replace(".form", "")).strip()
        fuid = str(schema.get("uuid") or "").strip()
        enc_uid = str(schema.get("encounterType") or "").strip()
        cat = _infer_form_category(rel_f, fname)
        fkey = _make_form_key(rel_f, fname)
        forms.append(
            BundleForm(
                key=fkey,
                name=fname,
                source_uuid=fuid,
                encounter_type_uuid=enc_uid,
                category=cat,
                rel_path=rel_f,
                file_path=fp,
                schema=schema,
            )
        )
        if enc_uid:
            grp = enc_groups.setdefault(
                enc_uid,
                {"uuid": enc_uid, "count": 0, "categories": set(), "sample_forms": []},
            )
            grp["count"] += 1
            grp["categories"].add(cat)
            if len(grp["sample_forms"]) < 3:
                grp["sample_forms"].append(fname)

    enc_group_list = [
        {
            "uuid": g["uuid"],
            "count": g["count"],
            "categories": sorted(g["categories"]),
            "sample_forms": g["sample_forms"],
        }
        for g in sorted(enc_groups.values(), key=lambda x: (-x["count"], x["uuid"]))
    ]

    return CareformsBundle(
        root_dir=root,
        concepts=concepts_list,
        concept_sets=sets_list,
        forms=forms,
        encounter_type_groups=enc_group_list,
        concept_files_count=len(concept_files),
        set_files_count=len(set_files),
    )


def preview_careforms_bundle(root_dir: str | Path) -> Dict[str, Any]:
    """Return a JSON-serializable summary + publish checklist for the UI."""
    b = scan_careforms_bundle(root_dir)
    real_concepts = [c for c in b.concepts if not c.is_placeholder]
    real_sets = [s for s in b.concept_sets if not s.is_placeholder]
    placeholders = [c for c in b.concepts + b.concept_sets if c.is_placeholder]
    return {
        "root_dir": str(b.root_dir),
        "concept_files_count": b.concept_files_count,
        "set_files_count": b.set_files_count,
        "concepts_count": len(real_concepts),
        "sets_count": len(real_sets),
        "placeholders_count": len(placeholders),
        "forms_count": len(b.forms),
        "encounter_type_groups": b.encounter_type_groups,
        "forms": [
            {
                "key": f.key,
                "name": f.name,
                "uuid": f.source_uuid,
                "category": f.category,
                "encounter_type": f.encounter_type_uuid,
                "rel_path": f.rel_path,
            }
            for f in sorted(b.forms, key=lambda x: (x.category, x.name.lower()))
        ],
    }


# ---------------------------------------------------------------------------
# Deterministic Non-Destructive Planner (REUSE / CREATE / CREATE_RENAMED)
# ---------------------------------------------------------------------------
@dataclass
class PlannedItem:
    item_type: str  # 'concept' | 'set'
    bundle_item: BundleConcept
    action: str  # 'REUSE' | 'CREATE' | 'CREATE_RENAMED' | 'SKIP_PLACEHOLDER'
    original_name: str
    final_name: str
    source_uuid: str
    final_uuid: str
    reason: str


@dataclass
class CareformsPlan:
    items: List[PlannedItem]
    uuid_map: Dict[str, str]  # source_uuid (original & lowercase mapped via lookup) -> final_uuid
    name_to_final_uuid: Dict[str, str]  # norm(original_name) -> final_uuid (prefers non-set/answer context)
    answer_name_to_final_uuid: Dict[str, str]
    set_name_to_final_uuid: Dict[str, str]
    renames: List[Dict[str, str]]
    skipped_placeholders: List[PlannedItem]
    missing_external_uuids: List[Dict[str, Any]]
    external_ok_count: int
    counts: Dict[str, int]

    def map_uuid(self, uid: str) -> str:
        low = str(uid or "").strip().lower()
        return self.uuid_map.get(low, uid)


def _concepts_equivalent(bundle_item: BundleConcept, srv: SnapshotConcept) -> Tuple[bool, str]:
    """Compare bundle concept/set against a server snapshot concept strictly without mutation."""
    if bundle_item.is_set:
        if srv.is_set is False and srv.concept_class.lower() != "convset":
            return False, "Server concept exists with same name as non-set"
        return True, "Equivalent ConvSet on server"

    # Non-set concept
    if srv.is_set is True:
        return False, "Server concept with same name is a ConvSet"

    b_dt = _canon_dt(bundle_item.datatype).lower()
    s_dt = _canon_dt(srv.datatype).lower()
    if b_dt != s_dt:
        return False, f"Datatype differs (server={srv.datatype}, bundle={bundle_item.datatype})"

    if b_dt == "coded":
        b_ans = {_norm(a) for a in bundle_item.answers if str(a or "").strip()}
        s_ans = {a for a in srv.answers if a}
        # Only enforce answer comparison when either side specifies answers
        if b_ans != s_ans:
            return (
                False,
                f"Coded answers differ (server={len(s_ans)} answer(s), bundle={len(b_ans)} answer(s))",
            )
    return True, "Exact match on server (name, datatype, answers)"


def _allocate_renamed_name(
    original_name: str,
    bundle_item: BundleConcept,
    taken_names: Set[str],
) -> str:
    if bundle_item.is_set:
        for i in range(1, 500):
            sfx = " set" if i == 1 else f" set {i}"
            cand = _truncate_name(original_name, sfx)
            if _norm(cand) not in taken_names:
                return cand
    elif bundle_item.datatype.lower() == "n/a" and bundle_item.used_as_answer and not bundle_item.used_as_question:
        for i in range(1, 500):
            sfx = "." * i
            cand = _truncate_name(original_name, sfx)
            if _norm(cand) not in taken_names:
                return cand
    else:
        for i in range(1, 500):
            sfx = "?" * i
            cand = _truncate_name(original_name, sfx)
            if _norm(cand) not in taken_names:
                return cand
    return _truncate_name(original_name, f" ({uuidlib.uuid5(CAREFORMS_NAMESPACE, original_name).hex[:6]})")


def _allocate_create_uuid(
    source_uuid: str,
    final_name: str,
    item_type: str,
    datatype: str,
    used_uuids: Set[str],
    renamed: bool,
) -> Tuple[str, str]:
    clean_src = str(source_uuid or "").strip()
    if clean_src and not renamed and clean_src.lower() not in used_uuids:
        return clean_src, "Using bundle source UUID"
    if clean_src and renamed and clean_src.lower() not in used_uuids:
        return clean_src, "Renamed to avoid name conflict; preserved bundle UUID"
    seed = f"{item_type}:{clean_src}:{_norm(final_name)}:{_canon_dt(datatype).lower()}"
    det = str(uuidlib.uuid5(CAREFORMS_NAMESPACE, seed))
    bump = 0
    while det.lower() in used_uuids:
        bump += 1
        det = str(uuidlib.uuid5(CAREFORMS_NAMESPACE, f"{seed}:{bump}"))
    note = (
        f"Source UUID already used by another concept on server; assigned deterministic UUID"
        if clean_src and clean_src.lower() in used_uuids
        else "Assigned deterministic UUID"
    )
    return det, note


def _collect_form_concept_refs(schema: Dict[str, Any]) -> Set[str]:
    refs: Set[str] = set()

    def _walk(obj: Any, key: str = "") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("encounterType", "referencedForms", "uuid"):
                    continue
                if k == "concept" and isinstance(v, str) and _is_uuid_like(v):
                    refs.add(v.strip())
                else:
                    _walk(v, k)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v, key)
        elif isinstance(obj, str) and ("expression" in key.lower()):
            for m in _CONCEPT_UUID_TOKEN_RE.findall(obj):
                refs.add(m.strip())

    _walk(schema)
    return refs


def _collect_obsgroup_defs(bundle: CareformsBundle) -> Dict[str, Dict[str, Any]]:
    """Collect metadata for every `type == 'obsGroup'` node across all form schemas.

    Returns `{uuid_lower: {'source_uuid', 'label', 'form_name', 'child_uuids'}}` so CM-19 can
    automatically synthesize missing or placeholder repeating obsGroup ConvSets with zero manual work.
    """
    defs: Dict[str, Dict[str, Any]] = {}

    def _walk(nodes: Any, form_name: str) -> None:
        if not isinstance(nodes, list):
            return
        for node in nodes:
            if not isinstance(node, dict):
                continue
            qopts = node.get("questionOptions") or {}
            if node.get("type") == "obsGroup":
                uid = str(qopts.get("concept") or "").strip()
                if _is_uuid_like(uid):
                    low = uid.lower()
                    lbl = str(node.get("label") or "").strip() or f"{form_name} Entry"
                    child_uids: List[str] = []
                    for cq in node.get("questions") or []:
                        if isinstance(cq, dict):
                            cu = str((cq.get("questionOptions") or {}).get("concept") or "").strip()
                            if _is_uuid_like(cu) and cu.lower() not in {x.lower() for x in child_uids}:
                                child_uids.append(cu)
                    rec = defs.get(low)
                    if rec is None:
                        defs[low] = {
                            "source_uuid": uid,
                            "label": lbl,
                            "form_name": form_name,
                            "child_uuids": child_uids,
                        }
                    else:
                        if not rec["label"] and lbl:
                            rec["label"] = lbl
                        seen_c = {x.lower() for x in rec["child_uuids"]}
                        for cu in child_uids:
                            if cu.lower() not in seen_c:
                                rec["child_uuids"].append(cu)
                                seen_c.add(cu.lower())
                _walk(node.get("questions"), form_name)

    for bf in bundle.forms:
        for page in (bf.schema.get("pages") or []):
            if isinstance(page, dict):
                for section in (page.get("sections") or []):
                    if isinstance(section, dict):
                        _walk(section.get("questions"), bf.name)
    return defs


def plan_careforms_import(
    bundle: CareformsBundle,
    snapshot: ServerSnapshot,
) -> CareformsPlan:
    """Create a fully deterministic, read-only import & UUID remap plan."""
    used_uuids: Set[str] = set(snapshot.by_uuid.keys())
    taken_names: Set[str] = set(snapshot.by_name.keys()) | set(snapshot.en_taken_names)
    obsgroup_defs = _collect_obsgroup_defs(bundle)

    # Track concepts/sets already planned within this bundle to preserve intra-bundle consistency
    planned_by_name_kind: Dict[Tuple[str, bool, str], PlannedItem] = {}

    items: List[PlannedItem] = []
    uuid_map: Dict[str, str] = {}
    name_to_final_uuid: Dict[str, str] = {}
    answer_name_to_final_uuid: Dict[str, str] = {}
    set_name_to_final_uuid: Dict[str, str] = {}
    renames: List[Dict[str, str]] = []
    skipped_placeholders: List[PlannedItem] = []

    counts: Dict[str, int] = {
        "reuse": 0,
        "create": 0,
        "create_renamed": 0,
        "skip_placeholder": 0,
    }

    # Order: non-coded leaf/answer concepts first, then coded concepts, then ConvSets
    non_coded = [c for c in bundle.concepts if _canon_dt(c.datatype).lower() != "coded"]
    coded = [c for c in bundle.concepts if _canon_dt(c.datatype).lower() == "coded"]
    ordered_all: List[BundleConcept] = list(non_coded) + list(coded) + list(bundle.concept_sets)

    # Also auto-discover any obsGroup UUID referenced in a form schema that is absent from both
    # the bundle and the target server snapshot (zero manual work!).
    known_bundle_uuids = {
        c.source_uuid.strip().lower()
        for c in ordered_all
        if c.source_uuid.strip()
    }
    for low_uid, og in sorted(obsgroup_defs.items()):
        if low_uid in known_bundle_uuids:
            continue
        if snapshot.lookup_uuid(og["source_uuid"]) is not None:
            continue
        ordered_all.append(
            BundleConcept(
                source_uuid=og["source_uuid"],
                name=og["label"],
                short_name="",
                description=f"Auto-synthesized obsGroup ConvSet for '{og['form_name']}'",
                datatype="N/A",
                concept_class="ConvSet",
                synonyms=[],
                answers=[],
                members=[],
                is_set=True,
                is_placeholder=True,
                raw_entry={"_auto_member_uuids": list(og["child_uuids"])},
            )
        )
        known_bundle_uuids.add(low_uid)

    for bc in ordered_all:
        itype = "set" if bc.is_set else "concept"
        src_uid = bc.source_uuid.strip()

        if bc.is_placeholder:
            existing_ph = snapshot.lookup_uuid(src_uid) if src_uid else None
            if existing_ph:
                uuid_map[src_uid.lower()] = existing_ph.uuid
                pi = PlannedItem(
                    item_type=itype,
                    bundle_item=bc,
                    action="REUSE",
                    original_name=bc.name,
                    final_name=existing_ph.name,
                    source_uuid=src_uid,
                    final_uuid=existing_ph.uuid,
                    reason="Placeholder UUID already exists on target server — reused",
                )
                items.append(pi)
                counts["reuse"] += 1
                continue

            # If this placeholder is actually used as an `obsGroup` container in any form schema,
            # auto-synthesize a real ConvSet (reusing a matching ConvSet by name on the server if
            # available, or creating a conflict-free ConvSet with its resolved child members)
            # instead of skipping it and leaving the repeating form broken!
            og = obsgroup_defs.get(src_uid.lower()) if src_uid else None
            if og is not None:
                og_label = og["label"] or f"{og['form_name']} Entry"
                bc = BundleConcept(
                    source_uuid=bc.source_uuid,
                    name=og_label,
                    short_name=bc.short_name,
                    description=f"Auto-synthesized obsGroup ConvSet for '{og['form_name']}'",
                    datatype="N/A",
                    concept_class="ConvSet",
                    synonyms=[],
                    answers=[],
                    members=[],
                    is_set=True,
                    is_placeholder=False,
                    raw_entry={
                        "_auto_obsgroup": True,
                        "_auto_member_uuids": list(og["child_uuids"]),
                    },
                )
                itype = "set"
                # Fall through to normal REUSE / CREATE / CREATE_RENAMED ConvSet planning below!
            else:
                pi = PlannedItem(
                    item_type=itype,
                    bundle_item=bc,
                    action="SKIP_PLACEHOLDER",
                    original_name=bc.name,
                    final_name="",
                    source_uuid=src_uid,
                    final_uuid=src_uid,
                    reason="Skipped broken placeholder ('could not be fetched from source server')",
                )
                items.append(pi)
                skipped_placeholders.append(pi)
                counts["skip_placeholder"] += 1
                continue

        # Check server snapshot matches by exact normalized name
        srv_matches = snapshot.lookup_name(bc.name)
        matched_equiv: Optional[SnapshotConcept] = None
        mismatch_reasons: List[str] = []

        # Prefer exact UUID match when multiple concepts share the same name
        if srv_matches:
            ordered_srv = sorted(
                srv_matches,
                key=lambda s: (0 if src_uid and s.uuid.lower() == src_uid.lower() else 1, s.uuid),
            )
            for cand in ordered_srv:
                ok, reason = _concepts_equivalent(bc, cand)
                if ok:
                    matched_equiv = cand
                    break
                mismatch_reasons.append(reason)

        if matched_equiv is not None:
            if src_uid:
                uuid_map[src_uid.lower()] = matched_equiv.uuid
            if bc.is_set:
                set_name_to_final_uuid.setdefault(_norm(bc.name), matched_equiv.uuid)
            elif bc.datatype.lower() == "n/a" and bc.used_as_answer:
                answer_name_to_final_uuid.setdefault(_norm(bc.name), matched_equiv.uuid)
            else:
                name_to_final_uuid.setdefault(_norm(bc.name), matched_equiv.uuid)
            pi = PlannedItem(
                item_type=itype,
                bundle_item=bc,
                action="REUSE",
                original_name=bc.name,
                final_name=matched_equiv.name,
                source_uuid=src_uid,
                final_uuid=matched_equiv.uuid,
                reason="Exact match on server (reused without modification)"
                + ("" if not src_uid or matched_equiv.uuid.lower() == src_uid.lower() else f"; UUID remapped {src_uid} -> {matched_equiv.uuid}"),
            )
            items.append(pi)
            counts["reuse"] += 1
            continue

        # Also check if we already planned an identical item in this bundle under the same normalized name & kind/datatype
        dedup_key = (_norm(bc.name), bc.is_set, _canon_dt(bc.datatype).lower())
        if dedup_key in planned_by_name_kind:
            prev = planned_by_name_kind[dedup_key]
            eq_prev = (
                prev.bundle_item.is_set == bc.is_set
                and {_norm(a) for a in prev.bundle_item.answers} == {_norm(a) for a in bc.answers}
                and {
                    str(u).lower()
                    for u in ((prev.bundle_item.raw_entry or {}).get("_auto_member_uuids") or [])
                }
                == {
                    str(u).lower()
                    for u in ((bc.raw_entry or {}).get("_auto_member_uuids") or [])
                }
            )
            if eq_prev:
                if src_uid:
                    uuid_map[src_uid.lower()] = prev.final_uuid
                pi = PlannedItem(
                    item_type=itype,
                    bundle_item=bc,
                    action="REUSE",
                    original_name=bc.name,
                    final_name=prev.final_name,
                    source_uuid=src_uid,
                    final_uuid=prev.final_uuid,
                    reason="Deduplicated with identical concept planned earlier in this bundle",
                )
                items.append(pi)
                counts["reuse"] += 1
                continue

        # Needs creation (either CREATE or CREATE_RENAMED)
        name_taken = _norm(bc.name) in taken_names
        if name_taken:
            final_name = _allocate_renamed_name(bc.name, bc, taken_names)
            action = "CREATE_RENAMED"
            reason_base = mismatch_reasons[0] if mismatch_reasons else "Name already taken in target server or bundle"
            final_uuid, uuid_note = _allocate_create_uuid(src_uid, final_name, itype, bc.datatype, used_uuids, renamed=True)
            reason = f"{reason_base}; renamed to '{final_name}' ({uuid_note})"
            counts["create_renamed"] += 1
            renames.append(
                {
                    "type": itype,
                    "original_name": bc.name,
                    "final_name": final_name,
                    "source_uuid": src_uid,
                    "final_uuid": final_uuid,
                    "datatype": bc.datatype,
                    "reason": reason_base,
                }
            )
        else:
            final_name = bc.name
            action = "CREATE"
            final_uuid, uuid_note = _allocate_create_uuid(src_uid, final_name, itype, bc.datatype, used_uuids, renamed=False)
            reason = uuid_note
            counts["create"] += 1

        used_uuids.add(final_uuid.lower())
        taken_names.add(_norm(final_name))
        if src_uid:
            uuid_map[src_uid.lower()] = final_uuid
        if bc.is_set:
            set_name_to_final_uuid[_norm(bc.name)] = final_uuid
        elif bc.datatype.lower() == "n/a" and bc.used_as_answer and not bc.used_as_question:
            answer_name_to_final_uuid[_norm(bc.name)] = final_uuid
        else:
            name_to_final_uuid[_norm(bc.name)] = final_uuid

        pi = PlannedItem(
            item_type=itype,
            bundle_item=bc,
            action=action,
            original_name=bc.name,
            final_name=final_name,
            source_uuid=src_uid,
            final_uuid=final_uuid,
            reason=reason,
        )
        planned_by_name_kind[dedup_key] = pi
        items.append(pi)

    # Check external / CIEL concept UUIDs referenced by forms
    bundle_src_uuids = {
        c.source_uuid.strip().lower()
        for c in bundle.concepts + bundle.concept_sets
        if c.source_uuid.strip() and not c.is_placeholder
    }
    placeholder_uuids = {
        p.source_uuid.strip().lower()
        for p in skipped_placeholders
        if p.source_uuid.strip()
    }
    missing_external: List[Dict[str, Any]] = []
    seen_ext: Dict[str, List[str]] = {}
    external_ok = 0
    for bf in bundle.forms:
        for ref_uid in _collect_form_concept_refs(bf.schema):
            low = ref_uid.lower()
            if low in bundle_src_uuids or low in uuid_map:
                continue
            if snapshot.lookup_uuid(ref_uid) is not None:
                if low not in seen_ext:
                    seen_ext[low] = []
                    external_ok += 1
                continue
            seen_ext.setdefault(low, [])
            if bf.name not in seen_ext[low]:
                seen_ext[low].append(bf.name)

    for low, form_names in sorted(seen_ext.items()):
        if not form_names:
            continue
        is_ph = low in placeholder_uuids
        missing_external.append(
            {
                "uuid": low,
                "kind": "placeholder_ref" if is_ph else "missing_external",
                "forms": "; ".join(form_names),
            }
        )

    return CareformsPlan(
        items=items,
        uuid_map=uuid_map,
        name_to_final_uuid=name_to_final_uuid,
        answer_name_to_final_uuid=answer_name_to_final_uuid,
        set_name_to_final_uuid=set_name_to_final_uuid,
        renames=renames,
        skipped_placeholders=skipped_placeholders,
        missing_external_uuids=missing_external,
        external_ok_count=external_ok,
        counts=counts,
    )


# ---------------------------------------------------------------------------
# Form Schema UUID & EncounterType Rewriter
# ---------------------------------------------------------------------------
def rewrite_form_schema(
    schema: Dict[str, Any],
    plan: CareformsPlan,
    *,
    encounter_type_uuid: Optional[str] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """Deep-copy and rewrite all concept UUIDs (including expressions) & encounterType."""
    rewritten = copy.deepcopy(schema)
    changes: List[Dict[str, str]] = []

    if encounter_type_uuid and str(rewritten.get("encounterType") or "") != encounter_type_uuid:
        changes.append(
            {
                "path": ".encounterType",
                "old_uuid": str(rewritten.get("encounterType") or ""),
                "new_uuid": encounter_type_uuid,
                "kind": "encounter_type",
            }
        )
        rewritten["encounterType"] = encounter_type_uuid

    def _walk(obj: Any, path: str, key: str = "") -> Any:
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                child_path = f"{path}.{k}"
                if k in ("encounterType", "referencedForms", "uuid") and path == "":
                    out[k] = v
                elif k == "concept" and isinstance(v, str) and _is_uuid_like(v):
                    mapped = plan.map_uuid(v)
                    if mapped.lower() != v.lower():
                        changes.append(
                            {
                                "path": child_path,
                                "old_uuid": v,
                                "new_uuid": mapped,
                                "kind": "concept_ref",
                            }
                        )
                    out[k] = mapped
                else:
                    out[k] = _walk(v, child_path, k)
            return out
        if isinstance(obj, list):
            return [_walk(v, f"{path}[{i}]", key) for i, v in enumerate(obj)]
        if isinstance(obj, str) and "expression" in key.lower():
            def _sub(match: re.Match) -> str:
                tok = match.group(1)
                mapped = plan.map_uuid(tok)
                if mapped.lower() != tok.lower():
                    changes.append(
                        {
                            "path": path,
                            "old_uuid": tok,
                            "new_uuid": mapped,
                            "kind": "expression_uuid",
                        }
                    )
                return mapped

            return _CONCEPT_UUID_TOKEN_RE.sub(_sub, obj)
        return obj

    rewritten = _walk(rewritten, "")
    return rewritten, changes


def _canonical_schema_fingerprint(schema: Dict[str, Any]) -> str:
    """Stable hashable representation of form clinical content ignoring metadata/published flags."""
    comparable = {
        "encounterType": str(schema.get("encounterType") or ""),
        "pages": schema.get("pages") or [],
        "processor": str(schema.get("processor") or "EncounterFormProcessor"),
        "referencedForms": schema.get("referencedForms") or [],
    }
    return json.dumps(comparable, sort_keys=True, ensure_ascii=False)


# ---------------------------------------------------------------------------
# OpenMRS 3 REST Helpers (Read Forms, Encounter Types, Concept Creation)
# ---------------------------------------------------------------------------
def _fetch_all_o3_forms(client: OpenMRSClient) -> List[Dict[str, Any]]:
    forms: List[Dict[str, Any]] = []
    next_url: Optional[str] = client._url("/ws/rest/v1/form")
    params: Optional[Dict[str, Any]] = {"v": "full", "limit": 50}
    seen: Set[str] = set()
    while next_url and next_url not in seen:
        seen.add(next_url)
        r = client.session.get(next_url, params=params, timeout=30)
        r.raise_for_status()
        payload = r.json() if hasattr(r, "json") else {}
        for f in payload.get("results") or []:
            if isinstance(f, dict) and f.get("uuid"):
                forms.append(f)
        next_url = None
        params = None
        for lk in payload.get("links") or []:
            if lk.get("rel") == "next" and lk.get("uri"):
                next_url = str(lk["uri"])
                break
    return forms


def _fetch_existing_form_schema(client: OpenMRSClient, form_obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    form_uuid = str(form_obj.get("uuid") or "").strip()
    if not form_uuid:
        return None
    resources = form_obj.get("resources")
    if not isinstance(resources, list):
        try:
            resources = get_form_resources(client, form_uuid)
        except Exception:
            return None
    for res in resources:
        if not isinstance(res, dict):
            continue
        rname = str(res.get("name") or "")
        rdt = str(res.get("dataType") or "")
        if rname in (RESOURCE_NAME, "jsonSchema", "JSON Schema") or rdt == "AmpathJsonSchema":
            val_ref = str(res.get("valueReference") or "").strip()
            if not val_ref:
                continue
            if val_ref.startswith("{"):
                try:
                    return json.loads(val_ref)
                except Exception:
                    return None
            try:
                rc = client.session.get(client._url(f"/ws/rest/v1/clobdata/{val_ref}"), timeout=30)
                if rc.status_code == 200:
                    return json.loads(rc.text)
            except Exception:
                return None
    return None


def _resolve_category_encounter_types(
    client: Optional[OpenMRSClient],
    bundle: CareformsBundle,
    *,
    maternal_override: Optional[str] = None,
    neonatal_override: Optional[str] = None,
    auto_create: bool = False,
) -> Dict[str, Tuple[str, str]]:
    """Return mapping `category -> (uuid, display_name)` for maternal/neonatal encounter types."""
    server_types: List[Dict[str, Any]] = []
    if client is not None:
        try:
            next_url: Optional[str] = client._url("/ws/rest/v1/encountertype")
            params: Optional[Dict[str, Any]] = {"v": "default", "limit": 100}
            seen: Set[str] = set()
            while next_url and next_url not in seen:
                seen.add(next_url)
                r = client.session.get(next_url, params=params, timeout=20)
                r.raise_for_status()
                payload = r.json() if hasattr(r, "json") else {}
                for t in payload.get("results") or []:
                    if isinstance(t, dict) and not t.get("retired") and t.get("uuid"):
                        server_types.append(t)
                next_url = None
                params = None
                for lk in payload.get("links") or []:
                    if lk.get("rel") == "next" and lk.get("uri"):
                        next_url = str(lk["uri"])
                        break
        except Exception:
            pass

    def _find(target_hint: str, fallbacks: Sequence[str], default_label: str) -> Tuple[str, str]:
        hint = str(target_hint or "").strip()
        if hint:
            if _is_uuid_like(hint):
                for t in server_types:
                    if str(t.get("uuid") or "").lower() == hint.lower():
                        return str(t["uuid"]), str(t.get("display") or t.get("name") or hint)
                return hint, hint
            for t in server_types:
                tn = str(t.get("display") or t.get("name") or "").strip()
                if _norm(tn) == _norm(hint):
                    return str(t["uuid"]), tn
        for cand in fallbacks:
            for t in server_types:
                tn = str(t.get("display") or t.get("name") or "").strip()
                if _norm(tn) == _norm(cand):
                    return str(t["uuid"]), tn
        for cand in fallbacks:
            for t in server_types:
                tn = str(t.get("display") or t.get("name") or "").strip()
                if _norm(cand) in _norm(tn):
                    return str(t["uuid"]), tn
        if auto_create and client is not None and not _is_uuid_like(hint):
            create_name = hint or default_label
            try:
                r_cr = client.session.post(
                    client._url("/ws/rest/v1/encountertype"),
                    json={"name": create_name, "description": f"Created for IMNID Careforms ({create_name})"},
                    timeout=20,
                )
                if r_cr.status_code < 400:
                    obj = r_cr.json()
                    server_types.append(obj)
                    return str(obj["uuid"]), str(obj.get("display") or obj.get("name") or create_name)
            except Exception:
                pass
        if server_types:
            t0 = server_types[0]
            return str(t0["uuid"]), str(t0.get("display") or t0.get("name") or "")
        return "", hint or default_label

    maternal_pair = _find(
        maternal_override or "",
        ("Delivery Encounter", "Maternal Inpatient", "Maternal", "Visit Note", "Consultation"),
        "Delivery Encounter",
    )
    neonatal_pair = _find(
        neonatal_override or "",
        ("NICU Encounter", "Neonatal Encounter", "NICU", "Neonatal", "Visit Note", "Consultation"),
        "NICU Encounter",
    )
    return {
        "maternal": maternal_pair,
        "neonatal": neonatal_pair,
        "general": maternal_pair if maternal_pair[0] else neonatal_pair,
    }


def _upload_o3_form_schema(
    client: OpenMRSClient,
    form_uuid: str,
    schema: Dict[str, Any],
    *,
    is_existing: bool,
    publish: bool,
    log_fn: Callable[[str], None],
) -> Dict[str, Any]:
    form_name = str(schema.get("name") or "Form").strip()
    form_version = str(schema.get("version") or "1.0")
    form_desc = str(schema.get("description") or form_name)

    payload: Dict[str, Any] = {
        "name": form_name,
        "description": form_desc,
        "version": form_version,
        "published": bool(publish),
    }
    if schema.get("encounterType"):
        payload["encounterType"] = schema["encounterType"]

    if is_existing:
        save_form(client, form_uuid, payload)
        log_fn(f"  Updated form '{form_name}' ({form_uuid}) [published={bool(publish)}]")
    else:
        payload["uuid"] = form_uuid
        created = create_form(client, payload)
        form_uuid = str(created.get("uuid") or form_uuid)
        schema["uuid"] = form_uuid
        log_fn(f"  Created form '{form_name}' ({form_uuid}) [published={bool(publish)}]")

    schema_str = json.dumps(schema, indent=2, ensure_ascii=False)
    try:
        clob = upload_clobdata(client, schema_str)
        value_ref = str(clob["uuid"])
    except Exception as clob_exc:
        log_fn(f"  WARNING uploading clobdata for '{form_name}' ({error_detail(clob_exc)}); using inline schema.")
        value_ref = schema_str

    try:
        for res in get_form_resources(client, form_uuid):
            rn = str(res.get("name") or "")
            rd = str(res.get("dataType") or "")
            if (rn in (RESOURCE_NAME, "jsonSchema", "JSON Schema") or rd == "AmpathJsonSchema") and res.get("uuid"):
                try:
                    delete_form_resource(client, form_uuid, str(res["uuid"]))
                except Exception:
                    pass
    except Exception:
        pass

    create_form_resource(
        client,
        form_uuid,
        {
            "name": RESOURCE_NAME,
            "dataType": "AmpathJsonSchema",
            "valueReference": value_ref,
        },
    )
    return {"uuid": form_uuid, "name": form_name, "published": bool(publish)}


def _is_form_checked_for_publish(bf: BundleForm, publish_forms: Optional[Iterable[str]]) -> bool:
    if not publish_forms:
        return False
    selected_norm = {_norm(x) for x in publish_forms if str(x or "").strip()}
    if not selected_norm:
        return False
    return (
        _norm(bf.key) in selected_norm
        or _norm(bf.name) in selected_norm
        or _norm(bf.rel_path) in selected_norm
        or (bf.source_uuid and _norm(bf.source_uuid) in selected_norm)
    )


def _write_csv(path: Path, headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        for row in rows:
            w.writerow(row)


# ---------------------------------------------------------------------------
# End-to-End Orchestrator (Dry-Run & Resumable Live Apply)
# ---------------------------------------------------------------------------
@dataclass
class CareformsImportResult:
    exit_code: int = 0
    stop_msg: str = ""
    counts: Dict[str, int] = field(default_factory=dict)
    created: int = 0
    reused: int = 0
    renamed: int = 0
    failed: int = 0
    forms_created: int = 0
    forms_updated: int = 0
    forms_skipped: int = 0
    forms_published: int = 0
    forms_draft: int = 0
    encounter_types_resolved: Dict[str, Tuple[str, str]] = field(default_factory=dict)
    plan_csv_path: Optional[str] = None
    uuid_map_path: Optional[str] = None
    rename_report_path: Optional[str] = None
    missing_external_path: Optional[str] = None
    form_report_path: Optional[str] = None
    rewrite_report_path: Optional[str] = None
    rewritten_forms_dir: Optional[str] = None
    summary_path: Optional[str] = None
    warnings: List[str] = field(default_factory=list)


def run_o3_careforms_import(
    *,
    bundle_dir: str | Path,
    snapshot_path: str | Path,
    out_dir: str | Path,
    client: Optional[OpenMRSClient] = None,
    apply: bool = False,
    existing_form_policy: str = "side_by_side",  # 'side_by_side' | 'update_draft' | 'skip'
    publish_forms: Optional[Sequence[str]] = None,
    maternal_encounter_type: Optional[str] = None,
    neonatal_encounter_type: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, int, str], None]] = None,
    cancel_fn: Optional[Callable[[], bool]] = None,
) -> CareformsImportResult:
    """Plan, rewrite form schemas, and (when `apply=True`) safely import Careforms into O3."""
    log = log_fn or (lambda _m: None)
    prog = progress_fn or (lambda _d, _t, _m: None)
    is_canceled = cancel_fn or (lambda: False)

    policy = str(existing_form_policy or "side_by_side").strip().lower()
    if policy not in ("side_by_side", "update_draft", "skip"):
        policy = "side_by_side"

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    rewritten_dir = out_path / "rewritten_forms"
    rewritten_dir.mkdir(parents=True, exist_ok=True)

    res = CareformsImportResult(rewritten_forms_dir=str(rewritten_dir))

    # 1. Load snapshot & bundle
    log(f"Loading CM-07 server concept snapshot: {snapshot_path}")
    snapshot = ServerSnapshot.from_file(snapshot_path)
    log(f"  Snapshot loaded: {snapshot.count} server concept(s).")

    log(f"Scanning Careforms bundle: {bundle_dir}")
    bundle = scan_careforms_bundle(bundle_dir)
    log(
        f"  Found {len(bundle.concepts)} unique concept(s), {len(bundle.concept_sets)} ConvSet(s), "
        f"{len(bundle.forms)} form schema(s) ({bundle.concept_files_count} concept files, {bundle.set_files_count} set files)."
    )

    if not bundle.concepts and not bundle.concept_sets and not bundle.forms:
        raise ValueError(
            "No concepts_import.json / concept_sets_import.json files or O3 form schema JSON files found in the selected bundle."
        )

    # 2. Deterministic offline plan
    prog(12, 100, "Planning REUSE / CREATE / CREATE_RENAMED actions from snapshot...")
    plan = plan_careforms_import(bundle, snapshot)
    res.counts = dict(plan.counts)
    log(
        f"Concept Plan: REUSE={plan.counts['reuse']} | CREATE={plan.counts['create']} | "
        f"CREATE_RENAMED={plan.counts['create_renamed']} | "
        f"SKIP_PLACEHOLDER={plan.counts['skip_placeholder']} | "
        f"External CIEL/server OK={plan.external_ok_count} | Missing external={len(plan.missing_external_uuids)}"
    )
    if plan.renames:
        log(f"  {len(plan.renames)} concept(s) will be created with conflict-free suffixes and auto-remapped in form schemas.")
    if plan.missing_external_uuids:
        w = f"{len(plan.missing_external_uuids)} referenced concept UUID(s) are not in the bundle or CM-07 snapshot (see missing_external_concepts.csv)."
        res.warnings.append(w)
        log(f"  WARNING: {w}")

    # 3. Resolve target server encounterTypes & live forms (read-only on Dry-Run if client provided)
    enc_map = _resolve_category_encounter_types(
        client,
        bundle,
        maternal_override=maternal_encounter_type,
        neonatal_override=neonatal_encounter_type,
        auto_create=bool(apply and client is not None),
    )
    res.encounter_types_resolved = enc_map
    log(
        f"Encounter Types: Maternal='{enc_map['maternal'][1]}' ({enc_map['maternal'][0] or 'unchanged'}) | "
        f"Neonatal='{enc_map['neonatal'][1]}' ({enc_map['neonatal'][0] or 'unchanged'})"
    )

    existing_forms_by_uuid: Dict[str, Dict[str, Any]] = {}
    existing_forms_by_name: Dict[str, Dict[str, Any]] = {}
    if client is not None:
        try:
            for fm in _fetch_all_o3_forms(client):
                if fm.get("retired"):
                    continue
                existing_forms_by_uuid[str(fm["uuid"]).lower()] = fm
                nm = _norm(fm.get("name") or "")
                if nm:
                    existing_forms_by_name[nm] = fm
            log(f"  Loaded {len(existing_forms_by_uuid)} active form(s) from target OpenMRS 3 server.")
        except Exception as exc:
            w = f"Could not inspect existing server forms ({error_detail(exc)}); planning against bundle only."
            res.warnings.append(w)
            log(f"  WARNING: {w}")

    # 4. Apply concepts & ConvSets (only CREATE / CREATE_RENAMED; never mutate REUSE server concepts!)
    ckpt = get_active_checkpoint() if (apply and client is not None) else None
    server_classes: Dict[str, dict] = {}
    datatype_uuids: Dict[str, str] = dict(_DEFAULT_CONCEPT_DATATYPE_UUIDS)
    confirmed_uuids: Dict[str, str] = dict(plan.uuid_map)

    if apply and client is not None:
        try:
            server_classes = client.get_concept_classes()
        except Exception as exc:
            log(f"WARNING: Could not fetch concept classes ({error_detail(exc)}); using bundle class names.")
        try:
            r_dt = client.session.get(client._url("/ws/rest/v1/conceptdatatype"), params={"v": "default"}, timeout=20)
            if r_dt.status_code == 200:
                for dt_obj in r_dt.json().get("results") or []:
                    if isinstance(dt_obj, dict) and dt_obj.get("uuid"):
                        dtn = _norm(dt_obj.get("display") or dt_obj.get("name"))
                        if dtn:
                            datatype_uuids[dtn] = str(dt_obj["uuid"])
        except Exception:
            pass

    def _resolve_dt(raw_dt: str) -> str:
        d = _canon_dt(raw_dt)
        return datatype_uuids.get(d.lower(), d)

    def _resolve_cls(raw_cls: str) -> str:
        c = (raw_cls or "Misc").strip() or "Misc"
        if not server_classes:
            return c
        if c.lower() in server_classes:
            return server_classes[c.lower()]["name"]
        if apply and client is not None:
            try:
                created_c = client.create_concept_class(c)
                cn = str(created_c.get("name") or c)
                server_classes[cn.lower()] = created_c
                return cn
            except Exception:
                pass
        return server_classes.get("misc", {}).get("name") or "Misc"

    created_plan_items: List[PlannedItem] = []
    plan_rows: List[List[Any]] = []
    to_create = [pi for pi in plan.items if pi.action in ("CREATE", "CREATE_RENAMED")]
    total_create = max(1, len(to_create))
    done_create = 0

    for pi in plan.items:
        if pi.action == "REUSE":
            res.reused += 1
            plan_rows.append([pi.item_type, pi.original_name, pi.final_name, pi.bundle_item.datatype, pi.bundle_item.concept_class, "REUSE", pi.source_uuid, pi.final_uuid, pi.reason])
        elif pi.action == "SKIP_PLACEHOLDER":
            plan_rows.append([pi.item_type, pi.original_name, "", pi.bundle_item.datatype, pi.bundle_item.concept_class, "SKIP_PLACEHOLDER", pi.source_uuid, "", pi.reason])
        elif pi.action == "CREATE_RENAMED":
            res.renamed += 1

    if apply and client is not None:
        # Phase A: Create non-set concepts (non-coded then coded)
        concept_creates = [pi for pi in to_create if pi.item_type == "concept"]
        for pi in concept_creates:
            if is_canceled():
                res.stop_msg = "Canceled by user during concept creation (checkpoint saved)."
                res.exit_code = 130
                break
            done_create += 1
            ck_key = f"c:{pi.final_uuid}"
            if ckpt and ckpt.is_done("cm19_concepts", ck_key):
                created_plan_items.append(pi)
                res.created += 1
                plan_rows.append([pi.item_type, pi.original_name, pi.final_name, pi.bundle_item.datatype, pi.bundle_item.concept_class, "CREATED_RESUMED", pi.source_uuid, pi.final_uuid, pi.reason])
                continue

            prog(15 + int((done_create / total_create) * 45), 100, f"Creating concept ({done_create}/{len(to_create)}): {pi.final_name}")
            bc = pi.bundle_item
            entry_to_create: Dict[str, Any] = {
                "uuid": pi.final_uuid,
                "fully_specified_name": pi.final_name,
                "short_name": bc.short_name,
                "description": bc.description,
                "synonyms": bc.synonyms,
                "datatype": _resolve_dt(bc.datatype),
                "conceptClass": bc.concept_class,
            }
            is_numeric = _canon_dt(bc.datatype).lower() == "numeric"
            numeric_extras = {
                k: bc.raw_entry[k]
                for k in _NUMERIC_ATTR_KEYS
                if k in bc.raw_entry and bc.raw_entry[k] is not None
            } if is_numeric else {}
            if numeric_extras:
                entry_to_create.update(numeric_extras)

            try:
                resolved_cls = _resolve_cls(bc.concept_class)
                try:
                    created = client.create_concept(entry_to_create, resolved_cls)
                except Exception as first_exc:
                    if is_numeric and numeric_extras:
                        base_entry = {k: v for k, v in entry_to_create.items() if k not in _NUMERIC_ATTR_KEYS}
                        created = client.create_concept(base_entry, resolved_cls)
                        tmp_uid = str(created["uuid"])
                        try:
                            r_num = client.session.post(
                                client._url(f"/ws/rest/v1/concept/{tmp_uid}"),
                                data=json.dumps(numeric_extras),
                                timeout=30,
                            )
                            if r_num.status_code >= 400:
                                log(f"  WARNING setting numeric attributes on '{pi.final_name}': HTTP {r_num.status_code}")
                        except Exception as num_exc:
                            log(f"  WARNING setting numeric attributes on '{pi.final_name}': {error_detail(num_exc)}")
                    else:
                        raise first_exc

                actual_uid = str(created["uuid"])
                if pi.source_uuid:
                    plan.uuid_map[pi.source_uuid.lower()] = actual_uid
                    confirmed_uuids[pi.source_uuid.lower()] = actual_uid
                if actual_uid.lower() != pi.final_uuid.lower():
                    plan.uuid_map[pi.final_uuid.lower()] = actual_uid
                pi.final_uuid = actual_uid
                if bc.datatype.lower() == "n/a" and bc.used_as_answer and not bc.used_as_question:
                    plan.answer_name_to_final_uuid[_norm(bc.name)] = actual_uid
                else:
                    plan.name_to_final_uuid[_norm(bc.name)] = actual_uid

                created_plan_items.append(pi)
                res.created += 1
                if ckpt:
                    ckpt.mark_done("cm19_concepts", ck_key)
                plan_rows.append([pi.item_type, pi.original_name, pi.final_name, bc.datatype, bc.concept_class, "CREATED" if pi.action == "CREATE" else "CREATED_RENAMED", pi.source_uuid, actual_uid, pi.reason])
            except Exception as exc:
                res.failed += 1
                err = error_detail(exc)
                log(f"  ERROR creating concept '{pi.final_name}': {err}")
                plan_rows.append([pi.item_type, pi.original_name, pi.final_name, bc.datatype, bc.concept_class, "ERROR", pi.source_uuid, pi.final_uuid, err])

        # Phase B: Link coded answers strictly on concepts CREATED by this run
        for pi in created_plan_items:
            if is_canceled():
                break
            bc = pi.bundle_item
            if _canon_dt(bc.datatype).lower() != "coded" or not bc.answers:
                continue
            ans_key = f"ans:{pi.final_uuid}"
            if ckpt and ckpt.is_done("cm19_answers", ans_key):
                continue
            ans_uuids: List[str] = []
            for a_name in bc.answers:
                an = _norm(a_name)
                au = (
                    plan.answer_name_to_final_uuid.get(an)
                    or plan.name_to_final_uuid.get(an)
                    or (snapshot.lookup_name(a_name)[0].uuid if snapshot.lookup_name(a_name) else None)
                )
                if au and au not in ans_uuids:
                    ans_uuids.append(au)
            if ans_uuids:
                try:
                    client.set_answers(pi.final_uuid, ans_uuids)
                    if ckpt:
                        ckpt.mark_done("cm19_answers", ans_key)
                except Exception as exc:
                    log(f"  WARNING linking answers for '{pi.final_name}': {error_detail(exc)}")

        # Phase C: Create ConvSets & link members strictly on sets CREATED by this run
        set_creates = [pi for pi in to_create if pi.item_type == "set"]
        for pi in set_creates:
            if is_canceled():
                res.stop_msg = "Canceled by user during ConvSet creation (checkpoint saved)."
                res.exit_code = 130
                break
            done_create += 1
            ck_key = f"s:{pi.final_uuid}"
            if ckpt and ckpt.is_done("cm19_sets", ck_key):
                res.created += 1
                plan_rows.append([pi.item_type, pi.original_name, pi.final_name, "N/A", pi.bundle_item.concept_class, "CREATED_RESUMED", pi.source_uuid, pi.final_uuid, pi.reason])
                continue

            prog(60 + int((done_create / total_create) * 10), 100, f"Creating ConvSet: {pi.final_name}")
            bc = pi.bundle_item
            s_entry = {
                "uuid": pi.final_uuid,
                "fully_specified_name": pi.final_name,
                "short_name": bc.short_name,
                "description": bc.description,
                "synonyms": bc.synonyms,
                "datatype": _resolve_dt("N/A"),
                "conceptClass": bc.concept_class,
            }
            try:
                created = client.create_concept(s_entry, _resolve_cls(bc.concept_class))
                actual_uid = str(created["uuid"])
                if pi.source_uuid:
                    plan.uuid_map[pi.source_uuid.lower()] = actual_uid
                pi.final_uuid = actual_uid
                plan.set_name_to_final_uuid[_norm(bc.name)] = actual_uid
                mem_uuids: List[str] = []
                # Auto-synthesized obsGroup ConvSets link direct child question concepts by resolved UUID.
                for raw_mu in (bc.raw_entry or {}).get("_auto_member_uuids") or []:
                    mu = (
                        plan.uuid_map.get(str(raw_mu).lower())
                        or (snapshot.lookup_uuid(str(raw_mu)).uuid if snapshot.lookup_uuid(str(raw_mu)) else None)
                    )
                    if mu and mu not in mem_uuids:
                        mem_uuids.append(mu)
                for m_name in bc.members:
                    mn = _norm(m_name)
                    mu = (
                        plan.name_to_final_uuid.get(mn)
                        or plan.set_name_to_final_uuid.get(mn)
                        or plan.answer_name_to_final_uuid.get(mn)
                        or (snapshot.lookup_name(m_name)[0].uuid if snapshot.lookup_name(m_name) else None)
                    )
                    if mu and mu not in mem_uuids:
                        mem_uuids.append(mu)
                if mem_uuids:
                    try:
                        client.set_members(actual_uid, mem_uuids)
                    except Exception as mem_exc:
                        log(f"  WARNING linking set members for '{pi.final_name}': {error_detail(mem_exc)}")
                res.created += 1
                if ckpt:
                    ckpt.mark_done("cm19_sets", ck_key)
                plan_rows.append([pi.item_type, pi.original_name, pi.final_name, "N/A", bc.concept_class, "CREATED" if pi.action == "CREATE" else "CREATED_RENAMED", pi.source_uuid, actual_uid, pi.reason])
            except Exception as exc:
                res.failed += 1
                err = error_detail(exc)
                log(f"  ERROR creating ConvSet '{pi.final_name}': {err}")
                plan_rows.append([pi.item_type, pi.original_name, pi.final_name, "N/A", bc.concept_class, "ERROR", pi.source_uuid, pi.final_uuid, err])
    else:
        for pi in to_create:
            plan_rows.append([pi.item_type, pi.original_name, pi.final_name, pi.bundle_item.datatype, pi.bundle_item.concept_class, pi.action, pi.source_uuid, pi.final_uuid, pi.reason])

    # 5. Rewrite all form schemas with final UUIDs & encounterTypes, compare against server, and apply
    prog(75, 100, f"Rewriting {len(bundle.forms)} form schema(s) with resolved UUIDs...")
    rewrite_rows: List[List[Any]] = []
    form_rows: List[List[Any]] = []
    total_forms = max(1, len(bundle.forms))

    for idx, bf in enumerate(bundle.forms, 1):
        if is_canceled():
            res.stop_msg = "Canceled by user during form schema processing (checkpoint saved)."
            res.exit_code = 130
            break

        target_enc_uid, target_enc_name = enc_map.get(bf.category) or enc_map["general"]
        rewritten, changes = rewrite_form_schema(
            bf.schema,
            plan,
            encounter_type_uuid=target_enc_uid or None,
        )
        for ch in changes:
            rewrite_rows.append([bf.name, bf.rel_path, ch["kind"], ch["path"], ch["old_uuid"], ch["new_uuid"]])

        should_publish = _is_form_checked_for_publish(bf, publish_forms)

        # Match existing active form by UUID or exact normalized name
        existing_fm = (
            existing_forms_by_uuid.get(bf.source_uuid.lower())
            if bf.source_uuid
            else None
        ) or existing_forms_by_name.get(_norm(bf.name))

        action = "CREATE"
        target_form_uuid = bf.source_uuid or str(uuidlib.uuid5(CAREFORMS_NAMESPACE, f"form:{bf.key}"))
        target_form_name = bf.name
        is_existing_update = False
        detail_note = ""

        if existing_fm is not None:
            existing_schema = _fetch_existing_form_schema(client, existing_fm) if client is not None else None
            if existing_schema is not None and (
                _canonical_schema_fingerprint(existing_schema) == _canonical_schema_fingerprint(rewritten)
            ):
                action = "SKIP_IDENTICAL"
                target_form_uuid = str(existing_fm["uuid"])
                detail_note = "Existing active form has identical schema"
            elif policy == "skip":
                action = "SKIP_EXISTING"
                target_form_uuid = str(existing_fm["uuid"])
                detail_note = "Existing form differs; policy=skip (rewritten JSON saved in output ZIP)"
            elif policy == "update_draft":
                action = "UPDATE"
                target_form_uuid = str(existing_fm["uuid"])
                is_existing_update = True
                detail_note = f"Existing form differs; policy=update_draft (published={should_publish})"
            else:
                # side_by_side: preserve hospital's existing form completely untouched!
                copy_name = f"{bf.name} (IMNID)"
                copy_suffix = 2
                matched_copy_uuid: Optional[str] = None
                while True:
                    cand_uuid = str(uuidlib.uuid5(CAREFORMS_NAMESPACE, f"form_copy:{bf.key}:{_norm(copy_name)}"))
                    if cand_uuid.lower() in existing_forms_by_uuid:
                        # Reuse previously created IMNID side-by-side copy on re-runs instead of duplicating (IMNID 2)
                        matched_copy_uuid = cand_uuid
                        copy_name = str(existing_forms_by_uuid[cand_uuid.lower()].get("name") or copy_name)
                        break
                    if _norm(copy_name) not in existing_forms_by_name:
                        break
                    copy_name = f"{bf.name} (IMNID {copy_suffix})"
                    copy_suffix += 1
                copy_uuid = matched_copy_uuid or str(uuidlib.uuid5(CAREFORMS_NAMESPACE, f"form_copy:{bf.key}:{_norm(copy_name)}"))
                # Reuse previously created side-by-side copy on re-runs if exact UUID exists
                if copy_uuid.lower() in existing_forms_by_uuid:
                    prev_copy = existing_forms_by_uuid[copy_uuid.lower()]
                    prev_schema = _fetch_existing_form_schema(client, prev_copy) if client is not None else None
                    if prev_schema is not None and (
                        _canonical_schema_fingerprint(prev_schema) == _canonical_schema_fingerprint(rewritten)
                    ):
                        action = "SKIP_IDENTICAL"
                        target_form_uuid = copy_uuid
                        target_form_name = copy_name
                        detail_note = f"Side-by-side copy '{copy_name}' already matches"
                    else:
                        action = "UPDATE_COPY"
                        target_form_uuid = copy_uuid
                        target_form_name = copy_name
                        is_existing_update = True
                        detail_note = f"Updating side-by-side copy '{copy_name}' (original hospital form untouched)"
                else:
                    action = "CREATE_COPY"
                    target_form_uuid = copy_uuid
                    target_form_name = copy_name
                    detail_note = f"Original form '{bf.name}' untouched; created side-by-side copy '{copy_name}'"

        rewritten["uuid"] = target_form_uuid
        rewritten["name"] = target_form_name
        out_form_file = rewritten_dir / bf.rel_path
        _atomic_write_text(out_form_file, json.dumps(rewritten, indent=2, ensure_ascii=False) + "\n")

        if not apply or client is None:
            if action in ("SKIP_IDENTICAL", "SKIP_EXISTING"):
                res.forms_skipped += 1
            elif action in ("UPDATE", "UPDATE_COPY"):
                res.forms_updated += 1
                if should_publish:
                    res.forms_published += 1
                else:
                    res.forms_draft += 1
            else:
                res.forms_created += 1
                if should_publish:
                    res.forms_published += 1
                else:
                    res.forms_draft += 1
            form_rows.append([bf.name, target_form_name, bf.category, action, "yes" if should_publish else "no", target_form_uuid, target_enc_name, len(changes), detail_note or "Dry-run"])
            continue

        if action in ("SKIP_IDENTICAL", "SKIP_EXISTING"):
            res.forms_skipped += 1
            log(f"  [{idx}/{len(bundle.forms)}] {action}: '{bf.name}' — {detail_note}")
            form_rows.append([bf.name, target_form_name, bf.category, action, "unchanged", target_form_uuid, target_enc_name, len(changes), detail_note])
            continue

        f_ck_key = f"f:{bf.key}:{target_form_uuid}"
        if ckpt and ckpt.is_done("cm19_forms", f_ck_key):
            res.forms_skipped += 1
            form_rows.append([bf.name, target_form_name, bf.category, "SKIP_RESUMED", "yes" if should_publish else "no", target_form_uuid, target_enc_name, len(changes), "Already imported in previous attempt"])
            continue

        prog(76 + int((idx / total_forms) * 20), 100, f"Importing form ({idx}/{len(bundle.forms)}): {target_form_name}")
        try:
            _upload_o3_form_schema(
                client,
                target_form_uuid,
                rewritten,
                is_existing=is_existing_update,
                publish=should_publish,
                log_fn=log,
            )
            if is_existing_update:
                res.forms_updated += 1
            else:
                res.forms_created += 1
            if should_publish:
                res.forms_published += 1
            else:
                res.forms_draft += 1
            if ckpt:
                ckpt.mark_done("cm19_forms", f_ck_key)
            form_rows.append([bf.name, target_form_name, bf.category, action, "yes" if should_publish else "no", target_form_uuid, target_enc_name, len(changes), detail_note or "Imported cleanly"])
        except Exception as exc:
            res.failed += 1
            err = error_detail(exc)
            log(f"  ERROR importing form '{target_form_name}': {err}")
            form_rows.append([bf.name, target_form_name, bf.category, "ERROR", "no", target_form_uuid, target_enc_name, len(changes), err])

    # 6. Write audit reports
    plan_csv = out_path / "import_plan.csv"
    _write_csv(plan_csv, ["type", "original_name", "final_name", "datatype", "class", "action", "source_uuid", "final_uuid", "reason"], plan_rows)
    res.plan_csv_path = str(plan_csv)

    umap_csv = out_path / "uuid_map.csv"
    _write_csv(
        umap_csv,
        ["source_uuid", "final_uuid", "type", "original_name", "final_name", "action"],
        [[pi.source_uuid, pi.final_uuid, pi.item_type, pi.original_name, pi.final_name, pi.action] for pi in plan.items if pi.source_uuid],
    )
    res.uuid_map_path = str(umap_csv)

    rename_csv = out_path / "concept_rename_report.csv"
    _write_csv(
        rename_csv,
        ["type", "original_name", "final_name", "datatype", "source_uuid", "final_uuid", "reason"],
        [[r["type"], r["original_name"], r["final_name"], r["datatype"], r["source_uuid"], r["final_uuid"], r["reason"]] for r in plan.renames],
    )
    res.rename_report_path = str(rename_csv)

    missing_csv = out_path / "missing_external_concepts.csv"
    _write_csv(
        missing_csv,
        ["uuid", "kind", "referenced_in_forms"],
        [[m["uuid"], m["kind"], m["forms"]] for m in plan.missing_external_uuids],
    )
    res.missing_external_path = str(missing_csv)

    form_csv = out_path / "form_import_report.csv"
    _write_csv(
        form_csv,
        ["source_form_name", "target_form_name", "category", "action", "published", "target_uuid", "encounter_type", "rewritten_refs", "detail"],
        form_rows,
    )
    res.form_report_path = str(form_csv)

    rewrite_csv = out_path / "rewrite_report.csv"
    _write_csv(
        rewrite_csv,
        ["form_name", "rel_path", "change_kind", "json_path", "old_uuid", "new_uuid"],
        rewrite_rows,
    )
    res.rewrite_report_path = str(rewrite_csv)

    summary_lines = [
        f"IMNID Hub — OpenMRS 3 Careforms Bundle Importer (CM-19 v{VERSION})",
        f"Timestamp: {datetime.datetime.now(datetime.timezone.utc).isoformat()}",
        f"Mode: {'LIVE APPLY' if apply else 'DRY RUN'}",
        f"Existing Form Policy: {policy}",
        f"Snapshot Concepts: {snapshot.count}",
        f"Bundle Concepts: {len(bundle.concepts)} | ConvSets: {len(bundle.concept_sets)} | Forms: {len(bundle.forms)}",
        f"Concept Plan: REUSE={plan.counts['reuse']} | CREATE={plan.counts['create']} | CREATE_RENAMED={plan.counts['create_renamed']} | SKIP_PLACEHOLDER={plan.counts['skip_placeholder']}",
        f"Concepts Applied: created={res.created}, reused={res.reused}, renamed={res.renamed}, failed={res.failed}",
        f"External/CIEL Refs: ok={plan.external_ok_count}, missing={len(plan.missing_external_uuids)}",
        f"Forms: created={res.forms_created}, updated={res.forms_updated}, skipped={res.forms_skipped} | published={res.forms_published}, draft={res.forms_draft}",
        f"Rewritten Schema References: {len(rewrite_rows)}",
        f"Encounter Types: Maternal={enc_map['maternal'][1]} ({enc_map['maternal'][0]}) | Neonatal={enc_map['neonatal'][1]} ({enc_map['neonatal'][0]})",
    ]
    if res.warnings:
        summary_lines.append("Warnings:")
        summary_lines.extend([f" - {w}" for w in res.warnings])

    summary_path = out_path / "summary.txt"
    _atomic_write_text(summary_path, "\n".join(summary_lines) + "\n")
    res.summary_path = str(summary_path)

    log("\n" + "\n".join(summary_lines))
    prog(100, 100, "Careforms bundle import complete." if apply else "Careforms dry-run plan complete.")
    return res
