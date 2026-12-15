from typing import Annotated, Any, Optional

from ai_prompter import Prompter
from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from open_notebook.ai.provision import provision_langchain_model
from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import IncompleteGenerationError, OpenNotebookError
from open_notebook.utils.checkpointing import chat_checkpointer
from open_notebook.utils.error_classifier import classify_error
from open_notebook.utils.text_utils import extract_text_content, parse_thinking_content


class ThreadState(TypedDict):
    messages: Annotated[list, add_messages]
    notebook: Optional[Notebook]
    context: Optional[str]
    context_config: Optional[dict]
    model_override: Optional[str]
    # Prompt extras from the turn pipeline (open_notebook/chat/pipeline.py):
    # instructions, documents_only, length/style instructions, memories,
    # web_context, graph_facts.
    prompt_extras: Optional[dict]
    # Stored with the answer as `additional_kwargs["on_meta"]` (passages with
    # scores, retrieval steps, route, web results, …).
    turn_meta: Optional[dict]


# Key under which a turn's metadata is kept on the answer message.
META_KEY = "on_meta"
# Longest reasoning trace kept with an answer.
MAX_THINKING_CHARS = 20000


# The graph's only node. Streaming attributes its checkpoint writes to it
# (`persist_state(..., as_node=NODE_NAME)`) and filters token chunks by it.
NODE_NAME = "agent"


def build_chat_payload(state: ThreadState) -> list:
    """Render the system prompt and prepend it to the thread's messages."""
    data = {**state, **(state.get("prompt_extras") or {})}
    system_prompt = Prompter(prompt_template="chat/system").render(data=data)
    return [SystemMessage(content=system_prompt)] + state.get("messages", [])


def extract_reasoning(message: Any) -> str:
    """Reasoning a provider returns outside the text: `reasoning_content`
    (DeepSeek, OpenAI-compatible servers) or thinking content blocks
    (Anthropic, Gemini)."""
    parts: list[str] = []
    extra = getattr(message, "additional_kwargs", None) or {}
    reasoning = extra.get("reasoning_content")
    if isinstance(reasoning, str):
        parts.append(reasoning)
    content = getattr(message, "content", None)
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") in (
                "thinking",
                "reasoning",
            ):
                text = block.get("thinking") or block.get("reasoning") or ""
                if isinstance(text, str):
                    parts.append(text)
    return "\n\n".join(p.strip() for p in parts if p.strip())


async def call_model_with_messages(state: ThreadState, config: RunnableConfig) -> dict:
    """Answer the thread's last message.

    Async so `graph.astream(..., stream_mode="messages")` can forward tokens
    while the node runs, and so a cancelled stream closes the provider request
    instead of letting it run to completion.
    """
    try:
        payload = build_chat_payload(state)
        model_id = config.get("configurable", {}).get("model_id") or state.get(
            "model_override"
        )

        # `streaming=True` is required for astream() to forward deltas rather
        # than fall back to a single whole-message chunk.
        notebook = state.get("notebook")
        model = await provision_langchain_model(
            str(payload),
            model_id,
            "chat",
            max_tokens=8192,
            streaming=True,
            feature="chat",
            notebook_id=getattr(notebook, "id", None),
        )

        ai_message = await model.ainvoke(payload)

        # Separate the reasoning (<think>…</think>, thinking content blocks,
        # `reasoning_content`) from the answer; the answer is what the thread
        # keeps as content, the reasoning goes into the message metadata.
        content = extract_text_content(ai_message.content)
        thinking, cleaned_content = parse_thinking_content(content)
        thinking = "\n\n".join(
            part for part in (extract_reasoning(ai_message), thinking) if part
        ).strip()
        if not cleaned_content.strip():
            # Raising inside the node keeps LangGraph from checkpointing a
            # blank AI message that would be replayed as context later.
            raise IncompleteGenerationError(
                "The model returned an empty response. Try again, or pick a "
                "different model if this keeps happening."
            )
        meta = dict(state.get("turn_meta") or {})
        if thinking:
            meta["thinking"] = thinking[:MAX_THINKING_CHARS]
        extra = dict(getattr(ai_message, "additional_kwargs", None) or {})
        extra.pop("reasoning_content", None)
        if meta:
            extra[META_KEY] = meta
        cleaned_message = ai_message.model_copy(
            update={"content": cleaned_content, "additional_kwargs": extra}
        )

        return {"messages": cleaned_message}
    except OpenNotebookError:
        raise
    except Exception as e:
        error_class, user_message = classify_error(e)
        raise error_class(user_message) from e


# Chat history lives in SurrealDB (ADR-021); the saver is async-only.
memory = chat_checkpointer

agent_state = StateGraph(ThreadState)
agent_state.add_node(NODE_NAME, call_model_with_messages)
agent_state.add_edge(START, NODE_NAME)
agent_state.add_edge(NODE_NAME, END)
graph = agent_state.compile(checkpointer=memory)
