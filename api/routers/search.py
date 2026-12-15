import json
from typing import AsyncGenerator, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from loguru import logger

from api.models import AskRequest, AskResponse, SearchRequest, SearchResponse
from api.permissions import Principal, get_principal, scope_notebook_ids
from open_notebook.ai.models import Model, model_manager
from open_notebook.domain.notebook import (
    resolve_notebook_scope,
    text_search,
    vector_search,
)
from open_notebook.exceptions import (
    DatabaseOperationError,
    InvalidInputError,
    OpenNotebookError,
)
from open_notebook.graphs.ask import graph as ask_graph

router = APIRouter()

NOTHING_TO_ASK = "You have no notebooks to ask about yet."


async def _allowed_scope(
    principal: Principal, requested: Optional[List[str]]
) -> Optional[List[str]]:
    """
    The notebooks a search or an ask may look in (ADR-029): the requested ones
    (validated, each readable), else every notebook the caller can read. An
    empty list means "the whole knowledge base" to the search functions, so
    a caller who can read nothing gets None here and must get no results.
    """
    requested_ids = await resolve_notebook_scope(requested or [])
    allowed = await scope_notebook_ids(principal, requested_ids)
    if allowed is None:
        return []  # everything
    return allowed or None


async def verify_ask_answer(
    final_answer: Optional[str], passages: List[dict]
) -> Optional[dict]:
    """Verify an Ask answer's citations against the search hits it was written
    from. Best effort: returns None when disabled or when verification fails."""
    if not final_answer:
        return None
    try:
        from open_notebook.citations.service import (
            ledger_for_search_results,
            run_verification,
        )
        from open_notebook.domain.citation import CitationSettings

        settings = await CitationSettings.get_instance()
        if not settings.enabled:
            return None
        ledger = await ledger_for_search_results(passages)
        result = await run_verification(final_answer, ledger, settings=settings)
        return result.model_dump(mode="json")
    except Exception as e:
        logger.warning(f"Citation verification skipped for this Ask answer: {e}")
        return None


@router.post("/search", response_model=SearchResponse)
async def search_knowledge_base(
    search_request: SearchRequest, principal: Principal = Depends(get_principal)
):
    """Search the notebooks the caller can read, by text or by meaning."""
    try:
        scope = await _allowed_scope(principal, search_request.scope_notebook_ids)
        if scope is None:
            return SearchResponse(
                results=[], total_count=0, search_type=search_request.type
            )
        notebook_ids = scope

        if search_request.chunk_types:
            return await _search_chunk_types(search_request, notebook_ids)

        if search_request.type == "vector":
            # Check if embedding model is available for vector search
            if not await model_manager.get_embedding_model():
                raise HTTPException(
                    status_code=400,
                    detail="Vector search requires an embedding model. Please configure one in the Models section.",
                )

            results = await vector_search(
                keyword=search_request.query,
                results=search_request.limit,
                source=search_request.search_sources,
                note=search_request.search_notes,
                minimum_score=search_request.minimum_score,
                notebook_ids=notebook_ids,
            )
        else:
            # Text search
            results = await text_search(
                keyword=search_request.query,
                results=search_request.limit,
                source=search_request.search_sources,
                note=search_request.search_notes,
                notebook_ids=notebook_ids,
            )

        return SearchResponse(
            results=results or [],
            total_count=len(results) if results else 0,
            search_type=search_request.type,
        )

    except InvalidInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except DatabaseOperationError as e:
        logger.error(f"Database error during search: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Search failed: {str(e)}")
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Unexpected error during search: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Search failed: {str(e)}")


async def _search_chunk_types(
    search_request: SearchRequest, notebook_ids: List[str]
) -> SearchResponse:
    """Search source chunks of the requested types only (ADR-036)."""
    from open_notebook.chunk_search import chunk_text_search, chunk_vector_search

    chunk_types = list(search_request.chunk_types or [])
    if search_request.type == "vector":
        if not await model_manager.get_embedding_model():
            raise HTTPException(
                status_code=400,
                detail="Vector search requires an embedding model. Please configure one in the Models section.",
            )
        results = await chunk_vector_search(
            search_request.query,
            search_request.limit,
            chunk_types,
            minimum_score=search_request.minimum_score,
            notebook_ids=notebook_ids,
        )
    else:
        results = await chunk_text_search(
            search_request.query,
            search_request.limit,
            chunk_types,
            notebook_ids=notebook_ids,
        )
    return SearchResponse(
        results=results, total_count=len(results), search_type=search_request.type
    )


