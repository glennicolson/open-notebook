"""Editing existing DOCX / XLSX / PDF-form files into a new copy."""

import hashlib
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml.ns import qn
from openpyxl import Workbook, load_workbook
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

from open_notebook.exceptions import InvalidInputError
from open_notebook.fileedit import (
    SUPPORTED_EXTENSIONS,
    apply_docx_edits,
    apply_xlsx_edits,
    describe_docx,
    describe_pdf_form,
    describe_xlsx,
    docx_edit,
    fill_pdf_form,
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_supported_extensions():
    assert SUPPORTED_EXTENSIONS == {".docx": "docx", ".xlsx": "xlsx", ".pdf": "pdf"}


# --------------------------------------------------------------------------
# DOCX
# --------------------------------------------------------------------------


@pytest.fixture
def docx_file(tmp_path: Path) -> Path:
    document = Document()
    document.add_heading("Quarterly report", level=1)  # 0
    paragraph = document.add_paragraph("The quick ")  # 1
    paragraph.add_run("brown").bold = True
    paragraph.add_run(" fox jumps.")
    document.add_paragraph("Delete me entirely.")  # 2
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Cell A"  # 3
    table.cell(0, 1).text = "Cell B"  # 4
    last = document.add_paragraph("Before break")  # 5
    last.add_run().add_break(WD_BREAK.PAGE)
    last.add_run("after break")
    path = tmp_path / "report.docx"
    document.save(str(path))
    return path


def test_describe_docx(docx_file: Path):
    paragraphs = describe_docx(str(docx_file))
    assert [p["index"] for p in paragraphs] == list(range(6))
    assert paragraphs[0] == {
        "index": 0,
        "text": "Quarterly report",
        "style": "Heading 1",
    }
    assert paragraphs[1]["text"] == "The quick brown fox jumps."
    assert paragraphs[1]["style"] == "Normal"
    assert paragraphs[3]["text"] == "Cell A"
    assert paragraphs[4]["text"] == "Cell B"
    assert paragraphs[5]["text"] == "Before breakafter break"
    assert len(describe_docx(str(docx_file), max_paragraphs=2)) == 2


def test_apply_docx_edits_tracked_changes(docx_file: Path, tmp_path: Path):
    before_hash = _sha(docx_file)
    before_description = describe_docx(str(docx_file))
    dst = tmp_path / "edited.docx"

    records = apply_docx_edits(
        str(docx_file),
        str(dst),
        [
            {"index": 1, "new_text": "The quick red fox leaps."},
            {"index": 2, "delete": True},
            {"after_index": 3, "insert_text": "Inserted in cell"},
            {"after_index": 3, "insert_text": "Second insert"},
            {"index": 99, "new_text": "nowhere"},
            {"index": 1, "new_text": "edited twice"},
            {"index": 5, "new_text": "Before break and after break"},
        ],
        author="Tester",
    )

    statuses = [r["status"] for r in records]
    assert statuses == [
        "applied",
        "applied",
        "applied",
        "applied",
        "skipped",
        "skipped",
        "applied",
    ]
    assert records[0]["where"] == "paragraph 1"
    assert records[0]["before"] == "The quick brown fox jumps."
    assert records[0]["after"] == "The quick red fox leaps."
    assert records[4]["reason"]

    # The original is untouched.
    assert _sha(docx_file) == before_hash
    assert describe_docx(str(docx_file)) == before_description

    edited = Document(str(dst))
    body = edited.element.body
    insertions = body.findall(".//" + qn("w:ins"))
    deletions = body.findall(".//" + qn("w:del"))
    assert insertions and deletions
    for change in insertions + deletions:
        assert change.get(qn("w:author")) == "Tester"
        assert change.get(qn("w:date"))
    ids = [c.get(qn("w:id")) for c in insertions + deletions]
    assert len(ids) == len(set(ids))

    paragraphs = docx_edit._paragraphs(edited)
    replaced = paragraphs[1]
    deleted_text = [t.text for t in replaced.iter(qn("w:delText"))]
    inserted_text = [
        t.text for ins in replaced.iter(qn("w:ins")) for t in ins.iter(qn("w:t"))
    ]
    assert "brown" in deleted_text and "jumps" in deleted_text
    assert "red" in inserted_text and "leaps" in inserted_text
    # Unchanged words stay as plain runs, outside any revision.
    plain = [
        t.text for run in replaced.findall(qn("w:r")) for t in run.findall(qn("w:t"))
    ]
    assert "The quick " in plain
    # "red" replaces the bold "brown" and keeps its formatting.
    red_run = next(
        run
        for ins in replaced.iter(qn("w:ins"))
        for run in ins.iter(qn("w:r"))
        if "red" in "".join(t.text for t in run.iter(qn("w:t")))
    )
    assert red_run.find(f"{qn('w:rPr')}/{qn('w:b')}") is not None

    # Deleted paragraph: all text in w:del, paragraph mark deleted.
    removed = paragraphs[2]
    assert not removed.findall(f"{qn('w:r')}/{qn('w:t')}")
    assert [t.text for t in removed.iter(qn("w:delText"))] == ["Delete me entirely."]
    assert removed.find(f"{qn('w:pPr')}/{qn('w:rPr')}/{qn('w:del')}") is not None

    # Two inserted paragraphs after "Cell A", inside the same cell, in order.
    cell = edited.tables[0].cell(0, 0)
    assert [p.text for p in cell.paragraphs][0] == "Cell A"
    new_paragraphs = cell._tc.findall(qn("w:p"))[1:]
    assert len(new_paragraphs) == 2
    texts = ["".join(t.text for t in p.iter(qn("w:t"))) for p in new_paragraphs]
    assert texts == ["Inserted in cell", "Second insert"]
    for p in new_paragraphs:
        assert p.find(f"{qn('w:pPr')}/{qn('w:rPr')}/{qn('w:ins')}") is not None

    # The page break survives the rewrite of its paragraph.
    breaks = paragraphs[-1].iter(qn("w:br"))
    assert any(br.get(qn("w:type")) == "page" for br in breaks)

    # Read with changes accepted, the copy shows the new text.
    described = {p["index"]: p["text"] for p in describe_docx(str(dst))}
    assert described[1] == "The quick red fox leaps."
    assert described[2] == ""


def test_apply_docx_edits_never_overwrites_source(docx_file: Path):
    with pytest.raises(ValueError):
        apply_docx_edits(str(docx_file), str(docx_file), [])


def test_docx_new_ids_do_not_collide(docx_file: Path, tmp_path: Path):
    first = tmp_path / "first.docx"
    second = tmp_path / "second.docx"
    apply_docx_edits(str(docx_file), str(first), [{"index": 0, "new_text": "A"}])
    apply_docx_edits(str(first), str(second), [{"index": 1, "new_text": "B"}])
    body = Document(str(second)).element.body
    changes = body.findall(".//" + qn("w:ins")) + body.findall(".//" + qn("w:del"))
    ids = [c.get(qn("w:id")) for c in changes]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize(
    "name, content",
    [
        ("garbage.docx", b"this is not a zip"),
        ("empty.docx", b""),
        ("notes.txt", b"hello"),
    ],
)
def test_docx_bad_input(tmp_path: Path, name: str, content: bytes):
    path = tmp_path / name
    path.write_bytes(content)
    with pytest.raises(InvalidInputError):
        describe_docx(str(path))
    with pytest.raises(InvalidInputError):
        apply_docx_edits(str(path), str(tmp_path / "out.docx"), [])


def test_docx_zip_without_document(tmp_path: Path):
    path = tmp_path / "fake.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("hello.txt", "hi")
    with pytest.raises(InvalidInputError):
        describe_docx(str(path))


def test_oversized_file_refused(docx_file: Path, monkeypatch):
    monkeypatch.setattr(docx_edit, "MAX_FILE_BYTES", 100)
    with pytest.raises(InvalidInputError, match="50 MB"):
        describe_docx(str(docx_file))


# --------------------------------------------------------------------------
# XLSX
# --------------------------------------------------------------------------


@pytest.fixture
def xlsx_file(tmp_path: Path) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Data"
    sheet["A1"] = 1
    sheet["A2"] = 2
    sheet["A3"] = "=SUM(A1:A2)"
    sheet["B1"] = "label"
    sheet["C1"] = "=A1+A2"
    other = workbook.create_sheet("Notes")
    other["A1"] = "note"
    path = tmp_path / "book.xlsx"
    workbook.save(str(path))
    return path


def test_describe_xlsx(xlsx_file: Path):
    description = describe_xlsx(str(xlsx_file))
    sheets = {sheet["name"]: sheet for sheet in description["sheets"]}
    assert set(sheets) == {"Data", "Notes"}
    cells = {cell["cell"]: cell for cell in sheets["Data"]["cells"]}
    assert cells["A1"] == {"cell": "A1", "value": "1", "formula": None}
    assert cells["A3"]["formula"] == "=SUM(A1:A2)"
    assert cells["B1"]["value"] == "label"
    assert sheets["Data"]["dimensions"] == "A1:C3"
    assert not description["truncated"]

    limited = describe_xlsx(str(xlsx_file), max_cells=2)
    assert limited["truncated"]
    assert sum(len(s["cells"]) for s in limited["sheets"]) == 2


def test_apply_xlsx_edits(xlsx_file: Path, tmp_path: Path):
    before_hash = _sha(xlsx_file)
    dst = tmp_path / "edited.xlsx"
    records = apply_xlsx_edits(
        str(xlsx_file),
        str(dst),
        [
            {"sheet": "Data", "cell": "A1", "value": 5},
            {"sheet": "Data", "cell": "A3", "value": 10},
            {"sheet": "Data", "cell": "C1", "value": "=A1*2"},
            {"sheet": "Data", "cell": "B1", "value": "12.5"},
            {"sheet": "Data", "cell": "b2", "value": 12.5},
            {"sheet": "Data", "cell": "D1", "value": True},
            {"sheet": "Nope", "cell": "A1", "value": 1},
            {"sheet": "Data", "cell": "ZZZZ1", "value": 1},
            {"sheet": "Data", "cell": "A0", "value": 1},
            {"sheet": "Notes", "cell": "A1", "value": None},
        ],
    )
    statuses = [r["status"] for r in records]
    assert statuses == [
        "applied",
        "skipped",
        "applied",
        "applied",
        "applied",
        "applied",
        "skipped",
        "skipped",
        "skipped",
        "applied",
    ]
    assert records[0] == {
        "where": "Data!A1",
        "before": "1",
        "after": "5",
        "status": "applied",
    }
    assert "formula" in records[1]["reason"]
    assert records[4]["where"] == "Data!B2"

    assert _sha(xlsx_file) == before_hash
    edited = load_workbook(str(dst))
    data = edited["Data"]
    assert data["A1"].value == 5
    assert data["A3"].value == "=SUM(A1:A2)"  # refused: still the formula
    assert data["C1"].value == "=A1*2"
    assert data["B1"].value == "12.5" and isinstance(data["B1"].value, str)
    assert data["B2"].value == 12.5
    assert data["D1"].value is True
    assert edited["Notes"]["A1"].value is None


def test_xlsx_replace_formula_when_asked(xlsx_file: Path, tmp_path: Path):
    dst = tmp_path / "edited.xlsx"
    records = apply_xlsx_edits(
        str(xlsx_file),
        str(dst),
        [{"sheet": "Data", "cell": "A3", "value": 10, "replace_formula": True}],
    )
    assert records[0]["status"] == "applied"
    assert records[0]["before"] == "=SUM(A1:A2)"
    edited = load_workbook(str(dst))
    assert edited["Data"]["A3"].value == 10
    assert edited["Data"]["C1"].value == "=A1+A2"


def test_xlsx_refuses_macros_and_garbage(xlsx_file: Path, tmp_path: Path):
    macro_named = tmp_path / "book.xlsm"
    macro_named.write_bytes(xlsx_file.read_bytes())
    with pytest.raises(InvalidInputError, match="Macro"):
        describe_xlsx(str(macro_named))

    hidden_macro = tmp_path / "hidden.xlsx"
    with (
        zipfile.ZipFile(xlsx_file) as source,
        zipfile.ZipFile(hidden_macro, "w") as target,
    ):
        for item in source.infolist():
            target.writestr(item, source.read(item.filename))
        target.writestr("xl/vbaProject.bin", b"\x00" * 16)
    with pytest.raises(InvalidInputError, match="Macro"):
        apply_xlsx_edits(str(hidden_macro), str(tmp_path / "out.xlsx"), [])

    garbage = tmp_path / "garbage.xlsx"
    garbage.write_bytes(b"PK\x03\x04 not really a zip")
    with pytest.raises(InvalidInputError):
        describe_xlsx(str(garbage))


# --------------------------------------------------------------------------
# PDF forms
# --------------------------------------------------------------------------


def _appearance(writer: PdfWriter, content: bytes):
    stream = DecodedStreamObject()
    stream.set_data(content)
    stream.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Form"),
            NameObject("/BBox"): ArrayObject([FloatObject(v) for v in (0, 0, 20, 20)]),
        }
    )
    return writer._add_object(stream)


