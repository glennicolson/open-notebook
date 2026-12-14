"""Testing a speech model on an OpenAI-compatible server whose voices differ."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from esperanto import TextToSpeechModel

from open_notebook.ai import connection_tester


def _speech_model(error=None):
    model = AsyncMock(spec=TextToSpeechModel)
    if error:
        model.agenerate_speech.side_effect = error
    else:
        model.agenerate_speech.return_value = SimpleNamespace(content=b"RIFF....")
    return model


async def _run(provider, esp_model):
    record = SimpleNamespace(
        id="model:x", type="text_to_speech", provider=provider, name="Kokoro"
    )
    with patch("open_notebook.ai.models.ModelManager") as manager:
        manager.return_value.get_model = AsyncMock(return_value=esp_model)
        return await connection_tester.test_individual_model(record)


@pytest.mark.asyncio
async def test_a_refused_test_voice_is_explained_not_reported_as_a_dead_model():
    ok, message = await _run(
        "openai_compatible", _speech_model(RuntimeError("Voice 'alloy' not found"))
    )
    assert ok is False
    assert "'alloy'" in message
    assert "their own voice names" in message
    assert "speaker profile" in message


@pytest.mark.asyncio
async def test_other_providers_keep_their_normal_error():
    ok, message = await _run("openai", _speech_model(RuntimeError("boom")))
    assert ok is False
    assert "their own voice names" not in message


@pytest.mark.asyncio
async def test_a_working_voice_still_passes():
    ok, message = await _run("openai_compatible", _speech_model())
    assert ok is True
    assert "Audio generated" in message
