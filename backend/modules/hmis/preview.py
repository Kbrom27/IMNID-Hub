"""Structured workbook, styled Excel preview, and standalone HTML view generator for HMIS reports and registers."""

from __future__ import annotations

from html import escape as html_escape
import json
import math
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles.colors import COLOR_INDEX
from openpyxl.utils import get_column_letter

_OFFICE_THEME_PALETTE: Tuple[str, ...] = (
    "FFFFFF",  # 0: lt1 / background1
    "000000",  # 1: dk1 / text1
    "E7E6E6",  # 2: lt2 / background2
    "44546A",  # 3: dk2 / text2
    "4472C4",  # 4: accent1
    "ED7D31",  # 5: accent2
    "A5A5A5",  # 6: accent3
    "FFC000",  # 7: accent4
    "5B9BD5",  # 8: accent5
    "70AD47",  # 9: accent6
)

_BORDER_WIDTH_MAP: Dict[str, str] = {
    "hair": "1px solid",
    "thin": "1px solid",
    "dotted": "1px dotted",
    "dashed": "1px dashed",
    "dashDot": "1px dashed",
    "dashDotDot": "1px dashed",
    "medium": "2px solid",
    "mediumDashed": "2px dashed",
    "mediumDashDot": "2px dashed",
    "mediumDashDotDot": "2px dashed",
    "thick": "3px solid",
    "double": "3px double",
}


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


def _apply_tint(hex6: str, tint: Optional[float]) -> str:
    if not tint or len(hex6) != 6:
        return f"#{hex6}"
    try:
        t = float(tint)
    except (TypeError, ValueError):
        return f"#{hex6}"
    if abs(t) < 1e-6:
        return f"#{hex6}"
    channels = []
    for i in (0, 2, 4):
        c = int(hex6[i : i + 2], 16)
        if t > 0:
            c = int(round(c + (255 - c) * min(1.0, t)))
        else:
            c = int(round(c * max(0.0, 1.0 + t)))
        channels.append(f"{max(0, min(255, c)):02X}")
    return f"#{''.join(channels)}"


def _normalize_argb_hex(
    raw: Any,
    tint: Optional[float] = None,
    *,
    allow_zero_black: bool = False,
) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip().upper().lstrip("#")
    if not s:
        return None
    if s == "00000000":
        return _apply_tint("000000", tint) if allow_zero_black else None
    if len(s) == 8:
        # openpyxl zero-pads 6-char RGB strings as "00RRGGBB" when saving/reloading styles
        s = s[2:]
    if len(s) != 6:
        return None
    try:
        int(s, 16)
    except ValueError:
        return None
    return _apply_tint(s, tint)


def _extract_openpyxl_color(color_obj: Any, *, allow_zero_black: bool = False) -> Optional[str]:
    if color_obj is None:
        return None
    ctype = getattr(color_obj, "type", None)
    tint = getattr(color_obj, "tint", None)

    if ctype == "rgb":
        return _normalize_argb_hex(
            getattr(color_obj, "rgb", None),
            tint,
            allow_zero_black=allow_zero_black,
        )
    if ctype == "indexed":
        idx = getattr(color_obj, "indexed", None)
        if idx is not None:
            try:
                i = int(idx)
                # 64/65 in OOXML mean system foreground/background auto
                if i in (64, 65):
                    return None
                if 0 <= i < len(COLOR_INDEX):
                    return _normalize_argb_hex(
                        COLOR_INDEX[i],
                        tint,
                        allow_zero_black=allow_zero_black,
                    )
            except (TypeError, ValueError):
                return None
    if ctype == "theme":
        theme_idx = getattr(color_obj, "theme", None)
        if theme_idx is not None:
            try:
                ti = int(theme_idx)
                if 0 <= ti < len(_OFFICE_THEME_PALETTE):
                    return _apply_tint(_OFFICE_THEME_PALETTE[ti], tint)
            except (TypeError, ValueError):
                return None
    # Fallback when type isn't populated reliably
    return _normalize_argb_hex(
        getattr(color_obj, "rgb", None),
        tint,
        allow_zero_black=allow_zero_black,
    )


def _border_css(side: Any) -> Optional[str]:
    if not side or not getattr(side, "style", None):
        return None
    prefix = _BORDER_WIDTH_MAP.get(str(side.style), "1px solid")
    color = _extract_openpyxl_color(getattr(side, "color", None), allow_zero_black=True) or "#CBD5E1"
    return f"{prefix} {color}"


def _extract_cell_style(cell: Any) -> Dict[str, Any]:
    style: Dict[str, Any] = {}

    fill = getattr(cell, "fill", None)
    if fill and getattr(fill, "fill_type", None) not in (None, "none"):
        bg = _extract_openpyxl_color(getattr(fill, "fgColor", None)) or _extract_openpyxl_color(
            getattr(fill, "start_color", None)
        )
        if bg:
            style["bg"] = bg

    font = getattr(cell, "font", None)
    if font:
        fg = _extract_openpyxl_color(getattr(font, "color", None), allow_zero_black=True)
        if fg:
            style["fg"] = fg
        if getattr(font, "bold", False):
            style["bold"] = True
        if getattr(font, "italic", False):
            style["italic"] = True
        sz = getattr(font, "size", None)
        if sz:
            try:
                style["size"] = round(float(sz), 1)
            except (TypeError, ValueError):
                pass

    align = getattr(cell, "alignment", None)
    if align:
        ha = getattr(align, "horizontal", None)
        if ha and ha != "general":
            style["align"] = str(ha)
        va = getattr(align, "vertical", None)
        if va:
            style["valign"] = str(va)
        if getattr(align, "wrap_text", False):
            style["wrap"] = True

    border = getattr(cell, "border", None)
    if border:
        for side_name, key in (("top", "bt"), ("bottom", "bb"), ("left", "bl"), ("right", "br")):
            css = _border_css(getattr(border, side_name, None))
            if css:
                style[key] = css

    return style


