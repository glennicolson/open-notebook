"""All connector types, by their ``type`` key."""

from typing import Dict, Type

from open_notebook.connectors.base import Connector
from open_notebook.connectors.cloud_drives import (
    DropboxConnector,
    GoogleDriveConnector,
    OneDriveConnector,
)
from open_notebook.connectors.code_hosts import GitHubConnector, GitLabConnector
from open_notebook.connectors.confluence import ConfluenceConnector
from open_notebook.connectors.notion import NotionConnector
from open_notebook.connectors.obsidian import ObsidianConnector
from open_notebook.connectors.paperless import PaperlessConnector
from open_notebook.exceptions import InvalidInputError

# Display order of the Settings page. Keep in step with the ASSERT on
# connector.type in migration 50.
CONNECTOR_TYPES: Dict[str, Type[Connector]] = {
    cls.type: cls
    for cls in (
        GoogleDriveConnector,
        NotionConnector,
        GitHubConnector,
        GitLabConnector,
        ConfluenceConnector,
        PaperlessConnector,
        ObsidianConnector,
        DropboxConnector,
        OneDriveConnector,
    )
}


def connector_class(kind: str) -> Type[Connector]:
    try:
        return CONNECTOR_TYPES[kind]
    except KeyError:
        raise InvalidInputError(f"Unknown connector type '{kind}'") from None