def _rect(*values: float) -> ArrayObject:
    return ArrayObject([FloatObject(v) for v in values])


def _make_form_pdf(path: Path) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    font = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
                NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            }
        )
    )
    widget = {
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Widget"),
        NameObject("/F"): NumberObject(4),
        NameObject("/P"): page.indirect_reference,
    }
    text_da = TextStringObject("/Helv 12 Tf 0 g")

    name = DictionaryObject(widget)
    name.update(
        {
            NameObject("/FT"): NameObject("/Tx"),
            NameObject("/T"): TextStringObject("name"),
            NameObject("/TU"): TextStringObject("Your full name"),
            NameObject("/Rect"): _rect(50, 700, 300, 720),
            NameObject("/DA"): text_da,
            NameObject("/V"): TextStringObject(""),
        }
    )
    agree = DictionaryObject(widget)
    agree.update(
        {
            NameObject("/FT"): NameObject("/Btn"),
            NameObject("/T"): TextStringObject("agree"),
            NameObject("/Rect"): _rect(50, 650, 70, 670),
            NameObject("/V"): NameObject("/Off"),
            NameObject("/AS"): NameObject("/Off"),
            NameObject("/AP"): DictionaryObject(
                {
                    NameObject("/N"): DictionaryObject(
                        {
                            NameObject("/Yes"): _appearance(writer, b"0 0 20 20 re f"),
                            NameObject("/Off"): _appearance(writer, b""),
                        }
                    )
                }
            ),
        }
    )
    signature = DictionaryObject(widget)
    signature.update(
        {
            NameObject("/FT"): NameObject("/Sig"),
            NameObject("/T"): TextStringObject("signature"),
            NameObject("/Rect"): _rect(50, 600, 200, 630),
        }
    )
    color = DictionaryObject(widget)
    color.update(
        {
            NameObject("/FT"): NameObject("/Ch"),
            NameObject("/Ff"): NumberObject(1 << 17),
            NameObject("/T"): TextStringObject("color"),
            NameObject("/Opt"): ArrayObject(
                [TextStringObject("Red"), TextStringObject("Green")]
            ),
            NameObject("/V"): TextStringObject("Red"),
            NameObject("/Rect"): _rect(50, 550, 200, 570),
            NameObject("/DA"): text_da,
        }
    )
    parent = DictionaryObject({NameObject("/T"): TextStringObject("person")})
    parent_ref = writer._add_object(parent)
    email = DictionaryObject(widget)
    email.update(
        {
            NameObject("/FT"): NameObject("/Tx"),
            NameObject("/T"): TextStringObject("email"),
            NameObject("/Parent"): parent_ref,
            NameObject("/Rect"): _rect(50, 500, 300, 520),
            NameObject("/DA"): text_da,
        }
    )
    refs = [writer._add_object(f) for f in (name, agree, signature, color, email)]
    parent[NameObject("/Kids")] = ArrayObject([refs[-1]])
    page[NameObject("/Annots")] = ArrayObject(refs)
    writer._root_object[NameObject("/AcroForm")] = DictionaryObject(
        {
            NameObject("/Fields"): ArrayObject(refs[:-1] + [parent_ref]),
            NameObject("/DA"): TextStringObject("/Helv 0 Tf 0 g"),
            NameObject("/DR"): DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/Helv"): font})}
            ),
        }
    )
    with open(path, "wb") as handle:
        writer.write(handle)


