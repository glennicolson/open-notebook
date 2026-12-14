"""Sources API, split by concern.

- ``duplicates``: the pre-creation duplicate probe
- ``crud``: list, read, update, delete
- ``creation``: form parsing and the two creation paths
- ``files``: upload storage, the file-type pre-flight check, download
- ``processing``: status and retry
- ``insights``: insights of a source

``router`` carries every route; ``api/main.py`` mounts it under ``/api``.
"""

from fastapi import APIRouter

from api.command_service import CommandService
from api.routers.sources import (
    creation,
    crud,
    duplicates,
    files,
    insights,
    processing,
)
from api.routers.sources._shared import (
    _source_to_response,
    _truncate_error,
    _with_truncated_error,
)
from api.routers.sources.creation import (
    create_source,
    create_source_json,
    parse_source_form_data,
)
from api.routers.sources.duplicates import find_duplicate_sources
from api.routers.sources.files import (
    _assert_file_supported,
    _is_source_file_available,
    _resolve_source_file,
    generate_unique_filename,
    save_uploaded_file,
)
from open_notebook.domain.notebook import Notebook, Source
from open_notebook.domain.transformation import Transformation
from open_notebook.utils.source_dedup import (
    content_hash,
    normalize_filename,
    normalize_source_url,
)

router = APIRouter()
router.include_router(duplicates.router)
router.include_router(crud.router)
router.include_router(creation.router)
router.include_router(files.router)
router.include_router(processing.router)
router.include_router(insights.router)

# Names the single-module router exposed. Other modules and the tests import
# them from here, and patch the domain classes through this namespace
# (``api.routers.sources.Source.get``).
__all__ = [
    "CommandService",
    "Notebook",
    "Source",
    "Transformation",
    "_assert_file_supported",
    "_is_source_file_available",
    "_resolve_source_file",
    "_source_to_response",
    "_truncate_error",
    "_with_truncated_error",
    "content_hash",
    "create_source",
    "create_source_json",
    "find_duplicate_sources",
    "generate_unique_filename",
    "normalize_filename",
    "normalize_source_url",
    "parse_source_form_data",
    "router",
    "save_uploaded_file",
]
