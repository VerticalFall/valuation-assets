# -*- coding: utf-8 -*-
"""XLSX 只读预览：openpyxl 读取缓存值，限制行列规模。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import openpyxl


def list_sheets(path: str | Path) -> list[dict]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return [{"name": ws.title, "rows": ws.max_row or 0, "cols": ws.max_column or 0}
                for ws in wb.worksheets]
    finally:
        wb.close()


def sheet_grid(
    path: str | Path,
    sheet: str | None = None,
    *,
    max_rows: int = 200,
    max_cols: int = 40,
) -> dict:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        grid: list[list] = []
        truncated = False
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= max_rows:
                truncated = True
                break
            cells = []
            for j, val in enumerate(row):
                if j >= max_cols:
                    truncated = True
                    break
                if isinstance(val, datetime):
                    cells.append(val.isoformat(sep=" ")[:19])
                elif val is None:
                    cells.append("")
                elif isinstance(val, (int, float, str, bool)):
                    cells.append(val)
                else:
                    cells.append(str(val))
            grid.append(cells)
        return {
            "sheet": ws.title,
            "rows": ws.max_row or 0,
            "cols": ws.max_column or 0,
            "grid": grid,
            "truncated": truncated,
            "sheets": [w.title for w in wb.worksheets],
        }
    finally:
        wb.close()