@pytest.fixture
def form_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "form.pdf"
    _make_form_pdf(path)
    return path


def test_describe_pdf_form(form_pdf: Path):
    fields = {field["name"]: field for field in describe_pdf_form(str(form_pdf))}
    assert set(fields) == {"name", "agree", "signature", "color", "person.email"}
    assert fields["name"]["type"] == "text"
    assert fields["name"]["tooltip"] == "Your full name"
    assert fields["agree"]["type"] == "checkbox"
    assert fields["agree"]["options"] == ["Yes"]
    assert fields["agree"]["value"] == "Off"
    assert fields["signature"]["type"] == "signature"
    assert fields["color"]["type"] == "choice"
    assert fields["color"]["options"] == ["Red", "Green"]
    assert fields["color"]["value"] == "Red"
    assert fields["person.email"]["type"] == "text"


def test_fill_pdf_form(form_pdf: Path, tmp_path: Path):
    before_hash = _sha(form_pdf)
    dst = tmp_path / "filled.pdf"
    records = fill_pdf_form(
        str(form_pdf),
        str(dst),
        {
            "name": "Alice Example",
            "agree": True,
            "signature": "forged",
            "color": "green",
            "person.email": "alice@example.org",
            "missing": "x",
        },
    )
    by_where = {r["where"]: r for r in records}
    assert by_where["field name"]["status"] == "applied"
    assert by_where["field agree"]["after"] == "Yes"
    assert by_where["field signature"]["status"] == "skipped"
    assert by_where["field color"]["after"] == "Green"
    assert by_where["field missing"]["status"] == "skipped"
    assert _sha(form_pdf) == before_hash

    reader = PdfReader(str(dst))
    fields = reader.get_fields()
    assert fields is not None
    assert fields["name"]["/V"] == "Alice Example"
    assert fields["agree"]["/V"] == "/Yes"
    assert fields["color"]["/V"] == "Green"
    assert fields["person.email"]["/V"] == "alice@example.org"
    assert "/V" not in fields["signature"]
    root: Any = reader.trailer["/Root"]
    assert root["/AcroForm"]["/NeedAppearances"]

    page_annotations: Any = reader.pages[0]["/Annots"]
    annotations = [a.get_object() for a in page_annotations]
    checkbox = next(a for a in annotations if a.get("/T") == "agree")
    assert checkbox["/AS"] == "/Yes"