def _effective_sheet_bounds(ws: Any, max_row: int, max_col: int) -> Tuple[int, int]:
    """Trim blank unstyled trailing template rows/columns while keeping populated cells & merges."""
    if max_row <= 0 or max_col <= 0:
        return (0, 0)

    last_row = 0
    last_col = 0
    scan_rows = min(max_row, 2500)
    scan_cols = min(max_col, 120)

    for r in range(1, scan_rows + 1):
        row_has_signal = False
        for c in range(1, scan_cols + 1):
            cell = ws.cell(row=r, column=c)
            val = _json_cell(cell.value)
            fill = getattr(cell, "fill", None)
            has_fill = bool(
                fill
                and getattr(fill, "fill_type", None) not in (None, "none")
                and (
                    _extract_openpyxl_color(getattr(fill, "fgColor", None))
                    or _extract_openpyxl_color(getattr(fill, "start_color", None))
                )
            )
            if (val != "" and val is not None) or has_fill:
                row_has_signal = True
                if c > last_col:
                    last_col = c
        if row_has_signal:
            last_row = r

    for rng in ws.merged_cells.ranges:
        if rng.min_row <= max(last_row, 10) and rng.max_col <= scan_cols:
            # Keep title/header horizontal merges in width calculation
            if rng.min_row <= 8 or rng.max_row <= last_row:
                last_col = max(last_col, rng.max_col)
                last_row = max(last_row, min(rng.max_row, scan_rows))

    return (max(last_row, 1), max(last_col, 1))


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


def _detect_report_header_end_row(ws: Any, max_row: int, max_col: int) -> int:
    """Detect frozen banner + column-header rows on MoH report and summary sheets."""
    if max_row <= 1:
        return max_row
    # Check if top row is merged across multiple columns (typical title banner)
    has_top_merge = any(rng.min_row == 1 and rng.max_col >= 2 for rng in ws.merged_cells.ranges)
    if not has_top_merge:
        return 1
    limit = min(max_row, 8)
    for r in range(2, limit + 1):
        vals = [str(_json_cell(ws.cell(row=r, column=c).value) or "").strip().casefold() for c in range(1, min(max_col, 12) + 1)]
        joined = " ".join(v for v in vals if v)
        if any(tok in joined for tok in ("s/no", "s.no", "indicator", "activity", "section", "facility")):
            if not any(rng.min_row == r and rng.max_row == r and rng.max_col - rng.min_col >= 2 for rng in ws.merged_cells.ranges):
                return r
    return 1


