"""OpenClawAgent: Agent subclass with integrated Memory, Skills, and Cron capabilities."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..llm import ChatContext, ChatMessage, Tool, Toolset
from ..types import NOT_GIVEN, NotGivenOr
from ..voice.agent import Agent
from .cron import CronService, CronToolset
from .memory import MemoryStore, MemoryToolset
from .skills import SkillsLoader, SkillsToolset

if TYPE_CHECKING:
    from ..inference import LLMModels, STTModels, TTSModels
    from ..llm import mcp
    from ..llm.chat_context import Instructions
    from ..stt import STT
    from ..tts import TTS
    from ..vad import VAD
    from ..voice.agent_session import AgentSession
    from ..voice.audio_recognition import TurnDetectionMode

logger = logging.getLogger("livekit.agents.openclaw")


class OpenClawAgent(Agent):
    """Agent with built-in OpenClaw capabilities: Memory, Skills, and optional Cron.

    Automatically assembles the appropriate Toolsets and injects memory context
    and always-on skill content into the agent's instructions.

    Example usage::

        from livekit.agents.openclaw import OpenClawAgent

        agent = OpenClawAgent(
            workspace=Path("~/.myagent/workspace").expanduser(),
            instructions="You are a helpful assistant.",
            llm="openai/gpt-4",
        )
    """

    def __init__(
        self,
        *,
        workspace: Path,
        instructions: str | Instructions = "",
        tools: list[Tool | Toolset] | None = None,
        builtin_skills_dir: Path | None = None,
        cron_service: CronService | None = None,
        enable_memory: bool = True,
        enable_skills: bool = True,
        enable_cron: bool = False,
        id: str | None = None,
        chat_ctx: NotGivenOr[ChatContext | None] = NOT_GIVEN,
        turn_detection: NotGivenOr[TurnDetectionMode | None] = NOT_GIVEN,
        stt: NotGivenOr[STT | STTModels | str | None] = NOT_GIVEN,
        vad: NotGivenOr[VAD | None] = NOT_GIVEN,
        llm: NotGivenOr[Any | None] = NOT_GIVEN,
        tts: NotGivenOr[TTS | TTSModels | str | None] = NOT_GIVEN,
        mcp_servers: NotGivenOr[list[mcp.MCPServer] | None] = NOT_GIVEN,
        allow_interruptions: NotGivenOr[bool] = NOT_GIVEN,
        min_consecutive_speech_delay: NotGivenOr[float] = NOT_GIVEN,
        use_tts_aligned_transcript: NotGivenOr[bool] = NOT_GIVEN,
        min_endpointing_delay: NotGivenOr[float] = NOT_GIVEN,
        max_endpointing_delay: NotGivenOr[float] = NOT_GIVEN,
    ) -> None:
        self._workspace = workspace
        workspace.mkdir(parents=True, exist_ok=True)

        all_tools: list[Tool | Toolset] = list(tools or [])

        self._memory_toolset: MemoryToolset | None = None
        self._skills_toolset: SkillsToolset | None = None
        self._cron_toolset: CronToolset | None = None

        if enable_memory:
            self._memory_toolset = MemoryToolset(workspace)
            all_tools.append(self._memory_toolset)

        if enable_skills:
            self._skills_toolset = SkillsToolset(
                workspace, builtin_skills_dir=builtin_skills_dir
            )
            all_tools.append(self._skills_toolset)

        if enable_cron and cron_service is not None:
            self._cron_toolset = CronToolset(cron_service)
            all_tools.append(self._cron_toolset)

        full_instructions = self._build_instructions(str(instructions))

        super().__init__(
            instructions=full_instructions,
            id=id,
            tools=all_tools,
            chat_ctx=chat_ctx,
            turn_detection=turn_detection,
            stt=stt,
            vad=vad,
            llm=llm,
            tts=tts,
            mcp_servers=mcp_servers,
            allow_interruptions=allow_interruptions,
            min_consecutive_speech_delay=min_consecutive_speech_delay,
            use_tts_aligned_transcript=use_tts_aligned_transcript,
            min_endpointing_delay=min_endpointing_delay,
            max_endpointing_delay=max_endpointing_delay,
        )

    @property
    def workspace(self) -> Path:
        return self._workspace

    @property
    def memory_toolset(self) -> MemoryToolset | None:
        return self._memory_toolset

    @property
    def skills_toolset(self) -> SkillsToolset | None:
        return self._skills_toolset

    @property
    def cron_toolset(self) -> CronToolset | None:
        return self._cron_toolset

    @property
    def memory_store(self) -> MemoryStore | None:
        """Shortcut to the memory store (if memory is enabled)."""
        if self._memory_toolset:
            return self._memory_toolset.store
        return None

    @property
    def skills_loader(self) -> SkillsLoader | None:
        """Shortcut to the skills loader (if skills are enabled)."""
        if self._skills_toolset:
            return self._skills_toolset.loader
        return None

    async def on_enter(self) -> None:
        """Refresh instructions with latest memory context on each session entry."""
        base = str(self._instructions)
        refreshed = self._build_instructions(base)
        if refreshed != self._instructions:
            await self.update_instructions(refreshed)

    def _build_instructions(self, base_instructions: str) -> str:
        """Compose full instructions from base + memory context + skills."""
        parts: list[str] = [base_instructions]

        if self._memory_toolset:
            memory_ctx = self._memory_toolset.store.get_memory_context()
            if memory_ctx:
                parts.append(memory_ctx)

        if self._skills_toolset:
            always_content = self._skills_toolset.loader.get_always_skills_content()
            if always_content:
                parts.append(f"## Always-Active Skills\n\n{always_content}")

            skills_summary = self._skills_toolset.loader.build_skills_summary()
            if skills_summary:
                parts.append(
                    f"## Available Skills\n\n"
                    f"Use the read_skill tool to load any skill when needed.\n\n"
                    f"{skills_summary}"
                )

        return "\n\n".join(p for p in parts if p)
