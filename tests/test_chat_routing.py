"""Automatic model routing for chat (open_notebook/chat/routing.py)."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio

from open_notebook.chat import routing
from open_notebook.chat.routing import (
    RoutingConfig,
    RoutingSettings,
    classify_llm,
    classify_rules,
    parse_llm_label,
    route,
)
from open_notebook.exceptions import ExternalServiceError
from tests.memdb import memory_database


@pytest.fixture(autouse=True)
def _fresh_settings():
    RoutingSettings.clear_instance()
    yield
    RoutingSettings.clear_instance()


async def _model(db, key: str, name: str, provider: str = "ollama", kind="language"):
    await db.query(
        "CREATE type::thing('model', $key) SET name = $name, provider = $provider, "
        "type = $type",
        {"key": key, "name": name, "provider": provider, "type": kind},
    )
    return f"model:{key}"


def _settings(**fields) -> RoutingConfig:
    return RoutingConfig(**{"enabled": True, **fields})


# --- rules classifier ---------------------------------------------------------


class TestRules:
    @pytest.mark.parametrize(
        "question",
        [
            "hi",
            "Thanks!",
            "What is the title of the second source?",
            "Who wrote this?",
            "Define entropy.",
            "Merci",
            "When was the paper published?",
        ],
    )
    def test_simple_questions(self, question):
        result = classify_rules(question)
        assert result.complex is False, (question, result.score, result.signals)

    @pytest.mark.parametrize(
        "question",
        [
            "Compare the methods in source A and source B and explain why they "
            "disagree.",
            "Derive the update rule step by step.",
            "Analyze the trade-offs between the two designs.",
            "Why does the model overfit? How would you fix it? What data helps?",
            "Write Python code to parse these timestamps and explain it.",
            "Solve for x: \\frac{x^2}{3} = 12 and prove the answer is unique.",
            "比较这两篇论文的方法并解释为什么结果不同",
            "Vergleiche die beiden Ansätze und erkläre die Unterschiede.",
        ],
    )
    def test_complex_questions(self, question):
        result = classify_rules(question)
        assert result.complex is True, (question, result.score, result.signals)

    def test_deterministic(self):
        question = "How does the method in section 3 compare to the baseline?"
        first = classify_rules(question, history_turns=7, context_tokens=9000)
        second = classify_rules(question, history_turns=7, context_tokens=9000)
        assert (first.score, first.signals) == (second.score, second.signals)

    def test_context_and_depth_tip_a_plain_question(self):
        plain = "Summarise the section about costs in the report please"
        assert classify_rules(plain).complex is False
        heavy = classify_rules(plain, history_turns=12, context_tokens=40_000)
        assert heavy.complex is True
        assert any("context" in s for s in heavy.signals)
        assert any("follow-up" in s for s in heavy.signals)

    def test_image_counts(self):
        result = classify_rules("What is in this picture here?", has_images=True)
        assert "image attached" in result.signals

    def test_long_question_counts(self):
        result = classify_rules(" ".join(["word"] * 70))
        assert any(s.startswith("long question") for s in result.signals)

    def test_everyday_words_do_not_trigger_code(self):
        result = classify_rules("Let me know the return policy and add a comment")
        assert "involves code" not in result.signals
        assert "why/how question" not in result.signals

    def test_dates_are_not_maths(self):
        result = classify_rules("What happened between 2020-2021 and on 12/05?")
        assert "involves mathematics" not in result.signals


# --- llm classifier -------------------------------------------------------------


class TestLlmClassifier:
    @pytest.mark.parametrize(
        "answer, expected",
        [
            ("simple", False),
            ("Complex", True),
            ("complex.", True),
            ("**simple**", False),
            ("The answer is: complex", True),
            ("", None),
            ("maybe", None),
            ("simple or complex", None),
            ("🤷", None),
        ],
    )
    def test_parse(self, answer, expected):
        assert parse_llm_label(answer) is expected

    @pytest.mark.asyncio
    async def test_uses_model_answer(self, monkeypatch):
        ask = AsyncMock(return_value="complex")
        monkeypatch.setattr(routing, "generate_text", ask)
        result = await classify_llm("hi", model_id="model:clf")
        assert result.complex is True and result.classifier == "llm"
        call = ask.await_args
        assert call is not None
        assert call.kwargs["model_id"] == "model:clf" and call.args[2] == "tools"

    @pytest.mark.asyncio
    async def test_thinking_is_stripped_by_generate_text(self, monkeypatch):
        """generate_text strips <think>; what's left is parsed."""
        from langchain_core.messages import AIMessage

        class FakeModel:
            async def ainvoke(self, payload):
                return AIMessage(content="<think>simple? no, complex</think>simple")

        monkeypatch.setattr(
            "open_notebook.utils.llm_text.provision_langchain_model",
            AsyncMock(return_value=FakeModel()),
        )
        result = await classify_llm("Who wrote it?")
        assert result.classifier == "llm" and result.complex is False

    @pytest.mark.asyncio
    async def test_garbage_falls_back_to_rules(self, monkeypatch):
        monkeypatch.setattr(
            routing,
            "generate_text",
            AsyncMock(return_value="I'd say it depends; simple-ish but complex"),
        )
        question = "Compare A and B and explain why they differ"
        result = await classify_llm(question)
        assert result.classifier == "rules (llm fallback)"
        assert result.complex is classify_rules(question).complex
        assert "unclear" in (result.note or "")

    @pytest.mark.asyncio
    async def test_error_falls_back_to_rules(self, monkeypatch):
        monkeypatch.setattr(
            routing,
            "generate_text",
            AsyncMock(side_effect=ExternalServiceError("down")),
        )
        result = await classify_llm("hello")
        assert result.classifier == "rules (llm fallback)"
        assert "ExternalServiceError" in (result.note or "")

    @pytest.mark.asyncio
    async def test_timeout_falls_back_to_rules(self, monkeypatch):
        async def slow(*args, **kwargs):
            await asyncio.sleep(5)
            return "complex"

        monkeypatch.setattr(routing, "generate_text", slow)
        result = await classify_llm("hello", timeout=0.05)
        assert result.classifier == "rules (llm fallback)"
        assert "did not answer" in (result.note or "")

    def test_prompt_renders(self):
        from ai_prompter import Prompter

        text = Prompter(prompt_template="chat/route").render(
            data={"history_turns": 3, "has_images": True}
        )
        assert "simple or complex" in text and "3 earlier turns" in text


