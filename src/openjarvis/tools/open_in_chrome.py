"""Tool for opening Google searches or https URLs in Google Chrome."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote_plus, urlsplit, urlunsplit

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

_MAX_QUERY_LENGTH = 500
_MAX_URL_LENGTH = 2048

_CHROME_CANDIDATES: tuple[Path, ...] = (
    Path("/Applications/Google Chrome.app"),
    Path.home() / "Applications" / "Google Chrome.app",
)


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def find_chrome_app(
    candidates: tuple[Path, ...] = _CHROME_CANDIDATES,
) -> Optional[Path]:
    """Return the installed Google Chrome bundle path, or None if missing."""
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return None


def _validate_https_url(raw_url: str) -> tuple[Optional[str], Optional[str]]:
    """Validate and normalize an ``https://`` URL.

    Returns ``(normalized_url, error_message)``.
    """
    value = raw_url.strip()
    if not value:
        return None, "Parameter 'url' must not be empty."
    if len(value) > _MAX_URL_LENGTH:
        return None, f"Parameter 'url' exceeds maximum length of {_MAX_URL_LENGTH} characters."
    if _has_control_chars(value):
        return None, "Parameter 'url' must not contain control characters."
    if any(ch.isspace() for ch in value):
        return None, "Parameter 'url' must not contain whitespace."

    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return None, "Parameter 'url' is not a valid URL."

    if parsed.scheme.lower() != "https":
        return None, (
            f"Unsupported URL scheme {parsed.scheme or '(none)'!r}. "
            "Only 'https://' URLs are allowed."
        )
    if not parsed.hostname:
        return None, "Parameter 'url' must include a valid hostname."
    if parsed.username is not None or parsed.password is not None:
        return None, "Parameter 'url' must not include embedded credentials."

    normalized = urlunsplit(
        ("https", parsed.netloc, parsed.path, parsed.query, parsed.fragment)
    )
    return normalized, None


def _build_search_url(raw_query: str) -> tuple[Optional[str], Optional[str]]:
    """Validate a search query and build an encoded Google search URL.

    Returns ``(search_url, error_message)``.
    """
    query = raw_query.strip()
    if not query:
        return None, "Parameter 'query' must not be empty."
    if len(query) > _MAX_QUERY_LENGTH:
        return (
            None,
            f"Parameter 'query' exceeds maximum length of {_MAX_QUERY_LENGTH} characters.",
        )
    if _has_control_chars(query):
        return None, "Parameter 'query' must not contain control characters."
    return f"https://www.google.com/search?q={quote_plus(query)}", None


@ToolRegistry.register("open_in_chrome")
class OpenInChromeTool(BaseTool):
    """Open a Google search or an ``https://`` URL in Google Chrome (no shell)."""

    tool_id = "open_in_chrome"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Open a website or Google search in Google Chrome. "
                "Provide exactly one of 'query' (for a Google search) or "
                "'url' (must be an https:// link; file, javascript, http, and "
                "other non-https links are rejected)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query to look up on Google.",
                    },
                    "url": {
                        "type": "string",
                        "description": "Full https:// URL to open in Google Chrome.",
                    },
                },
            },
            category="browser",
            timeout_seconds=10.0,
        )

    def execute(self, **params: Any) -> ToolResult:
        if sys.platform != "darwin":
            return ToolResult(
                tool_name=self.tool_id,
                content="open_in_chrome is only supported on macOS.",
                success=False,
            )

        raw_query = params.get("query")
        raw_url = params.get("url")

        has_query = raw_query is not None and not (
            isinstance(raw_query, str) and not raw_query.strip()
        )
        has_url = raw_url is not None and not (
            isinstance(raw_url, str) and not raw_url.strip()
        )

        if has_query and has_url:
            return ToolResult(
                tool_name=self.tool_id,
                content="Provide exactly one of 'query' or 'url', not both.",
                success=False,
            )
        if not has_query and not has_url:
            return ToolResult(
                tool_name=self.tool_id,
                content="Provide either 'query' or 'url'.",
                success=False,
            )

        if has_query:
            if not isinstance(raw_query, str):
                return ToolResult(
                    tool_name=self.tool_id,
                    content="Parameter 'query' must be a string.",
                    success=False,
                )
            final_url, error = _build_search_url(raw_query)
            mode = "search"
        else:
            if not isinstance(raw_url, str):
                return ToolResult(
                    tool_name=self.tool_id,
                    content="Parameter 'url' must be a string.",
                    success=False,
                )
            final_url, error = _validate_https_url(raw_url)
            mode = "url"

        if error is not None or final_url is None:
            return ToolResult(
                tool_name=self.tool_id,
                content=error or "Invalid input.",
                success=False,
            )

        chrome_path = find_chrome_app()
        if chrome_path is None:
            return ToolResult(
                tool_name=self.tool_id,
                content=(
                    "Google Chrome is not installed in /Applications or "
                    "~/Applications."
                ),
                success=False,
            )

        try:
            proc = subprocess.run(
                ["/usr/bin/open", "-a", str(chrome_path), final_url],
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to open Google Chrome for {final_url}: {exc}",
                success=False,
            )

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to open Google Chrome for {final_url}: {err}",
                success=False,
            )

        prefix = "Opened Google Chrome search:" if mode == "search" else "Opened Google Chrome:"
        return ToolResult(
            tool_name=self.tool_id,
            content=f"{prefix} {final_url}",
            success=True,
            metadata={"url": final_url, "mode": mode},
        )


__all__ = ["OpenInChromeTool", "find_chrome_app"]
