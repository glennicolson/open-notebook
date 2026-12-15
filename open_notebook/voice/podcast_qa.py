"""Interactive podcast: the listener asks, the hosts answer in their voices.

The answer is written by the chat model from the material the episode was
made from (``episode.content``) and the episode's own transcript, as a short
exchange between the episode's hosts. Each line is then spoken with the
voice that host has in the episode's speaker profile, through the same
text-to-speech model the episode used.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ai_prompter import Prompter
from langchain_core.messages import HumanMessage, SystemMessage

from open_notebook.ai.models import model_manager
from open_notebook.exceptions import (
    ConfigurationError,
    InvalidInputError,
    OpenNotebookError,
)
from open_notebook.observability.context import usage_scope
from open_notebook.podcasts.models import PodcastEpisode
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.error_classifier import classify_error
from open_notebook.utils.text_utils import extract_text_content
from open_notebook.voice.speech import SpeechAudio, synthesize

QUESTION_MAX_CHARS = 1000
SOURCES_MAX_CHARS = 80_000
TRANSCRIPT_MAX_CHARS = 20_000
LINE_MAX_CHARS = 800
MAX_LINES = 6


@dataclass
class HostLine:
    speaker: str
    text: str


def episode_speakers(episode: PodcastEpisode) -> List[Dict[str, Any]]:
    speakers = (episode.speaker_profile or {}).get("speakers") or []
    return [s for s in speakers if isinstance(s, dict) and s.get("name")]


def _transcript_text(episode: PodcastEpisode) -> str:
    raw = (episode.transcript or {}).get("transcript") or []
    lines = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            speaker = item.get("speaker") or ""
            text = item.get("dialogue") or item.get("text") or ""
            lines.append(f"{speaker}: {text}".strip())
    text = "\n".join(lines)
    if len(text) > TRANSCRIPT_MAX_CHARS:
        text = text[:TRANSCRIPT_MAX_CHARS] + "\n[…]"
    return text


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "\n[…material truncated…]"


def parse_host_lines(raw: str, speakers: List[str]) -> List[HostLine]:
    """Read the model's JSON reply. Unknown speaker names go to the first
    host; a reply that is not JSON at all is spoken by the first host."""
    if not speakers:
        raise ConfigurationError("The episode has no hosts")
    known = {name.lower(): name for name in speakers}
    payload: Any = None
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        try:
            payload = json.loads(match.group(0))
        except json.JSONDecodeError:
            payload = None
    lines: List[HostLine] = []
    items = payload.get("lines") if isinstance(payload, dict) else None
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            name = known.get(str(item.get("speaker") or "").strip().lower())
            lines.append(
                HostLine(speaker=name or speakers[0], text=text[:LINE_MAX_CHARS])
            )
    if not lines:
        text = re.sub(r"\s+", " ", raw).strip()
        if not text:
            raise InvalidInputError("The hosts had nothing to say")
        lines.append(HostLine(speaker=speakers[0], text=text[:LINE_MAX_CHARS]))
    return lines[:MAX_LINES]


async def answer_question(
    episode: PodcastEpisode, question: str, language: Optional[str] = None
) -> List[HostLine]:
    question = (question or "").strip()
    if not question:
        raise InvalidInputError("Ask a question first")
    if len(question) > QUESTION_MAX_CHARS:
        raise InvalidInputError(
            f"Questions are limited to {QUESTION_MAX_CHARS} characters"
        )
    speakers = episode_speakers(episode)
    if not speakers:
        raise ConfigurationError("The episode has no hosts")
    episode_language = (episode.episode_profile or {}).get("language")
    system = Prompter(prompt_template="voice/podcast_answer").render(
        data={
            "episode_name": episode.name,
            "speakers": speakers,
            "transcript": _transcript_text(episode),
            "sources": _truncate(episode.content or "", SOURCES_MAX_CHARS),
            "question": question,
            "language": language or episode_language or "the language of the question",
        }
    )
    from open_notebook.ai.provision import provision_langchain_model

    try:
        with usage_scope(feature="podcast_ask", notebook_id=episode.notebook):
            model = await provision_langchain_model(
                system, None, "chat", max_tokens=1200
            )
            response = await model.ainvoke(
                [SystemMessage(content=system), HumanMessage(content=question)]
            )
    except OpenNotebookError:
        raise
    except Exception as e:
        exc_class, message = classify_error(e)
        raise exc_class(message) from e
    raw = clean_thinking_content(extract_text_content(response.content))
    return parse_host_lines(raw, [str(s["name"]) for s in speakers])


async def speak_as_host(
    episode: PodcastEpisode, speaker_name: str, text: str, max_chars: int
) -> SpeechAudio:
    """Speak one line with that host's voice and voice model."""
    speakers = episode_speakers(episode)
    speaker = next(
        (s for s in speakers if str(s["name"]).lower() == speaker_name.strip().lower()),
        None,
    )
    if speaker is None:
        raise InvalidInputError("That speaker is not one of the episode's hosts")
    voice = str(speaker.get("voice_id") or "") or None
    model_id = speaker.get("voice_model") or (episode.speaker_profile or {}).get(
        "voice_model"
    )
    model = None
    if model_id:
        model = await model_manager.get_model(str(model_id))
    with usage_scope(feature="podcast_ask", notebook_id=episode.notebook):
        return await synthesize(text, voice=voice, model=model, max_chars=max_chars)
