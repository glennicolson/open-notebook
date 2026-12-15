"""Chat model routing settings and preview, and per-model image-input overrides."""

from typing import Dict, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.permissions import require_admin
from open_notebook.chat import routing, vision
from open_notebook.exceptions import InvalidInputError

router = APIRouter()

MAX_VISION_OVERRIDES = 500


class RoutingSettingsResponse(BaseModel):
    enabled: bool = False
    fast_model: Optional[str] = None
    strong_model: Optional[str] = None
    classifier: Literal["rules", "llm"] = "rules"
    classifier_model: Optional[str] = None


class RoutingSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    fast_model: Optional[str] = Field(None, max_length=200)
    strong_model: Optional[str] = Field(None, max_length=200)
    classifier: Optional[Literal["rules", "llm"]] = None
    classifier_model: Optional[str] = Field(None, max_length=200)


class RoutePreviewRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=20_000)
    history_turns: int = Field(0, ge=0, le=10_000)
    context_tokens: int = Field(0, ge=0, le=10_000_000)
    has_images: bool = False


class RoutePreviewResponse(BaseModel):
    enabled: bool = Field(..., description="Whether routing is on for real chats")
    decision: Optional[routing.RouteDecision] = Field(
        None,
        description=(
            "What routing would choose, even while it is off. None when no "
            "fast or strong model is set (or neither exists any more)."
        ),
    )


class VisionOverridesBody(BaseModel):
    models: Dict[str, bool] = Field(default_factory=dict)


class VisionSupportResponse(BaseModel):
    model_id: Optional[str] = None
    supports_vision: Optional[bool] = None
    source: Literal["override", "name", "unknown"] = "unknown"


def _settings_response(settings: routing.RoutingSettings) -> RoutingSettingsResponse:
    classifier = settings.classifier if settings.classifier == "llm" else "rules"
    return RoutingSettingsResponse(
        enabled=bool(settings.enabled),
        fast_model=settings.fast_model or None,
        strong_model=settings.strong_model or None,
        classifier=classifier,
        classifier_model=settings.classifier_model or None,
    )


async def _require_language_models(ids: Dict[str, Optional[str]]) -> None:
    """Every non-empty id must be an existing language model."""
    wanted = [value for value in ids.values() if value]
    found = await routing.language_models_by_id(wanted)
    for label, value in ids.items():
        if value and value not in found:
            raise InvalidInputError(
                f"The {label} '{value}' is not an existing language model"
            )


@router.get("/chat/routing", response_model=RoutingSettingsResponse)
async def get_chat_routing():
    return _settings_response(await routing.load_routing_settings())


@router.put(
    "/chat/routing",
    dependencies=[Depends(require_admin)],
    response_model=RoutingSettingsResponse,
)
async def update_chat_routing(body: RoutingSettingsUpdate):
    settings = await routing.load_routing_settings()
    sent = body.model_fields_set
    changes: Dict[str, Optional[str]] = {}
    for name in ("fast_model", "strong_model", "classifier_model"):
        if name in sent:
            changes[name] = (getattr(body, name) or "").strip() or None
    await _require_language_models(
        {
            "fast model": changes.get("fast_model"),
            "strong model": changes.get("strong_model"),
            "classifier model": changes.get("classifier_model"),
        }
    )
    for name, value in changes.items():
        setattr(settings, name, value)
    if "classifier" in sent and body.classifier is not None:
        settings.classifier = body.classifier
    if "enabled" in sent and body.enabled is not None:
        settings.enabled = body.enabled
    if settings.enabled and not settings.fast_model and not settings.strong_model:
        raise InvalidInputError(
            "Choose a fast model and a strong model before turning routing on"
        )
    await settings.update()
    return _settings_response(settings)


@router.post("/chat/routing/preview", response_model=RoutePreviewResponse)
async def preview_chat_routing(body: RoutePreviewRequest):
    """Show what the router would choose for a question ("test the router")."""
    settings = await routing.load_routing_settings()
    # A plain copy: changing the RecordModel singleton would turn routing on.
    trial = routing.RoutingConfig.from_settings(settings, enabled=True)
    decision = await routing.route(
        body.question,
        history_turns=body.history_turns,
        context_tokens=body.context_tokens,
        has_images=body.has_images,
        settings=trial,
    )
    return RoutePreviewResponse(enabled=bool(settings.enabled), decision=decision)


@router.get("/chat/vision-overrides", response_model=VisionOverridesBody)
async def get_vision_overrides():
    return VisionOverridesBody(models=await vision.load_vision_overrides())


@router.put(
    "/chat/vision-overrides",
    dependencies=[Depends(require_admin)],
    response_model=VisionOverridesBody,
)
async def update_vision_overrides(body: VisionOverridesBody):
    """Replace the overrides. A model left out goes back to the name rules."""
    if len(body.models) > MAX_VISION_OVERRIDES:
        raise InvalidInputError(
            f"At most {MAX_VISION_OVERRIDES} model overrides can be stored"
        )
    found = await routing.language_models_by_id(list(body.models))
    unknown = [model_id for model_id in body.models if model_id not in found]
    if unknown:
        raise InvalidInputError(
            "Not an existing language model: " + ", ".join(unknown[:5])
        )
    return VisionOverridesBody(models=await vision.save_vision_overrides(body.models))


@router.get("/chat/vision-support", response_model=VisionSupportResponse)
async def get_vision_support(
    model_id: Optional[str] = Query(
        None, max_length=200, description="Model id; the default chat model if empty"
    ),
):
    """Whether a model takes images: true, false or null (unknown)."""
    return VisionSupportResponse(**await vision.vision_support(model_id or None))
