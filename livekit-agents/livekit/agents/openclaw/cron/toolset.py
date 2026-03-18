"""CronToolset: exposes cron job management as function tools."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from ...llm.tool_context import Tool, Toolset, function_tool
from .service import CronService
from .types import CronSchedule

logger = logging.getLogger("livekit.agents.openclaw.cron")


def _format_timestamp(ms: int | None) -> str:
    """Format a millisecond timestamp for display."""
    if ms is None:
        return "N/A"
    dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


class CronToolset(Toolset):
    """Toolset that provides scheduled task management capabilities.

    Allows the LLM to create, list, and remove recurring or one-shot
    scheduled tasks via the CronService.
    """

    def __init__(self, cron_service: CronService) -> None:
        super().__init__(id="openclaw_cron")
        self._cron = cron_service

    @property
    def cron_service(self) -> CronService:
        return self._cron

    @property
    def tools(self) -> list[Tool]:
        return [self.add_cron_job, self.list_cron_jobs, self.remove_cron_job]

    @function_tool
    async def add_cron_job(
        self,
        name: str,
        message: str,
        every_seconds: int = 0,
        cron_expr: str = "",
        at_timestamp: str = "",
        timezone: str = "",
    ) -> str:
        """Create a new scheduled task.

        Specify exactly one of: every_seconds (repeating interval),
        cron_expr (cron expression like '0 9 * * *'), or at_timestamp
        (ISO format one-shot time like '2025-12-31T23:59:00').

        Args:
            name: Human-readable name for the task.
            message: The message/instruction to execute when triggered.
            every_seconds: Repeat every N seconds (for interval-based scheduling).
            cron_expr: Standard cron expression (for cron-based scheduling).
            at_timestamp: ISO 8601 timestamp for one-shot execution.
            timezone: Timezone for cron expressions (e.g., 'America/New_York').
        """
        try:
            schedule = self._parse_schedule(
                every_seconds=every_seconds,
                cron_expr=cron_expr,
                at_timestamp=at_timestamp,
                tz=timezone,
            )
        except ValueError as e:
            return f"Error: {e}"

        delete_after = schedule.kind == "at"
        job = self._cron.add_job(
            name=name,
            schedule=schedule,
            message=message,
            delete_after_run=delete_after,
        )

        next_run = _format_timestamp(job.state.next_run_at_ms)
        return (
            f"Created job '{job.name}' (id: {job.id})\n"
            f"Schedule: {self._describe_schedule(schedule)}\n"
            f"Next run: {next_run}"
        )

    @function_tool
    async def list_cron_jobs(self, include_disabled: bool = False) -> str:
        """List all scheduled tasks.

        Args:
            include_disabled: Whether to include disabled jobs.
        """
        jobs = self._cron.list_jobs(include_disabled=include_disabled)
        if not jobs:
            return "No scheduled tasks."

        lines: list[str] = []
        for job in jobs:
            status = "enabled" if job.enabled else "disabled"
            next_run = _format_timestamp(job.state.next_run_at_ms)
            last_status = job.state.last_status or "never run"
            lines.append(
                f"- **{job.name}** (id: {job.id}) [{status}]\n"
                f"  Schedule: {self._describe_schedule(job.schedule)}\n"
                f"  Message: {job.payload.message[:80]}{'...' if len(job.payload.message) > 80 else ''}\n"
                f"  Next run: {next_run} | Last: {last_status}"
            )

        return f"Scheduled tasks ({len(jobs)}):\n\n" + "\n\n".join(lines)

    @function_tool
    async def remove_cron_job(self, job_id: str) -> str:
        """Remove a scheduled task by its ID.

        Args:
            job_id: The ID of the job to remove.
        """
        removed = self._cron.remove_job(job_id)
        if removed:
            return f"Job '{job_id}' removed."
        return f"Job '{job_id}' not found."

    def _parse_schedule(
        self,
        *,
        every_seconds: int = 0,
        cron_expr: str = "",
        at_timestamp: str = "",
        tz: str = "",
    ) -> CronSchedule:
        """Parse user inputs into a CronSchedule."""
        specified = sum(
            [bool(every_seconds), bool(cron_expr), bool(at_timestamp)]
        )
        if specified == 0:
            raise ValueError(
                "Must specify one of: every_seconds, cron_expr, or at_timestamp"
            )
        if specified > 1:
            raise ValueError(
                "Specify only one of: every_seconds, cron_expr, or at_timestamp"
            )

        if every_seconds:
            if every_seconds < 1:
                raise ValueError("every_seconds must be positive")
            return CronSchedule(
                kind="every", every_ms=every_seconds * 1000
            )

        if cron_expr:
            return CronSchedule(
                kind="cron", expr=cron_expr, tz=tz or None
            )

        if at_timestamp:
            try:
                dt = datetime.fromisoformat(at_timestamp)
                at_ms = int(dt.timestamp() * 1000)
            except ValueError:
                raise ValueError(
                    f"Invalid timestamp format: '{at_timestamp}'. "
                    "Use ISO 8601 format like '2025-12-31T23:59:00'"
                ) from None
            return CronSchedule(kind="at", at_ms=at_ms)

        raise ValueError("No schedule specified")

    @staticmethod
    def _describe_schedule(schedule: CronSchedule) -> str:
        """Human-readable description of a schedule."""
        if schedule.kind == "at":
            return f"one-shot at {_format_timestamp(schedule.at_ms)}"
        if schedule.kind == "every" and schedule.every_ms:
            seconds = schedule.every_ms / 1000
            if seconds >= 86400:
                return f"every {seconds / 86400:.0f} day(s)"
            if seconds >= 3600:
                return f"every {seconds / 3600:.0f} hour(s)"
            if seconds >= 60:
                return f"every {seconds / 60:.0f} minute(s)"
            return f"every {seconds:.0f} second(s)"
        if schedule.kind == "cron":
            tz_info = f" ({schedule.tz})" if schedule.tz else ""
            return f"cron: {schedule.expr}{tz_info}"
        return "unknown"
