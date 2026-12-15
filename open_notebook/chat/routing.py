"""Automatic model routing for chat: easy questions to a fast model, hard
ones to a strong model.

The user picks two language models (``fast_model`` and ``strong_model``) and
a classifier in ``RoutingSettings``. ``route()`` sorts a question into
"simple" or "complex" and returns which model to use and why.

Two classifiers:

``rules`` (default)
    Deterministic scoring, no model call, no network. Every signal adds
    points; a total of ``COMPLEX_THRESHOLD`` (3) or more is "complex".

    ======================================  ======
    Signal                                  Points
    ======================================  ======
    Long question: 25+ words / 60+ words    +1 / +2
    Analytic verb (compare, explain,        +2, +1 per extra kind (max +3)
    derive, prove, analyse, step by step,
    trade-offs, pros and cons, ...)
    Open question word (why, how)           +1
    Code (fenced block, code keywords)      +2
    Mathematics (LaTeX, equations, maths    +2
    words)
    Several questions: 2 / 3+ question      +1 / +2
    marks, or a numbered list of asks
    Long context: 8k+ / 30k+ tokens         +1 / +2
    Deep follow-up: 6+ / 12+ earlier turns  +1 / +2
    Image attached                          +2
    Translation request                     +1
    Mostly non-Latin script                 +1
    Greeting or thanks only                 -3
    Very short question (under 6 words)     -1
    ======================================  ======

    Keywords cover English, Spanish, French, German, Portuguese, Italian,
    Dutch, Russian, Chinese and Japanese. Words that are also everyday words
    in English ("comment", "hoe") or very common elsewhere ("как", "como")
    are left out on purpose so they do not tip ordinary questions over.

``llm``
    One short prompt (``prompts/chat/route.jinja``) to the classifier model
    (default: the tools model), which answers ``simple`` or ``complex``. The
    answer is parsed defensively (thinking stripped, exactly one label must
    appear); any error, timeout or unclear answer falls back to the rules.

Models are checked at routing time: a chosen model that was deleted or is
not a language model is skipped, the other one is used, and ``reason``
says so.
"""

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any, ClassVar, Dict, List, Literal, Optional, Sequence, Union

from ai_prompter import Prompter
from loguru import logger
from pydantic import BaseModel, Field

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.base import RecordModel
from open_notebook.observability.context import usage_scope
from open_notebook.utils.llm_text import generate_text

COMPLEX_THRESHOLD = 3
LLM_CLASSIFIER_TIMEOUT_SECONDS = 8.0
LLM_CLASSIFIER_MAX_TOKENS = 256
# The classifier only needs the gist; a pasted essay is cut here.
LLM_CLASSIFIER_MAX_CHARS = 2000

Tier = Literal["fast", "strong"]
ClassifierName = Literal["rules", "llm"]


class RoutingSettings(RecordModel):
    """Chat routing settings, stored at ``open_notebook:chat_routing``."""

    record_id: ClassVar[str] = "open_notebook:chat_routing"
    enabled: bool = False
    fast_model: Optional[str] = Field(
        None, description="Language model (model record id) for simple questions"
    )
    strong_model: Optional[str] = Field(
        None, description="Language model (model record id) for complex questions"
    )
    classifier: ClassifierName = "rules"
    classifier_model: Optional[str] = Field(
        None,
        description="Model for the llm classifier; the tools model when empty",
    )


class RoutingConfig(BaseModel):
    """A plain (non-singleton) copy of the routing settings.

    ``RoutingSettings`` is a RecordModel singleton: constructing or changing
    one changes the shared instance. Use this for one-off variations such as
    the preview endpoint ("as if routing were on").
    """

    enabled: bool = False
    fast_model: Optional[str] = None
    strong_model: Optional[str] = None
    classifier: str = "rules"
    classifier_model: Optional[str] = None

    @classmethod
    def from_settings(cls, settings: Any, **overrides: Any) -> "RoutingConfig":
        values = {name: getattr(settings, name, None) for name in cls.model_fields}
        values = {k: v for k, v in values.items() if v is not None}
        return cls(**{**values, **overrides})


class RouteDecision(BaseModel):
    """Which model answers a question, and why."""

    model_id: str
    model_name: str
    provider: str
    tier: Tier
    reason: str
    classifier: str


@dataclass
class Classification:
    """The outcome of classifying one question."""

    complex: bool
    classifier: str
    score: Optional[int] = None
    signals: List[str] = field(default_factory=list)
    note: Optional[str] = None


