"""Secrets for services that are not AI models (search keys, SMTP, MCP headers).

They are stored as ordinary ``Credential`` records, so they get the same
encryption at rest, the same re-encryption on a key change, and the same
"never returned by an endpoint" rule as provider keys. The provider field is
``service:<scope>`` (for example ``service:websearch``) and the record name is
the key within that scope (for example ``brave``). The credentials endpoint
for AI providers leaves these records out of its list.
"""

from typing import Dict, List, Optional

from pydantic import SecretStr

from open_notebook.domain.credential import Credential

SERVICE_PREFIX = "service:"
SERVICE_MODALITY = "service"


def service_provider(scope: str) -> str:
    return f"{SERVICE_PREFIX}{scope}".lower()


def is_service_provider(provider: Optional[str]) -> bool:
    return str(provider or "").lower().startswith(SERVICE_PREFIX)


async def _records(scope: str) -> List[Credential]:
    return await Credential.get_by_provider(service_provider(scope))


async def get_secret(scope: str, name: str) -> Optional[str]:
    """The stored value, or None when there is none (or it cannot be read)."""
    for record in await _records(scope):
        if record.name == name and record.api_key:
            value = record.api_key.get_secret_value()
            if value and value != "UNDECRYPTABLE":
                return value
    return None


async def get_secrets(scope: str) -> Dict[str, str]:
    """Every readable value in a scope, by name."""
    found: Dict[str, str] = {}
    for record in await _records(scope):
        if record.api_key:
            value = record.api_key.get_secret_value()
            if value and value != "UNDECRYPTABLE":
                found[record.name] = value
    return found


async def secret_names(scope: str) -> List[str]:
    """Names that have a value stored. Never the values."""
    return sorted(
        {record.name for record in await _records(scope) if record.api_key is not None}
    )


async def set_secret(scope: str, name: str, value: Optional[str]) -> None:
    """Store, replace or (with an empty value) delete one secret."""
    existing = [record for record in await _records(scope) if record.name == name]
    if not value:
        for record in existing:
            await record.delete()
        return
    if existing:
        record = existing[0]
        record.api_key = SecretStr(value)
        await record.save()
        for extra in existing[1:]:
            await extra.delete()
        return
    record = Credential(
        name=name,
        provider=service_provider(scope),
        modalities=[SERVICE_MODALITY],
        api_key=SecretStr(value),
    )
    await record.save()


async def delete_scope(scope: str) -> None:
    for record in await _records(scope):
        await record.delete()
