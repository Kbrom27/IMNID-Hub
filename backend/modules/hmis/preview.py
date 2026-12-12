"""Structured workbook and MoH report preview generator for HMIS reports and registers."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Dict, List, Optional

import openpyxl


def _json_cell(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, bool):
        return val
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return ""
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M") if (val.hour or val.minute) else val.strftime("%Y-%m-%d")
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, time):
        return val.strftime("%H:%M")
    return val


def _row_values(ws: Any, row_idx: int, max_col: int) -> List[Any]:
    return [_json_cell(ws.cell(row=row_idx, column=c).value) for c in range(1, max_col + 1)]


def _merged_header_lookup(ws: Any, max_row_check: int) -> Dict[tuple[int, int], str]:
    merged_vals: Dict[tuple[int, int], str] = {}
    for rng in ws.merged_cells.ranges:
        if rng.min_row > max_row_check:
            continue
        top_val = _json_cell(ws.cell(row=rng.min_row, column=rng.min_col).value)
        val_str = str(top_val).strip()
        if not val_str:
            continue
        for r in range(rng.min_row, min(rng.max_row, max_row_check) + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                merged_vals[(r, c)] = val_str
    return merged_vals


def build_hmis_preview_payload(
    file_path: Path,
    *,
    sheet: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    search: str = "",
) -> Dict[str, Any]:
    """Build a structured JSON preview for Delivery/NICU registers and RMH/NCH reports."""
    safe_page = max(1, int(page or 1))
    safe_page_size = max(10, min(int(page_size or 50), 250))
    search_q = str(search or "").strip().casefold()

    json_companion = file_path.with_suffix(".json")
    sheet_names: List[str] = []
    if file_path.suffix.lower() == ".xlsx" and file_path.is_file():
        wb = openpyxl.load_workbook(file_path, data_only=True, read_only=False)
        try:
            sheet_names = list(wb.sheetnames)
            # Use companion JSON for structured RMH 01.2 / NCH 04.2 reports unless a specific Excel sheet is requested
            if (
                json_companion.is_file()
                and (not sheet or sheet == "__report__")
            ):
                try:
                    data = json.loads(json_companion.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and isinstance(data.get("rows"), list):
                        all_rows = data["rows"]
                        if search_q:
                            filtered = [
                                r
                                for r in all_rows
                                if r.get("status") == "HEADER"
                                or search_q in str(r.get("sno") or "").casefold()
                                or search_q in str(r.get("activity") or "").casefold()
                                or search_q in str(r.get("value") or "").casefold()
                            ]
                        else:
                            filtered = all_rows
                        return {
                            "kind": "aggregate_report",
                            "filename": file_path.name,
                            "report": data.get("report") or file_path.stem,
                            "facility": data.get("facility") or "",
                            "period": data.get("period") or "",
                            "sheets": sheet_names,
                            "selected_sheet": "__report__",
                            "rows": filtered,
                            "total_rows": len(filtered),
                            "indicators": data.get("indicators") or {},
                        }
                except Exception:
                    pass

            if not sheet_names:
                return {
                    "kind": "register_sheet",
                    "filename": file_path.name,
                    "sheets": [],
                    "selected_sheet": "",
                    "columns": [],
                    "rows": [],
                    "total_rows": 0,
                    "page": 1,
                    "page_size": safe_page_size,
                    "total_pages": 1,
                }

            target_sheet = sheet if (sheet and sheet in sheet_names) else sheet_names[0]
            ws = wb[target_sheet]
            max_col = ws.max_column or 0
            max_row = ws.max_row or 0

            row1 = _row_values(ws, 1, max_col) if max_row >= 1 else []
            row2 = _row_values(ws, 2, max_col) if max_row >= 2 else []
            title = str(row1[0] or target_sheet).strip() if row1 else target_sheet
            subtitle = str(row2[0] or "").strip() if row2 else ""

            row4 = _row_values(ws, 4, max_col) if max_row >= 4 else []
            row6 = _row_values(ws, 6, max_col) if max_row >= 6 else []
            row7 = _row_values(ws, 7, max_col) if max_row >= 7 else []

            is_official_register = (
                max_row >= 7
                and max_col >= 10
                and any(str(v).strip() for v in row4)
                and any(str(v).strip() for v in row6)
                and (str(row7[0]).strip() in ("(1)", "1") or "s.no" in str(row6[0]).strip().casefold() or "s.n" in str(row6[0]).strip().casefold())
            )

            columns: List[Dict[str, Any]] = []
            tally_row: Optional[List[Any]] = None
            data_start_row = 2

            if is_official_register:
                merged = _merged_header_lookup(ws, 6)
                for col_idx in range(1, max_col + 1):
                    col_label = str(row6[col_idx - 1] or "").strip()
                    col_num = str(row7[col_idx - 1] or "").strip()
                    grp = merged.get((4, col_idx)) or str(row4[col_idx - 1] or "").strip()
                    sub_grp = merged.get((5, col_idx)) or str(_json_cell(ws.cell(row=5, column=col_idx).value) or "").strip()
                    columns.append({
                        "index": col_idx - 1,
                        "label": col_label or f"Col {col_idx}",
                        "number": col_num,
                        "group": grp,
                        "sub_group": sub_grp,
                    })
                data_start_row = 8
            else:
                hdr_row = _row_values(ws, 1, max_col) if max_row >= 1 else []
                for col_idx in range(1, max_col + 1):
                    columns.append({
                        "index": col_idx - 1,
                        "label": str(hdr_row[col_idx - 1] or f"Col {col_idx}").strip(),
                        "number": "",
                        "group": "",
                        "sub_group": "",
                    })
                title = target_sheet
                subtitle = ""
                data_start_row = 2

            all_data_rows: List[List[Any]] = []
            for r_idx in range(data_start_row, max_row + 1):
                vals = _row_values(ws, r_idx, max_col)
                if not any(str(v).strip() for v in vals if v != 0):
                    # Keep rows that only contain integer 0 if it's a tally row
                    if not any(isinstance(v, (int, float)) for v in vals):
                        continue
                first_txt = str(vals[0] if vals else "").strip().upper()
                if is_official_register and r_idx == max_row and first_txt.startswith("TALLY"):
                    tally_row = vals
                    continue
                if search_q:
                    if not any(search_q in str(v).casefold() for v in vals):
                        continue
                all_data_rows.append(vals)

            total_rows = len(all_data_rows)
            total_pages = max(1, (total_rows + safe_page_size - 1) // safe_page_size)
            clamped_page = min(safe_page, total_pages)
            start_i = (clamped_page - 1) * safe_page_size
            page_rows = all_data_rows[start_i : start_i + safe_page_size]

            return {
                "kind": "register_sheet",
                "filename": file_path.name,
                "title": title,
                "subtitle": subtitle,
                "sheets": sheet_names,
                "selected_sheet": target_sheet,
                "columns": columns,
                "rows": page_rows,
                "tally_row": tally_row,
                "total_rows": total_rows,
                "page": clamped_page,
                "page_size": safe_page_size,
                "total_pages": total_pages,
            }
        finally:
            wb.close()

    if json_companion.is_file():
        data = json.loads(json_companion.read_text(encoding="utf-8"))
        return {
            "kind": "aggregate_report",
            "filename": file_path.name,
            "report": data.get("report") or file_path.stem,
            "facility": data.get("facility") or "",
            "period": data.get("period") or "",
            "sheets": [],
            "selected_sheet": "__report__",
            "rows": data.get("rows") or [],
            "total_rows": len(data.get("rows") or []),
            "indicators": data.get("indicators") or {},
        }

    raise ValueError(f"Unsupported preview file format: {file_path.name}")


def extract_tallies_from_workbook(file_path: Path) -> Dict[str, Any]:
    """Read aggregated indicator counts from the 'Tally Summary' worksheet of a register workbook."""
    if not file_path.is_file() or file_path.suffix.lower() != ".xlsx":
        return {}
    wb = openpyxl.load_workbook(file_path, data_only=True, read_only=True)
    try:
        if "Tally Summary" not in wb.sheetnames:
            return {}
        ws = wb["Tally Summary"]
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 2:
            return {}
        tallies: Dict[str, Any] = {}
        for row in rows[1:]:
            if not row or not row[0]:
                continue
            label = str(row[0]).strip()
            total_val = row[-1] if len(row) > 1 else 0
            tallies[label] = total_val if total_val is not None else 0
        return tallies
    except Exception:
        return {}
    finally:
        wb.close()
