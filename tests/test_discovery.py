"""Source discovery: providers (mocked HTTP), ranking, de-dup, adding.

No test here touches the network: every provider call goes through
httpx.MockTransport with a recorded-shape response.
"""

import socket
from unittest.mock import AsyncMock

import httpx
import pytest
from ai_prompter import Prompter

from open_notebook.discovery import service
from open_notebook.discovery.providers import (
    DEFAULT_ENABLED_PROVIDERS,
    PROVIDERS,
    Candidate,
    SearchProvider,
    clean_text,
)
from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    InvalidInputError,
    NotFoundError,
)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    def fake(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


def client_for(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


ARXIV_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2401.00001v2</id>
    <published>2024-01-01T00:00:00Z</published>
    <title>Attention  Is
      Still All You Need</title>
    <summary>  We revisit
   transformers. </summary>
    <author><name>A. One</name></author><author><name>B. Two</name></author>
    <author><name>C. Three</name></author><author><name>D. Four</name></author>
  </entry>
</feed>"""

RESPONSES = {
    "searx.example.org": {
        "results": [
            {
                "title": "A web page",
                "url": "https://site.example/page",
                "content": "Snippet <i>text</i>",
                "publishedDate": "2026-02-03T10:00:00",
            },
            {"title": "No url"},
            {"title": "Bad scheme", "url": "javascript:alert(1)"},
        ]
    },
    "api.semanticscholar.org": {
        "data": [
            {
                "title": "S2 paper",
                "abstract": "Abstract.",
                "url": "https://www.semanticscholar.org/paper/x",
                "year": 2023,
                "authors": [{"name": "Ada L"}],
                "externalIds": {"ArXiv": "2301.12345", "DOI": "10.1/x"},
            },
            {
                "title": "S2 pdf",
                "openAccessPdf": {"url": "https://host.example/p.pdf"},
                "publicationDate": "2022-05-06",
                "authors": [],
            },
        ]
    },
    "api.openalex.org": {
        "results": [
            {
                "id": "https://openalex.org/W1",
                "title": "OpenAlex work",
                "doi": "https://doi.org/10.2/y",
                "publication_date": "2021-03-04",
                "abstract_inverted_index": {"world": [1], "Hello": [0]},
                "authorships": [{"author": {"display_name": "Grace H"}}],
                "primary_location": {"landing_page_url": "https://journal.example/w1"},
            },
        ]
    },
    "api.crossref.org": {
        "message": {
            "items": [
                {
                    "DOI": "10.3/z",
                    "title": ["Crossref <i>article</i>"],
                    "URL": "https://doi.org/10.3/z",
                    "issued": {"date-parts": [[2020, 7]]},
                    "author": [{"given": "Alan", "family": "T"}],
                    "container-title": ["Journal of Tests"],
                },
                {"DOI": "10.3/none", "title": []},
                {
                    # a referee report has a DOI and a title, and is not a source
                    "DOI": "10.3/z/review1",
                    "type": "peer-review",
                    "title": ['Review for "Crossref article"'],
                    "URL": "https://doi.org/10.3/z/review1",
                },
            ]
        }
    },
}


def provider_handler(log):
    def handler(request):
        log.append(request)
        host = request.url.host
        if host == "export.arxiv.org":
            return httpx.Response(200, content=ARXIV_XML)
        return httpx.Response(200, json=RESPONSES[host])

    return handler


SETTINGS = {"searxng_url": "https://searx.example.org"}


class TestProviders:
    @pytest.mark.asyncio
    async def test_searxng_uses_the_json_api_of_the_configured_instance(self):
        log: list = []
        async with client_for(provider_handler(log)) as c:
            found = await PROVIDERS["searxng"].search("heat pumps", 10, SETTINGS, c)
        assert str(log[0].url).startswith("https://searx.example.org/search?")
        assert dict(log[0].url.params) == {
            "q": "heat pumps",
            "format": "json",
            "safesearch": "1",
        }
        assert [(c.title, c.url, c.snippet, c.date, c.provider) for c in found] == [
            (
                "A web page",
                "https://site.example/page",
                "Snippet text",
                "2026-02-03",
                "searxng",
            )
        ]

    @pytest.mark.asyncio
    async def test_searxng_without_a_url_is_a_configuration_error(self):
        assert PROVIDERS["searxng"].is_configured({}) is False
        with pytest.raises(ConfigurationError):
            await PROVIDERS["searxng"].search("x", 5, {}, None)

    @pytest.mark.asyncio
    async def test_searxng_403_explains_the_json_format_setting(self):
        async with client_for(lambda r: httpx.Response(403)) as c:
            with pytest.raises(ExternalServiceError, match="json format"):
                await PROVIDERS["searxng"].search("x", 5, SETTINGS, c)

    @pytest.mark.asyncio
    async def test_searxng_url_is_validated(self):
        async with client_for(lambda r: httpx.Response(200, json={})) as c:
            with pytest.raises(InvalidInputError):
                await PROVIDERS["searxng"].search(
                    "x", 5, {"searxng_url": "http://169.254.169.254"}, c
                )

    @pytest.mark.asyncio
    async def test_arxiv(self):
        log: list = []
        async with client_for(provider_handler(log)) as c:
            found = await PROVIDERS["arxiv"].search("transformers", 5, {}, c)
        assert dict(log[0].url.params)["search_query"] == "all:transformers"
        paper = found[0]
        assert paper.title == "Attention Is Still All You Need"
        assert paper.url == "https://arxiv.org/abs/2401.00001v2"
        assert paper.snippet == "We revisit transformers."
        assert (
            paper.date == "2024-01-01"
            and paper.authors == "A. One, B. Two, C. Three et al."
        )

    @pytest.mark.asyncio
    async def test_semantic_scholar_prefers_readable_links(self):
        async with client_for(provider_handler([])) as c:
            found = await PROVIDERS["semantic_scholar"].search("x", 5, {}, c)
        assert [(c.title, c.url, c.date) for c in found] == [
            ("S2 paper", "https://arxiv.org/abs/2301.12345", "2023"),
            ("S2 pdf", "https://host.example/p.pdf", "2022-05-06"),
        ]

    @pytest.mark.asyncio
    async def test_openalex_rebuilds_the_abstract(self):
        async with client_for(provider_handler([])) as c:
            found = await PROVIDERS["openalex"].search("x", 5, {}, c)
        assert found[0].url == "https://journal.example/w1"
        assert found[0].snippet == "Hello world" and found[0].authors == "Grace H"

    @pytest.mark.asyncio
    async def test_crossref(self):
        async with client_for(provider_handler([])) as c:
            found = await PROVIDERS["crossref"].search("x", 5, {}, c)
        assert len(found) == 1
        assert (found[0].title, found[0].url, found[0].date, found[0].authors) == (
            "Crossref article",
            "https://doi.org/10.3/z",
            "2020-07",
            "Alan T",
        )

    @pytest.mark.asyncio
    async def test_only_the_query_is_sent_to_a_provider(self):
        """No request carries anything but the query and fixed parameters."""
        log: list = []
        # The keyed web providers send their key by design; they are
        # covered in test_web_search_providers.py.
        keyless = [
            n for n, p in PROVIDERS.items() if not p.needs_key and n != "duckduckgo"
        ]
        async with client_for(provider_handler(log)) as c:
            for name in keyless:
                await PROVIDERS[name].search("solar storage", 5, SETTINGS, c)
        assert len(log) == len(keyless)
        for request in log:
            assert request.method == "GET" and request.content == b""
            assert (
                "authorization" not in request.headers
                and "cookie" not in request.headers
            )
            values = " ".join(dict(request.url.params).values())
            assert "solar storage" in values

    def test_registry_and_defaults(self):
        assert {
            "searxng",
            "arxiv",
            "semantic_scholar",
            "openalex",
            "crossref",
        } <= set(PROVIDERS)
        assert {
            "brave", "tavily", "serper", "exa", "bing", "google_pse",
            "duckduckgo", "kagi", "jina", "firecrawl",
        } <= set(PROVIDERS)  # fmt: skip
        assert all(
            isinstance(p, SearchProvider) and p.label for p in PROVIDERS.values()
        )
        # The keyless defaults work without setup; SearXNG needs its URL first.
        assert set(DEFAULT_ENABLED_PROVIDERS) <= set(PROVIDERS)
        assert "searxng" not in DEFAULT_ENABLED_PROVIDERS

    def test_clean_text_strips_markup_and_caps_length(self):
        assert clean_text("  a <b>b</b>\n c ") == "a b c"
        assert len(clean_text("x" * 900)) == 500


def cand(title, url, provider="arxiv", snippet=""):
    return Candidate(title=title, url=url, provider=provider, snippet=snippet)


class TestRanking:
    def test_the_same_link_from_two_lists_is_merged_and_rises(self):
        ranked = service.rank_candidates(
            "battery storage",
            ["battery storage"],
            [
                [
                    cand("Unrelated thing", "https://a.example/1"),
                    cand("Grid paper", "https://A.example/2/"),
                ],
                [
                    cand(
                        "Grid paper",
                        "http://a.example/2",
                        "openalex",
                        snippet="longer snippet",
                    )
                ],
            ],
        )
        assert [c.url for c in ranked][0] == "https://A.example/2/"
        assert len(ranked) == 2 and ranked[0].snippet == "longer snippet"

    def test_same_title_with_a_different_link_is_one_result(self):
        ranked = service.rank_candidates(
            "q",
            ["q"],
            [
                [cand("Same Paper", "https://arxiv.org/abs/1")],
                [cand("same paper ", "https://doi.org/10.1/x")],
            ],
        )
        assert len(ranked) == 1

    def test_question_terms_in_the_title_break_ties(self):
        ranked = service.rank_candidates(
            "perovskite solar cells",
            ["perovskite solar cells"],
            [
                [cand("Cooking with gas", "https://a.example/1")],
                [cand("Perovskite solar cells review", "https://a.example/2")],
            ],
        )
        assert ranked[0].title == "Perovskite solar cells review"


class FakeProvider(SearchProvider):
    def __init__(self, name, results=None, error=None):
        self.name, self.label = name, name.title()
        self.results, self.error, self.queries = results or [], error, []

    async def search(self, query, limit, settings, client=None):
        self.queries.append(query)
        if self.error:
            raise self.error
        return [Candidate(**vars(c)) for c in self.results]


@pytest.fixture
def fakes(monkeypatch):
    good = FakeProvider(
        "good",
        [
            cand("New paper", "https://new.example/p", "good"),
            cand("Known paper", "https://known.example/p?utm_source=x", "good"),
        ],
    )
    bad = FakeProvider("bad", error=ExternalServiceError("the server answered 500"))
    monkeypatch.setattr(service, "PROVIDERS", {"good": good, "bad": bad})
    monkeypatch.setattr(
        service,
        "notebook_source_keys",
        AsyncMock(
            return_value=(
                {service.normalize_url("https://known.example/p")},
                {"an existing title"},
            )
        ),
    )
    return good, bad


class TestRunDiscovery:
    @pytest.mark.asyncio
    async def test_results_already_in_the_notebook_are_left_out(self, fakes):
        result = await service.run_discovery("notebook:n1", "topic", ["good"], {})
        assert [c["url"] for c in result["candidates"]] == ["https://new.example/p"]
        assert result["already_in_notebook"] == 1
        assert result["queries"] == ["topic"] and result["warnings"] == []
        assert result["candidates"][0]["query"] == "topic"

    @pytest.mark.asyncio
    async def test_a_failing_provider_becomes_a_warning_not_a_failure(
        self, fakes, monkeypatch
    ):
        good, bad = fakes
        # Titles come from the database; this test must not need one.
        monkeypatch.setattr(service, "notebook_titles", AsyncMock(return_value=[]))
        progress: list = []

        async def report(update):
            progress.append(update)

        result = await service.run_discovery(
            "notebook:n1",
            "topic",
            ["good", "bad"],
            {},
            use_llm=True,
            propose=AsyncMock(return_value=["q one", "q two"]),
            progress=report,
        )
        assert len(result["candidates"]) == 1
        assert result["warnings"] == ["Bad: the server answered 500"]
        assert good.queries == ["q one", "q two"]
        assert bad.queries == ["q one"]  # not asked again after failing
        assert progress[-1]["stage"] == "ranking"
        assert {"stage": "searching", "done": 4, "total": 4} in progress

    @pytest.mark.asyncio
    async def test_the_model_sees_the_question_and_titles_only(
        self, fakes, monkeypatch
    ):
        monkeypatch.setattr(
            service, "notebook_titles", AsyncMock(return_value=["Title A", "Title B"])
        )
        propose = AsyncMock(return_value=["q"])
        await service.run_discovery(
            "notebook:n1", "my question", ["good"], {}, use_llm=True, propose=propose
        )
        propose.assert_awaited_once_with("my question", ["Title A", "Title B"])

    @pytest.mark.asyncio
    async def test_a_failed_query_proposal_falls_back_to_the_question(self, fakes):
        good, _ = fakes
        result = await service.run_discovery(
            "notebook:n1",
            "topic",
            ["good"],
            {},
            use_llm=True,
            propose=AsyncMock(side_effect=ConfigurationError("No chat model")),
        )
        assert good.queries == ["topic"]
        assert "Could not suggest queries" in result["warnings"][0]

    @pytest.mark.asyncio
    async def test_input_is_validated(self, fakes):
        with pytest.raises(InvalidInputError):
            await service.run_discovery("notebook:n1", "  ", ["good"], {})
        with pytest.raises(InvalidInputError):
            await service.run_discovery("notebook:n1", "topic", ["nope"], {})


class TestQueryProposal:
    def test_parse_queries_cleans_lists_and_caps_the_count(self):
        text = (
            '1. heat pump efficiency\n- "grid storage costs"\n\n* heat pump efficiency\n'
            + "\n".join(f"q{i}" for i in range(10))
        )
        queries = service.parse_queries(text)
        assert queries[:2] == ["heat pump efficiency", "grid storage costs"]
        assert len(queries) == 6 and len(set(queries)) == 6

    @pytest.mark.asyncio
    async def test_prompt_contains_titles_and_the_question_goes_as_the_user_turn(
        self, monkeypatch
    ):
        captured: dict = {}

        async def fake_generate(system_prompt, user_text, default_type, **kwargs):
            captured.update(system=system_prompt, user=user_text, type=default_type)
            return "query a\nquery b\nquery c"

        monkeypatch.setattr(service, "generate_text", fake_generate)
        queries = await service.propose_queries(
            "What about {{ 1+1 }}?", ["Existing {{ title }}"]
        )
        assert queries == ["query a", "query b", "query c"]
        assert "- Existing {{ title }}" in captured["system"]
        assert (
            captured["user"] == "What about {{ 1+1 }}?" and captured["type"] == "chat"
        )

    def test_prompt_without_titles(self):
        text = Prompter(prompt_template="discovery/queries").render(
            data={"titles": [], "max_queries": 6}
        )
        assert "no sources yet" in text and "between 3 and 6" in text

    @pytest.mark.asyncio
    async def test_titles_query_selects_titles_only(self, monkeypatch):
        seen: dict = {}

        async def query(q, params=None):
            seen["q"] = q
            return ["Title A", None, "Processing..."]

        monkeypatch.setattr(service, "repo_query", query)
        assert await service.notebook_titles("notebook:n1") == ["Title A"]
        assert "in.title" in seen["q"] and "full_text" not in seen["q"]


def stored_run(**extra):
    run = {
        "id": "discovery_run:r1",
        "notebook": "notebook:n1",
        "question": "topic",
        "candidates": [
            {"title": "One", "url": "https://a.example/1", "added_source_id": None},
            {
                "title": "Two",
                "url": "https://a.example/2",
                "added_source_id": "source:old",
            },
            {"title": "Three", "url": "https://a.example/3", "added_source_id": None},
        ],
    }
    run.update(extra)
    return run


class TestAddCandidates:
    @pytest.fixture
    def run_env(self, monkeypatch):
        updates: list = []

        async def update_run(run_id, **fields):
            updates.append(fields)

        monkeypatch.setattr(service, "get_run", AsyncMock(return_value=stored_run()))
        monkeypatch.setattr(service, "update_run", update_run)
        monkeypatch.setattr(
            service, "notebook_source_keys", AsyncMock(return_value=(set(), set()))
        )
        return updates

    @pytest.mark.asyncio
    async def test_only_ticked_results_of_this_run_are_added(self, run_env):
        ingested: list = []

        async def ingest(notebook_id, *, url=None, title=None, public_only=False):
            ingested.append((notebook_id, url, title))
            return "source:new1"

        result = await service.add_candidates(
            "discovery_run:r1",
            [
                "https://a.example/1",
                "https://a.example/2",
                "https://evil.example/not-a-result",
            ],
            ingest=ingest,
        )
        assert ingested == [("notebook:n1", "https://a.example/1", "One")]
        assert result["added"] == [
            {"url": "https://a.example/1", "source_id": "source:new1"}
        ]
        reasons = {s["reason"] for s in result["skipped"]}
        assert reasons == {"already in notebook", "not a result of this search"}
        saved = run_env[0]["candidates"]
        assert (
            saved[0]["added_source_id"] == "source:new1"
            and saved[2]["added_source_id"] is None
        )

    @pytest.mark.asyncio
    async def test_an_ingest_failure_skips_that_result_only(self, run_env):
        async def ingest(notebook_id, *, url=None, title=None, public_only=False):
            if url.endswith("/1"):
                raise InvalidInputError("blocked address")
            return "source:new3"

        result = await service.add_candidates(
            "discovery_run:r1",
            ["https://a.example/1", "https://a.example/3"],
            ingest=ingest,
        )
        assert [a["url"] for a in result["added"]] == ["https://a.example/3"]
        assert result["skipped"] == [
            {"url": "https://a.example/1", "reason": "blocked address"}
        ]

    @pytest.mark.asyncio
    async def test_empty_selection_is_rejected(self, run_env):
        with pytest.raises(InvalidInputError):
            await service.add_candidates("discovery_run:r1", [])

    @pytest.mark.asyncio
    async def test_run_ids_of_other_tables_are_not_found(self):
        with pytest.raises(NotFoundError):
            await service.get_run("notebook:n1")


class TestReport:
    @pytest.mark.asyncio
    async def test_ready_means_added_sources_have_text(self, monkeypatch):
        async def query(q, params=None):
            return [{"id": "source:old", "size": 1200}]

        monkeypatch.setattr(service, "repo_query", query)
        ready, pending = await service.added_sources_ready(stored_run())
        assert ready == ["source:old"] and pending == []

        async def empty(q, params=None):
            return [{"id": "source:old", "size": 0}]

        monkeypatch.setattr(service, "repo_query", empty)
        assert await service.added_sources_ready(stored_run()) == ([], ["source:old"])

    @pytest.mark.asyncio
    async def test_wait_gives_up_after_the_timeout(self, monkeypatch):
        monkeypatch.setattr(service, "get_run", AsyncMock(return_value=stored_run()))
        monkeypatch.setattr(
            service, "added_sources_ready", AsyncMock(return_value=([], ["source:old"]))
        )
        assert (
            await service.wait_for_sources("discovery_run:r1", timeout=0.02, poll=0.01)
            == []
        )

    @pytest.mark.asyncio
    async def test_report_is_written_as_a_note_from_the_ask_answer(self, monkeypatch):
        saved: list = []

        class FakeNote:
            def __init__(self, title, content, note_type):
                self.title, self.content, self.note_type = title, content, note_type
                self.id = "note:r"

            async def save(self):
                saved.append(self)

            async def add_to_notebook(self, notebook_id):
                self.notebook = notebook_id

        import open_notebook.domain.notebook as notebook_module

        monkeypatch.setattr(notebook_module, "Note", FakeNote)
        monkeypatch.setattr(service, "get_run", AsyncMock(return_value=stored_run()))
        asked: list = []

        async def answer(question, notebook_id):
            asked.append((question, notebook_id))
            return "Report with [source:old] citation"

        note_id = await service.write_report("discovery_run:r1", answer)
        assert note_id == "note:r" and saved[0].notebook == "notebook:n1"
        assert (
            saved[0].title == "Research report: topic"
            and "[source:old]" in saved[0].content
        )
        assert "QUESTION: topic" in asked[0][0] and asked[0][1] == "notebook:n1"

        async def blank(question, notebook_id):
            return "  "

        with pytest.raises(InvalidInputError):
            await service.write_report("discovery_run:r1", blank)
