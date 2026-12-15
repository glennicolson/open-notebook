"""Citation verification API (ADR-022).

Runs beside chat and Ask instead of inside them: a client asks for an answer
to be verified once the answer exists, so verification never delays a stream.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from open_notebook.citations import (
    Passage,
    PassageLedger,
    VerificationResult,
    ledger_from_context,
)
from open_notebook.citations.service import run_verification, store_verification
from open_notebook.domain.citation import (
    CitationSettings,
    CitationVerification,
    answer_hash,
)
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils.context_builder import (
    build_notebook_context,
    build_source_context,
)

router = APIRouter()

MAX_ANSWER_CHARS = 200_000


class PassageInput(BaseModel):
    ref_id: str = Field(..., description="Record id, e.g. source:abc or note:xyz")
    text: str = Field(..., description="Text supplied to the model for this record")
    title: Optional[str] = None
    parent_id: Optional[str] = None


class CitationVerifyRequest(BaseModel):
    answer: str = Field(..., min_length=1, max_length=MAX_ANSWER_CHARS)
    context: Optional[Dict[str, Any]] = Field(
        None, description="The context object returned by POST /api/chat/context"
    )
    notebook_id: Optional[str] = Field(
        None, description="With context_config: rebuild the notebook chat context"
    )
    context_config: Optional[Dict[str, Any]] = None
    source_id: Optional[str] = Field(
        None, description="Source chat: the source in context"
    )
    passages: Optional[List[PassageInput]] = Field(
        None, description="Explicit passages, for callers that built their own context"
    )
    session_id: Optional[str] = Field(
        None, description="Chat session; when set the result is stored with it"
    )
    message_id: Optional[str] = None
    llm_entailment: Optional[bool] = Field(
        None, description="Override the stored setting for this call"
    )
    include_passages: bool = Field(False, description="Return the supplied passages")


class CitationVerifyResponse(VerificationResult):
    stored: bool = False
    passages: Optional[List[Passage]] = None


class CitationLookupRequest(BaseModel):
    session_id: str
    answers: List[str] = Field(..., max_length=500)


class CitationLookupResponse(BaseModel):
    results: List[Optional[VerificationResult]]


class StoredVerificationResponse(BaseModel):
    id: str
    session_id: str
    answer_hash: str
    message_id: Optional[str] = None
    result: VerificationResult


class CitationSettingsResponse(BaseModel):
    enabled: bool
    use_embeddings: bool
    flag_uncited: bool
    llm_entailment: bool
    entailment_model: Optional[str] = None


class CitationSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    use_embeddings: Optional[bool] = None
    flag_uncited: Optional[bool] = None
    llm_entailment: Optional[bool] = None
    entailment_model: Optional[str] = None


def _session_key(session_id: str) -> str:
    session_id = session_id.strip()
    if not session_id:
        raise InvalidInputError("session_id cannot be empty")
    return session_id if ":" in session_id else f"chat_session:{session_id}"


async def _build_ledger(request: CitationVerifyRequest) -> PassageLedger:
    ledger = ledger_from_context(request.context)
    if (
        request.session_id
        and not request.context
        and not request.notebook_id
        and not request.source_id
        and not request.passages
    ):
        # A library chat retrieves its context per question; with only the
        # session to go on, rebuild what this answer was given.
        from open_notebook.library_chat import ledger_for_library_answer

        library = await ledger_for_library_answer(
            _session_key(request.session_id), request.answer
        )
        if library is not None:
            _merge(ledger, library)
    if request.notebook_id:
        notebook = await Notebook.get(request.notebook_id)
        context, _ = await build_notebook_context(notebook, request.context_config)
        _merge(ledger, ledger_from_context(context))
    if request.source_id:
        _merge(
            ledger, ledger_from_context(await build_source_context(request.source_id))
        )
    for passage in request.passages or []:
        if (
            ledger.add(
                passage.ref_id,
                passage.text,
                title=passage.title,
                parent_id=passage.parent_id,
            )
            is None
        ):
            raise InvalidInputError(
                f"Passage ref_id must be a source, note or source_insight id with text: {passage.ref_id}"
            )
    return ledger


def _merge(target: PassageLedger, other: PassageLedger) -> None:
    for ref_id in other.ref_ids():
        record = other.get(ref_id)
        if record is not None:
            target.add(
                record.ref_id,
                record.text,
                title=record.title,
                parent_id=record.parent_id,
                segments=record.segments,
                supplied=record.supplied,
                located=record.located,
            )


def _settings_response(settings: CitationSettings) -> CitationSettingsResponse:
    return CitationSettingsResponse(
        enabled=bool(settings.enabled),
        use_embeddings=bool(settings.use_embeddings),
        flag_uncited=bool(settings.flag_uncited),
        llm_entailment=bool(settings.llm_entailment),
        entailment_model=settings.entailment_model,
    )


@router.post("/citations/verify", response_model=CitationVerifyResponse)
async def verify_citations(request: CitationVerifyRequest):
    """Verify the citations of one answer against the context it was given.

    Supply the context in any of four ways (they are merged): the `context`
    object, `notebook_id` + `context_config`, `source_id`, or explicit
    `passages`. With none of them and the `session_id` of a library chat, the
    passages retrieved for the question this answer replied to are used. With
    nothing at all, cited records are loaded from the database and the result
    marks them as not having been in context.
    """
    ledger = await _build_ledger(request)
    result = await run_verification(
        request.answer, ledger, llm_entailment=request.llm_entailment
    )
    stored = False
    if request.session_id:
        await store_verification(
            _session_key(request.session_id), request.answer, result, request.message_id
        )
        stored = True
    return CitationVerifyResponse(
        **result.model_dump(),
        stored=stored,
        passages=ledger.manifest() if request.include_passages else None,
    )


@router.post("/citations/verifications/lookup", response_model=CitationLookupResponse)
async def lookup_verifications(request: CitationLookupRequest):
    """Stored results for a session's answers, in the order given (null when
    an answer has not been verified)."""
    hashes = [answer_hash(answer) for answer in request.answers]
    found = await CitationVerification.find(_session_key(request.session_id), hashes)
    return CitationLookupResponse(
        results=[
            VerificationResult(**found[digest].verification())
            if digest in found
            else None
            for digest in hashes
        ]
    )


@router.get("/citations/verifications", response_model=List[StoredVerificationResponse])
async def list_verifications(
    session_id: str = Query(..., description="Chat session id"),
):
    records = await CitationVerification.for_session(_session_key(session_id))
    return [
        StoredVerificationResponse(
            id=record.id or "",
            session_id=record.session_id,
            answer_hash=record.answer_hash,
            message_id=record.message_id,
            result=VerificationResult(**record.verification()),
        )
        for record in records
    ]


@router.delete("/citations/verifications")
async def delete_verifications(
    session_id: str = Query(..., description="Chat session id"),
):
    await CitationVerification.delete_for_session(_session_key(session_id))
    return {"success": True}


@router.get("/citations/settings", response_model=CitationSettingsResponse)
async def get_citation_settings():
    return _settings_response(await CitationSettings.get_instance())


@router.put("/citations/settings", response_model=CitationSettingsResponse)
async def update_citation_settings(update: CitationSettingsUpdate):
    settings = await CitationSettings.get_instance()
    changes = update.model_dump(exclude_unset=True)
    if "entailment_model" in changes and changes["entailment_model"] == "":
        changes["entailment_model"] = None
    for key, value in changes.items():
        setattr(settings, key, value)
    await settings.update()
    return _settings_response(settings)