def _extract_styled_sheet(
    ws: Any,
    sheet_name: str,
    max_col: int,
    header_end_row: int,
    row_indices: List[int],
    tally_row_idx: Optional[int] = None,
) -> Dict[str, Any]:
    """Extract deduplicated openpyxl fills, fonts, borders, widths, and cell merges for browser rendering."""
    styles: List[Dict[str, Any]] = []
    style_lookup: Dict[str, int] = {}

    def _intern_style(style_dict: Dict[str, Any]) -> int:
        key = json.dumps(style_dict, sort_keys=True, separators=(",", ":"))
        idx = style_lookup.get(key)
        if idx is None:
            idx = len(styles)
            styles.append(style_dict)
            style_lookup[key] = idx
        return idx

    col_widths: List[int] = []
    for c in range(1, max_col + 1):
        letter = get_column_letter(c)
        dim = ws.column_dimensions.get(letter)
        w = getattr(dim, "width", None) if dim else None
        if w is None or float(w) <= 0:
            px = 104
        else:
            px = max(46, min(380, int(round(float(w) * 7.8 + 12))))
        col_widths.append(px)

    merge_anchors: Dict[Tuple[int, int], Tuple[int, int]] = {}
    merge_covered: set[Tuple[int, int]] = set()
    for rng in ws.merged_cells.ranges:
        if rng.min_col > max_col:
            continue
        clamped_max_col = min(rng.max_col, max_col)
        col_span = clamped_max_col - rng.min_col + 1
        row_span = rng.max_row - rng.min_row + 1
        merge_anchors[(rng.min_row, rng.min_col)] = (row_span, col_span)
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, clamped_max_col + 1):
                if (r, c) != (rng.min_row, rng.min_col):
                    merge_covered.add((r, c))

    def _build_row(r_idx: int, *, clamp_max_row: Optional[int] = None) -> Dict[str, Any]:
        r_dim = ws.row_dimensions.get(r_idx)
        pt_h = getattr(r_dim, "height", None) if r_dim else None
        px_h = round(float(pt_h) * 1.33, 1) if pt_h else None

        cells: List[Dict[str, Any]] = []
        for c_idx in range(1, max_col + 1):
            if (r_idx, c_idx) in merge_covered:
                continue
            cell = ws.cell(row=r_idx, column=c_idx)
            row_span, col_span = merge_anchors.get((r_idx, c_idx), (1, 1))
            if clamp_max_row is not None and row_span > 1:
                row_span = max(1, min(row_span, clamp_max_row - r_idx + 1))

            # Format percentage / numeric float cleanly when openpyxl number_format specifies %
            raw_val = cell.value
            val = _json_cell(raw_val)
            num_fmt = str(getattr(cell, "number_format", "") or "")
            if isinstance(raw_val, (int, float)) and "%" in num_fmt:
                val = f"{raw_val * 100:.1f}%"

            s_dict = _extract_cell_style(cell)
            s_idx = _intern_style(s_dict)

            c_entry: Dict[str, Any] = {
                "col": c_idx,
                "value": val,
                "styleIndex": s_idx,
            }
            if col_span > 1:
                c_entry["colSpan"] = col_span
            if row_span > 1:
                c_entry["rowSpan"] = row_span
            cells.append(c_entry)

        row_obj: Dict[str, Any] = {"row": r_idx, "cells": cells}
        if px_h is not None:
            row_obj["height"] = px_h
        return row_obj

    header_rows = [
        _build_row(r_idx, clamp_max_row=header_end_row)
        for r_idx in range(1, header_end_row + 1)
    ]

    allowed_row_set = set(row_indices)
    body_rows = [
        _build_row(r_idx, clamp_max_row=r_idx if r_idx not in allowed_row_set else None)
        for r_idx in row_indices
    ]

    tally_styled = _build_row(tally_row_idx) if tally_row_idx is not None else None

    return {
        "sheet_name": sheet_name,
        "max_col": max_col,
        "freeze_rows": header_end_row,
        "col_widths": col_widths,
        "styles": styles,
        "header_rows": header_rows,
        "rows": body_rows,
        "tally_row": tally_styled,
    }


def _extract_report_workbook_styled_sheet(
    wb: Any,
    sheet_names: List[str],
    search_q: str = "",
) -> Optional[Dict[str, Any]]:
    if not sheet_names:
        return None
    target = sheet_names[0]
    ws = wb[target]
    raw_max_row = ws.max_row or 0
    raw_max_col = ws.max_column or 0
    if raw_max_row <= 0 or raw_max_col <= 0:
        return None
    eff_row, eff_col = _effective_sheet_bounds(ws, raw_max_row, raw_max_col)
    hdr_end = _detect_report_header_end_row(ws, eff_row, eff_col)

    data_indices: List[int] = []
    for r_idx in range(hdr_end + 1, eff_row + 1):
        vals = _row_values(ws, r_idx, eff_col)
        has_content = any(str(v).strip() for v in vals if v != 0) or any(
            isinstance(v, (int, float)) for v in vals
        )
        if not has_content:
            continue
        is_section_banner = any(
            rng.min_row == r_idx and rng.max_col - rng.min_col >= 1
            for rng in ws.merged_cells.ranges
        )
        if search_q and not is_section_banner:
            if not any(search_q in str(v).casefold() for v in vals):
                continue
        data_indices.append(r_idx)

    return _extract_styled_sheet(ws, target, eff_col, hdr_end, data_indices)


