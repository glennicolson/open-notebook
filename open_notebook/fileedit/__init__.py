"""Edit existing files for the Studio "Edit a file" action.

Each format has a ``describe_*`` function (what the model is shown) and a
function that writes the edits to a new file; the original is never
modified. All functions are synchronous: call them with
``asyncio.to_thread`` from async code. Bad or unsupported input raises
``InvalidInputError``.
"""

from open_notebook.fileedit.docx_edit import apply_docx_edits, describe_docx
from open_notebook.fileedit.pdf_form import describe_pdf_form, fill_pdf_form
from open_notebook.fileedit.xlsx_edit import apply_xlsx_edits, describe_xlsx

#: File extension -> editor kind.
SUPPORTED_EXTENSIONS = {".docx": "docx", ".xlsx": "xlsx", ".pdf": "pdf"}

__all__ = [
    "SUPPORTED_EXTENSIONS",
    "apply_docx_edits",
    "apply_xlsx_edits",
    "describe_docx",
    "describe_pdf_form",
    "describe_xlsx",
    "fill_pdf_form",
]
