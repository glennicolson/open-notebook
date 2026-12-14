"""Tier 1 of the citation verifier: splitting, markers, quotes, scoring (ADR-022)."""

import pytest

from open_notebook.citations import (
    EntailmentItem,
    PassageLedger,
    VerifierOptions,
    ledger_from_context,
    ledger_from_search_results,
    locate_span,
    verify_answer,
    verify_answer_sync,
)
from open_notebook.citations.entailment import parse_verdicts
from open_notebook.citations.passages import split_spans
from open_notebook.citations.text import (
    clean_claim_text,
    extract_quotes,
    find_markers,
    normalize_with_map,
    split_sentences,
    tokenize,
)

SOURCE_TEXT = (
    "Deep learning is a subset of machine learning. It uses neural networks with many "
    "layers to learn representations from data.\n\n"
    "The transformer architecture was introduced in 2017 and relies on self-attention. "
    "Training large models requires significant compute, often thousands of GPUs."
)

CONTEXT = {
    "sources": [
        {
            "id": "source:abc",
            "title": "Deep learning",
            "full_text": SOURCE_TEXT,
            "insights": [
                {
                    "id": "source_insight:i1",
                    "insight_type": "summary",
                    "content": "The paper argues that attention is all you need.",
                }
            ],
        }
    ],
    "notes": [
        {
            "id": "note:n1",
            "title": "Fruit",
            "content": "Bananas are rich in potassium and are grown in tropical regions.",
        }
    ],
}


def verify(answer: str, context=CONTEXT, **options):
    return verify_answer_sync(
        answer, ledger_from_context(context), VerifierOptions(**options)
    )


class TestText:
    def test_marker_after_the_full_stop_stays_with_its_sentence(self):
        answer = "Deep learning learns from data. [note:n1]. It has three types. [insight:i1]"
        sentences = split_sentences(answer)
        assert [s.text for s in sentences] == [
            "Deep learning learns from data.",
            "It has three types.",
        ]
        assert [[m.ref_id for m in s.markers] for s in sentences] == [
            ["note:n1"],
            ["source_insight:i1"],
        ]

    def test_offsets_index_the_answer(self):
        answer = "First claim here [source:a]. Second claim there [note:b]."
        for sentence in split_sentences(answer):
            assert answer[sentence.start : sentence.end] == sentence.raw

    def test_abbreviations_and_decimals_do_not_split(self):
        sentences = split_sentences(
            "The rate was 3.5 percent, e.g. in Dr. Smith's study. It fell later."
        )
        assert len(sentences) == 2

    def test_cjk_sentences_split_without_spaces(self):
        assert (
            len(split_sentences("深度学习是机器学习的一个分支。它使用神经网络。")) == 2
        )

    def test_code_is_never_a_claim_or_a_citation(self):
        answer = "Use it like this:\n\n```python\nprint('source:abc')\n```\n\nIt prints `source:abc`."
        sentences = split_sentences(answer)
        assert all(not s.markers for s in sentences)
        assert not any("print(" in s.text for s in sentences)

    def test_markers_follow_the_frontend_grammar(self):
        markers = find_markers(
            "[source:source:abc] and insight:x1, [source_insight:y2; note:z3]"
        )
        assert [m.ref_id for m in markers] == [
            "source:abc",
            "source_insight:x1",
            "source_insight:y2",
            "note:z3",
        ]

    def test_claim_text_drops_markers_and_markdown(self):
        assert clean_claim_text(
            "- **Bananas** are _rich_ in potassium [note:n1, source:a]."
        ) == ("Bananas are rich in potassium.")

    def test_headings_are_not_claims(self):
        sentences = split_sentences(
            "## Findings in 2020\n\nThe result held in 2020 [source:a]."
        )
        assert [s.is_claim for s in sentences] == [False, True]

    def test_quotes_need_three_words(self):
        text = 'He called it "RAG" and said "retrieval beats memory every time" and «la vida es sueño siempre».'
        assert extract_quotes(text) == [
            "retrieval beats memory every time",
            "la vida es sueño siempre",
        ]

    def test_tokenize_stems_normalizes_numbers_and_bigrams_cjk(self):
        assert tokenize("The networks were trained on 1,200 GPUs") == [
            "network",
            "train",
            "1200",
            "gpu",
        ]
        assert tokenize("深度学习") == ["深度", "度学", "学习"]

    def test_normalize_map_points_back_at_the_original(self):
        text = "He  said:\n“Hello — World”"
        folded, index_map = normalize_with_map(text)
        assert folded == 'he said: "hello - world"'
        start = folded.index("hello")
        assert text[index_map[start]] == "H"


