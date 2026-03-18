"""Skills loader: discovers and loads SKILL.md files from workspace and built-in directories."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("livekit.agents.openclaw.skills")


@dataclass
class SkillInfo:
    """Metadata about a discovered skill."""

    name: str
    path: str
    source: str
    description: str = ""
    available: bool = True


class SkillsLoader:
    """Loader for agent skills defined as SKILL.md markdown files.

    Skills are organized in directories, each containing a SKILL.md file with
    optional YAML frontmatter for metadata (description, requirements, flags).

    Supports both workspace-local skills (highest priority) and built-in skills.
    Compatible with both 'nanobot' and 'openclaw' metadata keys in frontmatter.
    """

    def __init__(
        self,
        workspace: Path,
        builtin_skills_dir: Path | None = None,
    ) -> None:
        self._workspace = workspace
        self._workspace_skills = workspace / "skills"
        self._builtin_skills = builtin_skills_dir

    @property
    def workspace_skills_dir(self) -> Path:
        return self._workspace_skills

    def list_skills(self, *, filter_unavailable: bool = True) -> list[SkillInfo]:
        """List all available skills from workspace and built-in directories.

        Args:
            filter_unavailable: If True, exclude skills with unmet requirements.

        Returns:
            List of SkillInfo objects.
        """
        skills: list[SkillInfo] = []
        seen_names: set[str] = set()

        if self._workspace_skills.exists():
            for skill_dir in sorted(self._workspace_skills.iterdir()):
                if not skill_dir.is_dir():
                    continue
                skill_file = skill_dir / "SKILL.md"
                if skill_file.exists():
                    info = self._build_skill_info(
                        skill_dir.name, str(skill_file), "workspace"
                    )
                    skills.append(info)
                    seen_names.add(skill_dir.name)

        if self._builtin_skills and self._builtin_skills.exists():
            for skill_dir in sorted(self._builtin_skills.iterdir()):
                if not skill_dir.is_dir():
                    continue
                if skill_dir.name in seen_names:
                    continue
                skill_file = skill_dir / "SKILL.md"
                if skill_file.exists():
                    info = self._build_skill_info(
                        skill_dir.name, str(skill_file), "builtin"
                    )
                    skills.append(info)

        if filter_unavailable:
            return [s for s in skills if s.available]
        return skills

    def load_skill(self, name: str) -> str | None:
        """Load a skill's content by name.

        Checks workspace first, then built-in directory.

        Args:
            name: Skill name (directory name).

        Returns:
            Skill markdown content, or None if not found.
        """
        workspace_skill = self._workspace_skills / name / "SKILL.md"
        if workspace_skill.exists():
            return workspace_skill.read_text(encoding="utf-8")

        if self._builtin_skills:
            builtin_skill = self._builtin_skills / name / "SKILL.md"
            if builtin_skill.exists():
                return builtin_skill.read_text(encoding="utf-8")

        return None

    def load_skill_content(self, name: str) -> str | None:
        """Load skill content with frontmatter stripped."""
        content = self.load_skill(name)
        if content is None:
            return None
        return self._strip_frontmatter(content)

    def get_always_skills(self) -> list[str]:
        """Get names of skills marked as always=true that meet requirements."""
        result: list[str] = []
        for skill in self.list_skills(filter_unavailable=True):
            meta = self._get_openclaw_metadata(skill.name)
            raw_meta = self.get_skill_metadata(skill.name) or {}
            if meta.get("always") or raw_meta.get("always"):
                result.append(skill.name)
        return result

    def get_always_skills_content(self) -> str:
        """Load and concatenate all always-on skill contents."""
        names = self.get_always_skills()
        if not names:
            return ""
        parts: list[str] = []
        for name in names:
            content = self.load_skill_content(name)
            if content:
                parts.append(f"### Skill: {name}\n\n{content}")
        return "\n\n---\n\n".join(parts)

    def build_skills_summary(self) -> str:
        """Build an XML summary of all skills for progressive loading.

        The agent uses this summary to decide which skills to load in full.
        """
        all_skills = self.list_skills(filter_unavailable=False)
        if not all_skills:
            return ""

        def escape_xml(s: str) -> str:
            return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        lines = ["<skills>"]
        for skill in all_skills:
            name = escape_xml(skill.name)
            desc = escape_xml(skill.description)
            available = str(skill.available).lower()

            lines.append(f'  <skill available="{available}">')
            lines.append(f"    <name>{name}</name>")
            lines.append(f"    <description>{desc}</description>")
            lines.append(f"    <location>{skill.path}</location>")

            if not skill.available:
                missing = self._get_missing_requirements(skill.name)
                if missing:
                    lines.append(f"    <requires>{escape_xml(missing)}</requires>")

            lines.append("  </skill>")
        lines.append("</skills>")

        return "\n".join(lines)

    def get_skill_metadata(self, name: str) -> dict[str, str] | None:
        """Parse YAML frontmatter from a skill file into a simple dict."""
        content = self.load_skill(name)
        if not content or not content.startswith("---"):
            return None

        match = re.match(r"^---\n(.*?)\n---", content, re.DOTALL)
        if not match:
            return None

        metadata: dict[str, str] = {}
        for line in match.group(1).split("\n"):
            if ":" in line:
                key, value = line.split(":", 1)
                metadata[key.strip()] = value.strip().strip("\"'")
        return metadata

    def _build_skill_info(self, name: str, path: str, source: str) -> SkillInfo:
        """Build a SkillInfo from a skill directory."""
        meta = self._get_openclaw_metadata(name)
        raw_meta = self.get_skill_metadata(name) or {}
        description = raw_meta.get("description", name)
        available = self._check_requirements(meta)
        return SkillInfo(
            name=name,
            path=path,
            source=source,
            description=description,
            available=available,
        )

    def _get_openclaw_metadata(self, name: str) -> dict:
        """Extract openclaw/nanobot metadata from skill frontmatter."""
        raw_meta = self.get_skill_metadata(name) or {}
        metadata_str = raw_meta.get("metadata", "")
        return self._parse_openclaw_metadata(metadata_str)

    def _parse_openclaw_metadata(self, raw: str) -> dict:
        """Parse metadata JSON, supporting both 'nanobot' and 'openclaw' keys."""
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data.get("nanobot", data.get("openclaw", {}))
            return {}
        except (json.JSONDecodeError, TypeError):
            return {}

    def _check_requirements(self, skill_meta: dict) -> bool:
        """Check if skill requirements (bins, env vars) are met."""
        requires = skill_meta.get("requires", {})
        if not isinstance(requires, dict):
            return True
        for binary in requires.get("bins", []):
            if not shutil.which(binary):
                return False
        for env_var in requires.get("env", []):
            if not os.environ.get(env_var):
                return False
        return True

    def _get_missing_requirements(self, name: str) -> str:
        """Describe unmet requirements for a skill."""
        meta = self._get_openclaw_metadata(name)
        requires = meta.get("requires", {})
        if not isinstance(requires, dict):
            return ""
        missing: list[str] = []
        for binary in requires.get("bins", []):
            if not shutil.which(binary):
                missing.append(f"CLI: {binary}")
        for env_var in requires.get("env", []):
            if not os.environ.get(env_var):
                missing.append(f"ENV: {env_var}")
        return ", ".join(missing)

    def _strip_frontmatter(self, content: str) -> str:
        """Remove YAML frontmatter from markdown content."""
        if content.startswith("---"):
            match = re.match(r"^---\n.*?\n---\n", content, re.DOTALL)
            if match:
                return content[match.end():].strip()
        return content
