"""Source formats handled before (or around) content-core.

``extract_special_file()`` is called by the source graph for every uploaded
file. It returns an ``ExtractionOutput`` for the formats this package reads
itself (images without Docling, Kindle e-books) and None for everything else,
which content-core then extracts as before.
"""

from pathlib import Path
from typing import Optional

from content_core.common import ExtractionOutput

from open_notebook.extraction.ebooks import extract_kindle_book, is_kindle_file
from open_notebook.extraction.images import extract_image_text, is_image_file


async def extract_special_file(
    file_path: Optional[str],
    *,
    document_engine: Optional[str] = None,
    vision_model_id: Optional[str] = None,
    use_local_ocr: bool = True,
) -> Optional[ExtractionOutput]:
    if not file_path:
        return None
    if is_kindle_file(file_path):
        import asyncio

        title, markdown = await asyncio.to_thread(extract_kindle_book, file_path)
        return ExtractionOutput(
            content=markdown,
            title=title,
            source_type="file",
            identified_type="application/x-mobipocket-ebook",
        )
    if is_image_file(file_path) and document_engine != "docling":
        text = await extract_image_text(
            file_path, vision_model_id=vision_model_id, use_local_ocr=use_local_ocr
        )
        return ExtractionOutput(
            content=text,
            title=Path(file_path).stem,
            source_type="file",
            identified_type="image/*",
        )
    return None
