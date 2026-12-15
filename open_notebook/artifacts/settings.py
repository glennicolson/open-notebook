"""Studio output settings: image defaults and the code-run sandbox switch."""

from typing import ClassVar, Literal, Optional

from pydantic import Field

from open_notebook.domain.base import RecordModel


class OutputSettings(RecordModel):
    record_id: ClassVar[str] = "open_notebook:output_settings"
    sandbox_enabled: Optional[bool] = Field(
        False,
        description=(
            "Run AI-written Python for data analysis in a locked-down Docker "
            "container. Off by default (docs/5-CONFIGURATION/security.md)."
        ),
    )
    image_size: Optional[Literal["1024x1024", "1536x1024", "1024x1536"]] = Field(
        "1024x1024", description="Default size of generated images"
    )
    image_quality: Optional[Literal["auto", "low", "medium", "high"]] = Field(
        "auto", description="Default quality of generated images"
    )


async def load_output_settings() -> OutputSettings:
    """Fresh values from the database (RecordModel caches per process)."""
    return await OutputSettings.get_instance(force_reload=True)
