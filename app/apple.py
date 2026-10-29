import asyncio
import contextlib
import re
import unicodedata

import httpx
from rapidfuzz import fuzz

from app import config
from app.models import FoundSong, Track
from app.sources.title import strip_noise

ITUNES_URL = "https://itunes.apple.com/search"
TIMEOUT_S = 10
CONCURRENCY = 3
BACKOFF_S = (0.5, 1.0, 2.0)
ALBUM_BONUS = 5
ALBUM_MATCH_RATIO = 80
SEARCH_LIMIT = 25
ARTIST_SEARCH_LIMIT = 5
LOOKUP_URL = "https://itunes.apple.com/lookup"
LOOKUP_LIMIT = 200
ARTIST_MATCH_RATIO = 90
PARTIAL_ARTIST_FACTOR = 0.97
MIN_TITLE_RATIO = 80  # titles less alike than this are different songs ("Love Me" vs "Let Me Go")
EXACT_TITLE_RATIO = 90  # below this a song can be at most low confidence ("Unstable" vs "Unstoppable")
MIN_ARTIST_RATIO = 60
ARTWORK_SIZE = 200
COVER_PENALTY = 40
VERSION_PENALTY = 10
_RETRY_STATUSES = {403, 429}
_FEAT = re.compile(
    r"\s*[\(\[]\s*(?:feat|ft|featuring)\b[^\)\]]*[\)\]]|\s+(?:feat|ft|featuring)\b\.?\s.*$",
    re.IGNORECASE,
)

_ARTIST_SPLIT = re.compile(r"\s*(?:&|,|/|\+|\band\b|\bwith\b|\bx\b)\s*")
# Words that mark covers, tributes and instrumental versions rather than the original recording.
_COVER_WORDS = re.compile(
    r"\b(?:covers?|tributes?|karaoke|instrumentals?|piano|lullab(?:y|ies)|string quartet|"
    r"originally performed|made famous|in the style of|renditions?|versions? of|music box|"
    r"8[ -]?bit|lo[ -]?fi|fingerstyle|ukulele|relaxing|meditation)\b"
)
# Other versions of the original recording; allowed, but the studio version is preferred.
_VERSION_WORDS = re.compile(
    r"\b(?:live|remix|acoustic|demo|sped up|slowed|reverb|radio edit|extended|a cappella|unplugged|session)\b"
)

_ARTWORK_HOST = re.compile(r"^https://[a-z0-9-]+\.mzstatic\.com/\S+$")
_BRACKETED = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_TITLE_SUFFIX = re.compile(r"\s+-\s+.*$")

_cache: dict[tuple[str, str], list[dict]] = {}
_locks: dict[tuple[str, str], asyncio.Lock] = {}


class ITunesError(Exception):
    """iTunes Search could not be queried after retries."""


def clear_cache() -> None:
    _cache.clear()
    _locks.clear()


def normalise(text: str) -> str:
    """Lowercase, strip accents and bracketed noise, collapse whitespace."""
    text = strip_noise(text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.lower().split())


def _search_text(text: str) -> str:
    return normalise(_FEAT.sub("", text))


def _score_text(text: str) -> str:
    """Normalised text without feat. clauses or punctuation, for fuzzy comparison."""
    return " ".join(re.sub(r"[^\w\s]", " ", _search_text(text)).split())


async def _get_results(
    client: httpx.AsyncClient, url: str, params: dict, semaphore: asyncio.Semaphore | None
) -> list[dict]:
    """GET an iTunes endpoint; cached per (url, params) for the process, retried with backoff."""
    key = (url, tuple(sorted((k, str(v)) for k, v in params.items())))
    async with _locks.setdefault(key, asyncio.Lock()):
        if key not in _cache:
            _cache[key] = await _fetch(client, url, params, semaphore)
        return _cache[key]


async def search_itunes(
    client: httpx.AsyncClient, term: str, country: str,
    semaphore: asyncio.Semaphore | None = None, entity: str = "song",
) -> list[dict]:
    params = {"term": term, "media": "music", "entity": entity, "country": country,
              "limit": SEARCH_LIMIT if entity == "song" else ARTIST_SEARCH_LIMIT}
    return await _get_results(client, ITUNES_URL, params, semaphore)


