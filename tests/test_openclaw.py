"""Tests for the OpenClaw module: Memory, Skills, and Cron."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from livekit.agents.openclaw.cron import CronService, CronToolset
from livekit.agents.openclaw.cron.types import CronJob, CronSchedule, CronStore
from livekit.agents.openclaw.memory import MemoryStore, MemoryToolset
from livekit.agents.openclaw.skills import SkillsLoader, SkillsToolset


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return tmp_path / "workspace"


@pytest.fixture
def memory_store(workspace: Path) -> MemoryStore:
    return MemoryStore(workspace)


@pytest.fixture
def skills_workspace(workspace: Path) -> Path:
    skills_dir = workspace / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)

    greeting_dir = skills_dir / "greeting"
    greeting_dir.mkdir()
    (greeting_dir / "SKILL.md").write_text(
        '---\ndescription: "Greeting skill"\n---\n\n'
        "# Greeting\n\nSay hello to the user warmly.\n",
        encoding="utf-8",
    )

    weather_dir = skills_dir / "weather"
    weather_dir.mkdir()
    (weather_dir / "SKILL.md").write_text(
        '---\ndescription: "Weather lookup"\n'
        'metadata: \'{"openclaw": {"always": true}}\'\n---\n\n'
        "# Weather\n\nLook up weather for a given city.\n",
        encoding="utf-8",
    )

    restricted_dir = skills_dir / "restricted"
    restricted_dir.mkdir()
    (restricted_dir / "SKILL.md").write_text(
        '---\ndescription: "Restricted skill"\n'
        'metadata: \'{"openclaw": {"requires": {"bins": ["nonexistent_binary_xyz"]}}}\'\n---\n\n'
        "# Restricted\n\nThis skill requires a binary that doesn't exist.\n",
        encoding="utf-8",
    )

    return workspace


@pytest.fixture
def cron_store_path(tmp_path: Path) -> Path:
    return tmp_path / "cron" / "jobs.json"


# ===========================================================================
# Memory Store Tests
# ===========================================================================


class TestMemoryStore:
    def test_creates_memory_directory(self, workspace: Path) -> None:
        store = MemoryStore(workspace)
        assert store.memory_dir.exists()
        assert store.memory_dir.is_dir()

    def test_read_empty_long_term(self, memory_store: MemoryStore) -> None:
        assert memory_store.read_long_term() == ""

    def test_write_and_read_long_term(self, memory_store: MemoryStore) -> None:
        memory_store.write_long_term("User prefers dark mode.")
        assert memory_store.read_long_term() == "User prefers dark mode."

    def test_overwrite_long_term(self, memory_store: MemoryStore) -> None:
        memory_store.write_long_term("first version")
        memory_store.write_long_term("second version")
        assert memory_store.read_long_term() == "second version"

    def test_append_history(self, memory_store: MemoryStore) -> None:
        memory_store.append_history("[2025-01-01 10:00] User asked about weather")
        memory_store.append_history("[2025-01-01 11:00] User set a reminder")
        history = memory_store.read_history()
        assert "[2025-01-01 10:00]" in history
        assert "[2025-01-01 11:00]" in history

    def test_get_memory_context_empty(self, memory_store: MemoryStore) -> None:
        assert memory_store.get_memory_context() == ""

    def test_get_memory_context_with_data(self, memory_store: MemoryStore) -> None:
        memory_store.write_long_term("User is a Python developer.")
        ctx = memory_store.get_memory_context()
        assert "Long-term Memory" in ctx
        assert "Python developer" in ctx

    def test_search_history_no_results(self, memory_store: MemoryStore) -> None:
        memory_store.append_history("User likes cats")
        results = memory_store.search_history("dogs")
        assert results == []

    def test_search_history_with_results(self, memory_store: MemoryStore) -> None:
        memory_store.append_history("[2025-01-01] Discussed Python frameworks")
        memory_store.append_history("[2025-01-02] Talked about JavaScript")
        memory_store.append_history("[2025-01-03] More Python topics")
        results = memory_store.search_history("Python")
        assert len(results) == 2

    def test_search_history_max_results(self, memory_store: MemoryStore) -> None:
        for i in range(20):
            memory_store.append_history(f"[entry {i}] topic alpha")
        results = memory_store.search_history("alpha", max_results=5)
        assert len(results) == 5

    def test_search_history_case_insensitive(self, memory_store: MemoryStore) -> None:
        memory_store.append_history("User prefers DARK MODE")
        results = memory_store.search_history("dark mode")
        assert len(results) == 1


# ===========================================================================
# Memory Toolset Tests
# ===========================================================================


class TestMemoryToolset:
    def test_toolset_id(self, workspace: Path) -> None:
        toolset = MemoryToolset(workspace)
        assert toolset.id == "openclaw_memory"

    def test_tools_list(self, workspace: Path) -> None:
        toolset = MemoryToolset(workspace)
        tools = toolset.tools
        assert len(tools) == 3
        tool_names = {t.info.name for t in tools}
        assert "save_memory" in tool_names
        assert "recall_memory" in tool_names
        assert "search_history" in tool_names

    @pytest.mark.asyncio
    async def test_save_and_recall(self, workspace: Path) -> None:
        toolset = MemoryToolset(workspace)
        save_result = await toolset.save_memory(
            content="User prefers dark mode", category="preferences"
        )
        assert "preferences" in save_result

        recall_result = await toolset.recall_memory()
        assert "dark mode" in recall_result

    @pytest.mark.asyncio
    async def test_search_history_tool(self, workspace: Path) -> None:
        toolset = MemoryToolset(workspace)
        toolset.store.append_history("[2025-01-01] Discussed Python")
        result = await toolset.search_history(query="Python")
        assert "Python" in result


# ===========================================================================
# Skills Loader Tests
# ===========================================================================


class TestSkillsLoader:
    def test_list_skills(self, skills_workspace: Path) -> None:
        loader = SkillsLoader(skills_workspace)
        skills = loader.list_skills(filter_unavailable=False)
        names = {s.name for s in skills}
        assert "greeting" in names
        assert "weather" in names
        assert "restricted" in names

    def test_list_skills_filter_unavailable(self, skills_workspace: Path) -> None:
        loader = SkillsLoader(skills_workspace)
        skills = loader.list_skills(filter_unavailable=True)
        names = {s.name for s in skills}
        assert "greeting" in names
        assert "weather" in names
        assert "restricted" not in names

    def test_load_skill(self, skills_workspace: Path) -> None:
        loader = SkillsLoader(skills_workspace)
        content = loader.load_skill("greeting")
        assert content is not None
        assert "Greeting" in content

    def test_load_skill_not_found(self, skills_workspace: Path) -> None:
        loader = SkillsLoader(skills_workspace)
        assert loader.load_skill("nonexistent") is None

    def test_load_skill_content_strips_frontmatter(
        self, skills_workspace: Path
    ) -> None:
        loader = SkillsLoader(skills_workspace)
        content = loader.load_skill_content("greeting")
        assert content is not None
        assert "---" not in content
        assert "Greeting" in content

    def test_get_always_skills(self, skills_workspace: Path) -> None:
        loader = SkillsLoader(skills_workspace)
        always = loader.get_always_skills()
        assert "weather" in always
        assert "greeting" not in always

    def test_get_always_skills_content(self, skills_workspace: Path) -> None:
        loader = SkillsLoader(skills_workspace)
        content = loader.get_always_skills_content()
        assert "Weather" in content
        assert "Look up weather" in content

    def test_build_skills_summary(self, skills_workspace: Path) -> None:
        loader = SkillsLoader(skills_workspace)
        summary = loader.build_skills_summary()
        assert "<skills>" in summary
        assert "<name>greeting</name>" in summary
        assert "<name>weather</name>" in summary
        assert 'available="false"' in summary  # restricted skill

    def test_get_skill_metadata(self, skills_workspace: Path) -> None:
        loader = SkillsLoader(skills_workspace)
        meta = loader.get_skill_metadata("greeting")
        assert meta is not None
        assert meta.get("description") == "Greeting skill"

    def test_builtin_skills_dir(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        builtin_dir = tmp_path / "builtin_skills"
        builtin_dir.mkdir()
        skill_dir = builtin_dir / "test_skill"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text(
            '---\ndescription: "builtin test"\n---\n\n# Test\n',
            encoding="utf-8",
        )

        loader = SkillsLoader(workspace, builtin_skills_dir=builtin_dir)
        skills = loader.list_skills()
        assert any(s.name == "test_skill" for s in skills)

    def test_workspace_overrides_builtin(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        skills_dir = workspace / "skills" / "shared"
        skills_dir.mkdir(parents=True)
        (skills_dir / "SKILL.md").write_text(
            '---\ndescription: "workspace version"\n---\n\n# Workspace\n',
            encoding="utf-8",
        )

        builtin_dir = tmp_path / "builtin"
        shared_builtin = builtin_dir / "shared"
        shared_builtin.mkdir(parents=True)
        (shared_builtin / "SKILL.md").write_text(
            '---\ndescription: "builtin version"\n---\n\n# Builtin\n',
            encoding="utf-8",
        )

        loader = SkillsLoader(workspace, builtin_skills_dir=builtin_dir)
        skills = loader.list_skills()
        shared_skills = [s for s in skills if s.name == "shared"]
        assert len(shared_skills) == 1
        assert shared_skills[0].source == "workspace"


# ===========================================================================
# Skills Toolset Tests
# ===========================================================================


class TestSkillsToolset:
    def test_toolset_id(self, skills_workspace: Path) -> None:
        toolset = SkillsToolset(skills_workspace)
        assert toolset.id == "openclaw_skills"

    def test_tools_list(self, skills_workspace: Path) -> None:
        toolset = SkillsToolset(skills_workspace)
        tools = toolset.tools
        assert len(tools) == 2
        tool_names = {t.info.name for t in tools}
        assert "list_skills" in tool_names
        assert "read_skill" in tool_names

    @pytest.mark.asyncio
    async def test_list_skills_tool(self, skills_workspace: Path) -> None:
        toolset = SkillsToolset(skills_workspace)
        result = await toolset.list_skills()
        assert "greeting" in result
        assert "weather" in result

    @pytest.mark.asyncio
    async def test_read_skill_tool(self, skills_workspace: Path) -> None:
        toolset = SkillsToolset(skills_workspace)
        result = await toolset.read_skill(name="greeting")
        assert "Greeting" in result
        assert "---" not in result  # frontmatter stripped

    @pytest.mark.asyncio
    async def test_read_nonexistent_skill(self, skills_workspace: Path) -> None:
        toolset = SkillsToolset(skills_workspace)
        result = await toolset.read_skill(name="nonexistent")
        assert "not found" in result


# ===========================================================================
# Cron Types Tests
# ===========================================================================


class TestCronTypes:
    def test_cron_schedule_defaults(self) -> None:
        schedule = CronSchedule(kind="every")
        assert schedule.at_ms is None
        assert schedule.every_ms is None
        assert schedule.expr is None

    def test_cron_job_defaults(self) -> None:
        job = CronJob(id="test", name="Test Job")
        assert job.enabled is True
        assert job.schedule.kind == "every"
        assert job.payload.kind == "agent_turn"
        assert job.state.last_status is None

    def test_cron_store_defaults(self) -> None:
        store = CronStore()
        assert store.version == 1
        assert store.jobs == []


# ===========================================================================
# Cron Service Tests
# ===========================================================================


class TestCronService:
    def test_add_job(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        job = service.add_job(
            name="Test Reminder",
            schedule=CronSchedule(kind="every", every_ms=60000),
            message="Check email",
        )
        assert job.id
        assert job.name == "Test Reminder"
        assert job.enabled is True
        assert job.payload.message == "Check email"
        assert job.state.next_run_at_ms is not None

    def test_list_jobs(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        service.add_job(
            name="Job A",
            schedule=CronSchedule(kind="every", every_ms=10000),
            message="task A",
        )
        service.add_job(
            name="Job B",
            schedule=CronSchedule(kind="every", every_ms=20000),
            message="task B",
        )
        jobs = service.list_jobs()
        assert len(jobs) == 2

    def test_remove_job(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        job = service.add_job(
            name="Removable",
            schedule=CronSchedule(kind="every", every_ms=5000),
            message="remove me",
        )
        assert service.remove_job(job.id) is True
        assert len(service.list_jobs()) == 0

    def test_remove_nonexistent_job(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        assert service.remove_job("nonexistent") is False

    def test_enable_disable_job(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        job = service.add_job(
            name="Toggle",
            schedule=CronSchedule(kind="every", every_ms=5000),
            message="toggle me",
        )
        disabled = service.enable_job(job.id, enabled=False)
        assert disabled is not None
        assert disabled.enabled is False
        assert disabled.state.next_run_at_ms is None

        enabled = service.enable_job(job.id, enabled=True)
        assert enabled is not None
        assert enabled.enabled is True
        assert enabled.state.next_run_at_ms is not None

    def test_persistence(self, cron_store_path: Path) -> None:
        service1 = CronService(cron_store_path)
        service1.add_job(
            name="Persistent",
            schedule=CronSchedule(kind="every", every_ms=5000),
            message="persist me",
        )

        service2 = CronService(cron_store_path)
        jobs = service2.list_jobs()
        assert len(jobs) == 1
        assert jobs[0].name == "Persistent"

    def test_status(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        service.add_job(
            name="Status Test",
            schedule=CronSchedule(kind="every", every_ms=5000),
            message="status",
        )
        status = service.status()
        assert status["jobs"] == 1
        assert status["next_wake_at_ms"] is not None

    def test_at_schedule(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        future_ms = int(time.time() * 1000) + 3600_000
        job = service.add_job(
            name="One Shot",
            schedule=CronSchedule(kind="at", at_ms=future_ms),
            message="one shot",
            delete_after_run=True,
        )
        assert job.state.next_run_at_ms == future_ms
        assert job.delete_after_run is True

    def test_at_schedule_past(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        past_ms = int(time.time() * 1000) - 3600_000
        job = service.add_job(
            name="Past Shot",
            schedule=CronSchedule(kind="at", at_ms=past_ms),
            message="past",
        )
        assert job.state.next_run_at_ms is None

    def test_invalid_tz_on_non_cron(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        with pytest.raises(ValueError, match="tz can only be used"):
            service.add_job(
                name="Bad TZ",
                schedule=CronSchedule(
                    kind="every", every_ms=5000, tz="America/New_York"
                ),
                message="bad",
            )

    @pytest.mark.asyncio
    async def test_execute_job_callback(self, cron_store_path: Path) -> None:
        executed: list[str] = []

        async def on_job(job: CronJob) -> str | None:
            executed.append(job.name)
            return None

        service = CronService(cron_store_path, on_job=on_job)
        job = service.add_job(
            name="Callback Test",
            schedule=CronSchedule(kind="every", every_ms=5000),
            message="callback",
        )
        await service.run_job(job.id)
        assert "Callback Test" in executed


# ===========================================================================
# Cron Toolset Tests
# ===========================================================================


class TestCronToolset:
    def test_toolset_id(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)
        assert toolset.id == "openclaw_cron"

    def test_tools_list(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)
        tools = toolset.tools
        assert len(tools) == 3
        tool_names = {t.info.name for t in tools}
        assert "add_cron_job" in tool_names
        assert "list_cron_jobs" in tool_names
        assert "remove_cron_job" in tool_names

    @pytest.mark.asyncio
    async def test_add_and_list(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)

        add_result = await toolset.add_cron_job(
            name="Test Job",
            message="Hello World",
            every_seconds=300,
        )
        assert "Test Job" in add_result
        assert "every" in add_result.lower()

        list_result = await toolset.list_cron_jobs()
        assert "Test Job" in list_result

    @pytest.mark.asyncio
    async def test_add_invalid_schedule(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)

        result = await toolset.add_cron_job(
            name="Bad Job",
            message="bad",
        )
        assert "Error" in result

    @pytest.mark.asyncio
    async def test_add_multiple_schedule_types(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)

        result = await toolset.add_cron_job(
            name="Conflicting",
            message="conflict",
            every_seconds=60,
            cron_expr="0 9 * * *",
        )
        assert "Error" in result

    @pytest.mark.asyncio
    async def test_remove_job_tool(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)

        await toolset.add_cron_job(
            name="To Remove",
            message="remove me",
            every_seconds=60,
        )
        jobs = service.list_jobs()
        assert len(jobs) == 1

        result = await toolset.remove_cron_job(job_id=jobs[0].id)
        assert "removed" in result.lower()
        assert len(service.list_jobs()) == 0

    @pytest.mark.asyncio
    async def test_cron_expr_schedule(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)

        result = await toolset.add_cron_job(
            name="Daily Cron",
            message="daily check",
            cron_expr="0 9 * * *",
        )
        assert "Daily Cron" in result
        assert "cron" in result.lower()

    @pytest.mark.asyncio
    async def test_at_timestamp_schedule(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)

        result = await toolset.add_cron_job(
            name="One Shot",
            message="one shot task",
            at_timestamp="2030-12-31T23:59:00",
        )
        assert "One Shot" in result
        assert "one-shot" in result.lower()

    @pytest.mark.asyncio
    async def test_empty_job_list(self, cron_store_path: Path) -> None:
        service = CronService(cron_store_path)
        toolset = CronToolset(service)
        result = await toolset.list_cron_jobs()
        assert "No scheduled tasks" in result
