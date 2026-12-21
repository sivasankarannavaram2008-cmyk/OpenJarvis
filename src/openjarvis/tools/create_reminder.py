"""Tool for creating macOS Reminders entries via osascript."""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

_MAX_TITLE_LENGTH = 500

_DATE_ONLY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DATE_TIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?$"
)

# Static AppleScript templates — user input is passed exclusively via argv.
_SCRIPT_NO_DUE = """\
on run argv
    set reminderTitle to item 1 of argv
    tell application "Reminders"
        make new reminder with properties {name:reminderTitle}
    end tell
    return "ok"
end run
"""

_SCRIPT_DATE_ONLY = """\
on run argv
    set reminderTitle to item 1 of argv
    set y to (item 2 of argv) as integer
    set m to (item 3 of argv) as integer
    set d to (item 4 of argv) as integer
    set dueDate to current date
    set day of dueDate to 1
    set year of dueDate to y
    set month of dueDate to m
    set day of dueDate to d
    set hours of dueDate to 0
    set minutes of dueDate to 0
    set seconds of dueDate to 0
    tell application "Reminders"
        make new reminder with properties {name:reminderTitle, allday due date:dueDate}
    end tell
    return "ok"
end run
"""

_SCRIPT_DATE_TIME = """\
on run argv
    set reminderTitle to item 1 of argv
    set y to (item 2 of argv) as integer
    set m to (item 3 of argv) as integer
    set d to (item 4 of argv) as integer
    set hr to (item 5 of argv) as integer
    set mn to (item 6 of argv) as integer
    set dueDate to current date
    set day of dueDate to 1
    set year of dueDate to y
    set month of dueDate to m
    set day of dueDate to d
    set hours of dueDate to hr
    set minutes of dueDate to mn
    set seconds of dueDate to 0
    tell application "Reminders"
        make new reminder with properties {name:reminderTitle, due date:dueDate, remind me date:dueDate}
    end tell
    return "ok"
end run
"""


def _parse_due(raw_due: str) -> tuple[datetime, bool]:
    """Parse ``YYYY-MM-DD`` or ``YYYY-MM-DD HH:MM`` (optional ``:SS``).

    Returns ``(parsed_datetime, has_time)``.
    """
    value = raw_due.strip()
    if _DATE_ONLY_RE.match(value):
        return datetime.strptime(value, "%Y-%m-%d"), False
    match = _DATE_TIME_RE.match(value)
    if match:
        fmt = "%Y-%m-%d %H:%M:%S" if match.group(6) is not None else "%Y-%m-%d %H:%M"
        return datetime.strptime(value.replace("T", " "), fmt), True
    raise ValueError(
        "Invalid 'due' format. Use 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' (24-hour local time)."
    )


@ToolRegistry.register("create_reminder")
class CreateReminderTool(BaseTool):
    """Create a reminder in the macOS Reminders app (create-only, no shell)."""

    tool_id = "create_reminder"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Create a new reminder in the macOS Reminders app. "
                "This tool can only create reminders (it cannot edit or delete them). "
                "For relative dates like 'tomorrow' or 'next Monday', resolve them "
                "using the current local date from the system prompt and pass 'due' as "
                "'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' in 24-hour local time."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Title of the reminder to create.",
                    },
                    "due": {
                        "type": "string",
                        "description": (
                            "Optional local due date or date/time: "
                            "'YYYY-MM-DD' (date only) or 'YYYY-MM-DD HH:MM' "
                            "(24-hour local time)."
                        ),
                    },
                },
                "required": ["title"],
            },
            category="system",
            timeout_seconds=15.0,
        )

    def execute(self, **params: Any) -> ToolResult:
        if sys.platform != "darwin":
            return ToolResult(
                tool_name=self.tool_id,
                content="create_reminder is only supported on macOS.",
                success=False,
            )

        raw_title = params.get("title")
        if not isinstance(raw_title, str):
            return ToolResult(
                tool_name=self.tool_id,
                content="Parameter 'title' must be a string.",
                success=False,
            )

        title = raw_title.strip()
        if not title:
            return ToolResult(
                tool_name=self.tool_id,
                content="Parameter 'title' must not be empty.",
                success=False,
            )
        if "\x00" in title:
            return ToolResult(
                tool_name=self.tool_id,
                content="Parameter 'title' must not contain null bytes.",
                success=False,
            )
        if len(title) > _MAX_TITLE_LENGTH:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Parameter 'title' exceeds maximum length of {_MAX_TITLE_LENGTH} characters.",
                success=False,
            )

        raw_due = params.get("due")
        if raw_due is None or (isinstance(raw_due, str) and not raw_due.strip()):
            script = _SCRIPT_NO_DUE
            script_args = [title]
            due_summary = ""
        elif not isinstance(raw_due, str):
            return ToolResult(
                tool_name=self.tool_id,
                content="Parameter 'due' must be a string.",
                success=False,
            )
        else:
            try:
                due_dt, has_time = _parse_due(raw_due)
            except ValueError as exc:
                return ToolResult(
                    tool_name=self.tool_id,
                    content=str(exc),
                    success=False,
                )
            if has_time:
                script = _SCRIPT_DATE_TIME
                script_args = [
                    title,
                    str(due_dt.year),
                    str(due_dt.month),
                    str(due_dt.day),
                    str(due_dt.hour),
                    str(due_dt.minute),
                ]
                due_summary = due_dt.strftime("%Y-%m-%d %H:%M")
            else:
                script = _SCRIPT_DATE_ONLY
                script_args = [
                    title,
                    str(due_dt.year),
                    str(due_dt.month),
                    str(due_dt.day),
                ]
                due_summary = due_dt.strftime("%Y-%m-%d")

        try:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", script, "--", *script_args],
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to create reminder: {exc}",
                success=False,
            )

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to create reminder: {err}",
                success=False,
            )

        if due_summary:
            msg = f"Created reminder '{title}' due {due_summary}."
            meta = {"title": title, "due": due_summary}
        else:
            msg = f"Created reminder '{title}'."
            meta = {"title": title}

        return ToolResult(
            tool_name=self.tool_id,
            content=msg,
            success=True,
            metadata=meta,
        )


__all__ = ["CreateReminderTool"]
