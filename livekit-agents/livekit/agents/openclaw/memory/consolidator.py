"""Memory consolidation: LLM-driven summarization of conversation history."""

from __future__ import annotations

import asyncio
import json
import logging
import weakref
from typing import TYPE_CHECKING, Any

from .store import MemoryStore

if TYPE_CHECKING:
    from ...llm import ChatContext, LLM

logger = logging.getLogger("livekit.agents.openclaw.memory")

_CONSOLIDATION_SYSTEM_PROMPT = (
    "You are a memory consolidation agent. "
    "Analyze the conversation and call the save_memory tool to persist important information."
)

_SAVE_MEMORY_SCHEMA: dict[str, Any] = {
    "name": "save_memory",
    "description": "Save the memory consolidation result to persistent storage.",
    "parameters": {
        "type": "object",
        "properties": {
            "history_entry": {
                "type": "string",
                "description": (
                    "A paragraph summarizing key events/decisions/topics. "
                    "Start with [YYYY-MM-DD HH:MM]. Include detail useful for search."
                ),
            },
            "memory_update": {
                "type": "string",
                "description": (
                    "Full updated long-term memory as markdown. "
                    "Include all existing facts plus new ones. "
                    "Return unchanged if nothing new."
                ),
            },
        },
        "required": ["history_entry", "memory_update"],
    },
}


def _normalize_tool_args(args: Any) -> dict[str, Any] | None:
    """Normalize LLM tool-call arguments to the expected dict shape."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return None
    if isinstance(args, list):
        return args[0] if args and isinstance(args[0], dict) else None
    return args if isinstance(args, dict) else None


def _ensure_text(value: Any) -> str:
    """Normalize tool-call payload values to text for file storage."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


class MemoryConsolidator:
    """Drives memory consolidation using an LLM to summarize conversations.

    Uses a dedicated LLM call with a save_memory tool to extract facts and
    history entries from conversation chunks, then persists them via MemoryStore.
    """

    _MAX_CONSOLIDATION_ROUNDS = 5

    def __init__(self, store: MemoryStore, llm: LLM, model: str | None = None) -> None:
        self._store = store
        self._llm = llm
        self._model = model
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )

    @property
    def store(self) -> MemoryStore:
        return self._store

    def get_lock(self, session_key: str) -> asyncio.Lock:
        """Return the shared consolidation lock for one session."""
        return self._locks.setdefault(session_key, asyncio.Lock())

    async def consolidate(self, chat_ctx: ChatContext) -> bool:
        """Consolidate a ChatContext into persistent memory.

        Extracts the conversation text from the ChatContext, sends it to the LLM
        with a save_memory tool, and persists the result.
        """
        conversation_text = self._extract_conversation_text(chat_ctx)
        if not conversation_text:
            return True

        current_memory = self._store.read_long_term()
        prompt = (
            f"Process this conversation and call the save_memory tool "
            f"with your consolidation.\n\n"
            f"## Current Long-term Memory\n{current_memory or '(empty)'}\n\n"
            f"## Conversation to Process\n{conversation_text}"
        )

        consolidation_ctx = self._build_consolidation_context(prompt)

        try:
            from ...llm import FunctionTool, RawFunctionTool, function_tool

            @function_tool(
                raw_schema=_SAVE_MEMORY_SCHEMA,
            )
            async def save_memory(raw_arguments: dict[str, Any]) -> str:
                args = _normalize_tool_args(raw_arguments)
                if args is None:
                    return "Error: invalid arguments"

                if entry := args.get("history_entry"):
                    self._store.append_history(_ensure_text(entry))
                if update := args.get("memory_update"):
                    update_text = _ensure_text(update)
                    if update_text != current_memory:
                        self._store.write_long_term(update_text)

                return "Memory saved successfully"

            async with self._llm.chat(
                chat_ctx=consolidation_ctx, tools=[save_memory]
            ) as stream:
                collected = await stream.collect()

            if not collected.tool_calls:
                logger.warning(
                    "Memory consolidation: LLM did not call save_memory"
                )
                return False

            logger.info("Memory consolidation completed")
            return True

        except Exception:
            logger.exception("Memory consolidation failed")
            return False

    def _extract_conversation_text(self, chat_ctx: ChatContext) -> str:
        """Extract readable text from a ChatContext."""
        lines: list[str] = []
        for item in chat_ctx.items:
            msg = getattr(item, "message", None)
            if msg is None:
                continue
            role = getattr(msg, "role", "unknown")
            content = getattr(msg, "content", None)
            if content and isinstance(content, str):
                lines.append(f"{role.upper()}: {content}")
            elif isinstance(content, list):
                text_parts = [
                    p for p in content if isinstance(p, str)
                ]
                if text_parts:
                    lines.append(f"{role.upper()}: {' '.join(text_parts)}")
        return "\n".join(lines)

    def _build_consolidation_context(self, prompt: str) -> ChatContext:
        """Build a minimal ChatContext for the consolidation LLM call."""
        from ...llm import ChatContext

        ctx = ChatContext()
        ctx.add_message(role="system", content=_CONSOLIDATION_SYSTEM_PROMPT)
        ctx.add_message(role="user", content=prompt)
        return ctx