def test_fill_pdf_checkbox_off_and_bad_option(form_pdf: Path, tmp_path: Path):
    dst = tmp_path / "filled.pdf"
    records = fill_pdf_form(
        str(form_pdf), str(dst), {"agree": "Off", "color": "Purple"}
    )
    assert [r["status"] for r in records] == ["applied", "skipped"]
    fields = PdfReader(str(dst)).get_fields()
    assert fields is not None
    assert fields["agree"]["/V"] == "/Off"
    assert fields["color"]["/V"] == "Red"


def test_pdf_without_fields(tmp_path: Path):
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    path = tmp_path / "plain.pdf"
    with open(path, "wb") as handle:
        writer.write(handle)
    with pytest.raises(InvalidInputError, match="no fillable form fields"):
        describe_pdf_form(str(path))
    with pytest.raises(InvalidInputError, match="no fillable form fields"):
        fill_pdf_form(str(path), str(tmp_path / "out.pdf"), {"a": "b"})


def test_encrypted_pdf_refused(form_pdf: Path, tmp_path: Path):
    writer = PdfWriter(clone_from=str(form_pdf))
    writer.encrypt("secret")
    path = tmp_path / "locked.pdf"
    with open(path, "wb") as handle:
        writer.write(handle)
    with pytest.raises(InvalidInputError, match="ncrypted"):
        describe_pdf_form(str(path))
    with pytest.raises(InvalidInputError, match="ncrypted"):
        fill_pdf_form(str(path), str(tmp_path / "out.pdf"), {"name": "x"})


@pytest.mark.parametrize(
    "content", [b"not a pdf at all", b"%PDF-1.7\n garbage \x00\x01 %%EOF", b""]
)
def test_garbage_pdf_refused(tmp_path: Path, content: bytes):
    path = tmp_path / "bad.pdf"
    path.write_bytes(content)
    with pytest.raises(InvalidInputError):
        describe_pdf_form(str(path))