class TestPassages:
    def test_passage_ids_and_offsets_are_stable_and_exact(self):
        ledger = ledger_from_context(CONTEXT)
        record = ledger.get("source:abc")
        assert record is not None
        passages = record.passages()
        assert passages and passages == record.passages()
        for passage in passages:
            assert SOURCE_TEXT[passage.char_start : passage.char_end] == passage.text
            assert passage.id == f"source:abc#{passage.char_start}-{passage.char_end}"

    def test_long_text_is_cut_at_sentence_ends_within_the_limit(self):
        text = " ".join(
            f"Sentence number {i} talks about topic {i}." for i in range(200)
        )
        spans = split_spans(text, 0, len(text), 300)
        assert len(spans) > 10
        assert all(end - start <= 300 for start, end in spans)
        assert all(text[end - 1] == "." for _, end in spans)

    def test_insights_resolve_through_their_source(self):
        ledger = ledger_from_context(CONTEXT)
        assert {r.ref_id for r in ledger.records_for("source:abc")} == {
            "source:abc",
            "source_insight:i1",
        }
        assert "source:missing" not in ledger

    def test_source_chat_context_shape(self):
        ledger = ledger_from_context(
            {
                "sources": [
                    {
                        "id": "source:s",
                        "title": "T",
                        "full_text": "Alpha beta gamma.",
                        "insights": [],
                    }
                ],
                "insights": [
                    {
                        "id": "source_insight:k",
                        "source_id": "source:s",
                        "insight_type": "x",
                        "content": "Delta.",
                    }
                ],
            }
        )
        assert [r.ref_id for r in ledger.records_for("source:s")] == [
            "source:s",
            "source_insight:k",
        ]

    def test_search_hits_become_segments_of_the_source_text(self):
        chunk = "The transformer architecture was introduced in 2017 and relies on self-attention."
        ledger = ledger_from_search_results(
            [
                {
                    "id": "source:abc",
                    "parent_id": "source:abc",
                    "title": "DL",
                    "matches": [chunk],
                }
            ],
            {"source:abc": SOURCE_TEXT},
        )
        passages = ledger.get("source:abc").passages()  # type: ignore[union-attr]
        assert [p.text for p in passages] == [chunk]
        assert SOURCE_TEXT[passages[0].char_start : passages[0].char_end] == chunk

    def test_search_hits_without_parent_text_are_kept_but_not_located(self):
        ledger = ledger_from_search_results(
            [{"id": "source:x", "matches": ["Loose chunk of text."]}]
        )
        passage = ledger.get("source:x").passages()[0]  # type: ignore[union-attr]
        assert passage.located is False

    def test_locate_span_tolerates_rejoined_whitespace(self):
        text = "Intro.\n\nThe quick   brown\nfox jumps."
        assert locate_span(text, "The quick brown fox jumps.") == (8, len(text))
        assert locate_span(text, "not there at all") is None


