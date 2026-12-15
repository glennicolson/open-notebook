"""Image sources without Docling.

An uploaded image (PNG, JPEG, WebP, HEIC/HEIF, GIF, TIFF, BMP) becomes text in
up to two ways, both optional:

- a vision-capable language model chosen in the content settings
  (``image_description_model``) transcribes the text in the image and
  describes what it shows;
- the local OCR library (``rapidocr-onnxruntime``, the ``ocr`` extra) reads
  the text on this machine, with no model call.

With neither available the source fails with a message that says what to set
up. The image is decoded with Pillow (HEIC through ``pillow-heif``), only its
first frame is used, and it is downscaled before it is sent to a model.
"""

import asyncio
import base64
import io
from pathlib import Path
from typing import Any, List, Optional, Tuple

from loguru import logger

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".jpe",
    ".webp",
    ".heic",
    ".heif",
    ".gif",
    ".tif",
    ".tiff",
    ".bmp",
}
# Longest side of the image sent to a vision model.
MAX_VISION_SIDE = 2048
# Refuse decompression bombs: images over this many pixels are not decoded.
MAX_PIXELS = 80_000_000

NO_IMAGE_READER_MESSAGE = (
    "This image could not be read: no vision model is set for images and the "
    "local OCR library is not installed. Choose a vision-capable model under "
    "Settings > Sources and connectors > Image sources, or install the 'ocr' "
    "extra (uv sync --extra ocr)."
)


def is_image_file(file_path: Optional[str]) -> bool:
    return bool(file_path) and Path(str(file_path)).suffix.lower() in IMAGE_EXTENSIONS


def _register_heif() -> bool:
    try:
        from pillow_heif import register_heif_opener  # type: ignore[import-untyped]
    except ImportError:
        return False
    register_heif_opener()
    return True


def load_image(file_path: str) -> Any:
    """Open an image with Pillow and return its first frame as RGB."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    if Path(file_path).suffix.lower() in (".heic", ".heif") and not _register_heif():
        raise ValueError(
            "HEIC images need the pillow-heif package, which is not installed."
        )
    try:
        with Image.open(file_path) as image:
            image.seek(0)
            return image.convert("RGB")
    except Image.DecompressionBombError as e:
        raise ValueError("This image is too large to process.") from e
    except (OSError, SyntaxError) as e:
        raise ValueError(
            "The image could not be decoded. It may be corrupted or in an "
            "unsupported format."
        ) from e


def image_to_data_url(image: Any, max_side: int = MAX_VISION_SIDE) -> str:
    """Encode an RGB image as a JPEG data URL, downscaled to ``max_side``."""
    copy = image.copy()
    copy.thumbnail((max_side, max_side))
    buffer = io.BytesIO()
    copy.save(buffer, format="JPEG", quality=88)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def local_ocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # type: ignore[import-not-found]  # noqa: F401
    except Exception:
        return False
    return True


_ocr_engine: Any = None


def _ocr_lines(image: Any) -> List[str]:
    """Run RapidOCR on an RGB image and return its lines in reading order."""
    global _ocr_engine
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]

    if _ocr_engine is None:
        _ocr_engine = RapidOCR()
    result, _ = _ocr_engine(np.array(image))
    return order_ocr_result(result or [])


def order_ocr_result(result: List[Any]) -> List[str]:
    """Sort RapidOCR boxes top to bottom, then left to right, by their top-left
    corner, grouping boxes whose tops are close into one line."""
    boxes: List[Tuple[float, float, str]] = []
    for entry in result:
        try:
            box, text = entry[0], str(entry[1])
            top = min(point[1] for point in box)
            left = min(point[0] for point in box)
        except (TypeError, ValueError, IndexError):
            continue
        if text.strip():
            boxes.append((float(top), float(left), text.strip()))
    boxes.sort()
    lines: List[List[Tuple[float, str]]] = []
    last_top: Optional[float] = None
    for top, left, text in boxes:
        if last_top is not None and abs(top - last_top) < 12 and lines:
            lines[-1].append((left, text))
        else:
            lines.append([(left, text)])
            last_top = top
    return [" ".join(text for _, text in sorted(line)) for line in lines]


async def run_local_ocr(image: Any) -> str:
    return "\n".join(await asyncio.to_thread(_ocr_lines, image))


async def describe_with_vision_model(
    image: Any, model_id: str, file_name: str, ocr_text: str = ""
) -> str:
    """Ask a vision-capable model to transcribe and describe the image."""
    from ai_prompter import Prompter
    from langchain_core.messages import HumanMessage

    from open_notebook.ai.provision import provision_langchain_model
    from open_notebook.exceptions import OpenNotebookError
    from open_notebook.utils import clean_thinking_content
    from open_notebook.utils.error_classifier import classify_error
    from open_notebook.utils.text_utils import extract_text_content

    prompt = Prompter(prompt_template="sources/image_description").render(
        data={"file_name": file_name, "ocr_text": ocr_text[:4000]}
    )
    message = HumanMessage(
        content=[
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_to_data_url(image)}},
        ]
    )
    try:
        model = await provision_langchain_model(
            prompt, model_id, "chat", feature="source_processing", max_tokens=4096
        )
        response = await model.ainvoke([message])
        return clean_thinking_content(extract_text_content(response.content)).strip()
    except OpenNotebookError:
        raise
    except Exception as e:
        error_class, message_text = classify_error(e)
        raise error_class(message_text) from e


async def extract_image_text(
    file_path: str,
    *,
    vision_model_id: Optional[str],
    use_local_ocr: bool = True,
) -> str:
    """Return Markdown text for an image, or raise ValueError when no reader
    is available or nothing could be read."""
    ocr_ready = use_local_ocr and local_ocr_available()
    if not vision_model_id and not ocr_ready:
        raise ValueError(NO_IMAGE_READER_MESSAGE)

    image = await asyncio.to_thread(load_image, file_path)
    ocr_text = ""
    if ocr_ready:
        try:
            ocr_text = await run_local_ocr(image)
        except Exception as e:
            logger.warning(f"Local OCR failed for {Path(file_path).name}: {e}")

    if vision_model_id:
        described = await describe_with_vision_model(
            image, vision_model_id, Path(file_path).name, ocr_text
        )
        if described:
            return described

    if ocr_text.strip():
        return f"## Text in the image\n\n{ocr_text.strip()}\n"
    raise ValueError(
        "No text was found in this image. Choose a vision-capable model under "
        "Settings > Sources and connectors > Image sources to describe images "
        "without text."
    )
