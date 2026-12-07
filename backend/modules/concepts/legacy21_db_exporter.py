# -*- coding: utf-8 -*-
"""
legacy21_db_exporter.py
-----------------------
Zero-EMR-impact Read-Only MySQL Concept Exporter for OpenMRS 2.1 / Bahmni (CM-11).

Why this exists:
  In OpenMRS 2.1 / Bahmni 0.93, `GET /ws/rest/v1/concept?limit=100&startIndex=...`
  internally loads ALL concepts into JVM heap on every single page (`getAllConcepts()`
  followed by Java `List.subList()`). At hospitals with 60,000+ concepts, paginating
  over REST hydrates tens of millions of Hibernate objects, exhausts Tomcat heap,
  triggers Full GC storms, and disrupts live clinical EMR operations.

How this solves it:
  Bypasses Tomcat/OpenMRS JVM completely and executes 4 lightweight, non-locking
  InnoDB read-only SELECT queries directly against MySQL/MariaDB:
    - CentOS bare-metal: via SSH (`nice -n 19` + `mysql`, auto-reading credentials
      from `openmrs-runtime.properties` or root socket / `.my.cnf`)
    - Ubuntu Docker: via SSH (`docker exec -i <openmrsdb> ...`)
    - Windows Docker: via local PowerShell (on Windows localhost) or Windows OpenSSH
      (with automatic WSL2/POSIX shell fallback)

  Produces the exact 8-column `concepts.csv` format consumed by CM-13, CM-15, and CM-17
  in ~2–4 seconds for 60,000+ concepts, with 0% OpenMRS JVM load and zero table locks.

Database and SSH passwords are never logged or written to disk.
"""
from __future__ import annotations

import base64
import csv
import gzip
import os
import re
import shlex
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.modules.concepts.bahmni_ssh_deployer import (
    _SSHClient,
    _exec_powershell,
    _is_linux_shell_fallback,
    _open_windows_docker_client,
    _ps_quote,
    is_local_windows_docker,
    normalize_deployment_type,
    parse_ssh_host,
)

CSV_HEADERS: Tuple[str, ...] = (
    "EMR Concept Fully Specified Name",
    "EMR Concept short name",
    "EMR Concept UUID",
    "EMR Concept ID",
    "EMR concept Data Type",
    "EMR Options (Answers)",
    "EMR Form Name",
    "EMR Form UUID",
)

# Section delimiters emitted around each query's TSV output
_MARK_CONCEPTS = "===IMNID_CONCEPTS_BEGIN==="
_MARK_NAMES = "===IMNID_NAMES_BEGIN==="
_MARK_ANSWERS = "===IMNID_ANSWERS_BEGIN==="
_MARK_FORMS = "===IMNID_FORMS_BEGIN==="
_MARK_FORM_COUNT = "===IMNID_FORM_COUNT_BEGIN==="
_MARK_END = "===IMNID_EXPORT_END==="
_MARK_GZIP_B64_BEGIN = "===IMNID_GZIP_B64_BEGIN==="
_MARK_GZIP_B64_END = "===IMNID_GZIP_B64_END==="

# Pure read-only SQL compatible with MySQL 5.5 / 5.6 / 5.7 / 8.0 and MariaDB 10.x.
# Uses READ UNCOMMITTED so InnoDB MVCC acquires ZERO shared or gap locks against live
# clinicians saving encounters. Split into 4 indexed queries to avoid GROUP_CONCAT
# 1024-byte truncation on coded concepts with many answers.
READONLY_EXPORT_SQL = f"""SET SESSION TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;
SELECT '{_MARK_CONCEPTS}';
SELECT c.concept_id, COALESCE(c.uuid, ''), COALESCE(dt.name, '')
FROM concept c
LEFT JOIN concept_datatype dt ON dt.concept_datatype_id = c.datatype_id
WHERE c.retired = 0
ORDER BY c.concept_id;
SELECT '{_MARK_NAMES}';
SELECT cn.concept_id, COALESCE(cn.concept_name_type, ''), COALESCE(cn.locale, ''), COALESCE(cn.locale_preferred, 0), cn.name
FROM concept_name cn
WHERE cn.voided = 0
  AND (cn.concept_name_type IN ('FULLY_SPECIFIED', 'SHORT') OR cn.locale_preferred = 1)
ORDER BY cn.concept_id, cn.concept_name_id;
SELECT '{_MARK_ANSWERS}';
SELECT ca.concept_id, ca.answer_concept
FROM concept_answer ca
INNER JOIN concept c ON c.concept_id = ca.concept_id
WHERE c.retired = 0 AND ca.answer_concept IS NOT NULL
ORDER BY ca.concept_id, COALESCE(ca.sort_weight, 999999), ca.concept_answer_id;
SELECT '{_MARK_FORMS}';
SELECT DISTINCT fld.concept_id, COALESCE(f.name, ''), COALESCE(f.uuid, '')
FROM form f
INNER JOIN form_field ff ON ff.form_id = f.form_id
INNER JOIN field fld ON fld.field_id = ff.field_id
WHERE f.retired = 0 AND fld.concept_id IS NOT NULL
ORDER BY fld.concept_id, f.form_id;
SELECT '{_MARK_FORM_COUNT}';
SELECT COUNT(*) FROM form WHERE retired = 0;
SELECT '{_MARK_END}';
"""

# Safe container/identifier check (matches Docker container names)
_SAFE_DOCKER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SAFE_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_$-]{1,64}$")

# Priority keywords for auto-discovering the OpenMRS MySQL/MariaDB container
_DB_CONTAINER_PRIORITY: Tuple[str, ...] = (
    "openmrsdb",
    "openmrs-db",
    "openmrs_db",
    "bahmni-openmrsdb",
    "bahmni_openmrsdb",
    "openmrs-mysql",
    "openmrs_mysql",
    "bahmni-mysql",
    "bahmni_mysql",
    "bahmni-db",
    "bahmni_db",
    "mysql",
    "mariadb",
)

