"""Evaluate retrieval and citation checking on a small fixed corpus.

    uv run python -m evals.run                    # offline, deterministic
    uv run python -m evals.run --check            # fail if a metric regressed
    uv run python -m evals.run --update-baseline  # accept the current numbers

The corpus is ingested through the app's own chunking, embedding and storage
code (the ``embed_source`` command), and questions go through the app's
``text_search`` and ``vector_search``. Offline, the embedding model is a hashed
bag of words (see ``evals/embedding.py``) and the database is SurrealDB's
embedded in-memory engine, so the numbers are identical on every machine.
"""

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from unittest.mock import AsyncMock, patch

from evals.db import eval_database
from evals.embedding import HashedBagOfWordsEmbedding
from evals.metrics import (
    dedupe,
    mean,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
    reciprocal_rank_fusion,
)

ROOT = Path(__file__).parent
BASELINE_PATH = ROOT / "baseline.json"
DEFAULT_TOLERANCE = 0.02
SEARCH_DEPTH = 10
RECALL_CUTOFFS = (1, 3, 5)
NDCG_CUTOFF = 5
_PLACEHOLDER_RE = re.compile(r"\{([a-z0-9-]+)\}")


def load_corpus() -> Dict[str, str]:
    return {
        path.stem: path.read_text(encoding="utf-8")
        for path in sorted((ROOT / "corpus").glob("*.md"))
    }


def load_golden() -> List[Dict[str, Any]]:
    return json.loads((ROOT / "golden.json").read_text(encoding="utf-8"))


def load_answers() -> List[Dict[str, Any]]:
    return json.loads((ROOT / "answers.json").read_text(encoding="utf-8"))


def squash(text: str) -> str:
    return " ".join(text.split())


def title_of(text: str, fallback: str) -> str:
    first = text.lstrip().splitlines()[0] if text.strip() else ""
    return first.lstrip("# ").strip() or fallback


def embedding_model(provider: Optional[str], model: Optional[str]) -> Any:
    """The offline model, or a real one when a provider and model are named.
    The provider reads its key from its usual environment variable."""
    if not provider and not model:
        return HashedBagOfWordsEmbedding()
    if not provider or not model:
        raise SystemExit("Give both --embedding-provider and --embedding-model.")
    from esperanto import AIFactory

    return AIFactory.create_embedding(provider, model)


async def ingest(corpus: Dict[str, str]) -> Dict[str, Any]:
    """Store each document as a source of one notebook and embed it through
    the same command the worker runs."""
    from commands.embedding_commands import EmbedSourceInput, embed_source_command
    from open_notebook.database.repository import repo_query
    from open_notebook.domain.notebook import Notebook, Source

    notebook = Notebook(name="Evaluation corpus", description="")
    await notebook.save()
    ids: Dict[str, str] = {}
    chunk_count = 0
    for slug, text in corpus.items():
        source = Source(title=title_of(text, slug), full_text=text)
        await source.save()
        await source.add_to_notebook(str(notebook.id))
        result = await embed_source_command(EmbedSourceInput(source_id=str(source.id)))
        if not result.success:
            raise RuntimeError(f"Embedding {slug} failed: {result.error_message}")
        ids[slug] = str(source.id)
        chunk_count += result.chunks_created
    chunks = await repo_query("SELECT source, content FROM source_embedding")
    return {
        "notebook_id": str(notebook.id),
        "ids": ids,
        "chunks": [(str(row["source"]), row["content"]) for row in chunks],
        "chunk_count": chunk_count,
    }


def retrieval_metrics(
    rankings: Sequence[Sequence[str]], relevant: Sequence[Sequence[str]]
) -> Dict[str, float]:
    metrics: Dict[str, float] = {}
    for k in RECALL_CUTOFFS:
        metrics[f"recall@{k}"] = mean(
            [recall_at_k(r, want, k) for r, want in zip(rankings, relevant)]
        )
    metrics["mrr"] = mean(
        [reciprocal_rank(r, want) for r, want in zip(rankings, relevant)]
    )
    metrics[f"ndcg@{NDCG_CUTOFF}"] = mean(
        [
            ndcg_at_k(r, {item: 1.0 for item in want}, NDCG_CUTOFF)
            for r, want in zip(rankings, relevant)
        ]
    )
    return metrics


