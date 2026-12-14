"""Register the fake provider in a freshly started end-to-end stack.

Does what a user does on Manage -> Models, through the same API: one
OpenAI-compatible credential pointing at the fake provider, a chat, an
embedding and a text-to-speech model linked to it, and the default models.
Running it twice changes nothing.

    python tests/e2e_support/configure_stack.py \
        --api http://127.0.0.1:5068 --provider http://127.0.0.1:5069/v1

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

CREDENTIAL_NAME = "E2E fake provider"
MODELS = (
    ("fake-chat", "language"),
    ("fake-embedding", "embedding"),
    ("fake-tts", "text_to_speech"),
)


def call(
    api: str, method: str, path: str, body: Optional[Dict[str, Any]] = None
) -> Any:
    request = urllib.request.Request(
        f"{api}/api{path}",
        method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")
        raise SystemExit(
            f"{method} {path} failed with {error.code}: {detail}"
        ) from error
    return json.loads(raw) if raw else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--api", required=True, help="API base URL, without /api")
    parser.add_argument("--provider", required=True, help="Fake provider URL, with /v1")
    args = parser.parse_args()
    api = args.api.rstrip("/")

    credentials = call(api, "GET", "/credentials")
    credential = next((c for c in credentials if c["name"] == CREDENTIAL_NAME), None)
    if credential is None:
        credential = call(
            api,
            "POST",
            "/credentials",
            {
                "name": CREDENTIAL_NAME,
                "provider": "openai_compatible",
                "modalities": ["language", "embedding", "text_to_speech"],
                "api_key": "e2e-not-a-real-key",
                "base_url": args.provider,
            },
        )

    existing = {(m["name"], m["type"]): m for m in call(api, "GET", "/models")}
    ids: Dict[str, str] = {}
    for name, kind in MODELS:
        model = existing.get((name, kind)) or call(
            api,
            "POST",
            "/models",
            {
                "name": name,
                "provider": "openai_compatible",
                "type": kind,
                "credential": credential["id"],
            },
        )
        ids[kind] = model["id"]

    call(
        api,
        "PUT",
        "/models/defaults",
        {
            "default_chat_model": ids["language"],
            "default_transformation_model": ids["language"],
            "default_tools_model": ids["language"],
            "large_context_model": ids["language"],
            "default_embedding_model": ids["embedding"],
            "default_text_to_speech_model": ids["text_to_speech"],
        },
    )
    # Fetch pages directly. The default "auto" engine hands the address to a
    # hosted service (Jina) first, and the suite must never leave this machine.
    # Text the user pastes is embedded without asking, as the journeys expect.
    call(
        api,
        "PUT",
        "/settings",
        {
            "default_content_processing_engine_url": "simple",
            "default_embedding_option": "always",
        },
    )
    print(f"configured {api} with credential {credential['id']} and models {ids}")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError as error:
        sys.exit(f"could not reach the API: {error}")
