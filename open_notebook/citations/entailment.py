"""Tier 2: ask a language model whether each claim follows from its evidence.

Off by default. It runs through ``provision_langchain_model`` like every other
model call, so it works with any configured provider (PDR-002), and a failure
here never fails the verification - the deterministic tier already answered.
"""

from __future__ import annotations

import json
import re
from typing import List, Optional

from ai_prompter import Prompter
from loguru import logger

from open_notebook.ai.provision import provision_langchain_model
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.text_utils import extract_text_content

from .verifier import EntailFn, EntailmentItem

ENTAILMENT_BATCH_SIZE = 10
ENTAILMENT_MAX_TOKENS = 2048
_EVIDENCE_CHARS = 1500
_VERDICTS = {"supported", "partially_supported", "unsupported"}
_ALIASES = {
    "partial": "partially_supported",
    "partially supported": "partially_supported",
}


def parse_verdicts(raw: str, count: int) -> List[Optional[str]]:
    """Read the model's JSON reply; anything unreadable stays ``None``."""
    verdicts: List[Optional[str]] = [None] * count
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        return verdicts
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError:
        return verdicts
    entries = payload.get("verdicts") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return verdicts
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        index = entry.get("index")
        label = str(entry.get("verdict", "")).strip().lower()
        label = _ALIASES.get(label, label.replace(" ", "_"))
        if isinstance(index, int) and 0 <= index < count and label in _VERDICTS:
            verdicts[index] = label
    return verdicts


def make_entailment_fn(model_id: Optional[str]) -> EntailFn:
    async def entail(items: List[EntailmentItem]) -> List[Optional[str]]:
        results: List[Optional[str]] = []
        for start in range(0, len(items), ENTAILMENT_BATCH_SIZE):
            batch = items[start : start + ENTAILMENT_BATCH_SIZE]
            prompt = Prompter(prompt_template="citations/entailment").render(
                data={
                    "items": [
                        {
                            "claim": item.claim,
                            "evidence": [
                                text[:_EVIDENCE_CHARS] for text in item.evidence
                            ],
                        }
                        for item in batch
                    ]
                }
            )
            model = await provision_langchain_model(
                prompt,
                model_id,
                "tools",
                max_tokens=ENTAILMENT_MAX_TOKENS,
                structured=dict(type="json"),
                feature="citation_check",
            )
            message = await model.ainvoke(prompt)
            content = clean_thinking_content(extract_text_content(message.content))
            verdicts = parse_verdicts(content, len(batch))
            if all(verdict is None for verdict in verdicts):
                logger.warning("Citation entailment: the model reply held no verdicts")
            results.extend(verdicts)
        return results

    return entail