async def load_routing_settings() -> RoutingSettings:
    """The stored settings, read fresh (the worker may have changed them)."""
    return await RoutingSettings.get_instance(force_reload=True)


# --- rules classifier --------------------------------------------------------

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_WORD_RE = re.compile(r"\w+", re.UNICODE)
_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)

# (signal label, pattern). Latin-script words are matched on word boundaries;
# CJK terms anywhere.
_ANALYTIC: List[tuple[str, str]] = [
    (
        "asks to compare",
        r"\b(compare|comparing|comparison|contrast|versus|vs\.?|difference between|"
        r"differences between|compara|comparar|comparer|comparez|vergleich\w*|"
        r"confronta\w*|vergelijk\w*|сравн\w*)\b|比较|對比|对比|比較|違い",
    ),
    (
        "asks to explain",
        r"\b(explain|explaining|explanation|elaborate|explica\w*|expliqu\w*|"
        r"erklär\w*|erklar\w*|spiega\w*|uitleg\w*|leg uit|объясн\w*)\b|解释|解釋|説明",
    ),
    (
        "asks to derive or prove",
        r"\b(derive|derivation|prove|proof|demonstrate|show that|demuestra\w*|"
        r"démontre\w*|demontre\w*|beweis\w*|dimostra\w*|bewijs\w*|"
        r"доказ\w*)\b|证明|證明|導出|推导",
    ),
    (
        "asks to analyse",
        r"\b(analy[sz]e|analy[sz]ing|analysis|evaluate|evaluation|assess|critique|"
        r"critically|synthes[iy][sz]e|implications|analiza\w*|analyse[rz]?|"
        r"analysier\w*|analizza\w*|analiseer\w*|analise\w*|анализ\w*)\b|分析",
    ),
    (
        "asks for step-by-step reasoning",
        r"\b(step by step|step-by-step|walk me through|reason through|in depth|"
        r"in detail|paso a paso|étape par étape|schritt für schritt|"
        r"passo a passo|stap voor stap|шаг за шагом)\b|一步一步|逐步|段階的",
    ),
    (
        "asks about trade-offs",
        r"\b(trade-?offs?|pros and cons|advantages and disadvantages|"
        r"strengths and weaknesses|ventajas y desventajas|avantages et inconvénients|"
        r"vor- und nachteile)\b|优缺点|利弊|長所と短所",
    ),
]
_OPEN_QUESTION = re.compile(
    r"\b(why|how|por qué|pourquoi|warum|wieso|weshalb|perché|"
    r"waarom|почему|зачем)\b|为什么|為什麼|如何|怎么|なぜ|どうして|どのように",
    re.IGNORECASE,
)
_CODE = re.compile(
    r"```|\b(def|function|fn|func)\s+\w+\s*\(|"
    r"\b(code|coding|source code|regex|regular expression|algorithm|debug|"
    r"debugging|stack trace|traceback|sql query|python|javascript|typescript|"
    r"golang|c\+\+)\b|\bSELECT\b.+\bFROM\b|=>",
    re.IGNORECASE,
)
_MATH = re.compile(
    r"\\(frac|int|sum|sqrt|partial|lim|begin)\b|\$[^$\n]+\$|"
    r"\b(equation|integral|derivative|differentiate|integrate|theorem|lemma|"
    r"matrix|eigen\w*|probability|regression|calculate|compute|"
    r"solve for|ecuación|équation|gleichung|equazione|уравнени\w*)\b|"
    r"\d\s*[+*^=]\s*\d|[a-z]\s*\^\s*\d|方程|积分|導関数|微分",
    re.IGNORECASE,
)
_TRANSLATE = re.compile(
    r"\b(translate|translation|traduce\w*|tradui\w*|übersetz\w*|traduz\w*|"
    r"vertaal\w*|перевед\w*)\b|翻译|翻譯|翻訳",
    re.IGNORECASE,
)
_SMALL_TALK = re.compile(
    r"^\W*(hi|hello|hey|thanks|thank you|thx|ok|okay|cool|great|bye|good morning|"
    r"hola|gracias|bonjour|merci|hallo|danke|ciao|grazie|obrigad[oa]|"
    r"привет|спасибо|你好|谢谢|ありがとう|こんにちは)\W*$",
    re.IGNORECASE,
)
_NUMBERED_ITEM = re.compile(r"^\s*(\d+[.)]|[-*•])\s+\S", re.MULTILINE)