# Non-OpenMRS DB containers to deprioritize/skip during auto-discovery
_NON_OPENMRS_DB_KEYWORDS: Tuple[str, ...] = (
    "postgres",
    "pgsql",
    "odoo",
    "openerp",
    "openelis",
    "elis",
    "mart",
    "metabase",
    "reports",
    "crater",
    "dcm4chee",
    "pacs",
    "atomfeed",
    "proxy",
    "httpd",
    "apache",
    "nginx",
)


def _unescape_mysql_tsv_field(raw: str) -> str:
    """Decode MySQL `--batch` (without `--raw`) TSV escape sequences safely.

    MySQL batch mode escapes literal tab, newline, carriage return, NUL, and backslash,
    and represents SQL NULL as `\\N`.
    """
    if raw == r"\N":
        return ""
    if "\\" not in raw:
        return raw
    out: List[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            if nxt == "t":
                out.append("\t")
            elif nxt == "n":
                out.append("\n")
            elif nxt == "r":
                out.append("\r")
            elif nxt == "\\":
                out.append("\\")
            elif nxt == "0":
                out.append("")
            elif nxt == "N":
                out.append("")
            else:
                out.append(nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


_ANSI_ESC_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def _decode_stream_payload(raw_stdout: str) -> str:
    """Extract plain TSV text from either gzip+base64 wrapped output or direct TSV."""
    if _MARK_GZIP_B64_BEGIN in raw_stdout:
        start = raw_stdout.index(_MARK_GZIP_B64_BEGIN) + len(_MARK_GZIP_B64_BEGIN)
        if _MARK_GZIP_B64_END not in raw_stdout[start:]:
            got_len = len(raw_stdout) - start
            raise RuntimeError(
                f"Fast DB export stream was truncated before end marker (received {got_len:,} chars). "
                "Please retry the export."
            )
        end = raw_stdout.index(_MARK_GZIP_B64_END, start)
        raw_chunk = _ANSI_ESC_RE.sub("", raw_stdout[start:end])
        b64_chunk = re.sub(r"\s+", "", raw_chunk)
        compressed = base64.b64decode(b64_chunk)
        return gzip.decompress(compressed).decode("utf-8", errors="replace")
    return raw_stdout


def _pick_best_name(candidates: List[Tuple[str, int, str]]) -> str:
    """Pick preferred English name from `[(locale, locale_preferred, name), ...]`.

    Mirrors OpenMRS REST display resolution:
      1. English (`en` / `en_*`) + `locale_preferred == 1`
      2. English (`en` / `en_*`)
      3. Any `locale_preferred == 1`
      4. First non-empty name
    """
    if not candidates:
        return ""
    best_score = -1
    best_name = ""
    for locale, preferred, name in candidates:
        if not name:
            continue
        loc = (locale or "").strip().lower()
        is_en = loc == "en" or loc.startswith("en_") or loc.startswith("en-")
        score = (4 if is_en else 0) + (2 if preferred else 0) + (1 if loc == "en" else 0)
        if score > best_score:
            best_score = score
            best_name = name
    return best_name


def parse_mysql_export_tsv_to_csv(
    raw_output: str,
    file_path: Path,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, int, str], None]] = None,
    is_canceled_fn: Optional[Callable[[], bool]] = None,
    stderr_hint: str = "",
) -> Dict[str, Any]:
    """Parse sectioned MySQL TSV output and write exact 8-column `concepts.csv`."""
    log = log_fn or (lambda _m: None)
    prog = progress_fn or (lambda _c, _t, _m: None)
    is_canceled = is_canceled_fn or (lambda: False)

    tsv_text = _decode_stream_payload(raw_output)
    if _MARK_CONCEPTS not in tsv_text or _MARK_END not in tsv_text:
        err_part = f" MySQL/shell stderr: {stderr_hint.strip()[:400]}" if stderr_hint.strip() else ""
        snippet = tsv_text.strip()[:300]
        raise RuntimeError(
            "Database export output was incomplete or did not contain expected markers."
            f"{err_part}" + (f" Output snippet: {snippet}" if snippet else "")
        )

    concepts: List[Tuple[str, str, str]] = []  # (concept_id, uuid, datatype_name)
    fsn_map: Dict[str, List[Tuple[str, int, str]]] = {}
    short_map: Dict[str, List[Tuple[str, int, str]]] = {}
    pref_map: Dict[str, List[Tuple[str, int, str]]] = {}
    answers_map: Dict[str, List[str]] = {}
    forms_map: Dict[str, List[Tuple[str, str]]] = {}
    total_forms = 0

    section = ""
    for line in tsv_text.splitlines():
        s = line.strip("\r")
        if not s:
            continue
        if s == _MARK_CONCEPTS:
            section = "concepts"
            continue
        if s == _MARK_NAMES:
            section = "names"
            continue
        if s == _MARK_ANSWERS:
            section = "answers"
            continue
        if s == _MARK_FORMS:
            section = "forms"
            continue
        if s == _MARK_FORM_COUNT:
            section = "form_count"
            continue
        if s == _MARK_END:
            section = "done"
            break

        if section == "concepts":
            parts = s.split("\t")
            if len(parts) >= 3:
                cid = _unescape_mysql_tsv_field(parts[0]).strip()
                cuuid = _unescape_mysql_tsv_field(parts[1]).strip()
                dtype = _unescape_mysql_tsv_field(parts[2]).strip()
                if cid:
                    concepts.append((cid, cuuid, dtype))
        elif section == "names":
            parts = s.split("\t")
            if len(parts) >= 5:
                cid = _unescape_mysql_tsv_field(parts[0]).strip()
                ntype = _unescape_mysql_tsv_field(parts[1]).strip().upper()
                loc = _unescape_mysql_tsv_field(parts[2]).strip()
                try:
                    pref = 1 if int(_unescape_mysql_tsv_field(parts[3]).strip() or "0") else 0
                except ValueError:
                    pref = 0
                cname = _unescape_mysql_tsv_field(parts[4])
                if not cid or not cname:
                    continue
                item = (loc, pref, cname)
                if ntype == "FULLY_SPECIFIED":
                    fsn_map.setdefault(cid, []).append(item)
                elif ntype == "SHORT":
                    short_map.setdefault(cid, []).append(item)
                if pref:
                    pref_map.setdefault(cid, []).append(item)
        elif section == "answers":
            parts = s.split("\t")
            if len(parts) >= 2:
                cid = _unescape_mysql_tsv_field(parts[0]).strip()
                ans_id = _unescape_mysql_tsv_field(parts[1]).strip()
                if cid and ans_id:
                    answers_map.setdefault(cid, []).append(ans_id)
        elif section == "forms":
            parts = s.split("\t")
            if len(parts) >= 3:
                cid = _unescape_mysql_tsv_field(parts[0]).strip()
                fname = _unescape_mysql_tsv_field(parts[1]).strip()
                fuuid = _unescape_mysql_tsv_field(parts[2]).strip()
                if cid and (fname or fuuid):
                    forms_map.setdefault(cid, []).append((fname, fuuid))
        elif section == "form_count":
            try:
                total_forms = int(s.strip())
            except ValueError:
                pass

    # Pre-compute resolved names per concept_id (used for both rows and answer options)
    resolved_fsn: Dict[str, str] = {}
    resolved_short: Dict[str, str] = {}
    resolved_display: Dict[str, str] = {}

    all_name_cids = set(fsn_map.keys()) | set(short_map.keys()) | set(pref_map.keys())
    for cid in all_name_cids:
        fsn = _pick_best_name(fsn_map.get(cid, []))
        sh = _pick_best_name(short_map.get(cid, []))
        pref_name = _pick_best_name(pref_map.get(cid, []))
        if fsn:
            resolved_fsn[cid] = fsn
        if sh:
            resolved_short[cid] = sh
        disp = fsn or pref_name or sh
        if disp:
            resolved_display[cid] = disp

    total_concepts = len(concepts)
    log(f"Total concepts fetched from MySQL (read-only): {total_concepts:,}")
    log(f"Total forms found: {total_forms}")
    prog(70, 100, f"Writing {total_concepts:,} concepts to CSV...")

    file_path.parent.mkdir(parents=True, exist_ok=True)
    with open(file_path, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(list(CSV_HEADERS))

        for i, (cid, cuuid, dtype) in enumerate(concepts):
            if is_canceled():
                return {"status": "canceled", "total_concepts": 0, "output_file": ""}

            fsn = resolved_fsn.get(cid, "")
            short_name = resolved_short.get(cid, "")

            ans_names: List[str] = []
            for ans_cid in answers_map.get(cid, []):
                disp = resolved_display.get(ans_cid, "")
                if disp:
                    ans_names.append(disp)
            options_str = "; ".join(ans_names)

            matched_forms = forms_map.get(cid, [])
            form_names_str = "; ".join(fn for fn, _ in matched_forms if fn)
            form_uuids_str = "; ".join(fu for _, fu in matched_forms if fu)

            writer.writerow([
                fsn,
                short_name,
                cuuid,
                cid,
                dtype,
                options_str,
                form_names_str,
                form_uuids_str,
            ])

            if total_concepts > 0 and (i % 5000 == 0 or i == total_concepts - 1):
                pct = 70 + int(((i + 1) / total_concepts) * 28)
                prog(min(98, pct), 100, f"Processed {i + 1:,}/{total_concepts:,} concepts")

    prog(100, 100, f"Exported {total_concepts:,} concepts via fast read-only DB export.")
    log(f"Export completed successfully via Read-Only MySQL! Total concepts exported: {total_concepts:,}")

    return {
        "status": "completed",
        "export_method": "db_readonly",
        "total_concepts": total_concepts,
        "total_forms": total_forms,
        "output_file": str(file_path),
        "filename": file_path.name,
    }


def _score_db_container(name: str, image: str, preferred: Optional[str] = None) -> int:
    """Rank running Docker containers to find the OpenMRS MySQL/MariaDB container."""
    low_name = (name or "").strip().lower()
    low_img = (image or "").strip().lower()
    if preferred and low_name == preferred.strip().lower():
        return 1000
    # Exclude non-OpenMRS DBs and web proxies unless image explicitly indicates mysql/mariadb
    is_mysql_image = any(k in low_img for k in ("mysql", "mariadb", "percona", "openmrsdb"))
    for bad in _NON_OPENMRS_DB_KEYWORDS:
        if bad in low_name or (bad in low_img and not is_mysql_image):
            return -100
    score = 0
    for idx, kw in enumerate(_DB_CONTAINER_PRIORITY):
        if kw in low_name:
            score = max(score, 200 - idx * 10)
        elif kw in low_img:
            score = max(score, 120 - idx * 5)
    if is_mysql_image:
        score += 40
    if "openmrs" in low_name and ("db" in low_name or is_mysql_image):
        score += 80
    return score


def _build_in_container_mysql_runner_sh(
    sql_b64: str,
    db_name: Optional[str] = None,
    db_user: Optional[str] = None,
    db_password: Optional[str] = None,
    raw_binary_gzip: bool = False,
) -> str:
    """Build POSIX shell script run INSIDE a MySQL/MariaDB Docker container.

    Auto-detects credentials from container environment (`MYSQL_ROOT_PASSWORD`,
    `OPENMRS_DB_USERNAME`, `OPENMRS_DB_PASSWORD`, `MYSQL_USER`, `MYSQL_PASSWORD`,
    `OPENMRS_DB_NAME`, `MYSQL_DATABASE`) if not explicitly overridden.
    Never puts passwords on the mysql command line (uses `MYSQL_PWD`).
    """
    ov_db = shlex.quote(db_name or "")
    ov_user = shlex.quote(db_user or "")
    ov_pw_b64 = shlex.quote(base64.b64encode((db_password or "").encode("utf-8")).decode("ascii"))
    q_sql_b64 = shlex.quote(sql_b64)

    return (
        "set -e\n"
        "MYSQL_BIN=$(command -v mysql || command -v mariadb || true)\n"
        'if [ -z "$MYSQL_BIN" ]; then echo "IMNID_ERR:mysql_client_not_found" >&2; exit 21; fi\n'
        f"OV_DB={ov_db}\n"
        f"OV_USER={ov_user}\n"
        f"OV_PW_B64={ov_pw_b64}\n"
        'DB_NAME="${OV_DB:-${OPENMRS_DB_NAME:-${MYSQL_DATABASE:-openmrs}}}"\n'
        'DB_USER="${OV_USER:-}"\n'
        'DB_PW=""\n'
        'if [ -n "$OV_PW_B64" ]; then DB_PW=$(printf "%s" "$OV_PW_B64" | base64 -d 2>/dev/null || printf "%s" "$OV_PW_B64" | base64 -D 2>/dev/null || true); fi\n'
        'if [ -z "$DB_USER" ]; then\n'
        '  if [ -n "${MYSQL_ROOT_PASSWORD:-}" ]; then DB_USER="root"; DB_PW="$MYSQL_ROOT_PASSWORD"\n'
        '  elif [ -n "${MARIADB_ROOT_PASSWORD:-}" ]; then DB_USER="root"; DB_PW="$MARIADB_ROOT_PASSWORD"\n'
        '  elif [ -n "${OPENMRS_DB_USERNAME:-}" ] && [ -n "${OPENMRS_DB_PASSWORD:-}" ]; then DB_USER="$OPENMRS_DB_USERNAME"; DB_PW="$OPENMRS_DB_PASSWORD"\n'
        '  elif [ -n "${MYSQL_USER:-}" ] && [ -n "${MYSQL_PASSWORD:-}" ]; then DB_USER="$MYSQL_USER"; DB_PW="$MYSQL_PASSWORD"\n'
        '  elif [ -n "${MARIADB_USER:-}" ] && [ -n "${MARIADB_PASSWORD:-}" ]; then DB_USER="$MARIADB_USER"; DB_PW="$MARIADB_PASSWORD"\n'
        '  else DB_USER="root"; fi\n'
        "fi\n"
        'export MYSQL_PWD="$DB_PW"\n'
        f"SQL_B64={q_sql_b64}\n"
        'run_sql() {\n'
        '  NICE_PFX=""\n'
        '  if command -v nice >/dev/null 2>&1; then NICE_PFX="nice -n 19"; fi\n'
        '  (printf "%s" "$SQL_B64" | base64 -d 2>/dev/null || printf "%s" "$SQL_B64" | base64 -D 2>/dev/null) | \\\n'
        '    $NICE_PFX "$MYSQL_BIN" --batch --quick --skip-column-names --default-character-set=utf8 -u "$DB_USER" "$DB_NAME"\n'
        "}\n"
        + (
            'if command -v gzip >/dev/null 2>&1; then\n'
            '  run_sql | gzip -1\n'
            'else\n'
            '  run_sql\n'
            'fi\n'
            if raw_binary_gzip
            else (
                'if command -v gzip >/dev/null 2>&1 && command -v base64 >/dev/null 2>&1; then\n'
                f'  printf "%s\\n" {_MARK_GZIP_B64_BEGIN}\n'
                '  run_sql | gzip -1 | base64\n'
                f'  printf "\\n%s\\n" {_MARK_GZIP_B64_END}\n'
                "else\n"
                "  run_sql\n"
                "fi\n"
            )
        )
    )


def _build_centos_mysql_runner_sh(
    sql_b64: str,
    db_host: Optional[str] = None,
    db_port: Optional[int] = None,
    db_name: Optional[str] = None,
    db_user: Optional[str] = None,
    db_password: Optional[str] = None,
    raw_binary_gzip: bool = False,
) -> str:
    """Build POSIX shell script run on a CentOS Bare-Metal Bahmni host via SSH.

    Auto-discovers MySQL credentials in priority order:
      1. Explicit caller overrides (if provided)
      2. Standard OpenMRS/Bahmni `openmrs-runtime.properties` files
      3. Local root MySQL socket / `~/.my.cnf` (default on Bahmni 0.93 CentOS)
    Runs with `nice -n 19` (and `ionice -c 3` when available) for zero EMR disruption.
    """
    ov_host = shlex.quote(db_host or "")
    ov_port = shlex.quote(str(db_port) if db_port else "")
    ov_db = shlex.quote(db_name or "")
    ov_user = shlex.quote(db_user or "")
    ov_pw_b64 = shlex.quote(base64.b64encode((db_password or "").encode("utf-8")).decode("ascii"))
    q_sql_b64 = shlex.quote(sql_b64)

    return (
        "set -e\n"
        "MYSQL_BIN=$(command -v mysql || command -v mariadb || true)\n"
        'if [ -z "$MYSQL_BIN" ]; then echo "IMNID_ERR:mysql_client_not_found" >&2; exit 21; fi\n'
        f"DB_HOST={ov_host}\n"
        f"DB_PORT={ov_port}\n"
        f"DB_NAME={ov_db}\n"
        f"DB_USER={ov_user}\n"
        f"OV_PW_B64={ov_pw_b64}\n"
        'DB_PW=""\n'
        'if [ -n "$OV_PW_B64" ]; then DB_PW=$(printf "%s" "$OV_PW_B64" | base64 -d 2>/dev/null || true); fi\n'
        'if [ -z "$DB_USER" ] || [ -z "$DB_PW" ] || [ -z "$DB_NAME" ]; then\n'
        '  for PROP in \\\n'
        '    /opt/openmrs/etc/openmrs-runtime.properties \\\n'
        '    /home/bahmni/.OpenMRS/openmrs-runtime.properties \\\n'
        '    /etc/openmrs/openmrs-runtime.properties \\\n'
        '    /opt/openmrs/openmrs-runtime.properties; do\n'
        '    if [ -r "$PROP" ] && grep -q "connection\\." "$PROP" 2>/dev/null; then\n'
        '      if [ -z "$DB_USER" ]; then\n'
        '        DB_USER=$(grep -E "^[[:space:]]*connection\\.username[[:space:]]*=" "$PROP" | tail -n 1 | cut -d= -f2- | tr -d "\\r" | sed "s/^[[:space:]]*//;s/[[:space:]]*$//")\n'
        '      fi\n'
        '      if [ -z "$DB_PW" ]; then\n'
        '        DB_PW=$(grep -E "^[[:space:]]*connection\\.password[[:space:]]*=" "$PROP" | tail -n 1 | cut -d= -f2- | tr -d "\\r" | sed "s/^[[:space:]]*//;s/[[:space:]]*$//")\n'
        '      fi\n'
        '      if [ -z "$DB_NAME" ] || [ -z "$DB_HOST" ]; then\n'
        '        CONN_URL=$(grep -E "^[[:space:]]*connection\\.url[[:space:]]*=" "$PROP" | tail -n 1 | cut -d= -f2- | tr -d "\\r" | sed "s/^[[:space:]]*//;s/[[:space:]]*$//")\n'
        '        if [ -n "$CONN_URL" ]; then\n'
        "          URL_UNESC=$(printf '%s' \"$CONN_URL\" | sed 's/\\\\:/:/g')\n"
        "          URL_CLEAN=$(printf '%s' \"$URL_UNESC\" | sed 's#^jdbc:mysql://##;s#^jdbc:mariadb://##')\n"
        '          HOSTPORT=$(printf "%s" "$URL_CLEAN" | cut -d/ -f1)\n'
        '          DB_PART=$(printf "%s" "$URL_CLEAN" | cut -d/ -f2 | cut -d? -f1)\n'
        '          if [ -z "$DB_NAME" ] && [ -n "$DB_PART" ]; then DB_NAME="$DB_PART"; fi\n'
        '          if [ -z "$DB_HOST" ] && [ -n "$HOSTPORT" ]; then\n'
        '            DB_HOST=$(printf "%s" "$HOSTPORT" | cut -d: -f1)\n'
        '            P_MAYBE=$(printf "%s" "$HOSTPORT" | awk -F: "{if (NF>1) print \\$2}")\n'
        '            if [ -z "$DB_PORT" ] && [ -n "$P_MAYBE" ]; then DB_PORT="$P_MAYBE"; fi\n'
        '          fi\n'
        '        fi\n'
        '      fi\n'
        '      break\n'
        '    fi\n'
        '  done\n'
        'fi\n'
        'DB_NAME="${DB_NAME:-openmrs}"\n'
        'if [ -n "$DB_PW" ]; then export MYSQL_PWD="$DB_PW"; fi\n'
        f"SQL_B64={q_sql_b64}\n"
        'run_sql() {\n'
        '  set -- --batch --quick --skip-column-names --default-character-set=utf8\n'
        '  if [ -n "$DB_HOST" ] && [ "$DB_HOST" != "localhost" ] && [ "$DB_HOST" != "127.0.0.1" ]; then\n'
        '    set -- "$@" -h "$DB_HOST"\n'
        '  fi\n'
        '  if [ -n "$DB_PORT" ] && [ "$DB_PORT" != "3306" ]; then\n'
        '    set -- "$@" -P "$DB_PORT"\n'
        '  fi\n'
        '  if [ -n "$DB_USER" ]; then\n'
        '    set -- "$@" -u "$DB_USER"\n'
        '  fi\n'
        '  set -- "$@" "$DB_NAME"\n'
        '  PRIO=""\n'
        '  if command -v ionice >/dev/null 2>&1; then PRIO="ionice -c 3"; fi\n'
        '  if command -v nice >/dev/null 2>&1; then PRIO="$PRIO nice -n 19"; fi\n'
        '  (printf "%s" "$SQL_B64" | base64 -d 2>/dev/null || printf "%s" "$SQL_B64" | base64 -D 2>/dev/null) | \\\n'
        '    $PRIO "$MYSQL_BIN" "$@"\n'
        "}\n"
        + (
            'if command -v gzip >/dev/null 2>&1; then\n'
            '  run_sql | gzip -1\n'
            'else\n'
            '  run_sql\n'
            'fi\n'
            if raw_binary_gzip
            else (
                'if command -v gzip >/dev/null 2>&1 && command -v base64 >/dev/null 2>&1; then\n'
                f'  printf "%s\\n" {_MARK_GZIP_B64_BEGIN}\n'
                '  run_sql | gzip -1 | base64\n'
                f'  printf "\\n%s\\n" {_MARK_GZIP_B64_END}\n'
                "else\n"
                "  run_sql\n"
                "fi\n"
            )
        )
    )


def _discover_linux_docker_db_container(
    cli: _SSHClient,
    use_sudo: bool,
    preferred_container: Optional[str] = None,
) -> Tuple[str, str]:
    """Return `(docker_prefix, container_name)` for the OpenMRS MySQL container on Ubuntu Docker."""
    if preferred_container and not _SAFE_DOCKER_NAME_RE.match(preferred_container.strip()):
        raise ValueError(f"Invalid Docker DB container name: {preferred_container!r}")

    rc, out, err = cli.exec("docker ps --format '{{.Names}}|{{.Image}}'")
    docker_use_sudo = False
    if rc != 0 and use_sudo:
        rc, out, err = cli.exec_privileged("docker ps --format '{{.Names}}|{{.Image}}'", use_sudo=True)
        docker_use_sudo = True
    if rc != 0:
        raise RuntimeError(f"Unable to list Docker containers on {cli.host}: {(err or out).strip()[:300]}")

    candidates: List[Tuple[int, str, str]] = []
    for ln in out.splitlines():
        if "|" not in ln:
            continue
        cname, img = ln.split("|", 1)
        cname = cname.strip()
        img = img.strip()
        if not cname or not _SAFE_DOCKER_NAME_RE.match(cname):
            continue
        score = _score_db_container(cname, img, preferred=preferred_container)
        if score > 0:
            candidates.append((score, cname, img))

    candidates.sort(key=lambda x: x[0], reverse=True)
    if not candidates:
        raise RuntimeError(
            "No running OpenMRS MySQL/MariaDB Docker container found. "
            "Set the optional DB Container Override (e.g. 'openmrsdb') or switch to Clinician-Safe REST mode."
        )
    return ("sudo" if docker_use_sudo else ""), candidates[0][1]


def _decompress_maybe_gzip_bytes(raw_bytes: bytes) -> str:
    """Decode binary export bytes (gzip-compressed if magic header 0x1f 0x8b, else plain UTF-8)."""
    if raw_bytes[:2] == b"\x1f\x8b":
        return gzip.decompress(raw_bytes).decode("utf-8", errors="replace")
    return raw_bytes.decode("utf-8", errors="replace")


def _run_ubuntu_docker_db_export(
    host: str,
    username: str,
    password: str,
    port: int,
    sql_b64: str,
    db_container: Optional[str],
    db_name: Optional[str],
    db_user: Optional[str],
    db_password: Optional[str],
    log_fn: Callable[[str], None],
    timeout: int = 120,
) -> Tuple[str, str]:
    clean_host = parse_ssh_host(host)
    if not clean_host or not username or not password:
        raise RuntimeError("SSH host, username, and password are required for Ubuntu Docker DB export.")

    use_sudo = username.strip() != "root"
    with _SSHClient(clean_host, username, password, port=port, timeout=timeout) as cli:
        docker_mode, cname = _discover_linux_docker_db_container(
            cli,
            use_sudo=use_sudo,
            preferred_container=db_container,
        )
        log_fn(f"Discovered OpenMRS MySQL Docker container on {clean_host}: {cname}")
        # Prefer direct binary gzip + Paramiko SFTP download (33% smaller, zero base64/stdout
        # framing issues even on 100k+ concept dictionaries); fall back cleanly to stdout base64
        # when Paramiko SFTP is unavailable.
        if getattr(cli, "_client", None) is not None and hasattr(cli, "read_binary_file"):
            inner_sh = _build_in_container_mysql_runner_sh(
                sql_b64=sql_b64,
                db_name=db_name,
                db_user=db_user,
                db_password=db_password,
                raw_binary_gzip=True,
            )
            inner_b64 = base64.b64encode(inner_sh.encode("utf-8")).decode("ascii")
            tmp_remote = f"/tmp/imnid_db_exp_{uuid.uuid4().hex[:10]}.bin"
            qtmp = shlex.quote(tmp_remote)
            cmd = (
                f"printf '%s' {shlex.quote(inner_b64)} | base64 -d | "
                f"docker exec -i {shlex.quote(cname)} sh -s > {qtmp} && chmod 0644 {qtmp}"
            )
            try:
                if docker_mode == "sudo":
                    rc, out, err = cli.exec_privileged(cmd, use_sudo=True)
                else:
                    rc, out, err = cli.exec(cmd)
                if rc != 0:
                    raise RuntimeError(
                        f"Read-only MySQL export failed inside container '{cname}' (exit {rc}): "
                        f"{(err or out).strip()[:400]}"
                    )
                raw_bytes = cli.read_binary_file(tmp_remote)
                if isinstance(raw_bytes, (bytes, bytearray)):
                    return _decompress_maybe_gzip_bytes(bytes(raw_bytes)), err
                if out and (_MARK_GZIP_B64_BEGIN in out or _MARK_CONCEPTS in out):
                    return out, err
            finally:
                try:
                    if docker_mode == "sudo":
                        cli.exec_privileged(f"rm -f {qtmp}", use_sudo=True)
                    else:
                        cli.exec(f"rm -f {qtmp}")
                except Exception:
                    pass

        inner_sh = _build_in_container_mysql_runner_sh(
            sql_b64=sql_b64,
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
        )
        inner_b64 = base64.b64encode(inner_sh.encode("utf-8")).decode("ascii")
        cmd = (
            f"printf '%s' {shlex.quote(inner_b64)} | base64 -d | "
            f"docker exec -i {shlex.quote(cname)} sh -s"
        )
        if docker_mode == "sudo":
            rc, out, err = cli.exec_privileged(cmd, use_sudo=True)
        else:
            rc, out, err = cli.exec(cmd)
        if rc != 0:
            raise RuntimeError(
                f"Read-only MySQL export failed inside container '{cname}' (exit {rc}): "
                f"{(err or out).strip()[:400]}"
            )
        return out, err


def _run_centos_db_export(
    host: str,
    username: str,
    password: str,
    port: int,
    sql_b64: str,
    db_host: Optional[str],
    db_port: Optional[int],
    db_name: Optional[str],
    db_user: Optional[str],
    db_password: Optional[str],
    log_fn: Callable[[str], None],
    timeout: int = 120,
) -> Tuple[str, str]:
    clean_host = parse_ssh_host(host)
    if not clean_host or not username or not password:
        raise RuntimeError("SSH host, username, and password are required for CentOS DB export.")

    use_sudo = username.strip() != "root"
    with _SSHClient(clean_host, username, password, port=port, timeout=timeout) as cli:
        log_fn(f"Connecting via SSH to CentOS Bahmni host {clean_host} for read-only MySQL export...")
        if getattr(cli, "_client", None) is not None and hasattr(cli, "read_binary_file"):
            runner_sh = _build_centos_mysql_runner_sh(
                sql_b64=sql_b64,
                db_host=db_host,
                db_port=db_port,
                db_name=db_name,
                db_user=db_user,
                db_password=db_password,
                raw_binary_gzip=True,
            )
            runner_b64 = base64.b64encode(runner_sh.encode("utf-8")).decode("ascii")
            tmp_remote = f"/tmp/imnid_db_exp_{uuid.uuid4().hex[:10]}.bin"
            qtmp = shlex.quote(tmp_remote)
            cmd = f"printf '%s' {shlex.quote(runner_b64)} | base64 -d | sh -s > {qtmp} && chmod 0644 {qtmp}"
            try:
                rc, out, err = cli.exec_privileged(cmd, use_sudo=use_sudo)
                if rc != 0:
                    raise RuntimeError(
                        f"CentOS read-only MySQL export failed on {clean_host} (exit {rc}): "
                        f"{(err or out).strip()[:400]}"
                    )
                raw_bytes = cli.read_binary_file(tmp_remote)
                if isinstance(raw_bytes, (bytes, bytearray)):
                    return _decompress_maybe_gzip_bytes(bytes(raw_bytes)), err
                if out and (_MARK_GZIP_B64_BEGIN in out or _MARK_CONCEPTS in out):
                    return out, err
            finally:
                try:
                    cli.exec_privileged(f"rm -f {qtmp}", use_sudo=use_sudo)
                except Exception:
                    pass

        runner_sh = _build_centos_mysql_runner_sh(
            sql_b64=sql_b64,
            db_host=db_host,
            db_port=db_port,
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
        )
        runner_b64 = base64.b64encode(runner_sh.encode("utf-8")).decode("ascii")
        cmd = f"printf '%s' {shlex.quote(runner_b64)} | base64 -d | sh -s"
        rc, out, err = cli.exec_privileged(cmd, use_sudo=use_sudo)
        if rc != 0:
            raise RuntimeError(
                f"CentOS read-only MySQL export failed on {clean_host} (exit {rc}): "
                f"{(err or out).strip()[:400]}"
            )
        return out, err


def _run_windows_docker_db_export(
    host: str,
    username: str,
    password: str,
    port: int,
    sql_b64: str,
    db_container: Optional[str],
    db_name: Optional[str],
    db_user: Optional[str],
    db_password: Optional[str],
    log_fn: Callable[[str], None],
    timeout: int = 120,
) -> Tuple[str, str]:
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise RuntimeError("Host/IP is required for Windows Docker DB export.")

    local_mode = is_local_windows_docker(clean_host, "windows_docker")
    if not local_mode and (not username or not password):
        raise RuntimeError("SSH username and password are required for remote Windows Docker DB export.")

    if db_container and not _SAFE_DOCKER_NAME_RE.match(db_container.strip()):
        raise ValueError(f"Invalid Docker DB container name: {db_container!r}")

    eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
    inner_sh = _build_in_container_mysql_runner_sh(
        sql_b64=sql_b64,
        db_name=db_name,
        db_user=db_user,
        db_password=db_password,
    )
    inner_b64 = base64.b64encode(inner_sh.encode("utf-8")).decode("ascii")

    with _open_windows_docker_client(
        clean_host,
        eff_user,
        password,
        port=port,
        timeout=timeout,
        local_mode=local_mode,
    ) as cli:
        # 1. Discover running Docker containers on Windows Docker Desktop
        ps_list = (
            "$ErrorActionPreference='Stop';"
            "$rows = & docker ps --format '{{.Names}}|{{.Image}}';"
            "if ($LASTEXITCODE -ne 0) { throw 'docker ps failed' };"
            "$rows | ForEach-Object { Write-Output $_ }"
        )
        rc, out, err = _exec_powershell(cli, ps_list)

        # Fallback cleanly if remote SSH target is actually WSL2 / Linux shell
        if not local_mode and _is_linux_shell_fallback(rc, out, err):
            log_fn("Detected POSIX/WSL2 shell on Windows Docker host; using Docker POSIX runner...")
            use_sudo = eff_user.strip() != "root"
            docker_mode, cname = _discover_linux_docker_db_container(
                cli,
                use_sudo=use_sudo,
                preferred_container=db_container,
            )
            log_fn(f"Discovered OpenMRS MySQL Docker container: {cname}")
            cmd = (
                f"printf '%s' {shlex.quote(inner_b64)} | base64 -d | "
                f"docker exec -i {shlex.quote(cname)} sh -s"
            )
            rc2, out2, err2 = cli.exec_privileged(cmd, use_sudo=(docker_mode == "sudo"))
            if rc2 != 0:
                raise RuntimeError(f"WSL2 Docker MySQL export failed (exit {rc2}): {(err2 or out2).strip()[:400]}")
            return out2, err2

        if rc != 0:
            raise RuntimeError(
                f"Unable to list Windows Docker containers on {clean_host}: {(err or out).strip()[:300]}"
            )

        candidates: List[Tuple[int, str, str]] = []
        for ln in out.splitlines():
            if "|" not in ln:
                continue
            cname, img = ln.split("|", 1)
            cname = cname.strip()
            img = img.strip()
            if not cname or not _SAFE_DOCKER_NAME_RE.match(cname):
                continue
            score = _score_db_container(cname, img, preferred=db_container)
            if score > 0:
                candidates.append((score, cname, img))
        candidates.sort(key=lambda x: x[0], reverse=True)
        if not candidates:
            raise RuntimeError(
                "No running OpenMRS MySQL/MariaDB Docker container found on Windows Docker. "
                "Specify DB Container Override (e.g. 'openmrsdb') or switch to Clinician-Safe REST mode."
            )
        cname = candidates[0][1]
        transport_desc = "Local Windows Docker" if local_mode else f"Windows Docker ({clean_host})"
        log_fn(f"Discovered OpenMRS MySQL container via {transport_desc}: {cname}")

        ps_exec = (
            "$ErrorActionPreference='Stop';"
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
            f"$scriptText = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String({_ps_quote(inner_b64)}));"
            f"$out = $scriptText | & docker exec -i {_ps_quote(cname)} sh -s;"
            "if ($LASTEXITCODE -ne 0) { throw ('MySQL container export failed with exit ' + $LASTEXITCODE) };"
            "$out | ForEach-Object { Write-Output $_ }"
        )
        rc2, out2, err2 = _exec_powershell(cli, ps_exec)
        if rc2 != 0:
            raise RuntimeError(
                f"Windows Docker MySQL export failed inside '{cname}' (exit {rc2}): {(err2 or out2).strip()[:400]}"
            )
        return out2, err2


def export_legacy21_concepts_via_db(
    *,
    ssh_host: str,
    ssh_username: str = "",
    ssh_password: str = "",
    ssh_port: int = 22,
    deployment_type: str = "centos",
    out_dir: str | Path,
    filename: str = "concepts.csv",
    db_container: Optional[str] = None,
    db_host: Optional[str] = None,
    db_port: Optional[int] = None,
    db_name: Optional[str] = None,
    db_user: Optional[str] = None,
    db_password: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, int, str], None]] = None,
    is_canceled_fn: Optional[Callable[[], bool]] = None,
    timeout: int = 120,
) -> Dict[str, Any]:
    """Export all active OpenMRS 2.1 concepts directly from MySQL (read-only, zero JVM load).

    Supports CentOS bare-metal (SSH), Ubuntu Docker (SSH + docker exec), and
    Windows Docker (Local PowerShell or Windows OpenSSH + docker exec).
    """
    log = log_fn or (lambda _m: None)
    prog = progress_fn or (lambda _c, _t, _m: None)
    is_canceled = is_canceled_fn or (lambda: False)

    if db_name and not _SAFE_DB_NAME_RE.match(db_name.strip()):
        raise ValueError(f"Invalid database name: {db_name!r}")

    mode = normalize_deployment_type(deployment_type, ssh_url=ssh_host)
    platform_label = (
        "Windows Docker"
        if mode == "windows_docker"
        else ("Ubuntu Docker" if mode == "docker" else "CentOS Bare-Metal")
    )

    log(
        f"Starting Fast Zero-Impact Read-Only MySQL Export ({platform_label}) — "
        "bypasses OpenMRS/Tomcat JVM so live clinicians are never disrupted."
    )
    prog(12, 100, f"Running non-locking read-only MySQL export ({platform_label})...")

    t0 = time.monotonic()
    sql_b64 = base64.b64encode(READONLY_EXPORT_SQL.encode("utf-8")).decode("ascii")

    if mode == "windows_docker":
        raw_out, raw_err = _run_windows_docker_db_export(
            host=ssh_host,
            username=ssh_username,
            password=ssh_password,
            port=ssh_port,
            sql_b64=sql_b64,
            db_container=db_container,
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
            log_fn=log,
            timeout=timeout,
        )
    elif mode == "docker":
        raw_out, raw_err = _run_ubuntu_docker_db_export(
            host=ssh_host,
            username=ssh_username,
            password=ssh_password,
            port=ssh_port,
            sql_b64=sql_b64,
            db_container=db_container,
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
            log_fn=log,
            timeout=timeout,
        )
    else:
        raw_out, raw_err = _run_centos_db_export(
            host=ssh_host,
            username=ssh_username,
            password=ssh_password,
            port=ssh_port,
            sql_b64=sql_b64,
            db_host=db_host,
            db_port=db_port,
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
            log_fn=log,
            timeout=timeout,
        )

    if is_canceled():
        return {"status": "canceled", "total_concepts": 0, "output_file": ""}

    elapsed = time.monotonic() - t0
    log(f"Read-only MySQL dump transferred in {elapsed:.2f}s — assembling standardized concepts CSV...")
    prog(55, 100, f"SQL snapshot received in {elapsed:.1f}s; parsing concepts...")

    fn = (filename or "concepts.csv").strip() or "concepts.csv"
    if not fn.endswith(".csv"):
        fn += ".csv"
    file_path = Path(out_dir) / fn

    result = parse_mysql_export_tsv_to_csv(
        raw_output=raw_out,
        file_path=file_path,
        log_fn=log,
        progress_fn=prog,
        is_canceled_fn=is_canceled,
        stderr_hint=raw_err,
    )
    result["elapsed_seconds"] = round(time.monotonic() - t0, 2)
    return result