async def lookup_artist_songs(
    client: httpx.AsyncClient, artist_id: int, country: str, semaphore: asyncio.Semaphore | None = None
) -> list[dict]:
    """The artist's own songs. Cover versions by other artists cannot appear here."""
    params = {"id": artist_id, "entity": "song", "country": country, "limit": LOOKUP_LIMIT}
    results = await _get_results(client, LOOKUP_URL, params, semaphore)
    return [r for r in results if "trackName" in r]


async def _find_artist_id(
    client: httpx.AsyncClient, name: str, country: str, semaphore: asyncio.Semaphore | None
) -> int | None:
    for artist in await search_itunes(client, _search_text(name), country, semaphore, entity="musicArtist"):
        if artist.get("artistId") and _artist_ratio(name, artist.get("artistName", "")) >= ARTIST_MATCH_RATIO:
            return artist["artistId"]
    return None


async def _fetch(
    client: httpx.AsyncClient, url: str, params: dict, semaphore: asyncio.Semaphore | None
) -> list[dict]:
    for attempt in range(len(BACKOFF_S) + 1):
        try:
            async with semaphore or contextlib.nullcontext():
                response = await client.get(url, params=params, timeout=TIMEOUT_S)
        except httpx.TransportError as exc:  # includes timeouts
            error = str(exc) or type(exc).__name__
        else:
            if response.status_code not in _RETRY_STATUSES and response.status_code < 500:
                try:
                    response.raise_for_status()
                    return response.json().get("results", [])
                except (httpx.HTTPStatusError, ValueError) as exc:
                    raise ITunesError(str(exc)) from exc
            error = f"HTTP {response.status_code}"
        if attempt < len(BACKOFF_S):
            await asyncio.sleep(BACKOFF_S[attempt])
    raise ITunesError(error)


def _artist_ratio(wanted: str, candidate: str) -> float:
    """Similarity of two artist names. A collaboration also matches through any one of its
    names, slightly discounted so a solo credit outranks a collaboration."""
    def names(text: str) -> list[str]:
        whole = _search_text(text)
        return [" ".join(re.sub(r"[^\w\s]", " ", n).split()) for n in [whole, *_ARTIST_SPLIT.split(whole)]]

    wanted_names, candidate_names = names(wanted), names(candidate)
    best = 0.0
    for i, w in enumerate(wanted_names):
        for j, c in enumerate(candidate_names):
            if w and c:
                best = max(best, fuzz.ratio(w, c) * (1.0 if i == j == 0 else PARTIAL_ARTIST_FACTOR))
    return best


def _version_penalty(song: FoundSong, candidate: dict) -> float:
    """Penalty for covers/instrumentals, and a smaller one for live/remix versions,
    unless the song as found on YouTube already says so."""
    wanted = _search_text(" ".join(filter(None, [song.artist, song.title, song.album])))
    seen = _search_text(" ".join(str(candidate.get(k, "")) for k in ("trackName", "artistName", "collectionName")))
    covers = set(_COVER_WORDS.findall(seen)) - set(_COVER_WORDS.findall(wanted))
    if covers:
        return COVER_PENALTY
    versions = set(_VERSION_WORDS.findall(seen)) - set(_VERSION_WORDS.findall(wanted))
    return VERSION_PENALTY if versions else 0.0


def _title_core(text: str) -> str:
    """Title without bracketed parts or a trailing " - Remastered 2011"-style suffix."""
    return _score_text(_TITLE_SUFFIX.sub("", _BRACKETED.sub(" ", _FEAT.sub("", text))))


def _title_ratio(a: str, b: str) -> float:
    """Whole-string similarity of two titles (so "Backwards" does not match "Feeling Like We
    Only Go Backwards"), also compared with extras like "(Mono Version)" removed."""
    core_a, core_b = _title_core(a), _title_core(b)
    core = fuzz.ratio(core_a, core_b) if core_a and core_b else 0.0
    return max(fuzz.ratio(_score_text(a), _score_text(b)), core)


