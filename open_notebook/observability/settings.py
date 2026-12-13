"""The privacy / usage-recording settings and their environment overrides.

Stored with the other application settings on the content-settings record
(``open_notebook.domain.content_settings.ContentSettings``).
"""

from typing import Any, Dict, Optional

from open_notebook.domain.content_settings import ContentSettings
from open_notebook.exceptions import ConfigurationError, InvalidInputError

from . import local_only, recorder
from .destinations import ALLOWED_HOSTS_ENV, _allowed_hosts


def _status(settings: ContentSettings) -> Dict[str, Any]:
    env_local_only = local_only.local_only_forced_by_env()
    env_tracking_off = recorder.tracking_disabled_by_env()
    stored_local_only = bool(settings.local_only_mode)
    stored_tracking = (
        True
        if settings.usage_tracking_enabled is None
        else bool(settings.usage_tracking_enabled)
    )
    return {
        "local_only": env_local_only or stored_local_only,
        # True when the environment forces local-only on: the toggle is locked.
        "local_only_locked": env_local_only,
        "local_only_env_var": local_only.LOCAL_ONLY_ENV,
        "recording_enabled": stored_tracking and not env_tracking_off,
        "recording_locked": env_tracking_off,
        "recording_env_var": recorder.TRACKING_ENV,
        "retention_days": recorder.clamp_retention_days(settings.usage_retention_days),
        "allowed_hosts": list(_allowed_hosts()),
        "allowed_hosts_env_var": ALLOWED_HOSTS_ENV,
    }


async def get_privacy_status() -> Dict[str, Any]:
    settings = await ContentSettings.get_instance(force_reload=True)
    local_only.remember_stored_value(bool(settings.local_only_mode))
    return _status(settings)


async def update_privacy_settings(
    *,
    local_only_mode: Optional[bool] = None,
    recording_enabled: Optional[bool] = None,
    retention_days: Optional[int] = None,
) -> Dict[str, Any]:
    """Change the stored settings. Refuses a change the environment overrides."""
    if local_only_mode is False and local_only.local_only_forced_by_env():
        raise ConfigurationError(
            f"Local-only mode is turned on by {local_only.LOCAL_ONLY_ENV} in the "
            "environment and cannot be turned off here."
        )
    if recording_enabled is True and recorder.tracking_disabled_by_env():
        raise ConfigurationError(
            f"Usage recording is turned off by {recorder.TRACKING_ENV} in the "
            "environment and cannot be turned on here."
        )
    if retention_days is not None and not (
        recorder.MIN_RETENTION_DAYS <= retention_days <= recorder.MAX_RETENTION_DAYS
    ):
        raise InvalidInputError(
            f"Retention must be between {recorder.MIN_RETENTION_DAYS} and "
            f"{recorder.MAX_RETENTION_DAYS} days."
        )

    settings = await ContentSettings.get_instance(force_reload=True)
    if local_only_mode is not None:
        settings.local_only_mode = local_only_mode
    if recording_enabled is not None:
        settings.usage_tracking_enabled = recording_enabled
    if retention_days is not None:
        settings.usage_retention_days = retention_days
    await settings.update()

    local_only.remember_stored_value(bool(settings.local_only_mode))
    recorder.invalidate_settings_cache()
    return _status(settings)
