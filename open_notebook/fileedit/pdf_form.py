"""Describe the fillable fields of a PDF form and fill them into a copy.

Only AcroForm fields are supported (the common kind of fillable PDF).
Encrypted or password-protected PDFs are refused, signature fields are never
filled, and the copy is flagged ``NeedAppearances`` so viewers redraw the
filled values.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    IndirectObject,
    NameObject,
    TextStringObject,
)

from open_notebook.exceptions import InvalidInputError
from open_notebook.fileedit.docx_edit import (
    applied,
    check_input_file,
    check_output_path,
    clean_text,
    skipped,
)

_FF_READ_ONLY = 1
_FF_COMBO = 1 << 17
_FF_EDIT = 1 << 18
_FF_RADIO = 1 << 15
_FF_PUSHBUTTON = 1 << 16
_MAX_TEXT_CHARS = 10_000
_TRUE_WORDS = {"true", "yes", "on", "1", "checked", "x"}
_FALSE_WORDS = {"false", "no", "off", "0", "unchecked", ""}


def _resolve(value: Any) -> Any:
    return value.get_object() if isinstance(value, IndirectObject) else value


def _open_reader(path: str) -> PdfReader:
    check_input_file(path, (".pdf",), "PDF")
    with open(path, "rb") as handle:
        head = handle.read(1024)
    if b"%PDF-" not in head:
        raise InvalidInputError("This file is not a PDF.")
    try:
        reader = PdfReader(path, strict=False)
        encrypted = reader.is_encrypted
    except Exception as e:  # pypdf raises many types on damaged files
        raise InvalidInputError(
            "This PDF could not be read (it may be damaged)."
        ) from e
    if encrypted:
        raise InvalidInputError(
            "Encrypted or password-protected PDFs cannot be filled."
        )
    return reader


def _qualified_name(field: Any) -> str:
    parts: List[str] = []
    node = field
    seen = 0
    while isinstance(node, DictionaryObject) and seen < 64:
        if "/T" in node:
            parts.append(str(node["/T"]))
        node = _resolve(node.get("/Parent"))
        seen += 1
    return ".".join(reversed(parts))


def _inherited(field: Any, key: str) -> Any:
    node = field
    for _ in range(64):
        if not isinstance(node, DictionaryObject):
            return None
        if key in node:
            return _resolve(node[key])
        node = _resolve(node.get("/Parent"))
    return None


def _terminal_fields(root: Any) -> List[DictionaryObject]:
    """Fields that hold a value (have no child fields), depth first."""
    acro_form = _resolve(root.get("/AcroForm"))
    if not isinstance(acro_form, DictionaryObject):
        return []
    found: List[DictionaryObject] = []
    seen: set = set()
    stack = list(reversed(list(_resolve(acro_form.get("/Fields")) or [])))
    while stack and len(seen) < 20_000:
        reference = stack.pop()
        field = _resolve(reference)
        if not isinstance(field, DictionaryObject) or id(field) in seen:
            continue
        seen.add(id(field))
        kids = [_resolve(kid) for kid in _resolve(field.get("/Kids")) or []]
        child_fields = [
            kid for kid in kids if isinstance(kid, DictionaryObject) and "/T" in kid
        ]
        if child_fields:
            stack.extend(reversed(child_fields))
        else:
            found.append(field)
    return found


def _widgets(field: DictionaryObject) -> List[DictionaryObject]:
    kids = [_resolve(kid) for kid in _resolve(field.get("/Kids")) or []]
    widgets = [kid for kid in kids if isinstance(kid, DictionaryObject)]
    return widgets or [field]


def _on_states(field: DictionaryObject) -> List[str]:
    states: List[str] = []
    for widget in _widgets(field):
        appearance = _resolve(widget.get("/AP"))
        if not isinstance(appearance, DictionaryObject):
            continue
        normal = _resolve(appearance.get("/N"))
        if isinstance(normal, DictionaryObject):
            for state in normal.keys():
                name = str(state)
                if name != "/Off" and name not in states:
                    states.append(name)
    return states


def _field_type(field: DictionaryObject) -> str:
    kind = str(_inherited(field, "/FT") or "")
    flags = int(_inherited(field, "/Ff") or 0)
    if kind == "/Tx":
        return "text"
    if kind == "/Ch":
        return "choice"
    if kind == "/Sig":
        return "signature"
    if kind == "/Btn":
        if flags & _FF_PUSHBUTTON:
            return "button"
        return "radio" if flags & _FF_RADIO else "checkbox"
    return "unknown"


def _choice_options(field: DictionaryObject) -> List[Tuple[str, str]]:
    """(export value, display text) pairs of a choice field."""
    options: List[Tuple[str, str]] = []
    for option in _resolve(_inherited(field, "/Opt")) or []:
        option = _resolve(option)
        if isinstance(option, ArrayObject) and len(option) >= 2:
            options.append((str(_resolve(option[0])), str(_resolve(option[1]))))
        else:
            options.append((str(option), str(option)))
    return options


def _value_text(value: Any) -> str:
    value = _resolve(value)
    if value is None:
        return ""
    if isinstance(value, NameObject):
        return str(value)[1:]
    if isinstance(value, ArrayObject):
        return ", ".join(_value_text(item) for item in value)
    return str(value)


def _describe(field: DictionaryObject) -> Dict[str, Any]:
    kind = _field_type(field)
    if kind == "choice":
        options = [export for export, _ in _choice_options(field)]
    elif kind in ("checkbox", "radio"):
        options = [state[1:] for state in _on_states(field)]
    else:
        options = []
    entry: Dict[str, Any] = {
        "name": _qualified_name(field),
        "type": kind,
        "value": _value_text(_inherited(field, "/V")),
        "options": options,
    }
    tooltip = _inherited(field, "/TU")
    if tooltip:
        entry["tooltip"] = str(tooltip)
    flags = int(_inherited(field, "/Ff") or 0)
    if flags & _FF_READ_ONLY:
        entry["read_only"] = True
    max_length = _inherited(field, "/MaxLen")
    if isinstance(max_length, int) and kind == "text":
        entry["max_length"] = int(max_length)
    return entry


def describe_pdf_form(path: str) -> List[Dict[str, Any]]:
    """List the form fields: name, type, current value, options, tooltip.

    ``type`` is text, checkbox, radio, choice, signature or button. For
    checkboxes and radio groups ``options`` are the "on" export values, for
    choice fields the export values of the list entries.
    """
    reader = _open_reader(path)
    try:
        fields = [
            _describe(field) for field in _terminal_fields(reader.trailer["/Root"])
        ]
    except InvalidInputError:
        raise
    except Exception as e:
        raise InvalidInputError("The form fields of this PDF could not be read.") from e
    fields = [field for field in fields if field["name"]]
    if not fields:
        raise InvalidInputError("This PDF has no fillable form fields")
    return fields


def _button_state(field: DictionaryObject, kind: str, value: Any) -> Optional[str]:
    """The appearance state name ("/Yes", "/Off", ...) for a button value."""
    states = _on_states(field)
    if isinstance(value, bool):
        if not value:
            return "/Off"
        return states[0] if kind == "checkbox" and states else None
    if not isinstance(value, (str, int)):
        return None
    text = str(value).strip()
    wanted = text[1:] if text.startswith("/") else text
    for state in states:
        if state[1:] == wanted or state[1:].casefold() == wanted.casefold():
            return state
    if wanted.casefold() in _FALSE_WORDS:
        return "/Off"
    if kind == "checkbox" and wanted.casefold() in _TRUE_WORDS and states:
        return states[0]
    return None


def _set_button(field: DictionaryObject, state: str) -> None:
    field[NameObject("/V")] = NameObject(state)
    for widget in _widgets(field):
        appearance = _resolve(widget.get("/AP"))
        normal = (
            _resolve(appearance.get("/N"))
            if isinstance(appearance, DictionaryObject)
            else None
        )
        has_state = isinstance(normal, DictionaryObject) and state in normal
        widget[NameObject("/AS")] = NameObject(state if has_state else "/Off")


def _choice_value(field: DictionaryObject, value: Any) -> Optional[str]:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    text = clean_text(str(value))
    options = _choice_options(field)
    for export, display in options:
        if text in (export, display):
            return export
    for export, display in options:
        if text.casefold() in (export.casefold(), display.casefold()):
            return export
    flags = int(_inherited(field, "/Ff") or 0)
    if flags & _FF_COMBO and flags & _FF_EDIT:
        return text
    return None


def fill_pdf_form(src: str, dst: str, values: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Write a copy of ``src`` to ``dst`` with form fields filled from ``values``.

    ``values`` maps field names (as ``describe_pdf_form`` lists them) to new
    values. Checkboxes take true/false or an export value such as "Yes";
    radio groups and choice fields take one of their options. Unknown names,
    signature fields, buttons and read-only fields are skipped. Returns one
    change record per name: ``{"where", "before", "after", "status"}`` plus
    ``"reason"`` when skipped. ``src`` is never modified.
    """
    check_output_path(src, dst)
    if not isinstance(values, dict):
        raise InvalidInputError("Form values must be an object of field names.")
    _open_reader(src)
    try:
        writer = PdfWriter(clone_from=src)
        fields = {
            _qualified_name(field): field
            for field in _terminal_fields(writer.root_object)
        }
    except Exception as e:
        raise InvalidInputError(
            "This PDF could not be read (it may be damaged)."
        ) from e
    if not fields:
        raise InvalidInputError("This PDF has no fillable form fields")

    records: List[Dict[str, Any]] = []
    text_updates: Dict[str, str] = {}
    for name, value in values.items():
        name = str(name)
        where = f"field {name}"
        after = (
            _value_text(value) if not isinstance(value, bool) else str(value).lower()
        )
        field = fields.get(name)
        if field is None:
            records.append(skipped(where, "", after, "No field with this name."))
            continue
        kind = _field_type(field)
        before = _value_text(_inherited(field, "/V"))
        if kind == "signature":
            records.append(
                skipped(where, before, after, "Signature fields are never filled.")
            )
            continue
        if kind in ("button", "unknown"):
            records.append(skipped(where, before, after, "This field holds no value."))
            continue
        if int(_inherited(field, "/Ff") or 0) & _FF_READ_ONLY:
            records.append(skipped(where, before, after, "This field is read-only."))
            continue

        if kind in ("checkbox", "radio"):
            state = _button_state(field, kind, value)
            if state is None:
                options = ", ".join(s[1:] for s in _on_states(field)) or "none"
                records.append(
                    skipped(
                        where,
                        before,
                        after,
                        f"Not one of the field's options ({options}, Off).",
                    )
                )
                continue
            _set_button(field, state)
            records.append(applied(where, before, state[1:]))
            continue

        if kind == "choice":
            choice = _choice_value(field, value)
            if choice is None:
                records.append(
                    skipped(where, before, after, "Not one of the field's options.")
                )
                continue
            text_updates[name] = choice
            records.append(applied(where, before, choice))
            continue

        # text
        if value is None:
            text = ""
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text = clean_text(str(value))
        else:
            records.append(skipped(where, before, after, "Not a valid text value."))
            continue
        max_length = _inherited(field, "/MaxLen")
        limit = int(max_length) if isinstance(max_length, int) else _MAX_TEXT_CHARS
        if len(text) > limit:
            records.append(
                skipped(where, before, text, f"Longer than {limit} characters.")
            )
            continue
        text_updates[name] = text
        records.append(applied(where, before, text))

    for name, text in text_updates.items():
        try:
            writer.update_page_form_field_values(
                None, {name: text}, auto_regenerate=None
            )
        except Exception:
            # No usable widget/appearance: still store the value on the field.
            fields[name][NameObject("/V")] = TextStringObject(text)
        if _value_text(_inherited(fields[name], "/V")) != text:
            fields[name][NameObject("/V")] = TextStringObject(text)

    writer.set_need_appearances_writer(True)
    with open(dst, "wb") as handle:
        writer.write(handle)
    return records