def build_hmis_preview_payload(
    file_path: Path,
    *,
    sheet: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    search: str = "",
) -> Dict[str, Any]:
    """Build a structured JSON preview with exact Excel styling for Delivery/NICU registers and RMH/NCH reports."""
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
                        report_styled = _extract_report_workbook_styled_sheet(
                            wb, sheet_names, search_q=search_q
                        )
                        payload: Dict[str, Any] = {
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
                        if report_styled is not None:
                            payload["styled_sheet"] = report_styled
                        return payload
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
            raw_max_col = ws.max_column or 0
            raw_max_row = ws.max_row or 0

            row1 = _row_values(ws, 1, raw_max_col) if raw_max_row >= 1 else []
            row2 = _row_values(ws, 2, raw_max_col) if raw_max_row >= 2 else []
            title = str(row1[0] or target_sheet).strip() if row1 else target_sheet
            subtitle = str(row2[0] or "").strip() if row2 else ""

            row4 = _row_values(ws, 4, raw_max_col) if raw_max_row >= 4 else []
            row6 = _row_values(ws, 6, raw_max_col) if raw_max_row >= 6 else []
            row7 = _row_values(ws, 7, raw_max_col) if raw_max_row >= 7 else []

            is_official_register = (
                raw_max_row >= 7
                and raw_max_col >= 10
                and any(str(v).strip() for v in row4)
                and any(str(v).strip() for v in row6)
                and (str(row7[0]).strip() in ("(1)", "1") or "s.no" in str(row6[0]).strip().casefold() or "s.n" in str(row6[0]).strip().casefold())
            )

            columns: List[Dict[str, Any]] = []
            tally_row: Optional[List[Any]] = None
            tally_row_idx: Optional[int] = None

            if is_official_register:
                max_row = raw_max_row
                max_col = raw_max_col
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
                header_end_row = 7
                data_start_row = 8
            else:
                max_row, max_col = _effective_sheet_bounds(ws, raw_max_row, raw_max_col)
                header_end_row = _detect_report_header_end_row(ws, max_row, max_col)
                hdr_row = _row_values(ws, header_end_row, max_col) if max_row >= header_end_row else []
                for col_idx in range(1, max_col + 1):
                    columns.append({
                        "index": col_idx - 1,
                        "label": str(hdr_row[col_idx - 1] or f"Col {col_idx}").strip(),
                        "number": "",
                        "group": "",
                        "sub_group": "",
                    })
                if header_end_row == 1:
                    title = target_sheet
                    subtitle = ""
                data_start_row = header_end_row + 1

            all_data_rows: List[Tuple[int, List[Any]]] = []
            for r_idx in range(data_start_row, max_row + 1):
                vals = _row_values(ws, r_idx, max_col)
                if not any(str(v).strip() for v in vals if v != 0):
                    # Keep rows that only contain integer 0 if it's a tally row
                    if not any(isinstance(v, (int, float)) for v in vals):
                        continue
                first_txt = str(vals[0] if vals else "").strip().upper()
                if is_official_register and r_idx == max_row and first_txt.startswith("TALLY"):
                    tally_row = vals
                    tally_row_idx = r_idx
                    continue
                if search_q:
                    if not any(search_q in str(v).casefold() for v in vals):
                        continue
                all_data_rows.append((r_idx, vals))

            total_rows = len(all_data_rows)
            total_pages = max(1, (total_rows + safe_page_size - 1) // safe_page_size)
            clamped_page = min(safe_page, total_pages)
            start_i = (clamped_page - 1) * safe_page_size
            page_pairs = all_data_rows[start_i : start_i + safe_page_size]
            page_rows = [vals for _, vals in page_pairs]
            page_row_indices = [r_idx for r_idx, _ in page_pairs]

            styled_sheet = _extract_styled_sheet(
                ws,
                target_sheet,
                max_col,
                header_end_row,
                page_row_indices,
                tally_row_idx=tally_row_idx,
            )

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
                "styled_sheet": styled_sheet,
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


def _style_dict_to_css(s: Dict[str, Any]) -> str:
    parts: List[str] = []
    if s.get("bg"):
        parts.append(f"background-color:{s['bg']}")
    if s.get("fg"):
        parts.append(f"color:{s['fg']}")
    if s.get("bold"):
        parts.append("font-weight:700")
    if s.get("italic"):
        parts.append("font-style:italic")
    if s.get("size"):
        parts.append(f"font-size:{s['size']}pt")
    if s.get("align"):
        parts.append(f"text-align:{s['align']}")
    if s.get("valign"):
        va = "middle" if s["valign"] == "center" else s["valign"]
        parts.append(f"vertical-align:{va}")
    if s.get("wrap"):
        parts.append("white-space:pre-wrap;word-break:break-word")
    else:
        parts.append("white-space:nowrap")
    if s.get("bt"):
        parts.append(f"border-top:{s['bt']}")
    if s.get("bb"):
        parts.append(f"border-bottom:{s['bb']}")
    if s.get("bl"):
        parts.append(f"border-left:{s['bl']}")
    if s.get("br"):
        parts.append(f"border-right:{s['br']}")
    return ";".join(parts)


def build_hmis_workbook_html(
    file_path: Path,
    *,
    sheet: Optional[str] = None,
    max_rows_per_sheet: int = 2000,
) -> str:
    """Render all sheets of an HMIS Excel workbook into a standalone self-contained HTML viewer."""
    rendered_sheets: List[Dict[str, Any]] = []
    safe_cap = max(100, min(int(max_rows_per_sheet or 2000), 5000))

    if file_path.suffix.lower() == ".xlsx" and file_path.is_file():
        wb = openpyxl.load_workbook(file_path, data_only=True, read_only=False)
        try:
            for sname in wb.sheetnames:
                ws = wb[sname]
                raw_max_row = ws.max_row or 0
                raw_max_col = ws.max_column or 0
                if raw_max_row <= 0 or raw_max_col <= 0:
                    continue
                row4 = _row_values(ws, 4, raw_max_col) if raw_max_row >= 4 else []
                row6 = _row_values(ws, 6, raw_max_col) if raw_max_row >= 6 else []
                row7 = _row_values(ws, 7, raw_max_col) if raw_max_row >= 7 else []
                is_official_register = (
                    raw_max_row >= 7
                    and raw_max_col >= 10
                    and any(str(v).strip() for v in row4)
                    and any(str(v).strip() for v in row6)
                    and (str(row7[0]).strip() in ("(1)", "1") or "s.no" in str(row6[0]).strip().casefold() or "s.n" in str(row6[0]).strip().casefold())
                )
                if is_official_register:
                    max_row, max_col = raw_max_row, raw_max_col
                    hdr_end = 7
                else:
                    max_row, max_col = _effective_sheet_bounds(ws, raw_max_row, raw_max_col)
                    hdr_end = _detect_report_header_end_row(ws, max_row, max_col)

                tally_idx: Optional[int] = None
                row_indices: List[int] = []
                for r_idx in range(hdr_end + 1, max_row + 1):
                    vals = _row_values(ws, r_idx, max_col)
                    if not any(str(v).strip() for v in vals if v != 0) and not any(
                        isinstance(v, (int, float)) for v in vals
                    ):
                        continue
                    first_txt = str(vals[0] if vals else "").strip().upper()
                    if is_official_register and r_idx == max_row and first_txt.startswith("TALLY"):
                        tally_idx = r_idx
                        continue
                    if len(row_indices) < safe_cap:
                        row_indices.append(r_idx)

                rendered_sheets.append(
                    _extract_styled_sheet(ws, sname, max_col, hdr_end, row_indices, tally_row_idx=tally_idx)
                )
        finally:
            wb.close()

    if not rendered_sheets:
        # Fallback if only companion JSON exists
        payload = build_hmis_preview_payload(file_path, sheet=sheet, page=1, page_size=250)
        rows = payload.get("rows") or []
        styles = [
            {"bg": "#1E4D8C", "fg": "#FFFFFF", "bold": True, "size": 12, "align": "center"},
            {"bg": "#3A7EBF", "fg": "#FFFFFF", "bold": True, "size": 10},
            {"bg": "#D9E1F2", "fg": "#1F4E79", "bold": True, "size": 10},
            {"bg": "#C8F4C8", "fg": "#1B5E20", "bold": True, "align": "center"},
            {"bg": "#F4F4F4", "fg": "#7F8C8D", "italic": True, "align": "center"},
            {"bg": "#FFFFFF", "fg": "#111827"},
        ]
        body = []
        for idx, r in enumerate(rows, start=3):
            if r.get("status") == "HEADER":
                body.append({"row": idx, "cells": [{"col": 1, "colSpan": 4, "value": r.get("activity") or "", "styleIndex": 2}]})
            else:
                val_si = 3 if r.get("status") == "COMPUTED" else 4
                body.append({
                    "row": idx,
                    "cells": [
                        {"col": 1, "value": r.get("sno") or "", "styleIndex": 5},
                        {"col": 2, "value": r.get("activity") or "", "styleIndex": 5},
                        {"col": 3, "value": r.get("value") if r.get("value") is not None else "Not available", "styleIndex": val_si},
                        {"col": 4, "value": r.get("status") or "", "styleIndex": val_si},
                    ],
                })
        rendered_sheets.append({
            "sheet_name": payload.get("report") or file_path.stem,
            "max_col": 4,
            "freeze_rows": 2,
            "col_widths": [90, 480, 120, 140],
            "styles": styles,
            "header_rows": [
                {"row": 1, "cells": [{"col": 1, "colSpan": 4, "value": payload.get("report") or file_path.name, "styleIndex": 0}]},
                {"row": 2, "cells": [
                    {"col": 1, "value": "S/No", "styleIndex": 1},
                    {"col": 2, "value": "Indicator / Activity", "styleIndex": 1},
                    {"col": 3, "value": "Value", "styleIndex": 1},
                    {"col": 4, "value": "Status", "styleIndex": 1},
                ]},
            ],
            "rows": body,
            "tally_row": None,
        })

    active_idx = 0
    if sheet:
        for i, sh in enumerate(rendered_sheets):
            if sh["sheet_name"] == sheet:
                active_idx = i
                break

    css_rules: List[str] = []
    sheet_tabs_html: List[str] = []
    sheet_panels_html: List[str] = []

    def _render_rows_html(rows_list: List[Dict[str, Any]], cls_prefix: str, *, include_search_attr: bool = False) -> str:
        out: List[str] = []
        for r in rows_list:
            h = r.get("height")
            tr_style = f' style="height:{h}px"' if h else ""
            search_attr = ""
            if include_search_attr:
                txt = " ".join(str(c.get("value") or "") for c in r.get("cells", []))
                search_attr = f' data-search="{html_escape(txt.casefold())}"'
            tds: List[str] = []
            for c in r.get("cells", []):
                cs = f' colspan="{c["colSpan"]}"' if c.get("colSpan", 1) > 1 else ""
                rs = f' rowspan="{c["rowSpan"]}"' if c.get("rowSpan", 1) > 1 else ""
                sc = f'{cls_prefix}-s{c.get("styleIndex", 0)}'
                v = c.get("value")
                v_str = html_escape("" if v is None else str(v))
                tds.append(f'<td class="{sc}"{cs}{rs}>{v_str}</td>')
            out.append(f'<tr{tr_style}{search_attr}>{"".join(tds)}</tr>')
        return "".join(out)

    for idx, sh in enumerate(rendered_sheets):
        pfx = f"sh{idx}"
        for s_i, s_dict in enumerate(sh.get("styles", [])):
            rule_body = _style_dict_to_css(s_dict)
            if rule_body:
                css_rules.append(f"table.excel-table td.{pfx}-s{s_i}{{{rule_body}}}")
        is_active = idx == active_idx
        active_cls = " active" if is_active else ""
        sheet_tabs_html.append(
            f'<button type="button" class="sheet-tab{active_cls}" onclick="showSheet({idx})">'
            f'{html_escape(sh["sheet_name"])} <span class="tab-count">({len(sh.get("rows", []))})</span></button>'
        )
        cols_html = "".join(f'<col style="width:{w}px" />' for w in sh.get("col_widths", []))
        thead_html = _render_rows_html(sh.get("header_rows", []), pfx)
        tbody_html = _render_rows_html(sh.get("rows", []), pfx, include_search_attr=True)
        tfoot_html = _render_rows_html([sh["tally_row"]], pfx) if sh.get("tally_row") else ""
        panel_display = "" if is_active else ' style="display:none"'
        sheet_panels_html.append(
            f'<div id="panel-{idx}" class="sheet-panel"{panel_display}>'
            f'<table class="excel-table"><colgroup>{cols_html}</colgroup>'
            f'<thead>{thead_html}</thead>'
            f'<tbody>{tbody_html}</tbody>'
            f'{f"<tfoot>{tfoot_html}</tfoot>" if tfoot_html else ""}'
            f'</table></div>'
        )

    title_esc = html_escape(file_path.name)
    fname_js = json.dumps(file_path.name)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{title_esc} — IMNID Hub Browser Spreadsheet</title>
<style>
  :root {{ --bar-bg:#0f172a; --bar-fg:#f8fafc; --bar-border:#1e293b; --accent:#2563eb; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #eef2f6; color: #0f172a; font-family: "Calibri", "Segoe UI", Arial, sans-serif; }}
  .toolbar {{
    position: sticky; top: 0; z-index: 50; display: flex; flex-wrap: wrap; align-items: center;
    justify-content: space-between; gap: 10px; padding: 10px 16px;
    background: var(--bar-bg); color: var(--bar-fg); border-bottom: 1px solid var(--bar-border);
    box-shadow: 0 2px 10px rgba(15, 23, 42, 0.2);
  }}
  .toolbar-left, .toolbar-right {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }}
  .doc-title {{ font-weight: 700; font-size: 14px; letter-spacing: -0.01em; margin-right: 8px; }}
  .sheet-tabs {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .sheet-tab {{
    padding: 5px 11px; border-radius: 7px; border: 1px solid #334155; background: #1e293b;
    color: #cbd5e1; font-size: 12px; font-weight: 600; cursor: pointer;
  }}
  .sheet-tab.active {{ background: var(--accent); border-color: #3b82f6; color: #ffffff; }}
  .tab-count {{ opacity: 0.78; font-weight: 500; }}
  .search-box {{
    padding: 6px 10px; border-radius: 7px; border: 1px solid #334155; background: #1e293b;
    color: #f8fafc; font-size: 12px; min-width: 190px;
  }}
  .btn {{
    padding: 6px 12px; border-radius: 7px; border: 1px solid #334155; background: #1e293b;
    color: #f8fafc; font-size: 12px; font-weight: 600; cursor: pointer;
  }}
  .btn:hover {{ background: #334155; }}
  .btn-primary {{ background: #059669; border-color: #10b981; color: #ffffff; }}
  .btn-primary:hover {{ background: #047857; }}
  .save-backdrop {{
    position: fixed; inset: 0; z-index: 100; display: none; align-items: center; justify-content: center;
    background: rgba(15, 23, 42, 0.65); padding: 16px;
  }}
  .save-backdrop.open {{ display: flex; }}
  .save-card {{
    width: 100%; max-width: 420px; background: #ffffff; color: #0f172a; border-radius: 12px;
    border: 1px solid #cbd5e1; box-shadow: 0 20px 50px rgba(15, 23, 42, 0.35); overflow: hidden;
  }}
  .save-head {{
    display: flex; align-items: center; justify-content: space-between; padding: 14px 16px;
    border-bottom: 1px solid #e2e8f0; font-weight: 700; font-size: 14px;
  }}
  .save-body {{ padding: 16px; display: flex; flex-direction: column; gap: 10px; }}
  .save-label {{ font-size: 12px; font-weight: 600; color: #334155; }}
  .save-input {{
    width: 100%; padding: 8px 10px; border-radius: 7px; border: 1px solid #cbd5e1;
    font-size: 13px; color: #0f172a; background: #ffffff;
  }}
  .save-hint {{ font-size: 11px; color: #64748b; line-height: 1.4; }}
  .save-foot {{
    display: flex; justify-content: flex-end; gap: 8px; padding: 12px 16px;
    background: #f8fafc; border-top: 1px solid #e2e8f0;
  }}
  .save-btn-cancel {{
    padding: 7px 12px; border-radius: 7px; border: 1px solid #cbd5e1; background: #ffffff;
    color: #334155; font-size: 12px; font-weight: 600; cursor: pointer;
  }}
  .sheet-wrap {{ padding: 14px; overflow: auto; height: calc(100vh - 54px); }}
  .sheet-panel {{
    display: inline-block; min-width: 100%; background: #ffffff; border-radius: 8px;
    border: 1px solid #cbd5e1; box-shadow: 0 4px 18px rgba(15, 23, 42, 0.08);
    transform-origin: top left;
  }}
  table.excel-table {{ border-collapse: collapse; table-layout: fixed; font-size: 11px; width: max-content; min-width: 100%; }}
  :where(table.excel-table td) {{ padding: 4px 6px; border: 1px solid #d1d5db; color: #111827; background-color: #ffffff; line-height: 1.25; }}
  table.excel-table td {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  table.excel-table thead {{ position: sticky; top: 0; z-index: 10; }}
  table.excel-table tfoot {{ position: sticky; bottom: 0; z-index: 9; }}
  {"".join(css_rules)}
  @media print {{
    * {{ -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
    .toolbar {{ display: none !important; }}
    .sheet-wrap {{ padding: 0; overflow: visible; height: auto; }}
    .sheet-panel {{ border: none; box-shadow: none; zoom: 1 !important; }}
    table.excel-table thead, table.excel-table tfoot {{ position: static; }}
  }}
</style>
</head>
<body>
  <div class="toolbar">
    <div class="toolbar-left">
      <span class="doc-title">{title_esc}</span>
      <div class="sheet-tabs">{"".join(sheet_tabs_html)}</div>
    </div>
    <div class="toolbar-right">
      <input id="filterInput" class="search-box" type="search" placeholder="Filter visible sheet rows..." oninput="filterRows(this.value)" />
      <select class="btn" onchange="setZoom(this.value)" aria-label="Zoom">
        <option value="0.75">75%</option>
        <option value="0.9">90%</option>
        <option value="1" selected>100%</option>
        <option value="1.15">115%</option>
      </select>
      <button type="button" class="btn" onclick="window.print()">Print / Save PDF</button>
      <button type="button" id="downloadXlsxBtn" class="btn btn-primary" onclick="openSaveModal()">Download / Save Excel (.xlsx)</button>
      <span id="saveStatusBadge" style="display:none; font-size:12px; font-weight:600; color:#6ee7b7;"></span>
    </div>
  </div>
  <div class="sheet-wrap" id="sheetWrap">
    {"".join(sheet_panels_html)}
  </div>
  <div id="saveModal" class="save-backdrop" onclick="if(event.target===this) closeSaveModal()">
    <div class="save-card" role="dialog" aria-modal="true" aria-label="Save Workbook to Computer">
      <div class="save-head">
        <span>Save Workbook to Computer</span>
        <button type="button" class="save-btn-cancel" onclick="closeSaveModal()" aria-label="Close">&times;</button>
      </div>
      <div class="save-body">
        <label class="save-label" for="saveNameInput">File Name (.xlsx)</label>
        <input id="saveNameInput" class="save-input" type="text" value="{title_esc}" onkeydown="if(event.key==='Enter') confirmExcelSave()" />
        <div id="folderRow" style="display:none; align-items:center; justify-content:space-between; gap:8px; padding:8px 10px; border-radius:8px; background:#f8fafc; border:1px solid #cbd5e1;">
          <span id="folderLabel" style="font-size:12px; color:#334155; font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">Folder: Ask when saving</span>
          <div style="display:flex; gap:6px; flex-shrink:0;">
            <button type="button" id="browseFolderBtn" class="save-btn-cancel" onclick="chooseSaveFolder()">Browse Folder</button>
            <button type="button" id="clearFolderBtn" class="save-btn-cancel" style="display:none;" onclick="clearSaveFolder()">Clear</button>
          </div>
        </div>
        <div id="saveLocationHint" class="save-hint">
          Choose your file name above, then click Save to choose your destination folder on your computer.
        </div>
      </div>
      <div class="save-foot">
        <button type="button" class="save-btn-cancel" onclick="closeSaveModal()">Cancel</button>
        <button type="button" id="confirmSaveBtn" class="btn btn-primary" onclick="confirmExcelSave()">Choose Folder &amp; Save (.xlsx)</button>
      </div>
    </div>
  </div>
<script>
  const FILENAME = {fname_js};
  let selectedDirHandle = null;
  function sanitizeName(raw) {{
    const cleaned = String(raw || '').trim().replace(/[<>:"/\\\\|?*]/g, '_').replace(/^\\.+/, '');
    if (!cleaned) return FILENAME;
    return cleaned.toLowerCase().endsWith('.xlsx') ? cleaned : (cleaned + '.xlsx');
  }}
  function showSheet(idx) {{
    document.querySelectorAll('.sheet-panel').forEach((el, i) => {{
      el.style.display = i === idx ? '' : 'none';
    }});
    document.querySelectorAll('.sheet-tab').forEach((el, i) => {{
      el.classList.toggle('active', i === idx);
    }});
    filterRows(document.getElementById('filterInput').value || '');
  }}
  function filterRows(q) {{
    const needle = (q || '').trim().toLowerCase();
    document.querySelectorAll('.sheet-panel').forEach((panel) => {{
      if (panel.style.display === 'none') return;
      panel.querySelectorAll('tbody tr').forEach((tr) => {{
        if (!needle) {{ tr.style.display = ''; return; }}
        const hay = tr.getAttribute('data-search') || '';
        tr.style.display = hay.indexOf(needle) !== -1 ? '' : 'none';
      }});
    }});
  }}
  function setZoom(val) {{
    document.querySelectorAll('.sheet-panel').forEach((el) => {{
      el.style.zoom = val;
    }});
  }}
  function refreshSaveControls() {{
    const btn = document.getElementById('confirmSaveBtn');
    const hint = document.getElementById('saveLocationHint');
    const folderRow = document.getElementById('folderRow');
    const folderLabel = document.getElementById('folderLabel');
    const clearBtn = document.getElementById('clearFolderBtn');
    const hasSavePicker = typeof window.showSaveFilePicker === 'function';
    const hasDirPicker = typeof window.showDirectoryPicker === 'function';
    if (folderRow) folderRow.style.display = hasDirPicker ? 'flex' : 'none';
    if (selectedDirHandle) {{
      if (folderLabel) folderLabel.textContent = 'Folder: ' + (selectedDirHandle.name || 'Selected Folder');
      if (clearBtn) clearBtn.style.display = '';
      if (btn) btn.textContent = 'Save to ' + (selectedDirHandle.name || 'Folder');
      if (hint) hint.textContent = 'The workbook will be saved with your chosen file name directly inside this folder.';
    }} else {{
      if (folderLabel) folderLabel.textContent = 'Folder: Choose when saving';
      if (clearBtn) clearBtn.style.display = 'none';
      if (btn) btn.textContent = hasSavePicker ? 'Choose Folder & Save (.xlsx)' : 'Download Excel (.xlsx)';
      if (hint) {{
        hint.textContent = hasSavePicker
          ? 'Choose your file name above, or click Browse Folder. Clicking Save lets you pick your destination directory.'
          : 'Choose your custom file name above. Your browser will save to Downloads (or prompt for a folder if enabled in browser settings).';
      }}
    }}
  }}
  async function chooseSaveFolder() {{
    if (typeof window.showDirectoryPicker !== 'function') return;
    try {{
      selectedDirHandle = await window.showDirectoryPicker({{ mode: 'readwrite' }});
      refreshSaveControls();
    }} catch (err) {{
      if (err && err.name === 'AbortError') return;
    }}
  }}
  function clearSaveFolder() {{
    selectedDirHandle = null;
    refreshSaveControls();
  }}
  function openSaveModal() {{
    const modal = document.getElementById('saveModal');
    const input = document.getElementById('saveNameInput');
    if (input && !input.value.trim()) input.value = FILENAME;
    refreshSaveControls();
    if (modal) modal.classList.add('open');
    if (input) {{ input.focus(); input.select(); }}
  }}
  function closeSaveModal() {{
    const modal = document.getElementById('saveModal');
    if (modal) modal.classList.remove('open');
  }}
  async function confirmExcelSave() {{
    const input = document.getElementById('saveNameInput');
    const btn = document.getElementById('confirmSaveBtn');
    const customName = sanitizeName(input ? input.value : FILENAME);
    if (input) input.value = customName;
    if (btn) btn.disabled = true;
    try {{
      const origin = (window.location.origin && window.location.origin !== 'null')
        ? window.location.origin
        : (window.opener && window.opener.location ? window.opener.location.origin : '');
      const token = (() => {{ try {{ return localStorage.getItem('imnid_token') || ''; }} catch (e) {{ return ''; }} }})();
      const canFetchDirectly = Boolean(origin && token);
      let fileHandle = null;
      if (canFetchDirectly && !selectedDirHandle && typeof window.showSaveFilePicker === 'function') {{
        try {{
          fileHandle = await window.showSaveFilePicker({{
            suggestedName: customName,
            types: [{{
              description: 'Excel Spreadsheet (*.xlsx)',
              accept: {{ 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'] }}
            }}]
          }});
        }} catch (err) {{
          if (err && err.name === 'AbortError') return;
        }}
      }}
      if (canFetchDirectly) {{
        const res = await fetch(origin + '/api/hmis/download/' + encodeURIComponent(FILENAME), {{
          headers: {{ 'Authorization': 'Bearer ' + token }}
        }});
        if (res.ok) {{
          const blob = await res.blob();
          const badge = document.getElementById('saveStatusBadge');
          if (selectedDirHandle) {{
            const fh = await selectedDirHandle.getFileHandle(customName, {{ create: true }});
            const writable = await fh.createWritable();
            await writable.write(blob);
            await writable.close();
            if (badge) {{ badge.textContent = 'Saved "' + customName + '" to ' + (selectedDirHandle.name || 'folder'); badge.style.display = ''; }}
          }} else if (fileHandle) {{
            const writable = await fileHandle.createWritable();
            await writable.write(blob);
            await writable.close();
            if (badge) {{ badge.textContent = 'Saved "' + (fileHandle.name || customName) + '"'; badge.style.display = ''; }}
          }} else {{
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = customName;
            document.body.appendChild(a);
            a.click();
            setTimeout(() => {{ a.remove(); URL.revokeObjectURL(url); }}, 150);
            if (badge) {{ badge.textContent = 'Downloaded "' + customName + '"'; badge.style.display = ''; }}
          }}
          closeSaveModal();
          return;
        }}
      }}
      if (window.opener && !window.opener.closed) {{
        window.opener.postMessage({{ type: 'imnid-hmis-download', filename: FILENAME, customFilename: customName }}, '*');
        closeSaveModal();
      }} else {{
        alert('Return to the IMNID Hub tab to download the .xlsx file cleanly with your active session.');
      }}
    }} finally {{
      if (btn) btn.disabled = false;
    }}
  }}
  function requestExcelDownload() {{
    openSaveModal();
  }}
  document.addEventListener('keydown', (e) => {{
    if (e.key === 'Escape') closeSaveModal();
  }});
</script>
</body>
</html>"""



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
