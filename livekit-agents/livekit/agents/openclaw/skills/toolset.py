"""SkillsToolset: exposes skill discovery and loading as function tools."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ...llm.tool_context import Tool, Toolset, function_tool
from .loader import SkillsLoader

logger = logging.getLogger("livekit.agents.openclaw.skills")


class SkillsToolset(Toolset):
    """Toolset that provides skill listing and loading capabilities.

    Allows the LLM to discover available skills and read their full content
    on demand, enabling progressive skill loading within the context window.
    """

    def __init__(
        self,
        workspace: Path,
        builtin_skills_dir: Path | None = None,
    ) -> None:
        super().__init__(id="openclaw_skills")
        self._loader = SkillsLoader(
            workspace, builtin_skills_dir=builtin_skills_dir
        )

    @property
    def loader(self) -> SkillsLoader:
        return self._loader

    @property
    def tools(self) -> list[Tool]:
        return [self.list_skills, self.read_skill]

    @function_tool
    async def list_skills(self) -> str:
        """List all available agent skills with their descriptions.

        Returns a summary of each skill including name, description,
        source (workspace or built-in), and availability status.
        """
        skills = self._loader.list_skills(filter_unavailable=False)
        if not skills:
            return "No skills available."

        lines: list[str] = []
        for s in skills:
            status = "available" if s.available else "unavailable"
            lines.append(
                f"- **{s.name}** [{s.source}] ({status}): {s.description}"
            )
        return f"Found {len(skills)} skills:\n\n" + "\n".join(lines)

    @function_tool
    async def read_skill(self, name: str) -> str:
        """Read and load a specific skill by name.

        Returns the full skill content (with frontmatter removed) so the agent
        can learn the skill's instructions and capabilities.

        Args:
            name: The skill name (directory name) to load.
        """
        content = self._loader.load_skill_content(name)
        if content is None:
            available = [s.name for s in self._loader.list_skills()]
            suggestion = (
                f" Available skills: {', '.join(available)}" if available else ""
            )
            return f"Skill '{name}' not found.{suggestion}"
        return f"## Skill: {name}\n\n{content}"
