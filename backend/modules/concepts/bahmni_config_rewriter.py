# -*- coding: utf-8 -*-
"""
bahmni_config_rewriter.py
-------------------------
Rewrites Bahmni 0.93 clinical configuration files (`formConditions.js` and
`conceptSetUI.json`) using the resolved `Plan` from `bahmni_concept_importer.py`.

Why this is needed:
When importing concepts into a live Bahmni 0.93 server, `bahmni_concept_importer`
deterministically adapts names to avoid mutating existing server concepts:
  - Question concepts with datatype/class clashes receive `?` / `??`
  - N/A answer concepts with role clashes receive `.` / `..`
  - Section concept sets receive ` set` / ` set 2`
  - Top-level form concept sets receive ` form` / ` form 2`
  - Reused server concepts retain the server's exact Fully Specified Name casing
    (e.g., `MUSCULOSKELETAL SYSTEM` -> `Musculoskeletal System`)

Bahmni's `formConditions.js` and `conceptSetUI.json` perform exact, case-sensitive
lookups on Fully Specified Names. This module adapts both files to the exact
`final_name` values produced for the target hospital server, scoped per form so
shared names (such as `Temperature` vs `Temperature set`, `Delivery Details set 1`
vs `Delivery Details set 2`, or `Induced?` vs `Induced.`) resolve accurately.

Standard library only (matches `bahmni_concept_importer.py`).
"""
from __future__ import annotations

import csv
import dataclasses
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s or "").strip().lower()


def _atomic_write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def default_config_dir() -> Optional[Path]:
    """Locate the bundled Bahmni clinical config templates directory."""
    candidates: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(
            Path(meipass).resolve() / "backend" / "modules" / "concepts" / "bahmni_config"
        )
    candidates.extend([
        Path(__file__).resolve().parent / "bahmni_config",
        Path.cwd() / "backend" / "modules" / "concepts" / "bahmni_config",
        Path("/app/backend/modules/concepts/bahmni_config"),
    ])
    for cand in candidates:
        if cand.is_dir() and (
            (cand / "formConditions.js").is_file() or (cand / "conceptSetUI.json").is_file()
        ):
            return cand
    return None


# ---------------------------------------------------------------------------
# Form-scoped resolution index built from a `Plan`
# ---------------------------------------------------------------------------
@dataclasses.dataclass
class _FormIndex:
    orig_name: str
    final_name: str
    # norm(orig_member_name) -> list of (role, final_name, dtype)
    # role is one of: "question", "set", "answer", "srv_na"
    members: Dict[str, List[Tuple[str, str, str]]] = dataclasses.field(default_factory=dict)
    # (norm(orig_question_name), norm(orig_answer_name)) -> final_answer_name
    answers: Dict[Tuple[str, str], str] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class RewriteEntry:
    file: str
    section: str
    context: str
    original_name: str
    final_name: str
    status: str  # RENAMED | UNCHANGED | NOT_IN_IMPORT


@dataclasses.dataclass
class RewriteResult:
    output_dir: str
    files_written: List[str] = dataclasses.field(default_factory=list)
    entries: List[RewriteEntry] = dataclasses.field(default_factory=list)
    renamed_count: int = 0
    unchanged_count: int = 0
    not_in_import_count: int = 0

    def summary_line(self) -> str:
        return (
            f"Bahmni config files generated in {self.output_dir}: "
            f"{', '.join(os.path.basename(p) for p in self.files_written)} "
            f"(renamed={self.renamed_count}, unchanged={self.unchanged_count}, "
            f"not_in_import={self.not_in_import_count})"
        )


_TYPE_HINT_TO_DT = {
    "c": "Coded",
    "m": "Coded",
    "b": "Boolean",
    "n": "Numeric",
    "t": "Text",
}


