"""Tool for launching a fixed allowlist of macOS apps."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

ALLOWED_APPS: dict[str, str] = {
    "safari": "Safari",
    "notes": "Notes",
    "calculator": "Calculator",
    "music": "Music",
}


@ToolRegistry.register("open_app")
class OpenAppTool(BaseTool):
    """Open one of the allowed macOS applications without using a shell."""

    tool_id = "open_app"

    @property
    def spec(self) -> ToolSpec:
        allowed_list = list(ALLOWED_APPS.values())
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Open one of the allowed macOS apps: "
                f"{', '.join(allowed_list)}."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "enum": allowed_list,
                        "description": "Name of the allowed app to open.",
                    },
                },
                "required": ["app"],
            },
            category="system",
            timeout_seconds=10.0,
        )

    def execute(self, **params: Any) -> ToolResult:
        if sys.platform != "darwin":
            return ToolResult(
                tool_name=self.tool_id,
                content="open_app is only supported on macOS.",
                success=False,
            )

        raw_app = params.get("app")
        if not isinstance(raw_app, str):
            return ToolResult(
                tool_name=self.tool_id,
                content="Parameter 'app' must be a string.",
                success=False,
            )

        app_name = ALLOWED_APPS.get(raw_app.strip().lower())
        if app_name is None:
            allowed_display = ", ".join(ALLOWED_APPS.values())
            return ToolResult(
                tool_name=self.tool_id,
                content=(
                    f"App {raw_app.strip()!r} is not allowed. "
                    f"Allowed apps: {allowed_display}."
                ),
                success=False,
            )

        try:
            proc = subprocess.run(
                ["/usr/bin/open", "-a", app_name],
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to open {app_name}: {exc}",
                success=False,
            )

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to open {app_name}: {err}",
                success=False,
            )

        return ToolResult(
            tool_name=self.tool_id,
            content=f"Opened {app_name}.",
            success=True,
            metadata={"app": app_name},
        )


__all__ = ["ALLOWED_APPS", "OpenAppTool"]
