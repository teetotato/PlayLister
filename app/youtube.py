import json
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

import httpx
import yt_dlp

from app.models import FoundSong
from app.sources.music_section import extract_music_section

log = logging.getLogger(__name__)

ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_PATH_ID = re.compile(r"^/(?:shorts|embed|live)/([^/?#]+)")
_WATCH_URL = "https://www.youtube.com/watch?v={}"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Cookie": "CONSENT=YES+1; SOCS=CAI",
}
_INITIAL_DATA_MARKER = "var ytInitialData = "

_UNAVAILABLE_HINTS = (
    "video unavailable", "video is unavailable", "private video", "this video is private", "has been removed",
    "confirm your age", "age-restricted", "not available in your country", "blocked it",
    "members-only", "terminated", "does not exist", "is not available",
)


class VideoUnavailableError(Exception):
    """Private, removed, age-restricted or region-blocked video."""


class YouTubeFetchError(Exception):
    """YouTube could not be fetched or parsed."""


@dataclass
class VideoData:
    title: str
    description: str
    chapters: list[tuple[int, str]] = field(default_factory=list)
    music_section: list[FoundSong] = field(default_factory=list)


def parse_video_id(url: str) -> str:
    """Return the 11-character video ID of a supported YouTube URL, else raise ValueError."""
    text = (url or "").strip()
    if not text:
        raise ValueError("Please paste a YouTube video URL.")
    parsed = urlparse(text if "//" in text else f"https://{text}")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise ValueError("That is not a YouTube video URL.")
    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/")[0]
    elif parsed.path == "/watch":
        candidate = (parse_qs(parsed.query).get("v") or [""])[0]
    elif match := _PATH_ID.match(parsed.path):
        candidate = match.group(1)
    else:
        raise ValueError("That URL does not point to a single YouTube video.")
    if not _VIDEO_ID.match(candidate):
        raise ValueError("Could not find a valid video ID in that URL.")
    return candidate


def _ydl_info(video_id: str, opts: dict) -> dict:
    base = {"quiet": True, "no_warnings": True, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL({**base, **opts}) as ydl:
            return ydl.extract_info(_WATCH_URL.format(video_id), download=False)
    except yt_dlp.utils.DownloadError as exc:
        message = str(exc).lower()
        if any(hint in message for hint in _UNAVAILABLE_HINTS):
            raise VideoUnavailableError("This video is unavailable (private, removed, age-restricted or blocked).") from exc
        raise YouTubeFetchError("Could not fetch the video from YouTube. Try again later.") from exc
    except Exception as exc:  # yt-dlp can raise assorted errors on layout changes
        raise YouTubeFetchError("Could not read the video from YouTube.") from exc


def _fetch_music_section(video_id: str, client: httpx.Client) -> list[FoundSong]:
    """Music-section songs from the watch page; [] if the page cannot be fetched or parsed."""
    try:
        response = client.get(
            _WATCH_URL.format(video_id), headers=_HEADERS, follow_redirects=True
        )
        response.raise_for_status()
        html = response.text
        start = html.find(_INITIAL_DATA_MARKER)
        if start < 0:
            log.warning("ytInitialData not found for %s (consent or block page?)", video_id)
            return []
        data, _ = json.JSONDecoder().raw_decode(html[start + len(_INITIAL_DATA_MARKER):])
        return extract_music_section(data)
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Music section fetch failed for %s: %s", video_id, exc)
        return []


def fetch_video(video_id: str, client: httpx.Client | None = None) -> VideoData:
    info = _ydl_info(video_id, {})
    chapters = [
        (int(c["start_time"]), str(c["title"]))
        for c in info.get("chapters") or []
        if c.get("title") is not None and c.get("start_time") is not None
    ]
    if client is None:
        with httpx.Client(timeout=20) as own_client:
            music = _fetch_music_section(video_id, own_client)
    else:
        music = _fetch_music_section(video_id, client)
    return VideoData(
        title=info.get("title") or "",
        description=info.get("description") or "",
        chapters=chapters,
        music_section=music,
    )


@dataclass
class Comment:
    text: str
    authoritative: bool  # pinned, or written by the video's own uploader


def fetch_comments(video_id: str, limit: int) -> list[Comment]:
    """Top-level comments, pinned first, then the uploader's own; at most `limit`."""
    opts = {
        "getcomments": True,
        "extractor_args": {"youtube": {
            "max_comments": [str(limit), str(limit), "0", "0"],
            "comment_sort": ["top"],
        }},
    }
    info = _ydl_info(video_id, opts)
    comments = [c for c in info.get("comments") or [] if c.get("text")]
    comments.sort(key=lambda c: (not c.get("is_pinned"), not c.get("author_is_uploader")))
    return [Comment(c["text"], bool(c.get("is_pinned") or c.get("author_is_uploader"))) for c in comments[:limit]]
