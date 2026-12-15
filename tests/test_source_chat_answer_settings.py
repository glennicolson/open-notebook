"""Source chat answers like notebook chat (ADR-031): the model's reasoning is
kept beside the answer, and the composer's length, style and documents-only
choices reach the prompt."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from open_notebook.chat.pipeline import TurnOptions, answer_format
from open_notebook.chat.settings import EffectiveChatSettings


def _model(reply: AIMessage) -> MagicMock:
    model = MagicMock()
    model.ainvoke = AsyncMock(return_value=reply)
    return model


async def _run_node(reply: AIMessage, **state_extra):
    from open_notebook.graphs.source_chat import call_model_with_source_context

    state = {
        "source_id": "source:1",
        "messages": [HumanMessage(content="What is it about?")],
        **state_extra,
    }
    model = _model(reply)
    with (
        patch(
            "open_notebook.graphs.source_chat.build_source_context",
            new=AsyncMock(return_value={"sources": [], "insights": []}),
        ),
        patch(
            "open_notebook.graphs.source_chat.provision_langchain_model",
            new=AsyncMock(return_value=model),
        ),
    ):
        result = await call_model_with_source_context(state, {"configurable": {}})  # type: ignore[arg-type]
    system_prompt = model.ainvoke.call_args.args[0][0].content
    return result["messages"], system_prompt


@pytest.mark.asyncio
async def test_reasoning_is_kept_with_the_answer_not_in_it():
    reply = AIMessage(
        content="<think>Check the abstract first.</think>It is about tides.",
        additional_kwargs={"reasoning_content": "Provider reasoning."},
    )
    message, _ = await _run_node(reply, turn_meta={"response": {"length": "short"}})

    assert message.content == "It is about tides."
    meta = message.additional_kwargs["on_meta"]
    assert "Provider reasoning." in meta["thinking"]
    assert "Check the abstract first." in meta["thinking"]
    assert meta["response"] == {"length": "short"}
    assert "reasoning_content" not in message.additional_kwargs


@pytest.mark.asyncio
async def test_answer_without_reasoning_or_settings_has_no_meta():
    message, _ = await _run_node(AIMessage(content="Plain answer."))
    assert "on_meta" not in message.additional_kwargs


@pytest.mark.asyncio
async def test_documents_only_length_style_and_instructions_reach_the_prompt():
    prompt, _ = answer_format(
        TurnOptions(
            response_length="short", response_style="bullets", documents_only=True
        ),
        EffectiveChatSettings(instructions="Use British spelling."),
    )
    _, system_prompt = await _run_node(AIMessage(content="ok"), prompt_extras=prompt)

    assert "DOCUMENTS-ONLY MODE" in system_prompt
    assert "Keep the answer short" in system_prompt
    assert "bullet points" in system_prompt
    assert "Use British spelling." in system_prompt


@pytest.mark.asyncio
async def test_without_extras_the_prompt_has_no_answer_rules():
    _, system_prompt = await _run_node(AIMessage(content="ok"))
    assert "DOCUMENTS-ONLY MODE" not in system_prompt
    assert "ANSWER FORMAT" not in system_prompt
    assert "CUSTOM INSTRUCTIONS" not in system_prompt


def test_the_message_choice_overrides_the_documents_only_setting():
    settings = EffectiveChatSettings(documents_only=True)
    _, follows = answer_format(TurnOptions(), settings)
    _, off = answer_format(TurnOptions(documents_only=False), settings)
    assert follows["documents_only"] is True
    assert off["documents_only"] is False


@pytest.mark.asyncio
async def test_source_turn_extras_use_the_global_settings_and_the_message():
    from api.routers.source_chat import SourceTurnOptions, source_turn_extras

    with patch(
        "api.routers.source_chat.effective_settings",
        new=AsyncMock(
            return_value=EffectiveChatSettings(
                documents_only=True, instructions="Be brief."
            )
        ),
    ) as settings:
        prompt, meta = await source_turn_extras(
            SourceTurnOptions(response_style="academic")
        )
    settings.assert_awaited_once_with(None)
    assert prompt["documents_only"] is True
    assert prompt["instructions"] == "Be brief."
    assert "formal academic register" in prompt["style_instruction"]
    assert meta == {
        "response": {"length": "normal", "style": "academic", "documents_only": True}
    }


def test_send_message_request_accepts_the_composer_options():
    from api.routers.source_chat import SendMessageRequest

    request = SendMessageRequest.model_validate(
        {
            "message": "hi",
            "options": {
                "response_length": "long",
                "response_style": "eli5",
                "documents_only": False,
            },
        }
    )
    assert request.options is not None
    assert request.options.documents_only is False
    with pytest.raises(ValueError):
        SendMessageRequest.model_validate(
            {"message": "hi", "options": {"response_length": "huge"}}
        )
