"""
Publishing library items to the instance and copying them (ADR-044).

Agents, transformations, artifact types and podcast profiles keep their own
routers for creating and editing. This router adds what is the same for all
of them: who may see an item, publishing it to everyone (or taking it back)
and making a private copy of someone else's item. The rules are in
api/library_access.py.
"""

import re
from typing import Any, Awaitable, Callable, Dict, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import audit
from api.library_access import (
    KINDS,
    LibrarySharing,
    can_edit,
    can_publish,
    creator,
    mark_created,
    one_sharing,
    require_can_create,
    require_read,
    set_visibility,
)
from api.permissions import Principal, get_principal
from open_notebook.database.repository import repo_query
from open_notebook.exceptions import NotFoundError, PermissionDeniedError

router = APIRouter(tags=["shared-items"])

Kind = Literal[
    "agents",
    "transformations",
    "artifact-types",
    "episode-profiles",
    "speaker-profiles",
]


class VisibilityUpdate(BaseModel):
    visibility: Literal["private", "instance"]


class CopyResponse(BaseModel):
    id: str
    kind: str
    name: str
    sharing: LibrarySharing


def _table(kind: str) -> str:
    if kind not in KINDS:
        raise NotFoundError("Unknown kind of item")
    return KINDS[kind][0]


async def _taken(table: str, name: str) -> bool:
    rows = await repo_query(
        f"SELECT VALUE id FROM {table} WHERE name = $name LIMIT 1",  # nosec: table from KINDS
        {"name": name},
    )
    return bool(rows)


async def _free_name(table: str, base: str, joiner: str = " ") -> str:
    """``base`` + " (copy)" (or "-copy"), numbered until no item has the name."""
    suffix = "copy" if joiner != " " else "(copy)"
    candidate = f"{base}{joiner}{suffix}"
    n = 2
    while await _taken(table, candidate):
        candidate = (
            f"{base}{joiner}copy{joiner}{n}" if joiner != " " else f"{base} (copy {n})"
        )
        n += 1
    return candidate


# --- one copier per kind: returns (new id, new name) ----------------------------


async def _copy_transformation(item_id: str) -> tuple[str, str]:
    from open_notebook.domain.transformation import Transformation

    source = await Transformation.get(item_id)
    name = await _free_name("transformation", source.name)
    copy = Transformation(
        name=name,
        title=f"{source.title} (copy)",
        description=source.description,
        prompt=source.prompt,
        # A copy never runs on new sources by itself until its owner says so.
        apply_default=False,
        model_id=source.model_id,
    )
    await copy.save()
    return str(copy.id), name


async def _copy_artifact_type(item_id: str) -> tuple[str, str]:
    from open_notebook.domain.artifact import ArtifactType

    source = await ArtifactType.get(item_id)
    base = re.sub(r"[^a-z0-9_]", "_", source.name.lower())[:40] or "type"
    name = await _free_name("artifact_type", base, joiner="_")
    copy = ArtifactType(
        name=name,
        title=f"{source.title} (copy)"[:80],
        description=source.description,
        prompt=source.prompt,
        output_format=source.output_format,
        json_schema=source.json_schema,
        renderer=source.renderer,
        builtin=False,
        model_id=source.model_id,
    )
    await copy.save()
    return str(copy.id), name


async def _copy_profile(item_id: str, table: str) -> tuple[str, str]:
    from open_notebook.podcasts.models import EpisodeProfile, SpeakerProfile

    model: Any = EpisodeProfile if table == "episode_profile" else SpeakerProfile
    source = await model.get(item_id)
    name = await _free_name(table, source.name)
    data = source.model_dump(exclude={"id", "created", "updated"})
    data["name"] = name
    copy = model(**data)
    await copy.save()
    return str(copy.id), name


async def _copy_agent(item_id: str, principal: Principal) -> tuple[str, str]:
    from open_notebook.agents import store

    agent = await store.get_agent(item_id)
    # The exported form leaves out the notebooks the agent was limited to:
    # the copier may not be able to read them.
    row = await store.import_agent(
        store.export_agent(agent), created_by=principal.user_id
    )
    return str(row["id"]), str(row.get("name") or "")


async def _copy(kind: str, item_id: str, principal: Principal) -> tuple[str, str]:
    copiers: Dict[str, Callable[[], Awaitable[tuple[str, str]]]] = {
        "transformations": lambda: _copy_transformation(item_id),
        "artifact-types": lambda: _copy_artifact_type(item_id),
        "episode-profiles": lambda: _copy_profile(item_id, "episode_profile"),
        "speaker-profiles": lambda: _copy_profile(item_id, "speaker_profile"),
        "agents": lambda: _copy_agent(item_id, principal),
    }
    return await copiers[kind]()


# --- routes -------------------------------------------------------------------------


@router.get("/shared-items/{kind}/{item_id}", response_model=LibrarySharing)
async def get_sharing(
    kind: Kind, item_id: str, principal: Principal = Depends(get_principal)
):
    """How an item is shared, and what the caller may do with it."""
    return await one_sharing(principal, _table(kind), item_id)


@router.put("/shared-items/{kind}/{item_id}/visibility", response_model=LibrarySharing)
async def update_visibility(
    kind: Kind,
    item_id: str,
    body: VisibilityUpdate,
    principal: Principal = Depends(get_principal),
):
    """Publish an item to everyone on the instance, or make it private again."""
    table = _table(kind)
    row = await require_read(principal, table, item_id)
    if not can_publish(principal, row):
        raise PermissionDeniedError("Only the owner of this item can share it.")
    if body.visibility == "instance" and not can_edit(principal, row):
        # Admins may take someone's item off the instance, never publish it.
        raise PermissionDeniedError("Only the owner of this item can share it.")
    await set_visibility(str(row["id"]), body.visibility)
    await audit.record(
        "library.publish" if body.visibility == "instance" else "library.unpublish",
        principal=principal,
        target=str(row["id"]),
        detail={"kind": kind},
    )
    return await one_sharing(principal, table, str(row["id"]))


@router.post(
    "/shared-items/{kind}/{item_id}/copy", response_model=CopyResponse, status_code=201
)
async def copy_item(kind: Kind, item_id: str, principal: Principal = Depends(creator)):
    """A private copy of an item the caller can see, owned by the caller."""
    table = _table(kind)
    row = await require_read(principal, table, item_id)
    require_can_create(principal)
    new_id, name = await _copy(kind, str(row["id"]), principal)
    await mark_created(new_id, principal, "private", copied_from=str(row["id"]))
    return CopyResponse(
        id=new_id,
        kind=kind,
        name=name,
        sharing=await one_sharing(principal, table, new_id),
    )