class _PlanNameIndex:
    """Form-scoped + fallback resolver over a `bahmni_concept_importer.Plan`."""

    def __init__(self, plan: Any) -> None:
        self.plan = plan
        self.form_names: Dict[str, str] = {}
        self.form_trees: Dict[str, _FormIndex] = {}
        # Global fallbacks for partial/non-form folders
        self.global_questions: Dict[str, List[Tuple[str, str, str]]] = {}
        self.global_sets: Dict[str, List[Tuple[str, str]]] = {}
        self.global_answers: Dict[Tuple[str, str], str] = {}
        self.global_answer_shorts: Dict[Tuple[str, str], str] = {}
        self.form_answer_shorts: Dict[str, Dict[Tuple[str, str], str]] = {}
        self.global_member_refs: Dict[str, List[Tuple[str, str, str, str]]] = {}
        self._build()

    def _add_member(
        self,
        bucket: Dict[str, List[Tuple[str, str, str]]],
        key: str,
        val: Tuple[str, str, str],
    ) -> None:
        lst = bucket.setdefault(key, [])
        if val not in lst:
            lst.append(val)

    def _build(self) -> None:
        plan = self.plan

        # 1. Global indexes across all recs
        for r in plan.recs:
            c = plan.canon(r)
            if not c.final_name or c.action == "ERROR":
                continue
            orig_k = _norm(r.row.name)
            if c.is_form:
                self.form_names[orig_k] = c.final_name
            if c.kind == "set":
                lst = self.global_sets.setdefault(orig_k, [])
                item = (r.row.folder, c.final_name)
                if item not in lst:
                    lst.append(item)
                for ref in c.refs:
                    rk = _norm(ref.name)
                    if ref.kind == "rec" and ref.rec is not None:
                        tc = plan.canon(ref.rec)
                        if not tc.final_name or tc.action == "ERROR":
                            continue
                        role = (
                            "set"
                            if tc.kind == "set"
                            else ("answer" if (tc.dtype or "") == "N/A" else "question")
                        )
                        entry = (r.row.folder, role, tc.final_name, tc.dtype or "")
                    elif ref.kind == "srv" and ref.entry is not None:
                        dt = ref.entry.datatype or ""
                        role = "srv_na" if dt == "N/A" else "question"
                        entry = (r.row.folder, role, ref.entry.name, dt)
                    else:
                        continue
                    mlst = self.global_member_refs.setdefault(rk, [])
                    if entry not in mlst:
                        mlst.append(entry)
            elif c.kind == "concept" and (c.dtype or "") != "N/A":
                qlst = self.global_questions.setdefault(orig_k, [])
                qitem = (r.row.folder, c.final_name, c.dtype or "")
                if qitem not in qlst:
                    qlst.append(qitem)
                if c.dtype == "Coded":
                    for ref in c.refs:
                        ans_fin = self._ref_final_name(ref)
                        if ans_fin:
                            ak = _norm(ref.name)
                            self.global_answers[(orig_k, ak)] = ans_fin
                            ans_short = self._ref_short_name(ref)
                            if ans_short:
                                self.global_answer_shorts[(orig_k, ak)] = ans_short

        # 2. Form-scoped DFS trees for every top-level form
        for root in plan.primaries():
            if not root.is_form or not root.final_name or root.action == "ERROR":
                continue
            fidx = _FormIndex(orig_name=root.row.name, final_name=root.final_name)
            visited: Set[int] = set()

            def dfs(rec: Any) -> None:
                c = plan.canon(rec)
                if c.rid in visited or c.action == "ERROR":
                    return
                visited.add(c.rid)
                if c.kind == "set":
                    for ref in c.refs:
                        rk = _norm(ref.name)
                        if ref.kind == "rec" and ref.rec is not None:
                            tc = plan.canon(ref.rec)
                            if not tc.final_name or tc.action == "ERROR":
                                continue
                            role = (
                                "set"
                                if tc.kind == "set"
                                else ("answer" if (tc.dtype or "") == "N/A" else "question")
                            )
                            self._add_member(fidx.members, rk, (role, tc.final_name, tc.dtype or ""))
                            dfs(tc)
                        elif ref.kind == "srv" and ref.entry is not None:
                            dt = ref.entry.datatype or ""
                            role = "srv_na" if dt == "N/A" else "question"
                            self._add_member(fidx.members, rk, (role, ref.entry.name, dt))
                elif c.kind == "concept" and c.dtype == "Coded":
                    q_names = {_norm(c.row.name)} | {_norm(ar.name) for ar in getattr(c, "rows", [])}
                    f_shorts = self.form_answer_shorts.setdefault(_norm(root.row.name), {})
                    for ref in c.refs:
                        ans_fin = self._ref_final_name(ref)
                        if ans_fin:
                            ak = _norm(ref.name)
                            ans_short = self._ref_short_name(ref)
                            for qk in q_names:
                                fidx.answers[(qk, ak)] = ans_fin
                                if ans_short:
                                    f_shorts[(qk, ak)] = ans_short

            dfs(root)
            self.form_trees[_norm(root.row.name)] = fidx
            for ar in getattr(root, "rows", []):
                self.form_trees.setdefault(_norm(ar.name), fidx)

    def _ref_final_name(self, ref: Any) -> Optional[str]:
        if ref.kind == "rec" and ref.rec is not None:
            tc = self.plan.canon(ref.rec)
            return tc.final_name if tc.final_name and tc.action != "ERROR" else None
        if ref.kind == "srv" and ref.entry is not None:
            return ref.entry.name
        return None

    def _ref_short_name(self, ref: Any) -> Optional[str]:
        """Return an answer concept's Bahmni shortName (if distinct from fully specified name).

        Bahmni's `<concept-dropdown>` sets `answer.name = concept.shortName || concept.name`,
        so reused hospital answers with a short name (e.g. `Amikacin` -> `AMK`) pass the short
        name into `formFieldValues` when selected.
        """
        if ref.kind == "rec" and ref.rec is not None:
            tc = self.plan.canon(ref.rec)
            if not tc.final_name or tc.action == "ERROR":
                return None
            if tc.action == "REUSE" and getattr(tc, "matched", None):
                exp = getattr(self.plan, "export", None)
                by_uuid = getattr(exp, "by_uuid", None) or {}
                srv = by_uuid.get(str(tc.matched).lower())
                if srv is not None and getattr(srv, "short", ""):
                    return str(srv.short).strip() or None
            row_short = getattr(getattr(tc, "row", None), "short", "") or ""
            return str(row_short).strip() or None
        if ref.kind == "srv" and ref.entry is not None:
            srv_short = getattr(ref.entry, "short", "") or ""
            return str(srv_short).strip() or None
        return None

    def resolve_form_name(self, orig_form: str) -> Tuple[str, bool]:
        fk = _norm(orig_form)
        if fk in self.form_names:
            return self.form_names[fk], True
        return orig_form, False

    def resolve_repeatable_section(self, orig_key: str) -> Tuple[str, str, bool]:
        """Resolve an inner repeatable wrapper set (e.g. 'APH CHART Section') or form name."""
        sk = _norm(orig_key)
        for fk, fidx in self.form_trees.items():
            sec_entries = [e for e in fidx.members.get(sk, []) if e[0] == "set"]
            if sec_entries:
                return sec_entries[0][1], self.form_names.get(fk, ""), True
        s_hits = self.global_sets.get(sk, [])
        if s_hits:
            return s_hits[0][1], "", True
        form_fin, form_found = self.resolve_form_name(orig_key)
        if form_found:
            return form_fin, form_fin, True
        return orig_key, "", False

    def collect_repeatable_sections(self) -> Dict[str, str]:
        """Return `{final_section_name: final_form_name}` for every wrapped `<Form> Section` set."""
        out: Dict[str, str] = {}
        for fk, fidx in self.form_trees.items():
            form_fin = self.form_names.get(fk, "")
            if not form_fin:
                continue
            sec_key = _norm(f"{fk} section")
            sec_entries = [e for e in fidx.members.get(sec_key, []) if e[0] == "set"]
            if sec_entries:
                out[sec_entries[0][1]] = form_fin
        return dict(sorted(out.items()))

    def resolve_question(
        self,
        orig_name: str,
        t_hint: Optional[str] = None,
    ) -> Tuple[List[str], List[str], bool]:
        """Resolve a question concept -> (unique final names, matched form keys, found_in_plan)."""
        qk = _norm(orig_name)
        want_dt = _TYPE_HINT_TO_DT.get(t_hint or "")

        # 1. Search form trees for question-role members
        form_hits: List[Tuple[str, str, str]] = []  # (form_key, final_name, dtype)
        for fk, fidx in self.form_trees.items():
            for role, fin, dt in fidx.members.get(qk, []):
                if role == "question":
                    form_hits.append((fk, fin, dt))

        if form_hits:
            if want_dt:
                dt_hits = [h for h in form_hits if h[2] == want_dt]
                if dt_hits:
                    form_hits = dt_hits
            finals = list(dict.fromkeys(h[1] for h in form_hits))
            forms = list(dict.fromkeys(h[0] for h in form_hits))
            return finals, forms, True

        # 2. Fallback to global_questions (for folders without a top-level form)
        ghits = self.global_questions.get(qk, [])
        if ghits:
            if want_dt:
                dt_hits = [h for h in ghits if h[2] == want_dt]
                if dt_hits:
                    ghits = dt_hits
            finals = list(dict.fromkeys(h[1] for h in ghits))
            return finals, [], True

        # 3. Fallback to global member refs (e.g. server-only concept in a loose set)
        mhits = [h for h in self.global_member_refs.get(qk, []) if h[1] == "question"]
        if mhits:
            if want_dt:
                dt_hits = [h for h in mhits if h[3] == want_dt]
                if dt_hits:
                    mhits = dt_hits
            finals = list(dict.fromkeys(h[2] for h in mhits))
            return finals, [], True

        return [orig_name], [], False

    def resolve_answer(
        self,
        orig_q: str,
        orig_ans: str,
        form_keys: List[str],
    ) -> Tuple[str, bool]:
        qk = _norm(orig_q)
        ak = _norm(orig_ans)
        for fk in form_keys:
            fidx = self.form_trees.get(fk)
            if fidx and (qk, ak) in fidx.answers:
                return fidx.answers[(qk, ak)], True
        if (qk, ak) in self.global_answers:
            return self.global_answers[(qk, ak)], True
        return orig_ans, False

    def resolve_answer_short(
        self,
        orig_q: str,
        orig_ans: str,
        form_keys: List[str],
    ) -> Optional[str]:
        qk = _norm(orig_q)
        ak = _norm(orig_ans)
        for fk in form_keys:
            f_shorts = self.form_answer_shorts.get(fk)
            if f_shorts and (qk, ak) in f_shorts:
                return f_shorts[(qk, ak)]
        return self.global_answer_shorts.get((qk, ak))

    def resolve_section_trigger(
        self,
        orig_section: str,
        target_orig_names: List[str],
    ) -> Tuple[str, str, bool]:
        """Resolve a top-level section set trigger (e.g. 'Newborn Information', 'Delivery') in form scope.

        Returns `(final_section_name, final_form_name, found)`.
        """
        sk = _norm(orig_section)
        target_keys = {_norm(t) for t in target_orig_names if t}

        # 1. Prefer a form tree that contains BOTH this section set and at least one of its targets
        best_any: Optional[Tuple[str, str]] = None
        for fk, fidx in self.form_trees.items():
            sec_entries = [e for e in fidx.members.get(sk, []) if e[0] == "set"]
            if not sec_entries:
                continue
            form_fin = self.form_names.get(fk, "")
            if best_any is None:
                best_any = (sec_entries[0][1], form_fin)
            if target_keys and any(tk in fidx.members for tk in target_keys):
                return sec_entries[0][1], form_fin, True

        if best_any is not None:
            return best_any[0], best_any[1], True

        # 2. Global sets fallback (for partial folders without top-level form)
        s_hits = self.global_sets.get(sk, [])
        if s_hits:
            return s_hits[0][1], "", True

        return orig_section, "", False

    def resolve_target(
        self,
        orig_target: str,
        trigger_forms: List[str],
        guard_forms: List[str],
        trigger_folders: Optional[List[str]] = None,
    ) -> Tuple[str, bool]:
        """Resolve a show/hide target (question concept or section set) in form scope."""
        tk = _norm(orig_target)

        # Priority 1: explicit `fn === "<form>"` guard forms, then trigger's forms
        candidate_forms: List[str] = []
        for fk in [_norm(g) for g in guard_forms] + list(trigger_forms):
            if fk in self.form_trees and fk not in candidate_forms:
                candidate_forms.append(fk)

        for fk in candidate_forms:
            fidx = self.form_trees[fk]
            entries = [e for e in fidx.members.get(tk, []) if e[0] != "answer"]
            if entries:
                # Prefer question over set if both somehow share a name in one form,
                # otherwise take the single/first matching non-answer member.
                q_only = [e for e in entries if e[0] == "question"]
                chosen = q_only[0] if q_only else entries[0]
                return chosen[1], True

        # Priority 2: any form tree in the plan (for orphan P entries or cross-form refs)
        all_form_entries: List[Tuple[str, str, str]] = []
        for fidx in self.form_trees.values():
            for e in fidx.members.get(tk, []):
                if e[0] != "answer":
                    all_form_entries.append(e)
        if all_form_entries:
            q_only = [e for e in all_form_entries if e[0] == "question"]
            chosen = q_only[0] if q_only else all_form_entries[0]
            return chosen[1], True

        # Priority 3: global questions / sets / member refs (for folders without top-level forms)
        folders = set(trigger_folders or [])
        q_hits = self.global_questions.get(tk, [])
        if q_hits:
            in_f = [h for h in q_hits if h[0] in folders] if folders else []
            return (in_f[0] if in_f else q_hits[0])[1], True

        s_hits = self.global_sets.get(tk, [])
        if s_hits:
            in_f = [h for h in s_hits if h[0] in folders] if folders else []
            return (in_f[0] if in_f else s_hits[0])[1], True

        m_hits = [h for h in self.global_member_refs.get(tk, []) if h[1] != "answer"]
        if m_hits:
            in_f = [h for h in m_hits if h[0] in folders] if folders else []
            return (in_f[0] if in_f else m_hits[0])[2], True

        return orig_target, False


