from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel, Field

from api.library_access import (
    LibrarySharing,
    creator,
    mark_created,
    one_sharing,
    require_can_create,
    require_delete,
    require_edit,
    require_read,
    visible_with_sharing,
)
from api.permissions import Principal, get_principal
from open_notebook.ai.models import Model
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import (
    ConfigurationError,
    InvalidInputError,
    OpenNotebookError,
    as_name_conflict,
    name_conflict,
)
from open_notebook.podcasts.models import SpeakerProfile

router = APIRouter()


class SpeakerProfileResponse(BaseModel):
    id: str
    name: str
    description: str
    voice_model: Optional[str] = None
    speakers: List[Dict[str, Any]]
    sharing: Optional[LibrarySharing] = None


async def _speaker_profile_named(name: str, exclude_id: Optional[str] = None) -> bool:
    """Whether a speaker profile already holds this name.

    Pre-checks the unique index the way models.py does before creating a model,
    so the 409 does not depend on the SurrealDB driver passing the rejection
    message back intact. `exclude_id` leaves a profile's own name alone when it
    is renamed to itself.
    """
    rows = await repo_query(
        "SELECT id FROM speaker_profile WHERE name = $name LIMIT 1", {"name": name}
    )
    for row in rows or []:
        if exclude_id is None or str(row.get("id", "")) != exclude_id:
            return True
    return False


def _profile_to_response(
    profile: SpeakerProfile, sharing: Optional[LibrarySharing] = None
) -> SpeakerProfileResponse:
    return SpeakerProfileResponse(
        id=str(profile.id),
        name=profile.name,
        description=profile.description or "",
        voice_model=profile.voice_model,
        speakers=profile.speakers,
        sharing=sharing,
    )


async def _respond(
    principal: Principal, profile: SpeakerProfile
) -> SpeakerProfileResponse:
    return _profile_to_response(
        profile, await one_sharing(principal, "speaker_profile", str(profile.id))
    )


@router.get("/speaker-profiles", response_model=List[SpeakerProfileResponse])
async def list_speaker_profiles(principal: Principal = Depends(get_principal)):
    """The caller's own speaker profiles and those shared with the instance."""
    try:
        profiles = await SpeakerProfile.get_all(order_by="name asc")
        sharing = await visible_with_sharing(
            principal, "speaker_profile", [str(p.id) for p in profiles]
        )
        return [
            _profile_to_response(p, sharing[str(p.id)])
            for p in profiles
            if str(p.id) in sharing
        ]
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch speaker profiles: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch speaker profiles")