class TestVerifier:
    def test_supported_sentence_points_at_the_supporting_span(self):
        result = verify("Deep learning is a subset of machine learning [source:abc].")
        sentence = result.sentences[0]
        assert sentence.status == "supported"
        assert sentence.match is not None
        assert (
            SOURCE_TEXT[sentence.match.char_start : sentence.match.char_end]
            == sentence.match.text
        )
        assert "subset of machine learning" in sentence.match.text
        assert sentence.citations[0].status == "supported"

    def test_wrong_number_is_not_fully_supported(self):
        result = verify(
            "The transformer architecture was introduced in 2019 [source:abc]."
        )
        assert result.sentences[0].status == "partially_supported"

    def test_unrelated_claim_is_unsupported(self):
        result = verify(
            "Whales are the largest mammals and can weigh 150 tons [note:n1]."
        )
        assert result.sentences[0].status == "unsupported"

    def test_unknown_id_is_citation_not_found(self):
        result = verify(
            "Neural networks learn representations from data [source:nope]."
        )
        sentence = result.sentences[0]
        assert sentence.status == "citation_not_found"
        assert sentence.citations[0].status == "citation_not_found"
        assert result.summary.citation_not_found == 1

    def test_one_good_citation_among_two_supports_the_sentence(self):
        result = verify("Bananas are rich in potassium [note:n1, source:nope].")
        sentence = result.sentences[0]
        assert sentence.status == "supported"
        assert [c.status for c in sentence.citations] == [
            "supported",
            "citation_not_found",
        ]
        assert "citation_not_found" in sentence.flags

    def test_exact_quote_is_found_with_offsets(self):
        result = verify(
            'The source says the model "relies on self-attention" for sequence modeling [source:abc].'
        )
        quote = result.sentences[0].quotes[0]
        assert quote.status == "exact"
        assert quote.match is not None
        assert (
            SOURCE_TEXT[quote.match.char_start : quote.match.char_end]
            == "relies on self-attention"
        )

    def test_fabricated_quote_is_flagged_and_unsupported(self):
        result = verify(
            'The author writes that "models dream of electric sheep at night" when training [source:abc].'
        )
        sentence = result.sentences[0]
        assert sentence.quotes[0].status == "quote_not_found"
        assert "quote_not_found" in sentence.flags
        assert sentence.status == "unsupported"
        assert result.summary.quotes_not_found == 1

    def test_near_quote_is_fuzzy(self):
        result = verify(
            'It says "training large models require significant compute, often thousand of GPUs" [source:abc].'
        )
        quote = result.sentences[0].quotes[0]
        assert quote.status == "fuzzy"
        assert quote.similarity >= 0.85

    def test_elided_quote_matches_in_order(self):
        result = verify(
            'It "uses neural networks ... to learn representations from data" [source:abc].'
        )
        assert result.sentences[0].quotes[0].status == "exact"

    def test_quote_in_an_insight_supports_the_insight_citation(self):
        result = verify(
            'The summary claims that "attention is all you need" [source_insight:i1].'
        )
        assert result.sentences[0].citations[0].status == "supported"

    def test_uncited_factual_sentence_is_flagged_conservatively(self):
        answer = (
            "The Eiffel Tower in Paris was completed in 1889 by Gustave Eiffel.\n\n"
            "Would you like more detail?\n\n"
            "I could not find more in the documents provided.\n\n"
            "It is tall."
        )
        assert [s.status for s in verify(answer).sentences] == [
            "uncited",
            "not_checked",
            "not_checked",
            "not_checked",
        ]
        assert verify(answer, flag_uncited=False).summary.uncited == 0

    def test_a_citation_later_in_the_paragraph_covers_earlier_sentences(self):
        answer = "Bananas were first exported in 1870 from Jamaica. They are rich in potassium [note:n1]."
        assert [s.status for s in verify(answer).sentences] == [
            "not_checked",
            "supported",
        ]

    def test_pointer_sentence_vouches_for_the_sentence_before_it(self):
        answer = "Bananas are rich in potassium and grown in tropical regions. See [note:n1]."
        statuses = [s.status for s in verify(answer).sentences]
        assert statuses == ["not_checked", "supported"]

    def test_summary_counts(self):
        answer = (
            "Deep learning is a subset of machine learning [source:abc]. "
            "Whales weigh 150 tons and live in every ocean [note:n1]. "
            "Bananas are rich in potassium [note:zzz]."
        )
        summary = verify(answer).summary
        assert (
            summary.cited_sentences,
            summary.supported,
            summary.unsupported,
            summary.citation_not_found,
        ) == (
            3,
            1,
            1,
            1,
        )
        assert summary.citations == 3

    def test_empty_answer_and_empty_ledger(self):
        assert verify("").sentences == []
        result = verify_answer_sync(
            "Bananas are rich in potassium [note:n1].", PassageLedger()
        )
        assert result.sentences[0].status == "citation_not_found"

    def test_unsupplied_record_is_marked_out_of_context(self):
        ledger = PassageLedger()
        ledger.add("note:n1", "Bananas are rich in potassium.", supplied=False)
        sentence = verify_answer_sync(
            "Bananas are rich in potassium [note:n1].", ledger
        ).sentences[0]
        assert sentence.status == "supported"
        assert sentence.citations[0].in_context is False
        assert "not_in_context" in sentence.flags