async def evaluate_retrieval(
    golden: List[Dict[str, Any]], state: Dict[str, Any]
) -> Dict[str, Dict[str, float]]:
    from open_notebook.domain.notebook import text_search, vector_search

    ids: Dict[str, str] = state["ids"]
    scope = [state["notebook_id"]]
    text_rankings: List[List[str]] = []
    vector_rankings: List[List[str]] = []
    combined_rankings: List[List[str]] = []
    relevant: List[List[str]] = []
    passage_hits: List[float] = []

    for item in golden:
        relevant.append([ids[slug] for slug in item["sources"]])
        # Full-text search matches every term, so it gets the keyword form of
        # the question, as a person would type it into the search box.
        text_rows = await text_search(
            item["keywords"], SEARCH_DEPTH, True, False, notebook_ids=scope
        )
        vector_rows = await vector_search(
            item["question"],
            SEARCH_DEPTH,
            True,
            False,
            minimum_score=0.0,
            notebook_ids=scope,
        )
        text_ranked = dedupe(str(row["parent_id"]) for row in text_rows or [])
        vector_ranked = dedupe(str(row["parent_id"]) for row in vector_rows or [])
        text_rankings.append(text_ranked)
        vector_rankings.append(vector_ranked)
        combined_rankings.append(reciprocal_rank_fusion([text_ranked, vector_ranked]))
        if item.get("passage"):
            wanted = squash(item["passage"])
            top = (vector_rows or [])[: RECALL_CUTOFFS[-1]]
            found = any(
                wanted in squash(str(match))
                for row in top
                for match in (row.get("matches") or [])
            )
            passage_hits.append(1.0 if found else 0.0)

    results = {
        "text": retrieval_metrics(text_rankings, relevant),
        "vector": retrieval_metrics(vector_rankings, relevant),
        "combined": retrieval_metrics(combined_rankings, relevant),
    }
    results["vector"][f"passage_recall@{RECALL_CUTOFFS[-1]}"] = mean(passage_hits)
    results["hybrid"] = await evaluate_hybrid(golden, state, relevant)
    return results


async def evaluate_hybrid(
    golden: List[Dict[str, Any]],
    state: Dict[str, Any],
    relevant: List[List[str]],
) -> Dict[str, float]:
    """Notebook chat's hybrid retrieval (ADR-031): chunk-level vector and
    full-text rankings fused by reciprocal rank, asked the plain question."""
    from open_notebook.chat.retrieval import hybrid_retrieve

    source_ids = list(state["ids"].values())
    rankings: List[List[str]] = []
    passage_hits: List[float] = []
    for item in golden:
        result = await hybrid_retrieve(
            item["question"], source_ids=source_ids, top_k=SEARCH_DEPTH
        )
        rankings.append(dedupe(p["ref_id"] for p in result.passages))
        if item.get("passage"):
            wanted = squash(item["passage"])
            top = result.passages[: RECALL_CUTOFFS[-1]]
            passage_hits.append(
                1.0 if any(wanted in squash(p["content"]) for p in top) else 0.0
            )
    metrics = retrieval_metrics(rankings, relevant)
    metrics[f"passage_recall@{RECALL_CUTOFFS[-1]}"] = mean(passage_hits)
    return metrics


def _predicted(status: str) -> str:
    if status in ("supported", "citation_not_found"):
        return status
    return "unsupported"


async def evaluate_citations(
    answers: List[Dict[str, Any]], state: Dict[str, Any]
) -> Dict[str, float]:
    """Run the citation verifier over canned answers whose sentences are
    labelled by hand, and score its `supported` verdicts against the labels."""
    from open_notebook.citations.passages import PassageLedger
    from open_notebook.citations.service import run_verification
    from open_notebook.domain.citation import CitationSettings

    ids: Dict[str, str] = state["ids"]
    settings = CitationSettings(
        enabled=True, use_embeddings=True, flag_uncited=True, llm_entailment=False
    )
    true_positive = false_positive = false_negative = correct = total = 0
    for item in answers:
        answer = _PLACEHOLDER_RE.sub(
            lambda match: ids[match.group(1)].split(":", 1)[1], item["answer"]
        )
        result = await run_verification(answer, PassageLedger(), settings=settings)
        cited = [sentence for sentence in result.sentences if sentence.citations]
        if len(cited) != len(item["labels"]):
            raise RuntimeError(
                f"{item['id']}: {len(cited)} cited sentences found, "
                f"{len(item['labels'])} labelled"
            )
        for sentence, label in zip(cited, item["labels"]):
            predicted = _predicted(sentence.status)
            total += 1
            correct += predicted == label
            true_positive += predicted == "supported" and label == "supported"
            false_positive += predicted == "supported" and label != "supported"
            false_negative += predicted != "supported" and label == "supported"
    return {
        "precision": true_positive / max(1, true_positive + false_positive),
        "recall": true_positive / max(1, true_positive + false_negative),
        "accuracy": correct / max(1, total),
    }