# ---------------------------------------------------------------------------
# Rewriting `conceptSetUI.json`
# ---------------------------------------------------------------------------
def rewrite_concept_set_ui(
    template_text: str,
    index: _PlanNameIndex,
    entries: List[RewriteEntry],
) -> str:
    raw_ui: Dict[str, Any] = json.loads((template_text or "").lstrip("\ufeff"))
    out_ui: Dict[str, Any] = {}

    for orig_key, cfg in raw_ui.items():
        # Repeatable inner wrapper sections (`<Form Name> Section`) or forms use `{"allowAddMore": true}`.
        # Resolve against set trees first (and form_names fallback) so server-renamed sets/forms
        # receive allowAddMore under their exact final server name.
        if (
            isinstance(cfg, dict)
            and cfg.get("allowAddMore") is True
            and not any(k in cfg for k in ("dropdown", "multiSelect", "autocomplete", "required"))
        ):
            sec_fin, _, sec_found = index.resolve_repeatable_section(orig_key)
            if sec_found:
                out_ui[sec_fin] = cfg
                entries.append(RewriteEntry(
                    file="conceptSetUI.json",
                    section="ui_config",
                    context=",".join(sorted(cfg.keys())),
                    original_name=orig_key,
                    final_name=sec_fin,
                    status="RENAMED" if sec_fin != orig_key else "UNCHANGED",
                ))
                continue

        t_hint = (
            "c"
            if (isinstance(cfg, dict) and (cfg.get("multiSelect") or cfg.get("autocomplete") or cfg.get("dropdown")))
            else None
        )
        finals, _, found = index.resolve_question(orig_key, t_hint=t_hint)
        if not found:
            out_ui[orig_key] = cfg
            entries.append(RewriteEntry(
                file="conceptSetUI.json",
                section="ui_config",
                context=",".join(sorted(cfg.keys())) if isinstance(cfg, dict) else "",
                original_name=orig_key,
                final_name=orig_key,
                status="NOT_IN_IMPORT",
            ))
            continue

        for fin in finals:
            out_ui[fin] = cfg
            status = "RENAMED" if fin != orig_key else "UNCHANGED"
            entries.append(RewriteEntry(
                file="conceptSetUI.json",
                section="ui_config",
                context=",".join(sorted(cfg.keys())) if isinstance(cfg, dict) else "",
                original_name=orig_key,
                final_name=fin,
                status=status,
            ))

    return json.dumps(out_ui, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


# ---------------------------------------------------------------------------
# Rewriting `formConditions.js`
# ---------------------------------------------------------------------------
_JS_STR_RE = r'"(?:[^"\\]|\\.)*"'
_C_BLOCK_RE = re.compile(r"(  var C = )(\{.*?\n  \})(;)", re.S)
_P_START_RE = re.compile(rf"^  P\[({_JS_STR_RE})\] = ", re.M)
_RETURN_START_RE = re.compile(r"^  return \{\r?\n", re.M)
_GV_CALL_RE = re.compile(rf"(gv\(f,\s*)({_JS_STR_RE})")
_FN_CHECK_RE = re.compile(rf"(fn\s*===\s*)({_JS_STR_RE})")
_RULE_LINE_RE = re.compile(
    rf"^(    )({_JS_STR_RE})(: function \(formName, f\) \{{)(.*?)(\}},?\r?)$",
    re.M,
)
_AP_CALL_RE = re.compile(
    rf"(ap\(c,\s*formName,\s*f,\s*)({_JS_STR_RE})(,\s*P\[)({_JS_STR_RE})(\]\))"
)
_NE_CALL_RE = re.compile(rf"(ne\(c,\s*f,\s*)({_JS_STR_RE})(\))")


def _js_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def rewrite_form_conditions(
    template_text: str,
    index: _PlanNameIndex,
    entries: List[RewriteEntry],
) -> str:
    template_text = (template_text or "").lstrip("\ufeff")
    # 1. Locate key structural sections
    c_match = _C_BLOCK_RE.search(template_text)
    ret_match = _RETURN_START_RE.search(template_text)
    if not c_match or not ret_match:
        raise ValueError("Unsupported formConditions.js structure: missing 'var C = {...};' or 'return {' block.")

    c_dict: Dict[str, Any] = json.loads(c_match.group(2))
    ret_section = template_text[ret_match.start():]

    # Pre-scan trigger -> targets so each P[target] knows which trigger controls it
    target_to_triggers: Dict[str, List[str]] = {}
    for rm in _RULE_LINE_RE.finditer(ret_section):
        orig_trig = json.loads(rm.group(2))
        for am in _AP_CALL_RE.finditer(rm.group(4)):
            orig_targ = json.loads(am.group(2))
            tlist = target_to_triggers.setdefault(orig_targ, [])
            if orig_trig not in tlist:
                tlist.append(orig_trig)

    # 2. Resolve all question concepts in C (and cache their final_name(s) + form_keys)
    q_final_map: Dict[str, str] = {}
    q_finals_map: Dict[str, List[str]] = {}
    q_forms_map: Dict[str, List[str]] = {}
    q_folders_map: Dict[str, List[str]] = {}
    new_c: Dict[str, Any] = {}

    for orig_q, meta in c_dict.items():
        t_hint = meta.get("t") if isinstance(meta, dict) else None
        finals, form_keys, found = index.resolve_question(orig_q, t_hint=t_hint)
        final_q = finals[0]
        q_final_map[orig_q] = final_q
        q_finals_map[orig_q] = list(dict.fromkeys(finals))
        q_forms_map[orig_q] = form_keys
        q_folders_map[orig_q] = [
            fld for fld, _, _ in index.global_questions.get(_norm(orig_q), [])
        ]

        entries.append(RewriteEntry(
            file="formConditions.js",
            section="question_concept",
            context=f"type={t_hint or ''}",
            original_name=orig_q,
            final_name=final_q,
            status="NOT_IN_IMPORT" if not found else ("RENAMED" if final_q != orig_q else "UNCHANGED"),
        ))

        if isinstance(meta, dict) and meta.get("t") in ("c", "m"):
            orig_codes: Dict[str, str] = meta.get("codes", {}) or {}
            orig_names: Dict[str, str] = meta.get("names", {}) or {}
            new_names: Dict[str, str] = dict(orig_names)

            # First pass: resolve primary final lowercase names for all options
            primary_codes: Dict[str, str] = {}
            legacy_aliases: List[Tuple[str, str]] = []

            for ans_low, code in orig_codes.items():
                orig_display = orig_names.get(code, ans_low)
                final_ans, ans_found = index.resolve_answer(orig_q, orig_display, form_keys)
                if not ans_found and orig_display.lower() != ans_low:
                    final_ans, ans_found = index.resolve_answer(orig_q, ans_low, form_keys)

                if ans_found:
                    final_low = final_ans.lower()
                    primary_codes[final_low] = code
                    new_names[code] = final_ans
                    if final_low != ans_low:
                        legacy_aliases.append((ans_low, code))
                    ans_short = (
                        index.resolve_answer_short(orig_q, orig_display, form_keys)
                        or index.resolve_answer_short(orig_q, ans_low, form_keys)
                    )
                    if ans_short:
                        short_low = ans_short.strip().lower()
                        if short_low and short_low != final_low and short_low != ans_low:
                            legacy_aliases.append((short_low, code))
                    status = "RENAMED" if (final_low != ans_low or final_ans != orig_display) else "UNCHANGED"
                    entries.append(RewriteEntry(
                        file="formConditions.js",
                        section="answer_option",
                        context=f"question={final_q}",
                        original_name=orig_display,
                        final_name=final_ans,
                        status=status,
                    ))
                else:
                    primary_codes[ans_low] = code
                    if found:
                        entries.append(RewriteEntry(
                            file="formConditions.js",
                            section="answer_option",
                            context=f"question={final_q}",
                            original_name=orig_display,
                            final_name=orig_display,
                            status="NOT_IN_IMPORT",
                        ))

            # Keep original lowercase answer key as a non-conflicting alias so both
            # Fully Specified Name (e.g. "yes.") and Short Name (e.g. "yes") match in Bahmni.
            merged_codes = dict(primary_codes)
            for alias_low, code in legacy_aliases:
                if alias_low not in merged_codes:
                    merged_codes[alias_low] = code

            new_meta = dict(meta)
            new_meta["codes"] = dict(sorted(merged_codes.items()))
            new_meta["names"] = new_names
            for fq in q_finals_map.get(orig_q, [final_q]):
                if fq not in new_c or fq == final_q:
                    new_c[fq] = new_meta
        else:
            for fq in q_finals_map.get(orig_q, [final_q]):
                if fq not in new_c or fq == final_q:
                    new_c[fq] = meta

    # Format `var C = ...;` preserving 2-space outer indent
    c_json_lines = json.dumps(new_c, indent=1, ensure_ascii=False, sort_keys=True).splitlines()
    formatted_c = c_json_lines[0] + "\n" + "\n".join("  " + ln for ln in c_json_lines[1:])

    # 3. Parse and rewrite the `P[...]` predicates section (supports multi-line predicates!)
    p_region_start = c_match.end()
    p_region = template_text[p_region_start:ret_match.start()]
    p_starts = list(_P_START_RE.finditer(p_region))

    target_final_map: Dict[str, str] = {}
    rewritten_p_parts: List[str] = []
    seen_form_guards: Set[Tuple[str, str]] = set()

    if p_starts:
        rewritten_p_parts.append(p_region[:p_starts[0].start()])
        for idx_i, pm in enumerate(p_starts):
            seg_start = pm.start()
            seg_end = p_starts[idx_i + 1].start() if idx_i + 1 < len(p_starts) else len(p_region)
            stmt = p_region[seg_start:seg_end]
            orig_target = json.loads(pm.group(1))

            # Collect guard form names (`fn === "..."`) inside this predicate
            guard_forms = [json.loads(fm.group(2)) for fm in _FN_CHECK_RE.finditer(stmt)]

            # Collect trigger forms/folders controlling this target
            trig_forms: List[str] = []
            trig_folders: List[str] = []
            for tr in target_to_triggers.get(orig_target, []):
                for fk in q_forms_map.get(tr, []):
                    if fk not in trig_forms:
                        trig_forms.append(fk)
                for fld in q_folders_map.get(tr, []):
                    if fld not in trig_folders:
                        trig_folders.append(fld)

            final_target, targ_found = index.resolve_target(
                orig_target,
                trigger_forms=trig_forms,
                guard_forms=guard_forms,
                trigger_folders=trig_folders,
            )
            target_final_map[orig_target] = final_target

            entries.append(RewriteEntry(
                file="formConditions.js",
                section="show_hide_target",
                context="trigger=" + ",".join(target_to_triggers.get(orig_target, []) or ["(none)"]),
                original_name=orig_target,
                final_name=final_target,
                status="NOT_IN_IMPORT" if not targ_found else ("RENAMED" if final_target != orig_target else "UNCHANGED"),
            ))

            # Replace LHS P["orig_target"]
            prefix_len = pm.end() - pm.start()
            lhs_new = f"  P[{_js_str(final_target)}] = "
            body = stmt[prefix_len:]

            # Replace gv(f, "orig_q") calls in body
            def _repl_gv(m: re.Match) -> str:
                oq = json.loads(m.group(2))
                if oq in q_final_map:
                    fq = q_final_map[oq]
                else:
                    finals, _, _ = index.resolve_question(oq)
                    fq = finals[0]
                return m.group(1) + _js_str(fq)

            body = _GV_CALL_RE.sub(_repl_gv, body)

            # Replace fn === "orig_form" checks in body
            def _repl_fn(m: re.Match) -> str:
                of = json.loads(m.group(2))
                ff, f_found = index.resolve_form_name(of)
                if (of, ff) not in seen_form_guards:
                    seen_form_guards.add((of, ff))
                    entries.append(RewriteEntry(
                        file="formConditions.js",
                        section="form_name_guard",
                        context=f"target={final_target}",
                        original_name=of,
                        final_name=ff,
                        status="NOT_IN_IMPORT" if not f_found else ("RENAMED" if ff != of else "UNCHANGED"),
                    ))
                return m.group(1) + _js_str(ff)

            body = _FN_CHECK_RE.sub(_repl_fn, body)
            rewritten_p_parts.append(lhs_new + body)
    else:
        rewritten_p_parts.append(p_region)

    rewritten_p_region = "".join(rewritten_p_parts)

    # 4. Rewrite the `return { ... };` trigger rules block
    cross_section_parents: Dict[str, str] = {}
    emitted_rule_keys: Set[str] = set()

    def _repl_rule_line(rm: re.Match) -> str:
        indent, orig_trig_lit, mid, body, tail = (
            rm.group(1), rm.group(2), rm.group(3), rm.group(4), rm.group(5)
        )
        orig_trig = json.loads(orig_trig_lit)
        extra_trigs: List[str] = []
        if orig_trig in q_final_map:
            final_trig = q_final_map[orig_trig]
            extra_trigs = [f for f in q_finals_map.get(orig_trig, []) if f != final_trig]
        else:
            has_ne = bool(_NE_CALL_RE.search(body))
            finals, _, q_found = index.resolve_question(orig_trig, t_hint="c" if has_ne else None)
            if q_found:
                final_trig = finals[0]
                extra_trigs = [f for f in dict.fromkeys(finals) if f != final_trig]
                if has_ne:
                    entries.append(RewriteEntry(
                        file="formConditions.js",
                        section="validation_trigger",
                        context="none_exclusivity",
                        original_name=orig_trig,
                        final_name=final_trig,
                        status="RENAMED" if final_trig != orig_trig else "UNCHANGED",
                    ))
            elif has_ne:
                final_trig = orig_trig
                entries.append(RewriteEntry(
                    file="formConditions.js",
                    section="validation_trigger",
                    context="none_exclusivity",
                    original_name=orig_trig,
                    final_name=final_trig,
                    status="NOT_IN_IMPORT",
                ))
            else:
                orig_targets = [json.loads(am.group(2)) for am in _AP_CALL_RE.finditer(body)]
                final_trig, owner_form, sec_found = index.resolve_section_trigger(orig_trig, orig_targets)
                if sec_found and owner_form:
                    cross_section_parents[final_trig] = owner_form
                entries.append(RewriteEntry(
                    file="formConditions.js",
                    section="section_trigger",
                    context="targets=" + ",".join(orig_targets[:3]),
                    original_name=orig_trig,
                    final_name=final_trig,
                    status="NOT_IN_IMPORT" if not sec_found else ("RENAMED" if final_trig != orig_trig else "UNCHANGED"),
                ))

        def _repl_ap(am: re.Match) -> str:
            ot = json.loads(am.group(2))
            if ot in target_final_map:
                ft = target_final_map[ot]
            else:
                ft, _ = index.resolve_target(
                    ot,
                    trigger_forms=q_forms_map.get(orig_trig, []),
                    guard_forms=[],
                    trigger_folders=q_folders_map.get(orig_trig, []),
                )
            lit = _js_str(ft)
            return f"{am.group(1)}{lit}{am.group(3)}{lit}{am.group(5)}"

        def _build_line(trig_name: str, line_tail: str) -> str:
            def _repl_ne_for(nm: re.Match) -> str:
                return f"{nm.group(1)}{_js_str(trig_name)}{nm.group(3)}"
            nb = _AP_CALL_RE.sub(_repl_ap, body)
            nb = _NE_CALL_RE.sub(_repl_ne_for, nb)
            return f"{indent}{_js_str(trig_name)}{mid}{nb}{line_tail}"

        emitted_rule_keys.add(final_trig)
        out_lines = [_build_line(final_trig, tail)]
        for extra_t in extra_trigs:
            if extra_t not in emitted_rule_keys:
                emitted_rule_keys.add(extra_t)
                # Ensure valid JS comma separation if the primary line was the last entry (no comma)
                if not out_lines[-1].rstrip().endswith(","):
                    stripped = out_lines[-1].rstrip("\r\n")
                    out_lines[-1] = stripped + ","
                out_lines.append(_build_line(extra_t, tail))
        return "\n".join(out_lines)

    rewritten_ret_section = _RULE_LINE_RE.sub(_repl_rule_line, ret_section)

    # Assemble final JS with an informative top comment + exact hospital-adapted IMNID metadata
    renamed_in_js = sum(1 for e in entries if e.file == "formConditions.js" and e.status == "RENAMED")
    imnid_form_names = sorted({fn for fn in index.form_names.values() if fn})
    repeatable_sections = index.collect_repeatable_sections()

    # If the template uses `var _rf = function (fn) { return fn; };`, embed a lightweight
    # Bahmni 0.93 runtime bridge (no-op if bahmni_config_merger already installed it) so
    # cross-section triggers (Number of Newborns, Instrumental delivery), cloned `+ Add Section`
    # repeatable wrappers, and fn=== guards also work standalone or when merged by an earlier CM-16.
    _rf_marker = "  var _rf = function (fn) { return fn; };"
    if _rf_marker in rewritten_p_region and (imnid_form_names or cross_section_parents or repeatable_sections):
        forms_map_js = json.dumps({n: True for n in imnid_form_names}, ensure_ascii=False)
        cs_map_js = json.dumps(dict(sorted(cross_section_parents.items())), ensure_ascii=False)
        rs_map_js = json.dumps(repeatable_sections, ensure_ascii=False)
        bridge_js = "\n".join([
            "  var _imF = " + forms_map_js + ", _imCS = " + cs_map_js + ", _imRS = " + rs_map_js + ", _imCurR = null, _imCurS = null, _imTmr = null;",
            "  var _rf = function (fn) { return (fn && _imRS[fn]) ? _imRS[fn] : ((_imCurR && (fn === _imCurS || fn === _imCurR)) ? _imCurR : fn); };",
            "  function _imStamp(n, r) {",
            "    if (!n || typeof n !== 'object') return;",
            "    try { Object.defineProperty(n, '__imnidFormRoot', { value: r, configurable: true, writable: true, enumerable: false }); } catch (e) {}",
            "    if (typeof n.cloneNew === 'function' && !n.cloneNew.__imnidWrapped) { var oc = n.cloneNew, wc = function () { var cl = oc.apply(this, arguments); _imStamp(cl, r); return cl; }; wc.__imnidWrapped = true; n.cloneNew = wc; }",
            "    if (n.groupMembers) for (var i = 0; i < n.groupMembers.length; i++) _imStamp(n.groupMembers[i], r);",
            "  }",
            "  function _imClr() { if (_imTmr || typeof setTimeout !== 'function') return; _imTmr = setTimeout(function () { _imCurR = null; _imCurS = null; _imTmr = null; }, 0); }",
            "  if (typeof Bahmni !== 'undefined') {",
            "    if (Bahmni.ConceptSet && typeof Bahmni.ConceptSet.ObservationMapper === 'function' && !Bahmni.ConceptSet.ObservationMapper.__imnidWrapped) {",
            "      var _OM = Bahmni.ConceptSet.ObservationMapper;",
            "      var _WM = function () { var ins = new _OM(); if (ins && typeof ins.map === 'function') { var om = ins.map; ins.map = function () { var ro = om.apply(ins, arguments); if (ro && ro.concept && _imF[ro.concept.name]) _imStamp(ro, ro); return ro; }; } return ins; };",
            "      _WM.__imnidWrapped = true; Bahmni.ConceptSet.ObservationMapper = _WM;",
            "    }",
            "    if (Bahmni.Common && Bahmni.Common.Obs && Bahmni.Common.Obs.ObservationUtil && typeof Bahmni.Common.Obs.ObservationUtil.flattenObsToArray === 'function' && !Bahmni.Common.Obs.ObservationUtil.flattenObsToArray.__imnidWrapped) {",
            "      var _OF = Bahmni.Common.Obs.ObservationUtil.flattenObsToArray;",
            "      var _WF = function (obs) {",
            "        if (obs && obs.length === 1 && obs[0] && obs[0].concept) {",
            "          var s = obs[0], sn = s.concept.name;",
            "          if (_imF[sn]) { _imStamp(s, s); _imCurR = sn; _imCurS = sn; _imClr(); }",
            "          else if (s.__imnidFormRoot && s.__imnidFormRoot.concept) { var rf = s.__imnidFormRoot, rn = rf.concept.name; _imCurR = rn; _imCurS = sn; _imClr(); if (_imCS[sn] === rn) return _OF.call(this, [rf]); }",
            "          else if (_imRS[sn]) { var own = _imRS[sn]; _imStamp(s, { concept: { name: own } }); _imCurR = own; _imCurS = sn; _imClr(); }",
            "          else { _imCurR = null; _imCurS = null; }",
            "        }",
            "        return _OF.apply(this, arguments);",
            "      };",
            "      _WF.__imnidWrapped = true; Bahmni.Common.Obs.ObservationUtil.flattenObsToArray = _WF;",
            "    }",
            "  }",
        ])
        rewritten_p_region = rewritten_p_region.replace(_rf_marker, bridge_js, 1)

    # Identify pre-existing hospital concepts that were REUSED (so skipLogics.json never emits
    # global `action: "show"` on concepts shared with existing hospital forms) and targets
    # that were NOT_IN_IMPORT (so skipLogics.json never emits rules for unimported forms).
    reused_final_names: Set[str] = set()
    for r in index.plan.recs:
        c = index.plan.canon(r)
        if c.action == "REUSE" and c.final_name:
            reused_final_names.add(c.final_name)
    reused_targets: Set[str] = set()
    not_in_import_targets: Set[str] = set()
    for e in entries:
        if e.file == "formConditions.js" and e.section == "show_hide_target":
            if e.status == "NOT_IN_IMPORT":
                not_in_import_targets.add(e.final_name)
            elif e.final_name in reused_final_names:
                reused_targets.add(e.final_name)

    header_prefix = template_text[:c_match.start()]
    banner = (
        f"// Adapted for target Bahmni server by bahmni_concept_importer (Legacy 2.1): "
        f"{renamed_in_js} concept/target/answer/form name(s) rewritten.\n"
    )
    if imnid_form_names:
        banner += f"// IMNID_FORM_NAMES: {json.dumps(imnid_form_names, ensure_ascii=False)}\n"
    if cross_section_parents:
        banner += f"// IMNID_CROSS_SECTION_PARENTS: {json.dumps(dict(sorted(cross_section_parents.items())), ensure_ascii=False)}\n"
    if repeatable_sections:
        banner += f"// IMNID_REPEATABLE_SECTIONS: {json.dumps(repeatable_sections, ensure_ascii=False)}\n"
    if reused_targets:
        banner += f"// IMNID_REUSED_TARGETS: {json.dumps(sorted(reused_targets), ensure_ascii=False)}\n"
    if not_in_import_targets:
        banner += f"// IMNID_NOT_IN_IMPORT_TARGETS: {json.dumps(sorted(not_in_import_targets), ensure_ascii=False)}\n"
    return banner + header_prefix + c_match.group(1) + formatted_c + c_match.group(3) + rewritten_p_region + rewritten_ret_section


# ---------------------------------------------------------------------------
# Public entrypoint called by `bahmni_concept_importer.py`
# ---------------------------------------------------------------------------
REPORT_HEADER = ["file", "section", "context", "original_name", "final_name", "status"]
_STATUS_ORDER = {"RENAMED": 0, "NOT_IN_IMPORT": 1, "UNCHANGED": 2}


def write_rewritten_configs(
    plan: Any,
    out_dir: str,
    template_dir: Optional[str] = None,
) -> Optional[RewriteResult]:
    """Rewrite bundled `formConditions.js` and `conceptSetUI.json` into `<out_dir>/config/`."""
    tpl_path = Path(template_dir) if template_dir else default_config_dir()
    if not tpl_path or not tpl_path.is_dir():
        return None

    fc_src = tpl_path / "formConditions.js"
    ui_src = tpl_path / "conceptSetUI.json"
    if not fc_src.is_file() and not ui_src.is_file():
        return None

    cfg_out_dir = os.path.join(out_dir, "config")
    os.makedirs(cfg_out_dir, exist_ok=True)

    index = _PlanNameIndex(plan)
    entries: List[RewriteEntry] = []
    written: List[str] = []

    if fc_src.is_file():
        fc_out = rewrite_form_conditions(fc_src.read_text(encoding="utf-8-sig"), index, entries)
        fc_dest = os.path.join(cfg_out_dir, "formConditions.js")
        _atomic_write_text(fc_dest, fc_out)
        written.append(fc_dest)

    if ui_src.is_file():
        ui_out = rewrite_concept_set_ui(ui_src.read_text(encoding="utf-8-sig"), index, entries)
        ui_dest = os.path.join(cfg_out_dir, "conceptSetUI.json")
        _atomic_write_text(ui_dest, ui_out)
        written.append(ui_dest)

    # Sort report rows with RENAMED first so users can review all adaptations immediately
    sorted_entries = sorted(
        entries,
        key=lambda e: (_STATUS_ORDER.get(e.status, 9), e.file, e.section, e.original_name.lower()),
    )
    report_dest = os.path.join(cfg_out_dir, "config_rewrite_report.csv")
    tmp_report = report_dest + ".tmp"
    with open(tmp_report, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(REPORT_HEADER)
        for e in sorted_entries:
            w.writerow([e.file, e.section, e.context, e.original_name, e.final_name, e.status])
    os.replace(tmp_report, report_dest)
    written.append(report_dest)

    res = RewriteResult(
        output_dir=cfg_out_dir,
        files_written=written,
        entries=sorted_entries,
        renamed_count=sum(1 for e in sorted_entries if e.status == "RENAMED"),
        unchanged_count=sum(1 for e in sorted_entries if e.status == "UNCHANGED"),
        not_in_import_count=sum(1 for e in sorted_entries if e.status == "NOT_IN_IMPORT"),
    )
    return res
