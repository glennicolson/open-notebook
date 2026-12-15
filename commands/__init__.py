"""Surreal-commands integration for Open Notebook"""

# The worker starts via `surreal-commands-worker --import-modules commands`,
# so this package is imported before the worker connects to SurrealDB. Inject
# the internal DB hosts into no_proxy first so the DB websocket is never
# tunnelled through a configured HTTP proxy (issue #1160).
from open_notebook.utils.proxy import ensure_internal_no_proxy

ensure_internal_no_proxy()

# The worker's surreal-commands connection must use the same namespace and
# database as Open Notebook, defaults included (#1466).
from open_notebook.database.repository import apply_database_defaults

apply_database_defaults()

# Scheduled jobs act as the person who made them (ADR-045): register the
# resolver that limits library searches to what the job's caller may read.
import api.run_as  # noqa: E402,F401
from open_notebook.utils.token_utils import prefetch_encoding

# Let the API tell whether a worker is draining the queue. Only inside the
# worker process: the API and the tests import this package too.
from open_notebook.utils.worker_heartbeat import (
    heartbeat_enabled,
    start_worker_heartbeat,
)

from .agents_commands import (
    deep_research_command,
    deliver_webhook_command,
    run_scheduled_research_command,
)
from .artifact_commands import generate_artifact_command
from .backup_commands import create_backup_command
from .embedding_commands import (
    embed_insight_command,
    embed_note_command,
    embed_source_command,
    rebuild_embeddings_command,
)
from .graph_commands import build_knowledge_graph_command
from .ingestion_commands import (
    crawl_site_command,
    resync_notebook_command,
    resync_source_command,
    run_connector_sync_command,
)
from .living_commands import (
    discover_sources_command,
    research_report_command,
    run_briefing_command,
    run_watcher_command,
)
from .output_commands import build_sandbox_image_command
from .podcast_commands import generate_podcast_command
from .source_commands import process_source_command
from .voice_commands import process_voice_recording_command

if heartbeat_enabled():
    start_worker_heartbeat()
    # Ready before the first source is chunked (no-op when it is cached).
    prefetch_encoding()

__all__ = [
    # Embedding commands
    "embed_note_command",
    "embed_insight_command",
    "embed_source_command",
    "rebuild_embeddings_command",
    # Other commands
    "generate_artifact_command",
    "create_backup_command",
    "generate_podcast_command",
    "process_source_command",
    "process_voice_recording_command",
    # Watchers, briefings and source discovery
    "run_watcher_command",
    "run_briefing_command",
    "discover_sources_command",
    "research_report_command",
    # Crawls, connectors and re-sync
    "crawl_site_command",
    "run_connector_sync_command",
    "resync_source_command",
    "resync_notebook_command",
    # Studio outputs (ADR-033)
    "build_sandbox_image_command",
    # Deep research, scheduled research and webhooks
    "deep_research_command",
    "run_scheduled_research_command",
    "deliver_webhook_command",
    # Knowledge graph for graph retrieval
    "build_knowledge_graph_command",
]

# Recurring jobs (watchers, briefings): the scheduler loop lives in the worker
# process. This is a no-op anywhere else, and when OPEN_NOTEBOOK_SCHEDULER is
# not "worker" (ADR-023).
from open_notebook.scheduler.runner import start_in_worker_process

start_in_worker_process()
