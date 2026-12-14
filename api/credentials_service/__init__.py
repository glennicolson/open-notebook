"""
Credentials Service

Business logic for managing AI provider credentials, behind the functions
the credentials router, the local preset and the sources router import from
this package:

- ``providers``: env-var configuration per provider and the status the UI shows
- ``connection``: testing a stored credential
- ``discovery``: listing a provider's models and registering the chosen ones
- ``migration``: moving ProviderConfig entries and env vars into credentials
- ``reencryption``: the one-shot pass to the versioned encryption format

All functions raise ValueError for business errors (router converts to HTTPException).
"""

from api.credentials_service import (
    connection,
    discovery,
    migration,
    providers,
    reencryption,
)
from api.credentials_service.connection import test_credential
from api.credentials_service.discovery import discover_with_config, register_models
from api.credentials_service.migration import (
    migrate_from_env,
    migrate_from_provider_config,
)
from api.credentials_service.providers import (
    PROVIDER_ENV_CONFIG,
    PROVIDER_MODALITIES,
    check_env_configured,
    create_credential_from_env,
    credential_to_response,
    ensure_provider_required_fields,
    get_default_modalities,
    get_env_status,
    get_provider_status,
    require_encryption_key,
)
from api.credentials_service.reencryption import (
    _reencrypt_stored_value,
    migrate_encryption_scheme,
)
from open_notebook.domain.credential import Credential
from open_notebook.utils.encryption import (
    DEFAULT_ENCRYPTION_KEY,
    require_private_encryption_key,
)
from open_notebook.utils.url_validation import validate_url

__all__ = [
    "DEFAULT_ENCRYPTION_KEY",
    "PROVIDER_ENV_CONFIG",
    "PROVIDER_MODALITIES",
    "Credential",
    "_reencrypt_stored_value",
    "check_env_configured",
    "connection",
    "create_credential_from_env",
    "credential_to_response",
    "discover_with_config",
    "discovery",
    "ensure_provider_required_fields",
    "get_default_modalities",
    "get_env_status",
    "get_provider_status",
    "migrate_encryption_scheme",
    "migrate_from_env",
    "migrate_from_provider_config",
    "migration",
    "providers",
    "reencryption",
    "register_models",
    "require_encryption_key",
    "require_private_encryption_key",
    "test_credential",
    "validate_url",
]
