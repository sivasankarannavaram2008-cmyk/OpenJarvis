"""Tool for launching installed macOS apps from standard Applications folders."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

_DEFAULT_APP_ROOTS: tuple[Path, ...] = (
    Path("/Applications"),
    Path("/System/Applications"),
    Path.home() / "Applications",
)

_SENSITIVE_APP_NAMES: frozenset[str] = frozenset(
    {
        "terminal",
        "iterm",
        "iterm2",
        "warp",
        "alacritty",
        "kitty",
        "wezterm",
        "ghostty",
        "hyper",
        "system settings",
        "system preferences",
        "settings",
        "automator",
        "shortcuts",
        "passwords",
        "time machine",
    }
)


@dataclass(frozen=True, slots=True)
class InstalledApp:
    """An installed ``.app`` bundle discovered under an allowed root."""

    name: str
    path: Path
    requires_confirmation: bool


def _is_utility_bundle(path: Path) -> bool:
    """Return True if the app bundle lives inside a ``Utilities`` folder."""
    return any(part.lower() == "utilities" for part in path.parent.parts)


def _needs_confirmation(name: str, path: Path) -> bool:
    """Return True for Terminal, System Settings, Utilities, and admin apps."""
    return name.lower() in _SENSITIVE_APP_NAMES or _is_utility_bundle(path)


def _scan_dir(
    directory: Path,
    apps: dict[str, InstalledApp],
    *,
    depth: int,
    max_depth: int,
) -> None:
    """Scan ``directory`` for ``.app`` bundles without recursing into bundles or symlinks."""
    try:
        entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return

    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.name.lower().endswith(".app"):
            # Keep symlinked .app bundles (e.g. Safari.app -> Cryptexes) as long as
            # the symlink resolves to a directory.
            try:
                is_app_dir = entry.is_dir()
            except OSError:
                continue
            if not is_app_dir:
                continue
            name = entry.stem
            key = name.lower()
            if key not in apps:
                apps[key] = InstalledApp(
                    name=name,
                    path=entry,
                    requires_confirmation=_needs_confirmation(name, entry),
                )
            continue

        if depth < max_depth:
            # Never recurse into symlinked non-.app directories.
            try:
                is_real_dir = not entry.is_symlink() and entry.is_dir()
            except OSError:
                continue
            if is_real_dir:
                _scan_dir(entry, apps, depth=depth + 1, max_depth=max_depth)


def discover_installed_apps(
    roots: tuple[Path, ...] = _DEFAULT_APP_ROOTS,
    *,
    max_depth: int = 1,
) -> dict[str, InstalledApp]:
    """Discover installed ``.app`` bundles under the allowed Applications roots.

    Returns a dict mapping lowercased app name (bundle stem) to ``InstalledApp``.
    Priority follows the order of ``roots``.
    """
    apps: dict[str, InstalledApp] = {}
    for root in roots:
        if root.exists():
            _scan_dir(root, apps, depth=0, max_depth=max_depth)
    return apps


def _normalize_app_name(raw_app: Any) -> tuple[Optional[str], Optional[str]]:
    """Validate and normalize ``app``; reject paths and unsafe strings.

    Returns ``(normalized_key, error_message)``.
    """
    if not isinstance(raw_app, str):
        return None, "Parameter 'app' must be a string."

    cleaned = raw_app.strip()
    if not cleaned:
        return None, "Parameter 'app' must not be empty."

    if "\x00" in cleaned:
        return None, "Parameter 'app' must not contain null bytes."

    if (
        "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or cleaned.startswith("~")
        or cleaned.startswith(".")
    ):
        return None, "Parameter 'app' must be an app name, not a file path."

    return cleaned.lower(), None


@ToolRegistry.register("open_app")
class OpenAppTool(BaseTool):
    """Open an installed macOS application matched against standard Applications folders."""

    tool_id = "open_app"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Open a macOS app installed in /Applications, "
                "/System/Applications, or ~/Applications. Pass only the app "
                "name (never a file path). Sensitive apps (Terminal, System "
                "Settings, and utility apps) require user confirmation."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "description": (
                            "Name of an installed macOS app (e.g. 'Safari', "
                            "'Notes', 'Visual Studio Code'). Do not pass a file path."
                        ),
                    },
                },
                "required": ["app"],
            },
            category="system",
            timeout_seconds=10.0,
        )

    def _lookup(self, raw_app: Any) -> tuple[Optional[InstalledApp], Optional[str]]:
        key, error = _normalize_app_name(raw_app)
        if error is not None or key is None:
            return None, error
        apps = discover_installed_apps()
        installed = apps.get(key)
        if installed is None:
            return None, (
                f"App {raw_app.strip()!r} was not found in "
                "/Applications, /System/Applications, or ~/Applications."
            )
        return installed, None

    def confirmation_prompt(self, params: dict[str, Any]) -> Optional[str]:
        """Require confirmation before opening Terminal, System Settings, or utilities."""
        if sys.platform != "darwin":
            return None
        installed, error = self._lookup(params.get("app"))
        if error is not None or installed is None:
            return None
        if installed.requires_confirmation:
            return f"Open sensitive app '{installed.name}'?"
        return None

    def execute(self, **params: Any) -> ToolResult:
        if sys.platform != "darwin":
            return ToolResult(
                tool_name=self.tool_id,
                content="open_app is only supported on macOS.",
                success=False,
            )

        installed, error = self._lookup(params.get("app"))
        if error is not None or installed is None:
            return ToolResult(
                tool_name=self.tool_id,
                content=error or "App not found.",
                success=False,
            )

        try:
            proc = subprocess.run(
                ["/usr/bin/open", "-a", str(installed.path)],
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to open {installed.name}: {exc}",
                success=False,
            )

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to open {installed.name}: {err}",
                success=False,
            )

        return ToolResult(
            tool_name=self.tool_id,
            content=f"Opened {installed.name}.",
            success=True,
            metadata={"app": installed.name, "path": str(installed.path)},
        )


__all__ = ["InstalledApp", "OpenAppTool", "discover_installed_apps"]
