"""Tool for searching YouTube via yt-dlp and playing the top result in Chrome."""

from __future__ import annotations

import re
import subprocess
import sys
from typing import Any, Optional

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.open_in_chrome import find_chrome_app

_MAX_QUERY_LENGTH = 500
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _search_top_video(query: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Return ``(video_id, title, error_message)`` for the top YouTube result."""
    try:
        import yt_dlp
        from yt_dlp.utils import DownloadError, ExtractorError
    except ImportError:
        return (
            None,
            None,
            "yt-dlp is not installed. Run `uv add yt-dlp` to enable play_youtube.",
        )

    ydl_opts: dict[str, Any] = {
        "extract_flat": True,
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 10,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch1:{query}", download=False)
    except (DownloadError, ExtractorError, OSError) as exc:
        return (
            None,
            None,
            f"Network error while searching YouTube for '{query}': {exc}",
        )

    if not isinstance(info, dict):
        return None, None, f"No YouTube videos found for '{query}'."

    raw_entries = info.get("entries")
    entry: Any = None
    if raw_entries is not None:
        try:
            entry = next(iter(raw_entries), None)
        except (DownloadError, ExtractorError, OSError) as exc:
            return (
                None,
                None,
                f"Network error while reading YouTube results for '{query}': {exc}",
            )

    if not isinstance(entry, dict):
        return None, None, f"No YouTube videos found for '{query}'."

    video_id = entry.get("id")
    if not isinstance(video_id, str) or not _VIDEO_ID_RE.fullmatch(video_id.strip()):
        return None, None, f"No valid YouTube video ID found for '{query}'."
    video_id = video_id.strip()

    raw_title = entry.get("title")
    title = raw_title.strip() if isinstance(raw_title, str) and raw_title.strip() else video_id
    return video_id, title, None


@ToolRegistry.register("play_youtube")
class PlayYouTubeTool(BaseTool):
    """Search YouTube with yt-dlp and open the top video in Google Chrome."""

    tool_id = "play_youtube"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Play a YouTube video or song. Use this whenever the user says play."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query for the YouTube video or song to play.",
                    },
                },
                "required": ["query"],
            },
            category="media",
            timeout_seconds=15.0,
        )

    def execute(self, **params: Any) -> ToolResult:
        if sys.platform != "darwin":
            return ToolResult(
                tool_name=self.tool_id,
                content="play_youtube is only supported on macOS.",
                success=False,
            )

        raw_query = params.get("query")
        if not isinstance(raw_query, str):
            return ToolResult(
                tool_name=self.tool_id,
                content="Parameter 'query' must be a non-empty string.",
                success=False,
            )

        query = raw_query.strip()
        if not query:
            return ToolResult(
                tool_name=self.tool_id,
                content="Parameter 'query' must not be empty.",
                success=False,
            )
        if len(query) > _MAX_QUERY_LENGTH:
            return ToolResult(
                tool_name=self.tool_id,
                content=(
                    f"Parameter 'query' exceeds maximum length of "
                    f"{_MAX_QUERY_LENGTH} characters."
                ),
                success=False,
            )
        if _has_control_chars(query):
            return ToolResult(
                tool_name=self.tool_id,
                content="Parameter 'query' must not contain control characters.",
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

        video_id, title, error = _search_top_video(query)
        if error is not None or video_id is None or title is None:
            return ToolResult(
                tool_name=self.tool_id,
                content=error or f"No YouTube videos found for '{query}'.",
                success=False,
            )

        watch_url = f"https://www.youtube.com/watch?v={video_id}"
        try:
            proc = subprocess.run(
                ["/usr/bin/open", "-a", str(chrome_path), watch_url],
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to open Google Chrome for {watch_url}: {exc}",
                success=False,
            )

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip() or f"exit code {proc.returncode}"
            return ToolResult(
                tool_name=self.tool_id,
                content=f"Failed to open Google Chrome for {watch_url}: {err}",
                success=False,
            )

        return ToolResult(
            tool_name=self.tool_id,
            content=f"Opened YouTube video in Google Chrome: {title}",
            success=True,
            metadata={
                "query": query,
                "video_id": video_id,
                "title": title,
                "url": watch_url,
            },
        )


__all__ = ["PlayYouTubeTool"]
