"""Citation verification settings and stored results (ADR-022)."""

import hashlib
from typing import Any, ClassVar, Dict, List, Optional

from pydantic import Field

from open_notebook.database.repository import repo_query
from open_notebook.domain.base import ObjectModel, RecordModel


def answer_hash(answer: str) -> str:
    """Key a stored verification by the answer text, not by a message id:
    chat message ids change between the stream and the stored thread."""
    return hashlib.sha256(answer.strip().encode("utf-8")).hexdigest()


class CitationSettings(RecordModel):
    record_id: ClassVar[str] = "open_notebook:citation_settings"
    enabled: Optional[bool] = Field(
        True, description="Verify citations after an answer"
    )
    use_embeddings: Optional[bool] = Field(
        True,
        description="Use the embedding model, when one is set, to catch paraphrase",
    )
    flag_uncited: Optional[bool] = Field(
        True, description="Flag factual-looking sentences that cite nothing"
    )
    llm_entailment: Optional[bool] = Field(
        False,
        description="Re-judge cited sentences with a language model (extra calls)",
    )
    entailment_model: Optional[str] = Field(
        None, description="Model for the entailment check; unset uses the tools default"
    )


class CitationVerification(ObjectModel):
    table_name: ClassVar[str] = "citation_verification"
    nullable_fields: ClassVar[set[str]] = {"message_id"}
    session_id: str
    answer_hash: str
    message_id: Optional[str] = None
    result: Dict[str, Any]
    # Set by re-sync (open_notebook/resync.py) when cited text changed.
    stale_passages: Optional[List[str]] = None

    def verification(self) -> Dict[str, Any]:
        """The stored result with the passages re-sync flagged since."""
        return {**self.result, "stale_passages": list(self.stale_passages or [])}

    @classmethod
    async def find(
        cls, session_id: str, hashes: List[str]
    ) -> Dict[str, "CitationVerification"]:
        if not session_id or not hashes:
            return {}
        rows = await repo_query(
            "SELECT * FROM citation_verification WHERE session_id = $session_id AND answer_hash IN $hashes",
            {"session_id": session_id, "hashes": hashes},
        )
        return {row["answer_hash"]: cls(**row) for row in rows}

    @classmethod
    async def for_session(cls, session_id: str) -> List["CitationVerification"]:
        rows = await repo_query(
            "SELECT * FROM citation_verification WHERE session_id = $session_id ORDER BY created ASC",
            {"session_id": session_id},
        )
        return [cls(**row) for row in rows]

    @classmethod
    async def delete_for_session(cls, session_id: str) -> None:
        await repo_query(
            "DELETE citation_verification WHERE session_id = $session_id",
            {"session_id": session_id},
        )
