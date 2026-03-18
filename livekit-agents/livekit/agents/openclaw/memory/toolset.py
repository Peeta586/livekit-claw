"""MemoryToolset: exposes memory operations as function tools via the Toolset interface."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ...llm.tool_context import Tool, Toolset, function_tool
from .store import MemoryStore

logger = logging.getLogger("livekit.agents.openclaw.memory")


class MemoryToolset(Toolset):
    """Toolset that provides save_memory, recall_memory, and search_history tools.

    Integrates with the LiveKit Agents ToolContext system, allowing the LLM to
    persist and retrieve information across conversations.
    """

    def __init__(self, workspace: Path) -> None:
        super().__init__(id="openclaw_memory")
        self._store = MemoryStore(workspace)

    @property
    def store(self) -> MemoryStore:
        return self._store

    @property
    def tools(self) -> list[Tool]:
        return [self.save_memory, self.recall_memory, self.search_history]

    @function_tool
    async def save_memory(self, content: str, category: str = "general") -> str:
        """Save important information to long-term memory.

        Use this to persist facts, preferences, or decisions that should be
        remembered across conversations.

        Args:
            content: The information to remember.
            category: Optional category tag for organization.
        """
        current = self._store.read_long_term()
        if current:
            updated = f"{current}\n\n### {category}\n{content}"
        else:
            updated = f"### {category}\n{content}"
        self._store.write_long_term(updated)
        logger.info("Memory saved under category '%s'", category)
        return f"Saved to memory under '{category}'"

    @function_tool
    async def recall_memory(self, query: str = "") -> str:
        """Recall information from long-term memory.

        Returns the current long-term memory contents. If a query is provided,
        also searches the history log for relevant entries.

        Args:
            query: Optional search query to filter history entries.
        """
        long_term = self._store.read_long_term()
        result_parts: list[str] = []

        if long_term:
            result_parts.append(f"## Long-term Memory\n{long_term}")
        else:
            result_parts.append("## Long-term Memory\n(empty)")

        if query:
            matches = self._store.search_history(query)
            if matches:
                result_parts.append(
                    f"## History Search Results ({len(matches)} matches)\n"
                    + "\n---\n".join(matches)
                )
            else:
                result_parts.append("## History Search Results\nNo matches found.")

        return "\n\n".join(result_parts)

    @function_tool
    async def search_history(self, query: str, max_results: int = 10) -> str:
        """Search the conversation history log for specific topics.

        Args:
            query: The search term to look for in history entries.
            max_results: Maximum number of results to return.
        """
        matches = self._store.search_history(query, max_results=max_results)
        if not matches:
            return f"No history entries matching '{query}'"
        header = f"Found {len(matches)} matching entries:\n\n"
        return header + "\n---\n".join(matches)
