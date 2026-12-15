"""Shareable bundles of prompts and profiles (ADR-041).

A bundle is one JSON document holding custom transformations, Studio artifact
types, podcast speaker profiles and episode profiles, so people can share
them the way AnythingLLM's Community Hub shares agents and prompts, without a
hub: the file is passed around however people like and imported here.

What travels and what does not:

- prompts, titles, descriptions, schemas, speaker personas and episode
  settings travel as they are;
- models do not: a record id means nothing on another install. Each model
  reference is exported as a *hint* (provider, model name, type) and, on
  import, matched to a model of this install with the same provider, name
  and type, or left empty for the user to choose;
- an episode profile names its speaker profile by name;
- imported transformations never run by default (``apply_default`` is off),
  so a shared prompt does not silently run on every new source.

Custom agents travel too (``agents``): each item is the ``agent`` object of
the agents feature's own JSON export (``open_notebook.agents.store.
export_agent``) plus a ``model_hint``. Notebook scopes stay behind, and the
model is matched like any other. Other kinds can be added with
``register_kind``.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.exceptions import InvalidInputError

BUNDLE_FORMAT = "open-notebook-bundle"
BUNDLE_VERSION = 1
MAX_BUNDLE_BYTES = 2 * 1024 * 1024
MAX_ITEMS_PER_KIND = 200
MAX_PROMPT_CHARS = 20_000
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,79}$")
ARTIFACT_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
# Agent names are free text (the Agents page allows any name up to 80).
AGENT_NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")

ConflictPolicy = Literal["skip", "replace", "rename"]


@dataclass
class Kind:
    key: str
    table: str
    export: Callable[[Optional[List[str]]], Awaitable[List[Dict[str, Any]]]]
    validate: Callable[[Dict[str, Any]], Dict[str, Any]]
    save: Callable[[Dict[str, Any], Optional[str]], Awaitable[str]]
    name_field: str = "name"
    name_pattern: "re.Pattern[str]" = NAME_RE


KINDS: Dict[str, Kind] = {}


def register_kind(kind: Kind) -> None:
    KINDS[kind.key] = kind


# --- model hints -------------------------------------------------------------


async def _model_hints(ids: List[Any]) -> Dict[str, Dict[str, str]]:
    clean = [str(i) for i in ids if i and str(i).startswith("model:")]
    if not clean:
        return {}
    rows = await repo_query(
        "SELECT id, name, provider, type FROM model WHERE id INSIDE $ids",
        {"ids": [ensure_record_id(i) for i in dict.fromkeys(clean)]},
    )
    return {
        str(r["id"]): {
            "provider": str(r.get("provider") or ""),
            "name": str(r.get("name") or ""),
            "type": str(r.get("type") or ""),
        }
        for r in rows
    }


async def _match_model(hint: Any) -> Optional[str]:
    if not isinstance(hint, dict) or not hint.get("name") or not hint.get("provider"):
        return None
    rows = await repo_query(
        "SELECT VALUE id FROM model WHERE provider = $provider AND name = $name "
        "AND ($type = NONE OR type = $type) LIMIT 1",
        {
            "provider": str(hint["provider"]),
            "name": str(hint["name"]),
            "type": str(hint.get("type")) if hint.get("type") else None,
        },
    )
    return str(rows[0]) if rows else None


def _text(item: Dict[str, Any], key: str, limit: int, required: bool = False) -> str:
    value = item.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise InvalidInputError(f"'{key}' must be text")
    if "\x00" in value:
        raise InvalidInputError(f"'{key}' contains a NUL character")
    if required and not value.strip():
        raise InvalidInputError(f"'{key}' is required")
    if len(value) > limit:
        raise InvalidInputError(f"'{key}' is longer than {limit} characters")
    return value


def _name(item: Dict[str, Any], pattern: "re.Pattern[str]" = NAME_RE) -> str:
    name = _text(item, "name", 80, required=True).strip()
    if not pattern.fullmatch(name):
        raise InvalidInputError(f"Invalid name: {name!r}")
    return name


def _selected(
    rows: List[Dict[str, Any]], ids: Optional[List[str]]
) -> List[Dict[str, Any]]:
    if ids is None:
        return rows
    wanted = set(ids)
    return [r for r in rows if str(r["id"]) in wanted]


# --- transformations -----------------------------------------------------------


async def _export_transformations(ids: Optional[List[str]]) -> List[Dict[str, Any]]:
    rows = _selected(
        await repo_query("SELECT * FROM transformation ORDER BY name"), ids
    )
    hints = await _model_hints([r.get("model_id") for r in rows])
    return [
        {
            "name": r.get("name") or "",
            "title": r.get("title") or "",
            "description": r.get("description") or "",
            "prompt": r.get("prompt") or "",
            "model_hint": hints.get(str(r.get("model_id"))),
        }
        for r in rows
    ]


def _validate_transformation(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": _name(item),
        "title": _text(item, "title", 200, required=True),
        "description": _text(item, "description", 2000),
        "prompt": _text(item, "prompt", MAX_PROMPT_CHARS, required=True),
        "model_hint": item.get("model_hint"),
    }


async def _save_transformation(item: Dict[str, Any], existing: Optional[str]) -> str:
    from open_notebook.domain.transformation import Transformation

    model_id = await _match_model(item.get("model_hint"))
    if existing:
        record = await Transformation.get(existing)
        record.title, record.description = item["title"], item["description"]
        record.prompt, record.model_id = item["prompt"], model_id
    else:
        record = Transformation(
            name=item["name"],
            title=item["title"],
            description=item["description"],
            prompt=item["prompt"],
            apply_default=False,
            model_id=model_id,
        )
    await record.save()
    return str(record.id)


# --- artifact types ----------------------------------------------------------------


async def _export_artifact_types(ids: Optional[List[str]]) -> List[Dict[str, Any]]:
    rows = _selected(await repo_query("SELECT * FROM artifact_type ORDER BY name"), ids)
    if ids is None:
        rows = [r for r in rows if not r.get("builtin")]
    hints = await _model_hints([r.get("model_id") for r in rows])
    result = []
    for r in rows:
        schema = r.get("json_schema")
        result.append(
            {
                "name": r.get("name") or "",
                "title": r.get("title") or "",
                "description": r.get("description") or "",
                "prompt": r.get("prompt") or "",
                "output_format": r.get("output_format") or "markdown",
                "renderer": r.get("renderer") or "",
                "json_schema": json.loads(schema)
                if isinstance(schema, str) and schema
                else None,
                "model_hint": hints.get(str(r.get("model_id"))),
            }
        )
    return result


def _validate_artifact_type(item: Dict[str, Any]) -> Dict[str, Any]:
    from open_notebook.artifacts.validation import check_type_definition

    output_format = item.get("output_format")
    if output_format not in ("markdown", "mermaid", "json"):
        raise InvalidInputError("output_format must be markdown, mermaid or json")
    renderer = _text(item, "renderer", 40, required=True)
    schema = item.get("json_schema")
    if schema is not None and not isinstance(schema, dict):
        raise InvalidInputError("json_schema must be an object")
    if output_format != "json":
        schema = None
    check_type_definition(output_format, renderer, schema)
    return {
        "name": _name(item, ARTIFACT_NAME_RE),
        "title": _text(item, "title", 80, required=True),
        "description": _text(item, "description", 400),
        "prompt": _text(item, "prompt", MAX_PROMPT_CHARS, required=True),
        "output_format": output_format,
        "renderer": renderer,
        "json_schema": schema,
        "model_hint": item.get("model_hint"),
    }


async def _save_artifact_type(item: Dict[str, Any], existing: Optional[str]) -> str:
    from open_notebook.domain.artifact import ArtifactType

    model_id = await _match_model(item.get("model_hint"))
    schema = json.dumps(item["json_schema"]) if item["json_schema"] else None
    fields = {
        "title": item["title"],
        "description": item["description"],
        "prompt": item["prompt"],
        "output_format": item["output_format"],
        "renderer": item["renderer"],
        "json_schema": schema,
        "model_id": model_id,
    }
    if existing:
        record = await ArtifactType.get(existing)
        if record.builtin:
            raise InvalidInputError("Built-in artifact types cannot be replaced")
        for key, value in fields.items():
            setattr(record, key, value)
    else:
        record = ArtifactType(name=item["name"], builtin=False, **fields)
    await record.save()
    return str(record.id)


# --- speaker profiles ----------------------------------------------------------------

SPEAKER_FIELDS = ("name", "voice_id", "backstory", "personality")


async def _export_speaker_profiles(ids: Optional[List[str]]) -> List[Dict[str, Any]]:
    rows = _selected(
        await repo_query("SELECT * FROM speaker_profile ORDER BY name"), ids
    )
    model_ids: List[Any] = []
    for r in rows:
        model_ids.append(r.get("voice_model"))
        model_ids.extend(s.get("voice_model") for s in r.get("speakers") or [])
    hints = await _model_hints(model_ids)
    result = []
    for r in rows:
        speakers = []
        for s in r.get("speakers") or []:
            speaker = {k: s.get(k) for k in SPEAKER_FIELDS if k in s}
            for extra in ("instructions", "language"):
                if s.get(extra):
                    speaker[extra] = s[extra]
            if s.get("voice_model"):
                speaker["voice_model_hint"] = hints.get(str(s["voice_model"]))
            speakers.append(speaker)
        result.append(
            {
                "name": r.get("name") or "",
                "description": r.get("description") or "",
                "voice_model_hint": hints.get(str(r.get("voice_model"))),
                "speakers": speakers,
            }
        )
    return result


def _validate_speaker_profile(item: Dict[str, Any]) -> Dict[str, Any]:
    speakers = item.get("speakers")
    if not isinstance(speakers, list) or not 1 <= len(speakers) <= 4:
        raise InvalidInputError("A speaker profile needs 1 to 4 speakers")
    clean = []
    for speaker in speakers:
        if not isinstance(speaker, dict):
            raise InvalidInputError("Each speaker must be an object")
        entry: Dict[str, Any] = {
            k: _text(speaker, k, 4000, required=True) for k in SPEAKER_FIELDS
        }
        for extra in ("instructions", "language"):
            if speaker.get(extra):
                entry[extra] = _text(speaker, extra, 4000)
        entry["voice_model_hint"] = speaker.get("voice_model_hint")
        clean.append(entry)
    return {
        "name": _name(item),
        "description": _text(item, "description", 2000),
        "voice_model_hint": item.get("voice_model_hint"),
        "speakers": clean,
    }


async def _save_speaker_profile(item: Dict[str, Any], existing: Optional[str]) -> str:
    from open_notebook.podcasts.models import SpeakerProfile

    speakers = []
    for speaker in item["speakers"]:
        entry = {k: v for k, v in speaker.items() if k != "voice_model_hint"}
        model = await _match_model(speaker.get("voice_model_hint"))
        if model:
            entry["voice_model"] = model
        speakers.append(entry)
    voice_model = await _match_model(item.get("voice_model_hint"))
    if existing:
        record = await SpeakerProfile.get(existing)
        record.description = item["description"] or None
        record.speakers = speakers
        record.voice_model = voice_model
    else:
        record = SpeakerProfile(
            name=item["name"],
            description=item["description"] or None,
            voice_model=voice_model,
            speakers=speakers,
        )
    await record.save()
    return str(record.id)


# --- episode profiles ----------------------------------------------------------------


async def _export_episode_profiles(ids: Optional[List[str]]) -> List[Dict[str, Any]]:
    rows = _selected(
        await repo_query("SELECT * FROM episode_profile ORDER BY name"), ids
    )
    hints = await _model_hints(
        [r.get("outline_llm") for r in rows] + [r.get("transcript_llm") for r in rows]
    )
    speaker_ids = [str(r["speaker_config"]) for r in rows if r.get("speaker_config")]
    names: Dict[str, str] = {}
    if speaker_ids:
        for row in await repo_query(
            "SELECT id, name FROM speaker_profile WHERE id INSIDE $ids",
            {"ids": [ensure_record_id(i) for i in speaker_ids]},
        ):
            names[str(row["id"])] = str(row.get("name") or "")
    return [
        {
            "name": r.get("name") or "",
            "description": r.get("description") or "",
            "speaker_profile": names.get(str(r.get("speaker_config"))),
            "outline_model_hint": hints.get(str(r.get("outline_llm"))),
            "transcript_model_hint": hints.get(str(r.get("transcript_llm"))),
            "language": r.get("language"),
            "default_briefing": r.get("default_briefing") or "",
            "num_segments": int(r.get("num_segments") or 5),
            "max_tokens": r.get("max_tokens"),
            "format": r.get("format"),
        }
        for r in rows
    ]


def _validate_episode_profile(item: Dict[str, Any]) -> Dict[str, Any]:
    from open_notebook.podcasts.formats import PODCAST_FORMATS

    segments = item.get("num_segments", 5)
    if not isinstance(segments, int) or not 1 <= segments <= 20:
        raise InvalidInputError("num_segments must be a whole number from 1 to 20")
    max_tokens = item.get("max_tokens")
    if max_tokens is not None and (not isinstance(max_tokens, int) or max_tokens <= 0):
        raise InvalidInputError("max_tokens must be a positive whole number")
    fmt = item.get("format") or None
    if fmt is not None and fmt not in PODCAST_FORMATS:
        raise InvalidInputError(f"Unknown podcast format {fmt!r}")
    speaker = item.get("speaker_profile")
    if speaker is not None and not isinstance(speaker, str):
        raise InvalidInputError("speaker_profile must be a profile name")
    language = item.get("language")
    if language is not None and (not isinstance(language, str) or len(language) > 20):
        raise InvalidInputError("language must be a locale code like en-US")
    return {
        "name": _name(item),
        "description": _text(item, "description", 2000),
        "speaker_profile": speaker,
        "outline_model_hint": item.get("outline_model_hint"),
        "transcript_model_hint": item.get("transcript_model_hint"),
        "language": language or None,
        "default_briefing": _text(
            item, "default_briefing", MAX_PROMPT_CHARS, required=True
        ),
        "num_segments": segments,
        "max_tokens": max_tokens,
        "format": fmt,
    }


async def _save_episode_profile(item: Dict[str, Any], existing: Optional[str]) -> str:
    from open_notebook.podcasts.models import EpisodeProfile, SpeakerProfile

    speaker_id: Optional[str] = None
    if item.get("speaker_profile"):
        speaker = await SpeakerProfile.get_by_name(item["speaker_profile"])
        speaker_id = str(speaker.id) if speaker else None
    fields = {
        "description": item["description"] or None,
        "speaker_config": speaker_id,
        "outline_llm": await _match_model(item.get("outline_model_hint")),
        "transcript_llm": await _match_model(item.get("transcript_model_hint")),
        "language": item["language"],
        "default_briefing": item["default_briefing"],
        "num_segments": item["num_segments"],
        "max_tokens": item["max_tokens"],
        "format": item["format"],
    }
    if existing:
        record = await EpisodeProfile.get(existing)
        for key, value in fields.items():
            setattr(record, key, value)
    else:
        record = EpisodeProfile(name=item["name"], **fields)
    await record.save()
    return str(record.id)


# --- custom agents -----------------------------------------------------------------

AGENT_EXPORT_FIELDS = (
    "name",
    "description",
    "instructions",
    "allowed_tools",
    "max_steps",
)


async def _export_agents(ids: Optional[List[str]]) -> List[Dict[str, Any]]:
    from open_notebook.agents.store import export_agent

    rows = _selected(await repo_query("SELECT * FROM agent ORDER BY name"), ids)
    hints = await _model_hints([r.get("model_id") for r in rows])
    result = []
    for r in rows:
        item = dict(export_agent(r)["agent"])
        # A record id means nothing on another install: the hint travels.
        item.pop("model_id", None)
        item["model_hint"] = hints.get(str(r.get("model_id")))
        result.append(item)
    return result


def _validate_agent(item: Dict[str, Any]) -> Dict[str, Any]:
    from open_notebook.agents.store import clean_agent

    name = _text(item, "name", 80, required=True).strip()
    if not AGENT_NAME_RE.fullmatch(name):
        raise InvalidInputError(f"Invalid name: {name!r}")
    tools = item.get("allowed_tools") or []
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        raise InvalidInputError("allowed_tools must be a list of tool names")
    steps = item.get("max_steps", 8)
    if not isinstance(steps, int) or isinstance(steps, bool):
        raise InvalidInputError("max_steps must be a whole number")
    clean = clean_agent(
        {
            "name": name,
            "description": _text(item, "description", 500),
            "instructions": _text(item, "instructions", MAX_PROMPT_CHARS),
            "allowed_tools": tools,
            "max_steps": steps,
        }
    )
    model_id = item.get("model_id")
    return {
        **{key: clean[key] for key in AGENT_EXPORT_FIELDS},
        "model_hint": item.get("model_hint"),
        "model_id": str(model_id) if isinstance(model_id, str) else None,
    }


async def _agent_model(item: Dict[str, Any]) -> Optional[str]:
    matched = await _match_model(item.get("model_hint"))
    if matched:
        return matched
    model_id = item.get("model_id")
    if model_id and str(model_id).startswith("model:"):
        # An export from this same install (the agents page's own format).
        rows = await repo_query(
            "SELECT id FROM $id", {"id": ensure_record_id(model_id)}
        )
        if rows:
            return str(model_id)
    return None


async def _save_agent(item: Dict[str, Any], existing: Optional[str]) -> str:
    from open_notebook.agents import store

    data = {key: item[key] for key in AGENT_EXPORT_FIELDS}
    data["model_id"] = await _agent_model(item)
    if existing:
        # Keeps the agent's notebook scope on this install.
        row = await store.update_agent(existing, data)
    else:
        row = await store.create_agent({**data, "notebook_ids": []})
    return str(row["id"])


register_kind(
    Kind(
        "transformations",
        "transformation",
        _export_transformations,
        _validate_transformation,
        _save_transformation,
    )
)
register_kind(
    Kind(
        "artifact_types",
        "artifact_type",
        _export_artifact_types,
        _validate_artifact_type,
        _save_artifact_type,
    )
)
# Speakers before episodes: an episode profile names its speaker profile.
register_kind(
    Kind(
        "speaker_profiles",
        "speaker_profile",
        _export_speaker_profiles,
        _validate_speaker_profile,
        _save_speaker_profile,
    )
)
register_kind(
    Kind(
        "episode_profiles",
        "episode_profile",
        _export_episode_profiles,
        _validate_episode_profile,
        _save_episode_profile,
    )
)
register_kind(
    Kind(
        "agents",
        "agent",
        _export_agents,
        _validate_agent,
        _save_agent,
        name_pattern=AGENT_NAME_RE,
    )
)


# --- catalog, export, preview, import ---------------------------------------------


async def catalog() -> Dict[str, List[Dict[str, Any]]]:
    """What can be exported, per kind: id, name and title."""
    result: Dict[str, List[Dict[str, Any]]] = {}
    for kind in KINDS.values():
        rows = await repo_query(f"SELECT * FROM {kind.table} ORDER BY name")
        result[kind.key] = [
            {
                "id": str(r["id"]),
                "name": str(r.get("name") or ""),
                "title": str(r.get("title") or r.get("name") or ""),
                "builtin": bool(r.get("builtin")),
            }
            for r in rows
        ]
    return result


async def export_bundle(
    name: str,
    description: str = "",
    selection: Optional[Dict[str, List[str]]] = None,
) -> Dict[str, Any]:
    """Build a bundle. `selection` maps kinds to record ids; None = everything."""
    items: Dict[str, List[Dict[str, Any]]] = {}
    for key, kind in KINDS.items():
        if selection is not None and key not in selection:
            continue
        ids = None if selection is None else list(selection[key])
        exported = await kind.export(ids)
        if exported:
            items[key] = exported
    return {
        "format": BUNDLE_FORMAT,
        "version": BUNDLE_VERSION,
        "name": (name or "").strip()[:120] or "Open Notebook bundle",
        "description": (description or "").strip()[:2000],
        "exported_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "items": items,
    }


def parse_bundle(bundle: Any) -> Dict[str, List[Dict[str, Any]]]:
    """Check the envelope; return the raw items per known kind."""
    if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
        raise InvalidInputError("This is not an Open Notebook bundle")
    version = bundle.get("version")
    if not isinstance(version, int) or version > BUNDLE_VERSION or version < 1:
        raise InvalidInputError("This bundle was made by a newer version; update first")
    if len(json.dumps(bundle)) > MAX_BUNDLE_BYTES:
        raise InvalidInputError("The bundle is larger than 2 MB")
    items = bundle.get("items")
    if not isinstance(items, dict):
        raise InvalidInputError("The bundle has no items")
    result: Dict[str, List[Dict[str, Any]]] = {}
    for key, value in items.items():
        if key not in KINDS:
            continue  # a kind this install does not know (yet): ignored
        if not isinstance(value, list):
            raise InvalidInputError(f"'{key}' must be a list")
        if len(value) > MAX_ITEMS_PER_KIND:
            raise InvalidInputError(f"Too many {key} (at most {MAX_ITEMS_PER_KIND})")
        result[key] = [v if isinstance(v, dict) else {} for v in value]
    return result


async def _existing_ids(kind: Kind) -> Dict[str, str]:
    rows = await repo_query(f"SELECT id, name FROM {kind.table}")
    return {str(r.get("name")): str(r["id"]) for r in rows}


async def preview_bundle(bundle: Any) -> List[Dict[str, Any]]:
    """What importing would do, item by item, without writing anything."""
    plan: List[Dict[str, Any]] = []
    parsed = parse_bundle(bundle)
    for key, raw_items in parsed.items():
        kind = KINDS[key]
        existing = await _existing_ids(kind)
        for raw in raw_items:
            entry: Dict[str, Any] = {
                "kind": key,
                "name": str(raw.get("name") or ""),
                "title": str(raw.get("title") or raw.get("name") or ""),
            }
            try:
                item = kind.validate(raw)
                entry["action"] = "conflict" if item["name"] in existing else "create"
            except (InvalidInputError, ValueError) as e:
                entry["action"], entry["error"] = "invalid", str(e)[:300]
            plan.append(entry)
    return plan


def _rename(name: str, taken: Dict[str, str], pattern: "re.Pattern[str]") -> str:
    joiner = "_" if pattern is ARTIFACT_NAME_RE else " "
    for n in range(2, 1000):
        candidate = f"{name[:70]}{joiner}{n}"
        if candidate not in taken and pattern.fullmatch(candidate):
            return candidate
    raise InvalidInputError(f"Could not find a free name for {name!r}")


async def import_bundle(
    bundle: Any,
    on_conflict: ConflictPolicy = "skip",
    selected: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Import a bundle. `selected` lists "kind:name" entries; None = all.

    Returns one result per item: created, replaced, renamed, skipped or
    invalid (with the reason). Invalid items never stop the others.
    """
    if on_conflict not in ("skip", "replace", "rename"):
        raise InvalidInputError("on_conflict must be skip, replace or rename")
    wanted = set(selected) if selected is not None else None
    parsed = parse_bundle(bundle)
    results: List[Dict[str, Any]] = []
    for key, kind in KINDS.items():
        existing = await _existing_ids(kind)
        for raw in parsed.get(key, []):
            label = f"{key}:{raw.get('name')}"
            if wanted is not None and label not in wanted:
                continue
            result: Dict[str, Any] = {"kind": key, "name": str(raw.get("name") or "")}
            try:
                item = kind.validate(raw)
                target: Optional[str] = None
                if item["name"] in existing:
                    if on_conflict == "skip":
                        results.append({**result, "status": "skipped"})
                        continue
                    if on_conflict == "replace":
                        target = existing[item["name"]]
                    else:
                        pattern = (
                            ARTIFACT_NAME_RE
                            if key == "artifact_types"
                            else kind.name_pattern
                        )
                        item["name"] = _rename(item["name"], existing, pattern)
                record_id = await kind.save(item, target)
                existing[item["name"]] = record_id
                status = (
                    "replaced"
                    if target
                    else ("renamed" if item["name"] != result["name"] else "created")
                )
                results.append(
                    {
                        **result,
                        "status": status,
                        "id": record_id,
                        "new_name": item["name"],
                    }
                )
            except (InvalidInputError, ValueError) as e:
                # ValueError: a model validator (pydantic) refused the item.
                results.append({**result, "status": "invalid", "error": str(e)[:300]})
    return results