def _word_count(text: str) -> int:
    """Words, counting every two CJK characters as one word."""
    cjk = len(_CJK_RE.findall(text))
    latin_words = len(_WORD_RE.findall(_CJK_RE.sub(" ", text)))
    return latin_words + (cjk + 1) // 2


def _mostly_non_latin(text: str) -> bool:
    letters = _LETTER_RE.findall(text)
    if len(letters) < 4:
        return False
    non_latin = sum(1 for ch in letters if ord(ch) > 0x024F)
    return non_latin / len(letters) > 0.5


def classify_rules(
    question: str,
    *,
    history_turns: int = 0,
    context_tokens: int = 0,
    has_images: bool = False,
) -> Classification:
    """Score a question with the documented rules. Pure and deterministic."""
    text = (question or "").strip()
    lowered = text.lower()
    score = 0
    signals: List[str] = []

    def add(points: int, label: str) -> None:
        nonlocal score
        score += points
        signals.append(label)

    words = _word_count(text)
    if words >= 60:
        add(2, f"long question ({words} words)")
    elif words >= 25:
        add(1, f"longer question ({words} words)")

    analytic = [
        label
        for label, pattern in _ANALYTIC
        if re.search(pattern, lowered, re.IGNORECASE)
    ]
    if analytic:
        score += min(2 + (len(analytic) - 1), 3)
        signals.extend(analytic)
    if _OPEN_QUESTION.search(lowered):
        add(1, "why/how question")
    if _CODE.search(text):
        add(2, "involves code")
    if _MATH.search(text):
        add(2, "involves mathematics")

    questions = text.count("?") + text.count("？")
    items = len(_NUMBERED_ITEM.findall(text))
    if questions >= 3:
        add(2, f"{questions} questions in one message")
    elif questions == 2 or items >= 2:
        add(1, "several questions in one message")

    if context_tokens >= 30_000:
        add(2, f"very long context ({context_tokens} tokens)")
    elif context_tokens >= 8_000:
        add(1, f"long context ({context_tokens} tokens)")

    if history_turns >= 12:
        add(2, f"deep follow-up ({history_turns} earlier turns)")
    elif history_turns >= 6:
        add(1, f"follow-up ({history_turns} earlier turns)")

    if has_images:
        add(2, "image attached")
    if _TRANSLATE.search(lowered):
        add(1, "translation")
    if _mostly_non_latin(text):
        add(1, "non-Latin script")

    if _SMALL_TALK.match(lowered):
        add(-3, "greeting or thanks")
    elif words < 6 and not analytic:
        add(-1, "very short question")

    return Classification(
        complex=score >= COMPLEX_THRESHOLD,
        classifier="rules",
        score=score,
        signals=signals,
    )


# --- llm classifier ----------------------------------------------------------

_LABEL_RE = re.compile(r"\b(simple|complex)\b", re.IGNORECASE)


def parse_llm_label(answer: str) -> Optional[bool]:
    """``True`` for complex, ``False`` for simple, None when unclear.

    Exactly one of the two labels must appear (any number of times);
    thinking output must already be stripped.
    """
    labels = {match.lower() for match in _LABEL_RE.findall(answer or "")}
    if len(labels) != 1:
        return None
    return labels.pop() == "complex"


async def _ask_classifier_model(
    question: str,
    model_id: Optional[str],
    history_turns: int,
    has_images: bool,
) -> str:
    system_prompt = Prompter(prompt_template="chat/route").render(
        data={"history_turns": history_turns, "has_images": has_images}
    )
    with usage_scope(feature="chat_routing"):
        return await generate_text(
            system_prompt,
            question[:LLM_CLASSIFIER_MAX_CHARS],
            "tools",
            model_id=model_id or None,
            max_tokens=LLM_CLASSIFIER_MAX_TOKENS,
        )


async def classify_llm(
    question: str,
    *,
    model_id: Optional[str] = None,
    history_turns: int = 0,
    context_tokens: int = 0,
    has_images: bool = False,
    timeout: float = LLM_CLASSIFIER_TIMEOUT_SECONDS,
) -> Classification:
    """Ask the classifier model; fall back to the rules on any problem."""
    try:
        answer = await asyncio.wait_for(
            _ask_classifier_model(question, model_id, history_turns, has_images),
            timeout=timeout,
        )
        verdict = parse_llm_label(answer)
        if verdict is None:
            problem = "gave an unclear answer"
        else:
            return Classification(complex=verdict, classifier="llm")
    except asyncio.TimeoutError:
        problem = f"did not answer within {timeout:g} s"
    except Exception as e:
        logger.debug(f"Chat routing: the classifier model failed: {e}")
        problem = f"failed ({type(e).__name__})"
    result = classify_rules(
        question,
        history_turns=history_turns,
        context_tokens=context_tokens,
        has_images=has_images,
    )
    result.classifier = "rules (llm fallback)"
    result.note = f"The classifier model {problem}; used the rules."
    return result


