"""Citation verification API (ADR-022).

Runs beside chat and Ask instead of inside them: a client asks for an answer
to be verified once the answer exists, so verification never delays a stream.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.permissions import (
    NB_VIEWER,
    Principal,
    accessible_notebook_ids,
    caller,
    get_principal,
    require_admin,
    require_note_role,
    require_notebook_role,
    require_source_role,
)
from api.principal import KIND_ACCESS_KEY, KIND_USER
from api.routers._chat_shared import (
    chat_session_owners,
    require_context_items,
)
from open_notebook.citations import (
    Passage,
    PassageLedger,
    VerificationResult,
    ledger_from_context,
)
from open_notebook.citations.service import (
    fetch_records,
    run_verification,
    store_verification,
)
from open_notebook.citations.text import find_markers, mask_code
from open_notebook.domain.citation import (
    CitationSettings,
    CitationVerification,
    answer_hash,
)
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import (
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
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


async def _require_session(principal: Principal, session_id: str) -> str:
    """The chat session a verification belongs to must be the caller's."""
    key = _session_key(session_id)
    if principal.kind not in (KIND_USER, KIND_ACCESS_KEY):
        return key
    owners = await chat_session_owners([key])
    if key not in owners:
        raise NotFoundError("Chat session not found")
    owner = owners[key]
    if owner != principal.user_id and not (
        owner is None and principal.sees_all_notebooks
    ):
        raise NotFoundError("Chat session not found")
    return key


async def _readable(principal: Principal, ref_id: str, row: Dict[str, Any]) -> bool:
    try:
        if ref_id.startswith("note:"):
            await require_note_role(principal, ref_id, NB_VIEWER)
        elif ref_id.startswith("source_insight:"):
            if not row.get("source"):
                return False
            await require_source_role(principal, str(row["source"]), NB_VIEWER)
        else:
            await require_source_role(principal, ref_id, NB_VIEWER)
    except (NotFoundError, PermissionDeniedError):
        return False
    return True


async def _add_readable_cited_records(
    principal: Principal, answer: str, ledger: PassageLedger
) -> None:
    """
    ``add_cited_records`` for this caller: a cited id that was not supplied is
    loaded only when the caller may read it, so an answer cannot be used to
    pull the text of someone else's source or note.
    """
    missing = [
        m.ref_id for m in find_markers(mask_code(answer)) if m.ref_id not in ledger
    ]
    if not missing:
        return
    for ref_id, row in (await fetch_records(missing)).items():
        if not await _readable(principal, ref_id, row):
            continue
        text = row.get("text")
        ledger.add(
            ref_id,
            text
            if isinstance(text, str) and text.strip()
            else (row.get("title") or ref_id),
            title=row.get("title"),
            parent_id=str(row["source"]) if row.get("source") else None,
            supplied=False,
        )


async def _build_ledger(
    request: CitationVerifyRequest, principal: Optional[Principal] = None
) -> PassageLedger:
    principal = caller(principal)
    if request.notebook_id:
        await require_notebook_role(principal, request.notebook_id, NB_VIEWER)
        await require_context_items(principal, request.context_config)
    if request.source_id:
        await require_source_role(principal, request.source_id, NB_VIEWER)
    ledger = ledger_from_context(request.context)
    if (
        request.session_id
        and not request.context
        and not request.notebook_id
        and not request.source_id
        and not request.passages
        # Retrieval again over the chat's scope would reach every notebook of
        # a tag or the library: only for callers who can read all of them.
        and await accessible_notebook_ids(principal) is None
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
async def verify_citations(
    request: CitationVerifyRequest, principal: Principal = Depends(get_principal)
):
    """Verify the citations of one answer against the context it was given.

    Supply the context in any of four ways (they are merged): the `context`
    object, `notebook_id` + `context_config`, `source_id`, or explicit
    `passages`. With none of them and the `session_id` of a library chat, the
    passages retrieved for the question this answer replied to are used. With
    nothing at all, cited records are loaded from the database and the result
    marks them as not having been in context.
    """
    principal = caller(principal)
    session_key = (
        await _require_session(principal, request.session_id)
        if request.session_id
        else None
    )
    ledger = await _build_ledger(request, principal)
    await _add_readable_cited_records(principal, request.answer, ledger)
    result = await run_verification(
        request.answer,
        ledger,
        llm_entailment=request.llm_entailment,
        resolve_missing=False,
    )
    stored = False
    if session_key:
        if not principal.can_write:
            raise PermissionDeniedError("This access key can only read.")
        await store_verification(
            session_key, request.answer, result, request.message_id
        )
        stored = True
    return CitationVerifyResponse(
        **result.model_dump(),
        stored=stored,
        passages=ledger.manifest() if request.include_passages else None,
    )


@router.post("/citations/verifications/lookup", response_model=CitationLookupResponse)
async def lookup_verifications(
    request: CitationLookupRequest, principal: Principal = Depends(get_principal)
):
    """Stored results for a session's answers, in the order given (null when
    an answer has not been verified)."""
    key = await _require_session(caller(principal), request.session_id)
    hashes = [answer_hash(answer) for answer in request.answers]
    found = await CitationVerification.find(key, hashes)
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
    principal: Principal = Depends(get_principal),
):
    key = await _require_session(caller(principal), session_id)
    records = await CitationVerification.for_session(key)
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
    principal: Principal = Depends(get_principal),
):
    principal = caller(principal)
    key = await _require_session(principal, session_id)
    if not principal.can_write:
        raise PermissionDeniedError("This access key can only read.")
    await CitationVerification.delete_for_session(key)
    return {"success": True}


@router.get("/citations/settings", response_model=CitationSettingsResponse)
async def get_citation_settings():
    return _settings_response(await CitationSettings.get_instance())


@router.put("/citations/settings", response_model=CitationSettingsResponse)
async def update_citation_settings(
    update: CitationSettingsUpdate, principal: Principal = Depends(require_admin)
):
    """Instance-wide settings: admins only."""
    settings = await CitationSettings.get_instance()
    changes = update.model_dump(exclude_unset=True)
    if "entailment_model" in changes and changes["entailment_model"] == "":
        changes["entailment_model"] = None
    for key, value in changes.items():
        setattr(settings, key, value)
    await settings.update()
    return _settings_response(settings)
