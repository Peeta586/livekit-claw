"""Two-layer persistent memory store: MEMORY.md (long-term facts) + HISTORY.md (event log)."""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("livekit.agents.openclaw.memory")


class MemoryStore:
    """Two-layer memory: MEMORY.md for long-term facts, HISTORY.md for grep-searchable log."""

    def __init__(self, workspace: Path) -> None:
        self._memory_dir = workspace / "memory"
        self._memory_dir.mkdir(parents=True, exist_ok=True)
        self._memory_file = self._memory_dir / "MEMORY.md"
        self._history_file = self._memory_dir / "HISTORY.md"

    @property
    def memory_dir(self) -> Path:
        return self._memory_dir

    @property
    def memory_file(self) -> Path:
        return self._memory_file

    @property
    def history_file(self) -> Path:
        return self._history_file

    def read_long_term(self) -> str:
        """Read the long-term memory content."""
        if self._memory_file.exists():
            return self._memory_file.read_text(encoding="utf-8")
        return ""

    def write_long_term(self, content: str) -> None:
        """Overwrite long-term memory with new content."""
        self._memory_file.write_text(content, encoding="utf-8")
        logger.debug("Long-term memory updated (%d chars)", len(content))

    def read_history(self) -> str:
        """Read the full history log."""
        if self._history_file.exists():
            return self._history_file.read_text(encoding="utf-8")
        return ""

    def append_history(self, entry: str) -> None:
        """Append a timestamped entry to the history log."""
        with open(self._history_file, "a", encoding="utf-8") as f:
            f.write(entry.rstrip() + "\n\n")
        logger.debug("History entry appended")

    def get_memory_context(self) -> str:
        """Build memory context string for inclusion in system instructions."""
        long_term = self.read_long_term()
        if not long_term:
            return ""
        return f"## Long-term Memory\n{long_term}"

    def search_history(self, query: str, max_results: int = 10) -> list[str]:
        """Simple substring search over history entries.

        Each entry in HISTORY.md is separated by blank lines.
        Returns matching entries containing the query string.
        """
        history = self.read_history()
        if not history or not query:
            return []

        entries = [e.strip() for e in history.split("\n\n") if e.strip()]
        query_lower = query.lower()
        matches = [e for e in entries if query_lower in e.lower()]
        return matches[:max_results]