@router.get("/speaker-profiles/{profile_name}", response_model=SpeakerProfileResponse)
async def get_speaker_profile(
    profile_name: str, principal: Principal = Depends(get_principal)
):
    """Get a specific speaker profile by name"""
    try:
        profile = await SpeakerProfile.get_by_name(profile_name)

        if not profile:
            raise HTTPException(
                status_code=404, detail=f"Speaker profile '{profile_name}' not found"
            )

        return await _respond(principal, profile)

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch speaker profile '{profile_name}': {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch speaker profile")


class SpeakerProfileCreate(BaseModel):
    name: str = Field(..., description="Unique profile name")
    description: str = Field("", description="Profile description")
    voice_model: Optional[str] = Field(None, description="Model record ID for TTS")
    speakers: List[Dict[str, Any]] = Field(
        ..., description="Array of speaker configurations"
    )
    visibility: Optional[Literal["private", "instance"]] = Field(
        None, description="New profiles only: private (default) or the instance"
    )


async def _validate_voice_models(
    voice_model: Optional[str], speakers: List[Dict[str, Any]]
) -> None:
    for model_id in [voice_model, *(s.get("voice_model") for s in speakers)]:
        if model_id is None:
            continue
        if (
            not isinstance(model_id, str)
            or not model_id.startswith("model:")
            or not model_id[len("model:") :]
        ):
            raise InvalidInputError(f"Invalid voice model id: {model_id}")
        try:
            ensure_record_id(model_id)
        except Exception:
            raise InvalidInputError(f"Invalid voice model id: {model_id}")
        model = await Model.get(model_id)
        if model.type != "text_to_speech":
            raise ConfigurationError("voice_model must be a text-to-speech model")


@router.post(
    "/speaker-profiles",
    response_model=SpeakerProfileResponse,
)
async def create_speaker_profile(
    profile_data: SpeakerProfileCreate, principal: Principal = Depends(creator)
):
    """Create a speaker profile, private to its creator unless published."""
    try:
        require_can_create(principal)
        await _validate_voice_models(profile_data.voice_model, profile_data.speakers)
        if await _speaker_profile_named(profile_data.name):
            raise name_conflict("speaker profile", profile_data.name)
        profile = SpeakerProfile(
            name=profile_data.name,
            description=profile_data.description,
            voice_model=profile_data.voice_model,
            speakers=profile_data.speakers,
        )

        await profile.save()
        await mark_created(str(profile.id), principal, profile_data.visibility)
        return await _respond(principal, profile)

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        conflict = as_name_conflict(e, "speaker profile", profile_data.name)
        if conflict is not None:
            raise conflict from e
        logger.error(f"Failed to create speaker profile: {e}")
        raise HTTPException(status_code=500, detail="Failed to create speaker profile")


@router.put(
    "/speaker-profiles/{profile_id}",
    response_model=SpeakerProfileResponse,
)
async def update_speaker_profile(
    profile_id: str,
    profile_data: SpeakerProfileCreate,
    principal: Principal = Depends(get_principal),
):
    """Update a speaker profile (its owner; admins for the instance's own)."""
    try:
        await require_edit(principal, "speaker_profile", profile_id)
        profile = await SpeakerProfile.get(profile_id)

        if not profile:
            raise HTTPException(
                status_code=404, detail=f"Speaker profile '{profile_id}' not found"
            )

        await _validate_voice_models(profile_data.voice_model, profile_data.speakers)
        update_data = profile_data.model_dump(
            exclude_unset=True, exclude={"visibility"}
        )
        if "name" in update_data and await _speaker_profile_named(
            update_data["name"], str(profile.id)
        ):
            raise name_conflict("speaker profile", update_data["name"])
        for field, value in update_data.items():
            setattr(profile, field, value)

        await profile.save()
        return await _respond(principal, profile)

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        conflict = as_name_conflict(e, "speaker profile", profile_data.name)
        if conflict is not None:
            raise conflict from e
        logger.error(f"Failed to update speaker profile: {e}")
        raise HTTPException(status_code=500, detail="Failed to update speaker profile")


@router.delete("/speaker-profiles/{profile_id}")
async def delete_speaker_profile(
    profile_id: str, principal: Principal = Depends(get_principal)
):
    """Delete a speaker profile (its owner; admins may remove any)"""
    try:
        await require_delete(principal, "speaker_profile", profile_id)
        profile = await SpeakerProfile.get(profile_id)

        if not profile:
            raise HTTPException(
                status_code=404, detail=f"Speaker profile '{profile_id}' not found"
            )

        await profile.delete()

        return {"message": "Speaker profile deleted successfully"}

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Failed to delete speaker profile: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete speaker profile")


@router.post(
    "/speaker-profiles/{profile_id}/duplicate",
    response_model=SpeakerProfileResponse,
)
async def duplicate_speaker_profile(
    profile_id: str, principal: Principal = Depends(get_principal)
):
    """A private copy of a speaker profile the caller can see, owned by them."""
    try:
        await require_read(principal, "speaker_profile", profile_id)
        require_can_create(principal)
        original = await SpeakerProfile.get(profile_id)

        if not original:
            raise HTTPException(
                status_code=404, detail=f"Speaker profile '{profile_id}' not found"
            )

        await _validate_voice_models(original.voice_model, original.speakers)
        duplicate = SpeakerProfile(
            name=f"{original.name} - Copy",
            description=original.description,
            voice_model=original.voice_model,
            speakers=original.speakers,
        )

        await duplicate.save()
        await mark_created(
            str(duplicate.id), principal, "private", copied_from=str(original.id)
        )
        return await _respond(principal, duplicate)

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Failed to duplicate speaker profile: {e}")
        raise HTTPException(
            status_code=500, detail="Failed to duplicate speaker profile"
        )
