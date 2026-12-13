"""The evaluation harness: its metrics, its fixed data, and the offline run."""

import asyncio
import json
import math
import re
from typing import Any

import pytest

from evals import run as eval_run
from evals.embedding import HashedBagOfWordsEmbedding, words
from evals.metrics import (
    dedupe,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
    reciprocal_rank_fusion,
)


class TestMetrics:
    def test_recall_counts_distinct_relevant_ids_in_the_top_k(self):
        ranked = ["a", "a", "b", "c", "d"]
        assert dedupe(ranked) == ["a", "b", "c", "d"]
        assert recall_at_k(ranked, ["c"], 2) == 0.0
        assert recall_at_k(ranked, ["c"], 3) == 1.0
        assert recall_at_k(ranked, ["a", "z"], 5) == 0.5
        assert recall_at_k(ranked, [], 5) == 0.0

    def test_reciprocal_rank(self):
        assert reciprocal_rank(["x", "y", "z"], ["x"]) == 1.0
        assert reciprocal_rank(["x", "y", "z"], ["z", "y"]) == 0.5
        assert reciprocal_rank(["x", "y"], ["q"]) == 0.0

    def test_ndcg_against_hand_computed_values(self):
        gains = {"a": 1.0, "b": 1.0}
        assert ndcg_at_k(["a", "b", "c"], gains, 3) == pytest.approx(1.0)
        # One relevant result, at rank 2, of two relevant.
        expected = (1 / math.log2(3)) / (1 + 1 / math.log2(3))
        assert ndcg_at_k(["c", "a", "d"], gains, 3) == pytest.approx(expected)
        assert ndcg_at_k(["c", "d"], gains, 3) == 0.0
        assert ndcg_at_k(["a"], {}, 3) == 0.0
        # Graded gains: the better result first scores higher.
        graded = {"a": 2.0, "b": 1.0}
        assert ndcg_at_k(["a", "b"], graded, 2) > ndcg_at_k(["b", "a"], graded, 2)

    def test_reciprocal_rank_fusion_rewards_agreement(self):
        fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "a", "d"]])
        assert set(fused[:2]) == {"a", "b"}
        assert fused[2:] == ["c", "d"]
        assert reciprocal_rank_fusion([["a", "b"], []]) == ["a", "b"]
        assert reciprocal_rank_fusion([]) == []


class TestOfflineEmbedding:
    def test_is_deterministic_and_normalised(self):
        model = HashedBagOfWordsEmbedding()
        first = model.embed(["The lamp was first lit in 1874."])[0]
        again = HashedBagOfWordsEmbedding().embed(["The lamp was first lit in 1874."])[
            0
        ]
        assert first == again
        assert len(first) == 512
        assert math.sqrt(sum(value * value for value in first)) == pytest.approx(1.0)

    def test_shared_words_bring_texts_together(self):
        model = HashedBagOfWordsEmbedding()
        cosine = lambda a, b: sum(x * y for x, y in zip(a, b))  # noqa: E731
        query, near, far = model.embed(
            [
                "When was the lighthouse lamp first lit?",
                "The lighthouse lamp was first lit in March.",
                "Feed the starter with flour and water.",
            ]
        )
        assert cosine(query, near) > 0.5 > cosine(query, far)

    def test_empty_text_still_has_a_unit_vector(self):
        vector = HashedBagOfWordsEmbedding(16).embed_one("the of and")
        assert vector == [1.0] + [0.0] * 15

    def test_words_drops_stopwords_and_strips_suffixes(self):
        assert words("The keepers were trimming the lamps") == [
            "keeper",
            "trimm",
            "lamp",
        ]

    def test_async_interface_matches(self):
        model = HashedBagOfWordsEmbedding()
        assert asyncio.run(model.aembed(["tide tables"])) == model.embed(
            ["tide tables"]
        )