# --- model lookup ------------------------------------------------------------


async def language_models_by_id(
    model_ids: Sequence[Optional[str]],
) -> Dict[str, Dict[str, Any]]:
    """Existing *language* models among ``model_ids``, keyed by id.

    Ids that are malformed, missing or of another model type are absent.
    """
    wanted = sorted(
        {
            str(mid).strip()
            for mid in model_ids
            if mid and str(mid).strip().startswith("model:")
        }
    )
    if not wanted:
        return {}
    record_ids = []
    for mid in wanted:
        try:
            record_ids.append(ensure_record_id(mid))
        except Exception:
            continue
    if not record_ids:
        return {}
    rows = await repo_query(
        "SELECT id, name, provider, type FROM model WHERE id IN $ids",
        {"ids": record_ids},
    )
    return {
        str(row["id"]): row
        for row in rows or []
        if isinstance(row, dict) and row.get("type") == "language"
    }


# --- routing -----------------------------------------------------------------


def _describe(result: Classification) -> str:
    kind = "Complex" if result.complex else "Simple"
    if result.classifier == "llm":
        text = f"{kind} question (classifier model)"
    else:
        detail = ", ".join(result.signals) if result.signals else "no signals"
        text = f"{kind} question (score {result.score}: {detail})"
    if result.note:
        text = f"{text}. {result.note}"
    return text


async def classify(
    question: str,
    settings: Union[RoutingSettings, RoutingConfig],
    *,
    history_turns: int = 0,
    context_tokens: int = 0,
    has_images: bool = False,
) -> Classification:
    """Run the classifier the settings ask for."""
    if getattr(settings, "classifier", "rules") == "llm":
        return await classify_llm(
            question,
            model_id=settings.classifier_model,
            history_turns=history_turns,
            context_tokens=context_tokens,
            has_images=has_images,
        )
    return classify_rules(
        question,
        history_turns=history_turns,
        context_tokens=context_tokens,
        has_images=has_images,
    )


async def route(
    question: str,
    *,
    history_turns: int = 0,
    context_tokens: int = 0,
    has_images: bool = False,
    settings: Optional[Union[RoutingSettings, RoutingConfig]] = None,
) -> Optional[RouteDecision]:
    """Pick the fast or the strong model for ``question``.

    Returns None when routing is off, or when neither model is set or still
    exists as a language model (the caller then uses its usual model).
    """
    if settings is None:
        settings = await load_routing_settings()
    if not settings.enabled:
        return None
    if not settings.fast_model and not settings.strong_model:
        return None

    models = await language_models_by_id([settings.fast_model, settings.strong_model])
    available: Dict[Tier, Optional[Dict[str, Any]]] = {
        "fast": models.get(str(settings.fast_model)) if settings.fast_model else None,
        "strong": models.get(str(settings.strong_model))
        if settings.strong_model
        else None,
    }
    if available["fast"] is None and available["strong"] is None:
        logger.warning(
            "Chat routing is on but neither the fast nor the strong model exists "
            "as a language model; using the usual chat model."
        )
        return None

    result = await classify(
        question,
        settings,
        history_turns=history_turns,
        context_tokens=context_tokens,
        has_images=has_images,
    )
    wanted: Tier = "strong" if result.complex else "fast"
    reason = f"{_describe(result)} → {wanted} model."
    tier = wanted
    chosen = available[wanted]
    if chosen is None:
        tier = "fast" if wanted == "strong" else "strong"
        chosen = available[tier]
        configured = (
            settings.strong_model if wanted == "strong" else settings.fast_model
        )
        problem = (
            "is not set"
            if not configured
            else "no longer exists or is not a language model"
        )
        reason = f"{reason} The {wanted} model {problem}, so the {tier} model is used."
    assert chosen is not None
    return RouteDecision(
        model_id=str(chosen["id"]),
        model_name=str(chosen.get("name") or ""),
        provider=str(chosen.get("provider") or ""),
        tier=tier,
        reason=reason,
        classifier=result.classifier,
    )