class TestLaterTiers:
    @pytest.mark.asyncio
    async def test_embedding_similarity_lifts_a_paraphrase_one_level(self):
        answer = "Fruit from hot climates supplies a key mineral [note:n1]."
        ledger = ledger_from_context(CONTEXT)
        assert verify_answer_sync(answer, ledger).sentences[0].status == "unsupported"

        async def embed(texts):
            return [[1.0, 0.0] for _ in texts]

        # Lexically weak but not zero is required for a candidate to exist.
        answer = "Bananas supply a key mineral for the body [note:n1]."
        before = verify_answer_sync(answer, ledger).sentences[0].status
        result = await verify_answer(answer, ledger, embed=embed)
        after = result.sentences[0]
        assert before in ("unsupported", "partially_supported")
        assert ["unsupported", "partially_supported", "supported"].index(
            after.status
        ) == (["unsupported", "partially_supported", "supported"].index(before) + 1)
        assert after.method == "lexical+embedding"
        assert "embedding" in result.tiers

    @pytest.mark.asyncio
    async def test_embedding_never_lifts_a_claim_with_a_wrong_number(self):
        async def embed(texts):
            return [[1.0, 0.0] for _ in texts]

        # Lexically partial (found by the eval harness): the number is not in
        # the passage, so similarity must not promote it to supported.
        answer = "Training large models often needs 9000 GPUs of compute [source:abc]."
        ledger = ledger_from_context(CONTEXT)
        before = verify_answer_sync(answer, ledger).sentences[0]
        assert before.status in ("partially_supported", "unsupported")
        assert "number_mismatch" in before.flags
        after = (await verify_answer(answer, ledger, embed=embed)).sentences[0]
        assert after.status == before.status
        assert after.method == "lexical"

    @pytest.mark.asyncio
    async def test_embedding_never_rescues_a_fabricated_quote(self):
        async def embed(texts):
            return [[1.0, 0.0] for _ in texts]

        answer = 'The author writes that "models dream of electric sheep at night" when training [source:abc].'
        result = await verify_answer(answer, ledger_from_context(CONTEXT), embed=embed)
        assert result.sentences[0].status == "unsupported"

    @pytest.mark.asyncio
    async def test_a_failing_embedder_falls_back_to_the_lexical_result(self):
        async def embed(texts):
            raise RuntimeError("provider down")

        answer = "Bananas supply a key mineral for the body [note:n1]."
        result = await verify_answer(answer, ledger_from_context(CONTEXT), embed=embed)
        assert result.tiers == ["lexical"]
        assert result.notes == ["embedding_failed"]

    @pytest.mark.asyncio
    async def test_entailment_verdict_replaces_the_lexical_one(self):
        seen: list[EntailmentItem] = []

        async def entail(items):
            seen.extend(items)
            return ["unsupported" for _ in items]

        answer = "Deep learning is a subset of machine learning [source:abc]."
        result = await verify_answer(
            answer, ledger_from_context(CONTEXT), entail=entail
        )
        assert result.sentences[0].status == "unsupported"
        assert result.sentences[0].method == "llm"
        assert seen[0].claim == "Deep learning is a subset of machine learning."
        assert seen[0].evidence

    def test_parse_verdicts_is_forgiving(self):
        raw = 'Sure:\n```json\n{"verdicts": [{"index": 0, "verdict": "Supported"}, {"index": 1, "verdict": "partial"}, {"index": 9, "verdict": "supported"}, {"index": 2, "verdict": "maybe"}]}\n```'
        assert parse_verdicts(raw, 3) == ["supported", "partially_supported", None]
        assert parse_verdicts("not json", 2) == [None, None]


# --- claims a real model writes: several paragraphs of one source, table rows ---

REPORT = (
    "# Kestrel Ridge Microgrid Report 2025\n\n"
    "Kestrel Ridge serves 310 homes and was commissioned on 14 March 2024.\n\n"
    "The site has a lithium iron phosphate battery with 4.2 MWh of usable capacity. "
    "The battery was supplied by Tallis Energy and is warranted for 6,000 cycles.\n\n"
    "The longest period of islanded operation was 43 hours during the storm of "
    "November 2025."
)
REPORT_CONTEXT = {
    "sources": [{"id": "source:kr", "title": "Kestrel Ridge", "full_text": REPORT}]
}


def _verdicts(answer: str):
    result = verify_answer_sync(answer, ledger_from_context(REPORT_CONTEXT))
    return [s for s in result.sentences if s.citations]


def test_figures_from_two_paragraphs_of_the_cited_source_are_not_a_mismatch():
    (verdict,) = _verdicts(
        "The 4.2 MWh battery kept 310 homes islanded for 43 hours [source:kr]."
    )
    assert "number_mismatch" not in verdict.flags
    assert verdict.status == "supported"


def test_a_figure_the_source_does_not_contain_is_still_a_mismatch():
    (verdict,) = _verdicts(
        "The 9.9 MWh battery kept 310 homes islanded for 43 hours [source:kr]."
    )
    assert "number_mismatch" in verdict.flags
    assert verdict.status != "supported"


def test_a_table_row_with_another_record_id_is_checked_as_its_claim():
    row = (
        "| Battery usable capacity | 4.2 MWh, supplied by Tallis Energy, warranted "
        "for 6,000 cycles | Kestrel Ridge Microgrid Report 2025 [source:kr] | "
        "Energy [notebook:v3pyzs7nc0x5k6n5aqz1] |"
    )
    (verdict,) = _verdicts(row)
    assert "notebook" not in verdict.text and "v3pyzs7nc0x5k6n5aqz1" not in verdict.text
    assert "number_mismatch" not in verdict.flags
    assert verdict.status == "supported"


def test_a_claim_the_source_does_not_make_stays_unsupported_across_paragraphs():
    (verdict,) = _verdicts(
        "The battery was supplied by Northwind Power and caught fire twice [source:kr]."
    )
    assert verdict.status == "unsupported"
