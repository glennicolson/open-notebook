"""One-shot text generation for background features (briefings, discovery).

A thin wrapper so those features call the model the same way graph nodes do:
through ``provision_langchain_model()``, with thinking output stripped and
provider errors classified into typed exceptions.
"""

from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage

from open_notebook.ai.provision import provision_langchain_model
from open_notebook.exceptions import IncompleteGenerationError, OpenNotebookError
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.error_classifier import classify_error
from open_notebook.utils.text_utils import extract_text_content


async def generate_text(
    system_prompt: str,
    user_text: str,
    default_type: str = "transformation",
    model_id: Optional[str] = None,
    max_tokens: int = 4096,
) -> str:
    """Run one system+user exchange and return the cleaned answer text."""
    payload = [SystemMessage(content=system_prompt), HumanMessage(content=user_text)]
    try:
        model = await provision_langchain_model(
            str(payload), model_id, default_type, max_tokens=max_tokens
        )
        response = await model.ainvoke(payload)
        text = clean_thinking_content(extract_text_content(response.content))
    except OpenNotebookError:
        raise
    except Exception as e:
        error_class, message = classify_error(e)
        raise error_class(message) from e
    if not text.strip():
        raise IncompleteGenerationError("The model returned no usable text.")
    return text.strip()
