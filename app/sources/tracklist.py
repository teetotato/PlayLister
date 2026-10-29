import re

from app.models import FoundSong
from app.sources.title import SEPARATOR, strip_noise

MIN_SONGS = 3
_TS = r"(?:\d{1,2}:)?\d{1,2}:\d{2}"
_DECORATION = re.compile(r"^[\s*>•·▪●■□▶►☆★♪♫🎵🎶🎧🔥✅\-]+")
_LEADING_TS = re.compile(rf"^[\[(]?\s*({_TS})\s*[\])]?\s*[-–—:|]?\s*")
_TRAILING_TS = re.compile(rf"\s*[-–—:|]?\s*[\[(]?\s*({_TS})\s*[\])]?\s*$")
_INDEX_PATTERNS = (
    re.compile(r"^\d{1,3}\s*[.)]\s*"),
    re.compile(r"^#\d{1,3}\s*[.)\-:]?\s*"),
    re.compile(r"^\d{1,3}\s+-\s+"),
)
_MAX_LINE = 200


def _to_seconds(stamp: str) -> int:
    seconds = 0
    for part in stamp.split(":"):
        seconds = seconds * 60 + int(part)
    return seconds


def _split(text: str) -> tuple[str, str] | None:
    parts = SEPARATOR.split(text.strip(), maxsplit=1)
    if len(parts) != 2:
        return None
    artist = parts[0].strip(" *_\"'")
    title = strip_noise(parts[1]).strip(" *_\"'")
    return (artist, title) if artist and title else None


def _strip_timestamp(line: str) -> tuple[str, str | None, bool] | None:
    """Return (rest of line, timestamp text, has_timestamp), or None for lines that cannot be songs."""
    line = _DECORATION.sub("", line.strip())
    if not line or len(line) > _MAX_LINE or "http" in line.lower():
        return None
    if match := _LEADING_TS.match(line):
        return line[match.end():], match.group(1), True
    if match := _TRAILING_TS.search(line):
        return line[:match.start()], match.group(1), True
    return line, None, False


def _parse_line(line: str) -> tuple[str, str, int | None, bool] | None:
    """Return (artist, title, timestamp_s, has_prefix) for a tracklist line."""
    prepared = _strip_timestamp(line)
    if prepared is None:
        return None
    line, stamp, marked = prepared
    split = _split(line)
    if split is None or not marked:
        for pattern in _INDEX_PATTERNS:
            if match := pattern.match(line):
                candidate = _split(line[match.end():])
                if candidate:
                    split, marked = candidate, True
                    break
    if split is None:
        return None
    return split[0], split[1], _to_seconds(stamp) if stamp else None, marked


def _runs(parsed: list[tuple[int, FoundSong]]) -> list[list[FoundSong]]:
    """Group weak (unmarked) songs into runs of consecutive source lines."""
    runs: list[list[FoundSong]] = []
    previous = None
    for index, song in parsed:
        if previous is None or index != previous + 1:
            runs.append([])
        runs[-1].append(song)
        previous = index
    return runs


_LIST_NUMBER = re.compile(r"^(\d{1,3})\s+(?=\S)")


def _strip_list_numbers(text: str) -> str:
    """Drop the numbers of a numbered list (`01 Ocho Rios 00:01`, `02 Get You 02:34`, ...).

    Only runs of at least MIN_SONGS lines numbered n, n+1, n+2, ... are touched, so a lone
    title that starts with a number (`21 Savage`) is left alone.
    """
    lines = text.splitlines()
    runs: list[list[tuple[int, int, int]]] = []  # (line index, number, where the title starts)
    for index, line in enumerate(lines):
        match = _LIST_NUMBER.match(_DECORATION.sub("", line.strip()))
        if not match:
            continue
        entry = (index, int(match.group(1)), match.end())
        if runs and runs[-1][-1][1] + 1 == entry[1]:
            runs[-1].append(entry)
        else:
            runs.append([entry])
    for run in runs:
        if len(run) >= MIN_SONGS:
            for index, _, start in run:
                lines[index] = _DECORATION.sub("", lines[index].strip())[start:]
    return "\n".join(lines)


def parse_tracklist(text: str, source: str) -> list[FoundSong]:
    """Songs from `Artist <sep> Title` lines, optionally with an index and/or timestamp.

    Lines carrying an index or timestamp count as a tracklist when there are at
    least MIN_SONGS of them; otherwise a run of MIN_SONGS consecutive plain lines does.
    """
    text = _strip_list_numbers(text)
    strong: list[FoundSong] = []
    weak: list[tuple[int, FoundSong]] = []
    for number, raw in enumerate(text.splitlines()):
        parsed = _parse_line(raw)
        if parsed is None:
            continue
        artist, title, stamp, marked = parsed
        song = FoundSong(artist=artist, title=title, source=source, timestamp_s=stamp)
        if marked:
            strong.append(song)
        else:
            weak.append((number, song))
    if len(strong) >= MIN_SONGS:
        return strong
    runs = [run for run in _runs(weak) if len(run) >= MIN_SONGS]
    return max(runs, key=len) if runs else []


def parse_chapters(chapters: list[tuple[int, str]], source: str = "chapters") -> list[FoundSong]:
    songs = []
    for start, title in chapters:
        split = _split(_DECORATION.sub("", title))
        if split:
            songs.append(FoundSong(artist=split[0], title=split[1], source=source, timestamp_s=start))
    return songs if len(songs) >= MIN_SONGS else []


# Chapter/line titles that are not songs.
_NOT_SONGS = {
    "intro", "introduction", "outro", "start", "end", "ending", "beginning", "interlude",
    "credits", "thanks", "thank you", "bonus", "sponsor", "ad", "ads", "announcement",
}
_MAX_TITLE = 80


def _bare_title(text: str) -> str | None:
    """A song title from a line that has no artist, or None if it is not plausibly one."""
    title = strip_noise(text).strip(" *_\"'")
    if not title or len(title) > _MAX_TITLE or SEPARATOR.search(title):
        return None
    if not any(ch.isalpha() for ch in title) or title.lower() in _NOT_SONGS:
        return None
    return title


def parse_titles(text: str, source: str) -> list[FoundSong]:
    """Songs from lines that only have a title (`00:56 Song Title`, `3. Song Title`), artist unknown.

    Only lines carrying a timestamp or an index count, and there must be at least MIN_SONGS.
    """
    songs = []
    for raw in _strip_list_numbers(text).splitlines():
        prepared = _strip_timestamp(raw)
        if prepared is None:
            continue
        line, stamp, marked = prepared
        for pattern in _INDEX_PATTERNS:
            if match := pattern.match(line):
                line, marked = line[match.end():], True
                break
        title = _bare_title(line) if marked else None
        if title:
            songs.append(FoundSong(artist=None, title=title, source=source,
                                   timestamp_s=_to_seconds(stamp) if stamp else None))
    return songs if len(songs) >= MIN_SONGS else []


def parse_chapter_titles(chapters: list[tuple[int, str]], source: str = "chapters") -> list[FoundSong]:
    songs = []
    for start, chapter in chapters:
        title = _bare_title(_DECORATION.sub("", chapter))
        if title:
            songs.append(FoundSong(artist=None, title=title, source=source, timestamp_s=start))
    return songs if len(songs) >= MIN_SONGS else []
