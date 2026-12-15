"""Describe an Excel workbook and write cell edits to a copy of it.

``describe_xlsx`` lists each sheet's non-empty cells with their displayed
(cached) value and, for formula cells, the formula. ``apply_xlsx_edits``
changes only the cells it is given and keeps every other formula as it is.
Formulas are never evaluated here; the copy is flagged so Excel recalculates
it on open.

Only ``.xlsx`` workbooks are accepted: macro-enabled files are refused.
openpyxl does not keep everything when it re-saves a workbook: charts,
images, form controls and some advanced features of the original can be
lost in the edited copy (the original file is never modified).
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from openpyxl.utils.exceptions import CellCoordinatesException
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from open_notebook.exceptions import InvalidInputError
from open_notebook.fileedit.docx_edit import (
    MAX_EDITS,
    applied,
    check_input_file,
    check_office_zip,
    check_output_path,
    clean_text,
    skipped,
)

_CELL_REF = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]{1,7})$")
_MAX_ROW = 1_048_576
_MAX_COLUMN = 16_384
_MAX_VALUE_CHARS = 2_000
_MAX_STRING_CHARS = 32_767  # Excel's limit for one cell


def _check_workbook(path: str) -> None:
    if path.lower().endswith((".xlsm", ".xltm", ".xlsb")):
        raise InvalidInputError("Macro-enabled workbooks are not supported.")
    check_input_file(path, (".xlsx",), "Excel")
    names = check_office_zip(path, "Excel")
    if any(name.lower().endswith("vbaproject.bin") for name in names):
        raise InvalidInputError("Macro-enabled workbooks are not supported.")


def _load(path: str, **options: Any) -> Any:
    try:
        return load_workbook(path, keep_vba=False, **options)
    except Exception as e:  # openpyxl raises many types on bad input
        raise InvalidInputError(
            "This file could not be opened as an Excel workbook (.xlsx)."
        ) from e


def _formula_text(value: Any) -> Optional[str]:
    if isinstance(value, ArrayFormula):
        return str(value.text or "")
    if isinstance(value, DataTableFormula):
        return "=TABLE()"
    if isinstance(value, str) and value.startswith("="):
        return value
    return None


def _display(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    text = _formula_text(value) or str(value)
    if len(text) > _MAX_VALUE_CHARS:
        return text[:_MAX_VALUE_CHARS] + "..."
    return text


def describe_xlsx(path: str, max_cells: int = 2000) -> Dict[str, Any]:
    """Describe a workbook: per sheet its name, dimensions and non-empty cells.

    Returns ``{"sheets": [{"name", "dimensions", "max_row", "max_column",
    "cells": [{"cell", "value", "formula"}], "truncated"}], "truncated"}``.
    ``value`` is the value Excel last displayed (the cached result for a
    formula, empty if the file was never calculated) and ``formula`` is the
    formula text or None. At most ``max_cells`` cells are listed in total.
    """
    _check_workbook(path)
    formulas = _load(path, read_only=True)
    values = _load(path, read_only=True, data_only=True)
    sheets: List[Dict[str, Any]] = []
    remaining = max(0, max_cells)
    truncated = False
    try:
        for sheet in formulas.worksheets:
            cached = values[sheet.title]
            try:
                dimensions = sheet.calculate_dimension(force=True)
            except Exception:
                dimensions = ""
            cells: List[Dict[str, Any]] = []
            sheet_truncated = False
            rows = zip(
                sheet.iter_rows(values_only=True), cached.iter_rows(values_only=True)
            )
            for row_number, (formula_row, value_row) in enumerate(rows, start=1):
                for column, raw in enumerate(formula_row, start=1):
                    if raw is None or raw == "":
                        continue
                    if remaining <= 0:
                        sheet_truncated = True
                        break
                    shown = value_row[column - 1] if column <= len(value_row) else None
                    formula = _formula_text(raw)
                    cells.append(
                        {
                            "cell": f"{_column_letter(column)}{row_number}",
                            "value": _display(raw if formula is None else shown),
                            "formula": formula,
                        }
                    )
                    remaining -= 1
                if sheet_truncated:
                    break
            truncated = truncated or sheet_truncated
            sheets.append(
                {
                    "name": sheet.title,
                    "dimensions": dimensions,
                    "max_row": sheet.max_row,
                    "max_column": sheet.max_column,
                    "cells": cells,
                    "truncated": sheet_truncated,
                }
            )
    except InvalidInputError:
        raise
    except Exception as e:
        raise InvalidInputError("This Excel workbook could not be read.") from e
    finally:
        formulas.close()
        values.close()
    return {"sheets": sheets, "truncated": truncated}


def _column_letter(index: int) -> str:
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _parse_cell(reference: Any) -> Optional[str]:
    """``"b3"`` / ``"$B$3"`` -> ``"B3"``; None when not a valid cell."""
    if not isinstance(reference, str):
        return None
    match = _CELL_REF.match(reference.strip())
    if not match:
        return None
    try:
        column_letters, row = coordinate_from_string(
            f"{match.group(1).upper()}{match.group(2)}"
        )
        column = column_index_from_string(column_letters)
    except (ValueError, CellCoordinatesException):
        return None
    if not (1 <= row <= _MAX_ROW and 1 <= column <= _MAX_COLUMN):
        return None
    return f"{column_letters}{row}"


def _new_value(value: Any) -> Tuple[bool, Any]:
    """(valid, value to write) for a JSON value from an edit."""
    if value is None or isinstance(value, bool):
        return True, value
    if isinstance(value, int):
        return True, value
    if isinstance(value, float):
        return (math.isfinite(value), value)
    if isinstance(value, str):
        text = clean_text(value)
        return (len(text) <= _MAX_STRING_CHARS, text)
    return False, None


def apply_xlsx_edits(
    src: str, dst: str, edits: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Write a copy of ``src`` to ``dst`` with the given cells changed.

    Each edit is ``{"sheet": "Sheet1", "cell": "B3", "value": ...}``. A string
    starting with ``=`` is written as a formula; other strings stay text (even
    ``"12.5"``), JSON numbers and booleans keep their type, ``None`` clears the
    cell. A cell holding a formula is only overwritten with a plain value when
    the edit has ``"replace_formula": true``. Returns one change record per
    edit (``{"where", "before", "after", "status"}``, plus ``"reason"`` when
    skipped). ``src`` is never modified.
    """
    check_output_path(src, dst)
    if not isinstance(edits, list):
        raise InvalidInputError("Edits must be a list.")
    if len(edits) > MAX_EDITS:
        raise InvalidInputError(f"Too many edits (at most {MAX_EDITS}).")
    _check_workbook(src)
    workbook = _load(src)
    records: List[Dict[str, Any]] = []
    changed = False

    for edit in edits:
        if not isinstance(edit, dict):
            records.append(skipped("unknown", "", "", "Not a valid edit."))
            continue
        sheet_name = edit.get("sheet")
        raw_cell = edit.get("cell")
        where = f"{sheet_name}!{raw_cell}"
        valid, value = _new_value(edit.get("value"))
        after = _display(value)
        if not isinstance(sheet_name, str) or sheet_name not in workbook.sheetnames:
            records.append(skipped(where, "", after, "No sheet with this name."))
            continue
        sheet = workbook[sheet_name]
        if sheet not in workbook.worksheets:
            records.append(skipped(where, "", after, "This sheet is a chart."))
            continue
        cell_ref = _parse_cell(raw_cell)
        if cell_ref is None:
            records.append(skipped(where, "", after, "Not a valid cell reference."))
            continue
        where = f"{sheet_name}!{cell_ref}"
        if not valid:
            records.append(skipped(where, "", "", "Not a valid cell value."))
            continue
        cell = sheet[cell_ref]
        before = _display(cell.value)
        old_formula = _formula_text(cell.value)
        new_is_formula = isinstance(value, str) and value.startswith("=")
        if (
            old_formula is not None
            and not new_is_formula
            and edit.get("replace_formula") is not True
        ):
            records.append(
                skipped(
                    where,
                    before,
                    after,
                    "This cell holds a formula; it is only replaced by a plain "
                    "value when replace_formula is true.",
                )
            )
            continue
        if before == after and type(cell.value) is type(value):
            records.append(skipped(where, before, after, "The value is unchanged."))
            continue
        try:
            cell.value = value
        except AttributeError:  # MergedCell is read-only
            records.append(
                skipped(where, before, after, "This cell is inside a merged range.")
            )
            continue
        except (ValueError, TypeError) as e:
            records.append(skipped(where, before, after, f"Not accepted: {e}"))
            continue
        changed = True
        records.append(applied(where, before, after))

    if changed:
        workbook.calculation.fullCalcOnLoad = True
    workbook.save(dst)
    return records