class TestFixedData:
    def test_corpus_is_small_and_chunkable(self):
        corpus = eval_run.load_corpus()
        assert 8 <= len(corpus) <= 15
        for slug, text in corpus.items():
            assert text.startswith("# "), slug
            assert 350 <= len(text.split()) <= 700, slug

    def test_golden_questions_point_at_real_passages(self):
        corpus = eval_run.load_corpus()
        golden = eval_run.load_golden()
        assert len(golden) >= 30
        assert len({item["id"] for item in golden}) == len(golden)
        for item in golden:
            assert item["question"].strip() and item["keywords"].strip()
            assert item["sources"], item["id"]
            for slug in item["sources"]:
                assert slug in corpus, item["id"]
            if "passage" in item:
                assert item["passage"] in corpus[item["sources"][0]], item["id"]
        # Every document is asked about.
        assert {slug for item in golden for slug in item["sources"]} == set(corpus)

    def test_canned_answers_are_labelled_sentence_by_sentence(self):
        corpus = eval_run.load_corpus()
        answers = eval_run.load_answers()
        labels = [label for item in answers for label in item["labels"]]
        assert set(labels) == {"supported", "unsupported", "citation_not_found"}
        assert len(labels) >= 40
        for item in answers:
            assert item["answer"].count("[source:") == len(item["labels"]), item["id"]
            for slug in re.findall(r"\{([a-z0-9-]+)\}", item["answer"]):
                assert slug in corpus, item["id"]

    def test_baseline_covers_every_search_mode_and_the_verifier(self):
        baseline = eval_run.read_baseline()
        assert baseline is not None
        names = set(baseline["metrics"])
        for mode in ("text", "vector", "combined"):
            assert {f"{mode}.recall@5", f"{mode}.mrr", f"{mode}.ndcg@5"} <= names
        assert "citations.precision" in names
        assert all(0.0 <= value <= 1.0 for value in baseline["metrics"].values())


class TestBaselineComparison:
    def test_small_drops_pass_and_large_drops_fail(self):
        baseline = {"vector.mrr": 0.9, "text.mrr": 1.0}
        assert (
            eval_run.compare({"vector.mrr": 0.885, "text.mrr": 1.0}, baseline, 0.02)
            == []
        )
        assert (
            eval_run.compare({"vector.mrr": 0.95, "text.mrr": 1.0}, baseline, 0.02)
            == []
        )
        problems = eval_run.compare(
            {"vector.mrr": 0.7, "text.mrr": 1.0}, baseline, 0.02
        )
        assert len(problems) == 1 and problems[0].startswith("vector.mrr: 0.7000")

    def test_a_metric_that_disappears_is_a_regression(self):
        assert eval_run.compare({}, {"text.mrr": 1.0}, 0.02) == [
            "text.mrr: missing (baseline 1.0000)"
        ]


def _embedded_engine_available() -> bool:
    async def probe() -> bool:
        from surrealdb import AsyncSurreal

        db: Any
        async with AsyncSurreal("mem://") as db:
            await db.use("probe", "probe")
            await db.query("RETURN 1;")
        return True

    try:
        return asyncio.run(probe())
    except Exception:
        return False


needs_database = pytest.mark.skipif(
    not _embedded_engine_available(),
    reason="no embedded SurrealDB engine in this environment",
)


@needs_database
class TestOfflineRun:
    def test_run_reproduces_the_baseline(self, capsys, tmp_path, monkeypatch):
        monkeypatch.delenv("EVAL_SURREAL_URL", raising=False)
        monkeypatch.delenv("EVAL_EMBEDDING_PROVIDER", raising=False)
        monkeypatch.delenv("EVAL_EMBEDDING_MODEL", raising=False)
        out = tmp_path / "report.json"
        assert eval_run.main(["--check", "--json", str(out)]) == 0
        report = json.loads(out.read_text())
        baseline = eval_run.read_baseline()
        assert baseline is not None
        assert set(report["metrics"]) == set(baseline["metrics"])
        for name, expected in baseline["metrics"].items():
            assert report["metrics"][name] == pytest.approx(
                expected, abs=baseline["tolerance"]
            ), name
        assert report["mode"] == "offline"
        assert report["documents"] == len(eval_run.load_corpus())
        assert report["chunks"] > report["documents"]
        assert "No metric fell" in capsys.readouterr().out

    def test_check_fails_when_retrieval_gets_worse(self, capsys, monkeypatch):
        monkeypatch.delenv("EVAL_SURREAL_URL", raising=False)
        monkeypatch.delenv("EVAL_EMBEDDING_PROVIDER", raising=False)
        monkeypatch.delenv("EVAL_EMBEDDING_MODEL", raising=False)

        # An embedding that ignores its input: vector search can only guess.
        def blind(self: HashedBagOfWordsEmbedding, text: str) -> list[float]:
            return [1.0] + [0.0] * (self.dimensions - 1)

        monkeypatch.setattr(HashedBagOfWordsEmbedding, "embed_one", blind)
        assert eval_run.main(["--check"]) == 1
        captured = capsys.readouterr()
        assert "Regression:" in captured.err
        assert "vector.mrr" in captured.err
        # Full-text search does not use the embeddings and is unaffected.
        assert "text.mrr" not in captured.err
