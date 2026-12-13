"""Built-in podcast formats.

A format is a fixed, developer-written instruction block that shapes an
episode: who speaks, in what structure, for how long. podcast-creator renders
one outline template and one transcript template for every episode and gives
both the episode's briefing, so a format is applied by rendering
``prompts/podcast/formats/<format>.jinja`` around the profile's briefing
before generation starts.

The user's briefing is passed to the template as a plain variable; it is never
compiled as template source (see the SSTI note in
``commands/podcast_commands.py``).
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

from ai_prompter import Prompter


@dataclass(frozen=True)
class PodcastFormat:
    name: str
    template: str
    min_speakers: int = 1
    max_speakers: int = 4


PODCAST_FORMATS: Dict[str, PodcastFormat] = {
    fmt.name: fmt
    for fmt in (
        PodcastFormat("narration", "podcast/formats/narration", max_speakers=1),
        PodcastFormat("paper_walkthrough", "podcast/formats/paper_walkthrough"),
        PodcastFormat("daily_briefing", "podcast/formats/daily_briefing"),
        PodcastFormat("debate", "podcast/formats/debate", min_speakers=2),
    )
}


def _speaker_view(speaker: Any) -> Dict[str, str]:
    """Reduce a speaker (dict or object) to the fields templates may use."""
    if isinstance(speaker, Mapping):
        get = speaker.get
    else:

        def get(key: str, default: Any = None) -> Any:
            return getattr(speaker, key, default)

    return {
        "name": str(get("name") or ""),
        "backstory": str(get("backstory") or ""),
        "personality": str(get("personality") or ""),
    }


def validate_format_speakers(format_name: str, speaker_count: int) -> None:
    """Raise ValueError when a speaker profile can't carry a format.

    ValueError is the commands' permanent-failure signal: retrying a debate
    with one speaker can never work.
    """
    fmt = PODCAST_FORMATS.get(format_name)
    if fmt is None:
        raise ValueError(f"Unknown podcast format '{format_name}'")
    if speaker_count < fmt.min_speakers:
        raise ValueError(
            f"The '{format_name}' format needs at least {fmt.min_speakers} "
            f"speakers; the selected speaker profile has {speaker_count}."
        )
    if speaker_count > fmt.max_speakers:
        raise ValueError(
            f"The '{format_name}' format allows at most {fmt.max_speakers} "
            f"speaker(s); the selected speaker profile has {speaker_count}."
        )


def render_format_briefing(
    format_name: Optional[str],
    briefing: str,
    speakers: List[Any],
    num_segments: int,
    language: Optional[str] = None,
) -> str:
    """Return the briefing with the format's instructions applied.

    No format (the default conversation) returns the briefing unchanged.
    """
    if not format_name:
        return briefing
    views = [_speaker_view(speaker) for speaker in speakers]
    validate_format_speakers(format_name, len(views))
    prompter = Prompter(prompt_template=PODCAST_FORMATS[format_name].template)
    rendered = prompter.render(
        data={
            "briefing": briefing,
            "speakers": views,
            "num_segments": num_segments,
            "language": language,
        }
    )
    return str(rendered).strip()
