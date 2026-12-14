"""Built-in podcast formats: instruction templates and profile validation."""

import re
from pathlib import Path

import pytest

from open_notebook.podcasts.formats import (
    PODCAST_FORMATS,
    render_format_briefing,
    validate_format_speakers,
)
from open_notebook.podcasts.models import EpisodeProfile

MIGRATIONS = Path(__file__).parent.parent / "open_notebook/database/migrations"
HOST = {"name": "Morgan", "backstory": "Narrator", "personality": "Calm"}
PRO = {"name": "Priya", "backstory": "Debater", "personality": "Confident"}
CON = {"name": "Daniel", "backstory": "Journalist", "personality": "Skeptical"}


def render(name, briefing="Cover the main points.", speakers=None, segments=4):
    return render_format_briefing(
        name, briefing, speakers or [HOST], segments, "English"
    )


def test_the_four_formats_exist_and_each_has_a_template():
    assert set(PODCAST_FORMATS) == {
        "narration",
        "paper_walkthrough",
        "daily_briefing",
        "debate",
    }
    for name in PODCAST_FORMATS:
        assert (Path("prompts/podcast/formats") / f"{name}.jinja").is_file()


def test_no_format_returns_the_briefing_unchanged():
    assert render_format_briefing(None, "As written.", [HOST], 3) == "As written."
    assert render_format_briefing("", "As written.", [HOST], 3) == "As written."


@pytest.mark.parametrize("name", sorted(PODCAST_FORMATS))
def test_every_format_keeps_the_users_briefing_first(name):
    speakers = [PRO, CON] if name == "debate" else [HOST]
    text = render(name, "Focus on chapter 3.", speakers)
    assert text.startswith("Focus on chapter 3.")
    assert "EPISODE FORMAT" in text
    assert "{{" not in text and "{%" not in text
    assert "English" in text


def test_user_briefing_is_data_not_template_source():
    raw = "{{ 7 * 7 }} {% for x in speakers %}boom{% endfor %}"
    text = render("narration", raw)
    # Rendered verbatim: the expression is not evaluated, the loop not run.
    assert text.startswith(raw + "\n")
    assert "49" not in text


def test_narration_is_a_single_voice():
    text = render("narration")
    assert "Morgan" in text
    assert re.search(r"single.narrator", text, re.I)


def test_paper_walkthrough_covers_four_parts_and_speaks_equations():
    text = render("paper_walkthrough")
    for part in ("Problem", "Method", "Results", "Limits"):
        assert part in text
    assert "equations in words" in text.lower()
    assert "never read raw latex" in text.lower()


def test_daily_briefing_is_three_to_five_minutes():
    text = render("daily_briefing", segments=3).lower()
    assert "three to five minutes" in text
    assert "450" in text and "750" in text


def test_debate_assigns_opposing_sides_to_the_first_two_speakers():
    text = render("debate", speakers=[PRO, CON], segments=5)
    assert re.search(r"Priya.*FOR the motion", text)
    assert re.search(r"Daniel.*AGAINST", text)


def test_debate_needs_two_speakers_and_narration_one():
    validate_format_speakers("debate", 2)
    validate_format_speakers("narration", 1)
    with pytest.raises(ValueError):
        validate_format_speakers("debate", 1)
    with pytest.raises(ValueError):
        validate_format_speakers("narration", 2)
    with pytest.raises(ValueError):
        render("debate", speakers=[PRO])


def test_episode_profile_accepts_known_formats_only():
    base = dict(name="p", num_segments=4, default_briefing="b")
    assert EpisodeProfile(**base).format is None
    assert EpisodeProfile(**base, format="").format is None
    assert EpisodeProfile(**base, format="debate").format == "debate"
    with pytest.raises(Exception):
        EpisodeProfile(**base, format="musical")


class TestSeedMigration:
    sql = (MIGRATIONS / "33.surrealql").read_text()

    def test_seeds_use_insert_ignore_so_user_profiles_survive(self):
        assert "INSERT IGNORE INTO episode_profile" in self.sql
        assert "INSERT IGNORE INTO speaker_profile" in self.sql
        statements = re.sub(r"^--.*$", "", self.sql, flags=re.M)
        assert not re.search(r"\b(UPDATE|DELETE|UPSERT)\b", statements)

    def test_one_profile_per_format_with_a_fitting_speaker_profile(self):
        for name in PODCAST_FORMATS:
            assert f'format: "{name}"' in self.sql
        assert self.sql.count('name: "debate_duo"') == 1
        debate = self.sql[self.sql.index('name: "debate",') :]
        assert "speaker_config: $debaters" in debate[:400]

    def test_field_is_optional_and_rollback_keeps_the_profiles(self):
        assert "DEFINE FIELD IF NOT EXISTS format ON TABLE episode_profile" in self.sql
        assert "option<string>" in self.sql
        down = (MIGRATIONS / "33_down.surrealql").read_text()
        statements = re.sub(r"^--.*$", "", down, flags=re.M)
        assert "REMOVE FIELD IF EXISTS format" in statements
        assert "DELETE" not in statements

    def test_feed_and_format_migrations_are_registered_up_and_down(self):
        from open_notebook.database.async_migrate import AsyncMigrationManager

        manager = AsyncMigrationManager()
        assert len(manager.up_migrations) == len(manager.down_migrations)
        for number in (32, 33, 34):
            assert (MIGRATIONS / f"{number}.surrealql").is_file()
            assert (MIGRATIONS / f"{number}_down.surrealql").is_file()


def test_a_validation_error_becomes_a_short_user_message():
    """An out-of-range profile value is reported as the caller's mistake."""
    from pydantic import BaseModel, Field, ValidationError

    from api.routers.episode_profiles import _first_validation_message

    class Probe(BaseModel):
        num_segments: int = Field(ge=3, le=20)

    try:
        Probe(num_segments=99)
    except ValidationError as error:
        message = _first_validation_message(error)
    assert message.startswith("Invalid num_segments:")


@pytest.mark.parametrize("job_id", ["None", "undefined", "command:", "a b", "x" * 80])
def test_a_malformed_podcast_job_id_is_not_found(job_id):
    """A client bug that sends "None" used to surface as a 500."""
    from fastapi.testclient import TestClient

    from api.main import app

    response = TestClient(app).get(f"/api/podcasts/jobs/{job_id}")
    assert response.status_code == 404