async def run(
    surreal_url: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    corpus, golden, answers = load_corpus(), load_golden(), load_answers()
    embedder = embedding_model(provider, model)
    async with eval_database(surreal_url) as database:
        # Imported here: the database settings above must be in place first.
        from open_notebook.ai.models import model_manager

        with patch.object(
            model_manager, "get_embedding_model", AsyncMock(return_value=embedder)
        ):
            state = await ingest(corpus)
            retrieval = await evaluate_retrieval(golden, state)
            citations = await evaluate_citations(answers, state)
    metrics = {
        f"{mode}.{name}": round(value, 4)
        for mode, values in {**retrieval, "citations": citations}.items()
        for name, value in values.items()
    }
    return {
        "mode": "offline"
        if isinstance(embedder, HashedBagOfWordsEmbedding)
        else "provider",
        "embedding_model": getattr(embedder, "model_name", str(model)),
        "database": database,
        "documents": len(corpus),
        "chunks": state["chunk_count"],
        "questions": len(golden),
        "labelled_sentences": sum(len(item["labels"]) for item in answers),
        "metrics": metrics,
    }


def compare(
    metrics: Dict[str, float], baseline: Dict[str, float], tolerance: float
) -> List[str]:
    """Metrics that fell more than ``tolerance`` below the baseline, or vanished."""
    problems = []
    for name, expected in sorted(baseline.items()):
        actual = metrics.get(name)
        if actual is None:
            problems.append(f"{name}: missing (baseline {expected:.4f})")
        elif actual < expected - tolerance:
            problems.append(
                f"{name}: {actual:.4f} is below baseline {expected:.4f} "
                f"by more than {tolerance}"
            )
    return problems


def format_report(report: Dict[str, Any], baseline: Optional[Dict[str, float]]) -> str:
    lines = [
        f"Database:   {report['database']}",
        f"Embeddings: {report['embedding_model']} ({report['mode']})",
        f"Corpus:     {report['documents']} documents, {report['chunks']} chunks, "
        f"{report['questions']} questions, {report['labelled_sentences']} labelled sentences",
        "",
        f"{'metric':<28}{'value':>8}{'baseline':>10}",
    ]
    for name, value in report["metrics"].items():
        reference = baseline.get(name) if baseline else None
        lines.append(
            f"{name:<28}{value:>8.4f}"
            + (f"{reference:>10.4f}" if reference is not None else f"{'-':>10}")
        )
    return "\n".join(lines)


def read_baseline(path: Path = BASELINE_PATH) -> Optional[Dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument(
        "--surreal-url",
        default=os.environ.get("EVAL_SURREAL_URL"),
        help="A throwaway SurrealDB server (ws://host:port/rpc). Default: the embedded "
        "in-memory engine. Credentials: EVAL_SURREAL_USER / EVAL_SURREAL_PASSWORD.",
    )
    parser.add_argument(
        "--embedding-provider", default=os.environ.get("EVAL_EMBEDDING_PROVIDER")
    )
    parser.add_argument(
        "--embedding-model", default=os.environ.get("EVAL_EMBEDDING_MODEL")
    )
    parser.add_argument("--check", action="store_true", help="Fail on a regression")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument(
        "--tolerance",
        type=float,
        help=f"Allowed drop per metric. Default: the baseline's, else {DEFAULT_TOLERANCE}.",
    )
    parser.add_argument("--json", type=Path, help="Also write the report to this file")
    args = parser.parse_args(argv)

    report = asyncio.run(
        run(args.surreal_url, args.embedding_provider, args.embedding_model)
    )
    stored = read_baseline()
    tolerance = (
        args.tolerance
        if args.tolerance is not None
        else float((stored or {}).get("tolerance", DEFAULT_TOLERANCE))
    )
    # The baseline holds offline numbers; a real model is not comparable to it.
    baseline = stored["metrics"] if stored and report["mode"] == "offline" else None
    print(format_report(report, baseline))
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.update_baseline:
        if report["mode"] != "offline":
            print(
                "\nThe baseline is only written from an offline run.", file=sys.stderr
            )
            return 2
        BASELINE_PATH.write_text(
            json.dumps(
                {
                    "embedding_model": report["embedding_model"],
                    "tolerance": tolerance,
                    "metrics": report["metrics"],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"\nBaseline written to {BASELINE_PATH}")
        return 0

    if args.check:
        if baseline is None:
            print("\nNo baseline to check against for this mode.", file=sys.stderr)
            return 2
        problems = compare(report["metrics"], baseline, tolerance)
        if problems:
            print("\nRegression:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 1
        print(f"\nNo metric fell more than {tolerance} below the baseline.")
    return 0


if __name__ == "__main__":
    from loguru import logger

    # Keep the report readable: the app logs every chunk it embeds.
    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    sys.exit(main())
