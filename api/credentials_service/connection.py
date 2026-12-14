"""Testing a stored credential against its provider."""

from loguru import logger

from open_notebook.domain.credential import Credential


async def test_credential(credential_id: str) -> dict:
    """
    Test connection using a credential's configuration.

    Returns dict with provider, success, message keys. A provider that
    refuses or cannot be reached is a result (``success: False``), not an
    error. A credential that does not exist, or cannot be read, is an error:
    ``Credential.get`` raises ``NotFoundError`` / ``DatabaseOperationError``
    and the global handlers answer 404 / 500.
    """
    from open_notebook.ai.connection_tester import (
        _is_vertex_credentials_file_error,
        _test_anthropic_compatible_connection,
        _test_azure_connection,
        _test_ollama_connection,
        _test_openai_compatible_connection,
        classify_provider_test_error,
    )

    # Outside the try below: its catch-all turns provider failures into a
    # result, and must not do the same to a missing credential.
    cred = await Credential.get(credential_id)
    provider = cred.provider.lower()

    try:
        config = cred.to_esperanto_config()

        # Handle special providers
        if provider == "ollama":
            base_url = config.get("base_url", "http://localhost:11434")
            success, message = await _test_ollama_connection(base_url)
            return {"provider": provider, "success": success, "message": message}

        if provider == "openai_compatible":
            base_url = config.get("base_url")
            api_key = config.get("api_key")
            if not base_url:
                return {
                    "provider": provider,
                    "success": False,
                    "message": "No base URL configured",
                }
            success, message = await _test_openai_compatible_connection(
                base_url, api_key
            )
            return {"provider": provider, "success": success, "message": message}

        if provider == "anthropic_compatible":
            base_url = config.get("base_url")
            api_key = config.get("api_key")
            if not base_url:
                return {
                    "provider": provider,
                    "success": False,
                    "message": "No base URL configured",
                }
            success, message = await _test_anthropic_compatible_connection(
                base_url, api_key
            )
            return {"provider": provider, "success": success, "message": message}

        if provider == "omlx":
            # Esperanto oMLX profile default; port 11435 avoids SurrealDB on 8000.
            base_url = config.get("base_url") or "http://localhost:11435/v1"
            api_key = config.get("api_key")
            success, message = await _test_openai_compatible_connection(
                base_url, api_key
            )
            return {"provider": provider, "success": success, "message": message}

        if provider == "azure":
            success, message = await _test_azure_connection(
                endpoint=config.get("endpoint"),
                api_key=config.get("api_key"),
                api_version=config.get("api_version"),
            )
            return {"provider": provider, "success": success, "message": message}

        # Standard provider: use Esperanto to create and test
        from esperanto.factory import AIFactory

        from open_notebook.ai.connection_tester import TEST_MODELS
        from open_notebook.observability.esperanto_hook import prepare_model_egress

        # Read the local-only setting before the factory guard relies on it.
        await prepare_model_egress(config)

        if provider not in TEST_MODELS:
            return {
                "provider": provider,
                "success": False,
                "message": f"Unknown provider: {provider}",
            }

        test_model, test_type = TEST_MODELS[provider]
        if not test_model:
            return {
                "provider": provider,
                "success": False,
                "message": f"No test model configured for {provider}",
            }

        if test_type == "language":
            model = AIFactory.create_language(
                model_name=test_model, provider=provider, config=config
            )
            lc_model = model.to_langchain()
            await lc_model.ainvoke("Hi")
            return {
                "provider": provider,
                "success": True,
                "message": "Connection successful",
            }

        elif test_type == "embedding":
            embedding_model = AIFactory.create_embedding(
                model_name=test_model, provider=provider, config=config
            )
            await embedding_model.aembed(["test"])
            return {
                "provider": provider,
                "success": True,
                "message": "Connection successful",
            }

        elif test_type == "text_to_speech":
            AIFactory.create_text_to_speech(
                model_name=test_model, provider=provider, config=config
            )
            return {
                "provider": provider,
                "success": True,
                "message": "Connection successful (key format valid)",
            }

        return {
            "provider": provider,
            "success": False,
            "message": f"Unsupported test type: {test_type}",
        }

    except Exception as e:
        # Refused by local-only mode (ADR-020): report the refusal itself.
        from open_notebook.observability.local_only import LocalOnlyError

        if isinstance(e, LocalOnlyError):
            return {"provider": provider, "success": False, "message": str(e)}

        if provider == "vertex" and _is_vertex_credentials_file_error(e):
            logger.debug(
                f"Vertex credentials file error for credential {credential_id}: {e}"
            )
            return {
                "provider": provider,
                "success": False,
                "message": "Invalid or inaccessible credentials file",
            }

        error_msg = str(e)
        success, message = classify_provider_test_error(error_msg)
        if not success:
            logger.debug(f"Test connection error for credential {credential_id}: {e}")
        return {"provider": provider, "success": success, "message": message}