def _candidate_score(song: FoundSong, candidate: dict) -> float:
    cand_name = candidate.get("trackName", "")
    cand_artist_raw = candidate.get("artistName", "")
    if not song.artist:  # such songs are never matched (see match_song)
        return 0.0
    straight_title = _title_ratio(song.title, cand_name)
    swapped_title = _title_ratio(song.artist, cand_name)
    straight_artist = _artist_ratio(song.artist, cand_artist_raw)
    swapped_artist = _artist_ratio(song.title, cand_artist_raw)
    straight = 0.6 * straight_title + 0.4 * straight_artist
    swapped = 0.6 * swapped_title + 0.4 * swapped_artist
    score, title_ratio, artist_ratio = max(
        (straight, straight_title, straight_artist), (swapped, swapped_title, swapped_artist)
    )
    # The right artist with a different song, or the right song by an unrelated artist, is not a match.
    if title_ratio < MIN_TITLE_RATIO or artist_ratio < MIN_ARTIST_RATIO:
        return 0.0
    if song.album and fuzz.ratio(_score_text(song.album), _score_text(candidate.get("collectionName", ""))) >= ALBUM_MATCH_RATIO:
        score += ALBUM_BONUS
    score = max(score - _version_penalty(song, candidate), 0.0)
    if title_ratio < EXACT_TITLE_RATIO:  # a near-miss title is never confident, however well the artist fits
        score = min(score, config.MATCH_THRESHOLD - 1)
    return score


def _best(song: FoundSong, candidates: list[dict]) -> tuple[float, dict | None]:
    best_score, best = 0.0, None
    for candidate in candidates:
        score = _candidate_score(song, candidate)
        if best is None or score > best_score:
            best_score, best = score, candidate
    return best_score, best


def _term(song: FoundSong, with_artist: bool = True) -> str:
    if song.artist and with_artist:
        return f"{_search_text(song.artist)} {_search_text(song.title)}"
    return _search_text(song.title)


def _artwork_url(candidate: dict) -> str | None:
    """Cover art of the release, enlarged from the 100px thumbnail; only Apple's image host is accepted."""
    url = candidate.get("artworkUrl100")
    if not isinstance(url, str) or not _ARTWORK_HOST.match(url):
        return None
    return url.replace("100x100bb", f"{ARTWORK_SIZE}x{ARTWORK_SIZE}bb")


def _track(song: FoundSong, score: float, candidate: dict | None) -> Track:
    if candidate is None or score < config.LOW_THRESHOLD:
        return Track(found=song, status="not_found", score=round(min(score, 100.0), 1))
    status = "matched" if score >= config.MATCH_THRESHOLD else "low_confidence"
    release = candidate.get("releaseDate")
    return Track(
        found=song,
        status=status,
        score=round(min(score, 100.0), 1),
        track_name=candidate.get("trackName"),
        artist_name=candidate.get("artistName"),
        album_name=candidate.get("collectionName"),
        release_date=release[:10] if release else None,
        apple_url=candidate.get("trackViewUrl"),
        artwork_url=_artwork_url(candidate),
    )


async def _match_from_artist(
    client: httpx.AsyncClient, song: FoundSong, country: str, semaphore: asyncio.Semaphore | None
) -> tuple[float, dict | None]:
    """Best candidate among the artist's own songs (the tracklist may have artist and title swapped)."""
    for name in (song.artist, song.title) if song.artist else ():
        artist_id = await _find_artist_id(client, name, country, semaphore)
        if artist_id:
            return _best(song, await lookup_artist_songs(client, artist_id, country, semaphore))
    return 0.0, None


async def match_song(
    client: httpx.AsyncClient, song: FoundSong, semaphore: asyncio.Semaphore | None = None
) -> Track:
    if not song.artist:
        # A bare title ("Child", "Focus") matches many unrelated songs, so it is listed but never linked.
        return Track(found=song, status="artist_unknown", score=0.0)
    country = config.COUNTRY
    try:
        score, best = await _match_from_artist(client, song, country, semaphore)
        if score < config.MATCH_THRESHOLD:
            # Text search is the fallback: it is flooded with covers, which _candidate_score penalises.
            found_score, found = _best(song, await search_itunes(client, _term(song), country, semaphore))
            if found_score > score:
                score, best = found_score, found
            if score < config.LOW_THRESHOLD:
                retry_score, retry_best = _best(song, await search_itunes(client, _term(song, False), country, semaphore))
                if retry_score > score:
                    score, best = retry_score, retry_best
    except ITunesError:
        return Track(found=song, status="not_found", score=0.0)
    track = _track(song, score, best)
    if song.artist_inferred and track.status == "not_found":
        # The artist was only guessed from the Music section, so do not claim it for a song that isn't theirs.
        return Track(found=song.model_copy(update={"artist": None}), status="artist_unknown", score=0.0)
    return track


async def match_all(songs: list[FoundSong]) -> list[Track]:
    semaphore = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient() as client:
        return list(await asyncio.gather(*(match_song(client, song, semaphore) for song in songs)))