# --- route() --------------------------------------------------------------------


class TestRoute:
    @pytest.mark.asyncio
    async def test_disabled_or_unconfigured_returns_none(self):
        assert await route("hi", settings=_settings(enabled=False)) is None
        assert await route("hi", settings=_settings()) is None

    @pytest.mark.asyncio
    async def test_routes_by_complexity(self):
        async with memory_database() as db:
            fast = await _model(db, "fast", "llama3.2:3b")
            strong = await _model(db, "strong", "qwen3:32b", provider="openai")
            settings = _settings(fast_model=fast, strong_model=strong)

            simple = await route("hi there", settings=settings)
            assert simple is not None
            assert (simple.tier, simple.model_id, simple.model_name) == (
                "fast",
                fast,
                "llama3.2:3b",
            )
            assert simple.classifier == "rules" and "Simple question" in simple.reason

            hard = await route(
                "Compare both papers and explain why the results differ step by step",
                settings=settings,
            )
            assert hard is not None
            assert (hard.tier, hard.model_id, hard.provider) == (
                "strong",
                strong,
                "openai",
            )
            assert "asks to compare" in hard.reason

    @pytest.mark.asyncio
    async def test_missing_strong_model_falls_back_and_says_so(self):
        async with memory_database() as db:
            fast = await _model(db, "fast", "small")
            settings = _settings(fast_model=fast, strong_model="model:deleted")
            decision = await route(
                "Compare A and B and explain why they differ", settings=settings
            )
            assert decision is not None
            assert decision.tier == "fast" and decision.model_id == fast
            assert "strong model no longer exists" in decision.reason

    @pytest.mark.asyncio
    async def test_unset_fast_model_uses_strong(self):
        async with memory_database() as db:
            strong = await _model(db, "strong", "big")
            decision = await route("hi", settings=_settings(strong_model=strong))
            assert decision is not None and decision.tier == "strong"
            assert "fast model is not set" in decision.reason

    @pytest.mark.asyncio
    async def test_non_language_model_is_ignored(self):
        async with memory_database() as db:
            emb = await _model(db, "emb", "nomic-embed-text", kind="embedding")
            assert (
                await route("hi", settings=_settings(fast_model=emb, strong_model=emb))
                is None
            )

    @pytest.mark.asyncio
    async def test_llm_classifier_in_route(self, monkeypatch):
        monkeypatch.setattr(routing, "generate_text", AsyncMock(return_value="complex"))
        async with memory_database() as db:
            fast = await _model(db, "fast", "small")
            strong = await _model(db, "strong", "big")
            decision = await route(
                "hi",
                settings=_settings(
                    fast_model=fast, strong_model=strong, classifier="llm"
                ),
            )
            assert decision is not None
            assert decision.tier == "strong" and decision.classifier == "llm"

    @pytest.mark.asyncio
    async def test_reads_stored_settings(self):
        async with memory_database() as db:
            fast = await _model(db, "fast", "small")
            strong = await _model(db, "strong", "big")
            settings = await routing.load_routing_settings()
            assert settings.enabled is False
            settings.enabled = True
            settings.fast_model = fast
            settings.strong_model = strong
            await settings.update()
            RoutingSettings.clear_instance()
            decision = await route("hi")
            assert decision is not None and decision.model_id == fast


