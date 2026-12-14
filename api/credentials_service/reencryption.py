"""Re-encrypting stored API keys into the versioned PBKDF2 format (ADR-009)."""

from typing import Any, Dict, List, Literal

from loguru import logger

from api.credentials_service.providers import require_encryption_key
from open_notebook.utils.encryption import (
    PBKDF2_MARKER,
    decrypt_value,
    encrypt_value,
)

# Placeholder the domain layer substitutes when a stored key cannot be
# decrypted (open_notebook/domain/credential.py). Must never be re-encrypted:
# it is a marker of a previous failure, not a secret.
_UNDECRYPTABLE_PLACEHOLDER = "UNDECRYPTABLE"

# Closed set of per-record outcomes for the encryption-scheme pass.
ReencryptStatus = Literal["migrated", "skipped", "error"]


def _reencrypt_stored_value(stored: object) -> tuple[ReencryptStatus, str]:
    """
    Decide the fate of one stored api_key value.

    Returns (status, payload) where status is one of migrated, skipped, or
    error. Payload is the new marked value for migrated rows, otherwise a
    short reason code. Reasons carry record context only, never key material.

    Args:
        stored: The raw api_key value read from the database.

    Returns:
        Tuple of status and payload.
    """
    if stored is None or stored == "":
        return ("skipped", "empty")
    if not isinstance(stored, str):
        return ("error", "unexpected-type")
    if stored == _UNDECRYPTABLE_PLACEHOLDER:
        return ("error", "decrypt-placeholder")
    if stored.startswith(PBKDF2_MARKER):
        try:
            decrypt_value(stored)
        except ValueError:
            return ("error", "undecryptable-marked")
        return ("skipped", "already-migrated")
    try:
        secret = decrypt_value(stored)
    except ValueError:
        return ("error", "undecryptable-legacy")
    return ("migrated", encrypt_value(secret))


def _record_settled_outcome(
    status: ReencryptStatus,
    payload: str,
    label: str,
    skipped: List[str],
    errors: List[str],
) -> None:
    """
    Record a skipped/error outcome plus its log line.

    Only called for settled (non-migrated) outcomes; migrated rows take
    their own write path. Reasons carry record context only, never key
    material.

    Args:
        status: Settled outcome (skipped or error).
        payload: Skip reason or error reason.
        label: Record label for logs and summaries.
        skipped: Summary list to append skip entries to.
        errors: Summary list to append error entries to.
    """
    if status == "skipped":
        skipped.append(f"{label}: {payload}")
    else:
        logger.warning(f"[{label}] Left untouched: {payload}")
        errors.append(f"{label}: {payload}")


def _migrate_provider_config_entries(
    creds: Dict[str, Any],
    skipped: List[str],
    errors: List[str],
) -> List[str]:
    """
    Re-encrypt nested provider_configs entries in memory.

    Mutates entries with successfully decrypted values; undecryptable
    entries are left untouched and reported. Never writes to the database:
    the caller persists the map and owns the migrated labels, so a failed
    rewrite is never reported as migrated.

    Args:
        creds: The raw credentials map from the singleton record.
        skipped: Summary list to append skip entries to.
        errors: Summary list to append error entries to.

    Returns:
        Labels re-encrypted in memory, pending persistence.
    """
    pending: List[str] = []
    for provider, entries in creds.items():
        if not isinstance(entries, list):
            errors.append(f"provider_configs/{provider}: unexpected-group-type")
            continue
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                errors.append(
                    f"provider_configs/{provider}/{index}: unexpected-entry-type"
                )
                continue
            label = f"provider_configs/{provider}/{entry.get('name', index)}"
            try:
                status, payload = _reencrypt_stored_value(entry.get("api_key"))
            except Exception as e:
                logger.error(f"[{label}] Re-encryption FAILED: {type(e).__name__}")
                errors.append(f"{label}: unexpected-failure")
                continue
            if status == "migrated":
                entry["api_key"] = payload
                pending.append(label)
            else:
                _record_settled_outcome(status, payload, label, skipped, errors)
    return pending


async def migrate_encryption_scheme() -> dict:
    """
    Re-encrypt stored API keys into the versioned PBKDF2 format.

    One-shot, idempotent, and fail-closed per record. Reads raw database
    rows (never domain-decrypted objects, which can carry UNDECRYPTABLE
    placeholders) and writes a row back only when its value decrypted
    successfully. Undecryptable rows are left untouched and reported.

    Run as a single-admin operation: there is no locking, so concurrent
    credential edits during the pass can be overwritten. Re-running over a
    migrated corpus changes nothing.

    Returns dict with message, migrated, skipped, errors.
    """
    from open_notebook.database.repository import (
        ensure_record_id,
        repo_query,
        repo_update,
        repo_upsert,
    )
    from open_notebook.domain.provider_config import ProviderConfig

    logger.info("=== Starting encryption-scheme migration ===")

    require_encryption_key()
    logger.info("Encryption key verified")

    migrated: List[str] = []
    skipped: List[str] = []
    errors: List[str] = []

    rows = await repo_query("SELECT id, api_key FROM credential")
    for row in rows:
        record_id = str(row.get("id", ""))
        try:
            status, payload = _reencrypt_stored_value(row.get("api_key"))
        except Exception as e:
            logger.error(f"[{record_id}] Re-encryption FAILED: {type(e).__name__}")
            errors.append(f"{record_id}: unexpected-failure")
            continue
        if status == "migrated":
            try:
                await repo_update("credential", record_id, {"api_key": payload})
            except Exception as e:
                logger.error(f"[{record_id}] Write FAILED: {type(e).__name__}")
                errors.append(f"{record_id}: write-failed")
                continue
            logger.info(f"[{record_id}] Re-encrypted to versioned format")
            migrated.append(record_id)
        else:
            _record_settled_outcome(status, payload, record_id, skipped, errors)

    singleton_rows = await repo_query(
        "SELECT * FROM ONLY $record_id",
        {"record_id": ensure_record_id(ProviderConfig.record_id)},
    )
    if singleton_rows:
        data = singleton_rows[0] if isinstance(singleton_rows, list) else singleton_rows
        creds = data.get("credentials") if isinstance(data, dict) else None
        if isinstance(creds, dict):
            pending = _migrate_provider_config_entries(creds, skipped, errors)
            if pending:
                try:
                    await repo_upsert(
                        "open_notebook",
                        ProviderConfig.record_id,
                        {"credentials": creds},
                    )
                except Exception as e:
                    logger.error(f"Singleton rewrite FAILED: {type(e).__name__}")
                    errors.extend(f"{label}: write-failed" for label in pending)
                    pending = []
                migrated.extend(pending)

    logger.info(
        "=== Encryption-scheme migration complete === "
        f"migrated={len(migrated)} skipped={len(skipped)} errors={len(errors)}"
    )
    if migrated:
        logger.info(f"  Migrated: {', '.join(migrated)}")
    if errors:
        logger.error(f"  Errors: {'; '.join(errors)}")

    return {
        "message": (
            f"Encryption migration complete. Migrated {len(migrated)} "
            f"record(s) with {len(errors)} error(s)."
        ),
        "migrated": migrated,
        "skipped": skipped,
        "errors": errors,
    }