async def stream_ask_response(
    question: str,
    strategy_model: Model,
    answer_model: Model,
    final_answer_model: Model,
    notebook_ids: List[str],
) -> AsyncGenerator[str, None]:
    """Stream the ask response as Server-Sent Events."""
    try:
        final_answer = None
        passages: List[dict] = []

        # LangGraph accepts a partial state dict at runtime, but its typed
        # overloads require the full state type (langgraph typing limitation).
        async for chunk in ask_graph.astream(  # type: ignore[call-overload]
            input=dict(question=question, notebook_ids=notebook_ids),
            config=dict(
                configurable=dict(
                    strategy_model=strategy_model.id,
                    answer_model=answer_model.id,
                    final_answer_model=final_answer_model.id,
                )
            ),
            stream_mode="updates",
        ):
            if "agent" in chunk:
                strategy_data = {
                    "type": "strategy",
                    "reasoning": chunk["agent"]["strategy"].reasoning,
                    "searches": [
                        {"term": search.term, "instructions": search.instructions}
                        for search in chunk["agent"]["strategy"].searches
                    ],
                }
                yield f"data: {json.dumps(strategy_data)}\n\n"

            elif "provide_answer" in chunk:
                passages.extend(chunk["provide_answer"].get("passages") or [])
                for answer in chunk["provide_answer"]["answers"]:
                    answer_data = {"type": "answer", "content": answer}
                    yield f"data: {json.dumps(answer_data)}\n\n"

            elif "write_final_answer" in chunk:
                final_answer = chunk["write_final_answer"]["final_answer"]
                final_data = {"type": "final_answer", "content": final_answer}
                yield f"data: {json.dumps(final_data)}\n\n"

        # Send completion signal
        completion_data = {"type": "complete", "final_answer": final_answer}
        yield f"data: {json.dumps(completion_data)}\n\n"

        # Citation verification runs after `complete`, so it never delays the
        # answer; clients that do not know the event ignore it (ADR-022).
        verification = await verify_ask_answer(final_answer, passages)
        if verification is not None:
            yield f"data: {json.dumps({'type': 'verification', 'result': verification})}\n\n"

    except Exception as e:
        from open_notebook.utils.error_classifier import classify_error

        # Typed errors already carry a user-facing message; only raw provider
        # exceptions need classifying.
        if isinstance(e, OpenNotebookError):
            user_message = str(e)
        else:
            _, user_message = classify_error(e)
        logger.error(f"Error in ask streaming: {str(e)}")
        error_data = {"type": "error", "message": user_message}
        yield f"data: {json.dumps(error_data)}\n\n"


@router.post("/search/ask")
async def ask_knowledge_base(
    ask_request: AskRequest, principal: Principal = Depends(get_principal)
):
    """Ask the knowledge base a question using AI models."""
    try:
        # Cheapest check first: a malformed or unknown scope fails before any
        # model lookup or embedding check can mask it.
        scope = await _allowed_scope(principal, ask_request.scope_notebook_ids)
        if scope is None:
            raise InvalidInputError(NOTHING_TO_ASK)
        notebook_ids = scope

        # Validate models exist
        strategy_model = await Model.get(ask_request.strategy_model)
        answer_model = await Model.get(ask_request.answer_model)
        final_answer_model = await Model.get(ask_request.final_answer_model)

        if not strategy_model:
            raise HTTPException(
                status_code=400,
                detail=f"Strategy model {ask_request.strategy_model} not found",
            )
        if not answer_model:
            raise HTTPException(
                status_code=400,
                detail=f"Answer model {ask_request.answer_model} not found",
            )
        if not final_answer_model:
            raise HTTPException(
                status_code=400,
                detail=f"Final answer model {ask_request.final_answer_model} not found",
            )

        # Check if embedding model is available
        if not await model_manager.get_embedding_model():
            raise HTTPException(
                status_code=400,
                detail="Ask feature requires an embedding model. Please configure one in the Models section.",
            )

        # For streaming response
        return StreamingResponse(
            stream_ask_response(
                ask_request.question,
                strategy_model,
                answer_model,
                final_answer_model,
                notebook_ids,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error in ask endpoint: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Ask operation failed: {str(e)}")


@router.post("/search/ask/simple", response_model=AskResponse)
async def ask_knowledge_base_simple(
    ask_request: AskRequest, principal: Principal = Depends(get_principal)
):
    """Ask the knowledge base a question and return a simple response (non-streaming)."""
    try:
        # Cheapest check first: a malformed or unknown scope fails before any
        # model lookup or embedding check can mask it.
        scope = await _allowed_scope(principal, ask_request.scope_notebook_ids)
        if scope is None:
            raise InvalidInputError(NOTHING_TO_ASK)
        notebook_ids = scope

        # Validate models exist
        strategy_model = await Model.get(ask_request.strategy_model)
        answer_model = await Model.get(ask_request.answer_model)
        final_answer_model = await Model.get(ask_request.final_answer_model)

        if not strategy_model:
            raise HTTPException(
                status_code=400,
                detail=f"Strategy model {ask_request.strategy_model} not found",
            )
        if not answer_model:
            raise HTTPException(
                status_code=400,
                detail=f"Answer model {ask_request.answer_model} not found",
            )
        if not final_answer_model:
            raise HTTPException(
                status_code=400,
                detail=f"Final answer model {ask_request.final_answer_model} not found",
            )

        # Check if embedding model is available
        if not await model_manager.get_embedding_model():
            raise HTTPException(
                status_code=400,
                detail="Ask feature requires an embedding model. Please configure one in the Models section.",
            )

        # Run the ask graph and get final result
        final_answer = None
        # LangGraph accepts a partial state dict at runtime, but its typed
        # overloads require the full state type (langgraph typing limitation).
        async for chunk in ask_graph.astream(  # type: ignore[call-overload]
            input=dict(question=ask_request.question, notebook_ids=notebook_ids),
            config=dict(
                configurable=dict(
                    strategy_model=strategy_model.id,
                    answer_model=answer_model.id,
                    final_answer_model=final_answer_model.id,
                )
            ),
            stream_mode="updates",
        ):
            if "write_final_answer" in chunk:
                final_answer = chunk["write_final_answer"]["final_answer"]

        if not final_answer:
            raise HTTPException(status_code=500, detail="No answer generated")

        return AskResponse(answer=final_answer, question=ask_request.question)

    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error in ask simple endpoint: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Ask operation failed: {str(e)}")