# --- API --------------------------------------------------------------------------


@pytest_asyncio.fixture
async def api():
    """The app over ASGI, with an in-memory database and three models."""
    from api.main import app

    async with memory_database() as db:
        ids = {
            "fast": await _model(db, "fast", "small"),
            "strong": await _model(db, "strong", "big"),
            "emb": await _model(db, "emb", "embed", kind="embedding"),
        }
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            http.ids = ids  # type: ignore[attr-defined]
            http.db = db  # type: ignore[attr-defined]
            yield http


class TestApi:
    @pytest.mark.asyncio
    async def test_settings_round_trip_and_validation(self, api):
        fast, strong, emb = api.ids["fast"], api.ids["strong"], api.ids["emb"]
        got = await api.get("/api/chat/routing")
        assert got.status_code == 200 and got.json()["enabled"] is False

        bad = await api.put("/api/chat/routing", json={"fast_model": emb})
        assert bad.status_code == 400
        assert "not an existing language model" in bad.json()["detail"]

        none = await api.put("/api/chat/routing", json={"enabled": True})
        assert none.status_code == 400

        ok = await api.put(
            "/api/chat/routing",
            json={
                "enabled": True,
                "fast_model": fast,
                "strong_model": strong,
                "classifier": "rules",
            },
        )
        assert ok.status_code == 200
        assert ok.json() == {
            "enabled": True,
            "fast_model": fast,
            "strong_model": strong,
            "classifier": "rules",
            "classifier_model": None,
        }
        assert (await api.get("/api/chat/routing")).json() == ok.json()

        preview = await api.post(
            "/api/chat/routing/preview",
            json={"question": "Derive the formula step by step and prove it"},
        )
        body = preview.json()
        assert body["enabled"] is True
        assert body["decision"]["tier"] == "strong"
        assert body["decision"]["model_id"] == strong

        cleared = await api.put("/api/chat/routing", json={"enabled": False})
        assert cleared.json()["enabled"] is False
        assert cleared.json()["fast_model"] == fast

    @pytest.mark.asyncio
    async def test_preview_works_while_routing_is_off(self, api):
        await api.db.query(
            "UPSERT open_notebook:chat_routing SET enabled = false, "
            "fast_model = $f, strong_model = $s, classifier = 'rules'",
            {"f": api.ids["fast"], "s": api.ids["strong"]},
        )
        response = await api.post("/api/chat/routing/preview", json={"question": "hi"})
        assert response.status_code == 200
        body = response.json()
        assert body["enabled"] is False and body["decision"]["tier"] == "fast"

    @pytest.mark.asyncio
    async def test_preview_without_models_has_no_decision(self, api):
        response = await api.post("/api/chat/routing/preview", json={"question": "hi"})
        assert response.status_code == 200
        assert response.json() == {"enabled": False, "decision": None}

    @pytest.mark.asyncio
    async def test_preview_rejects_empty_question(self, api):
        response = await api.post("/api/chat/routing/preview", json={"question": ""})
        assert response.status_code == 422
