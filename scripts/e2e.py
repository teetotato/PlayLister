"""End-to-end check: run the full pipeline on the test videos and print the results.

Usage (from the project root):
    python scripts/e2e.py [url ...]                 print a report
    python scripts/e2e.py --json [url ...]          print a machine-readable summary
    python scripts/e2e.py --compare old.json [url ...]
                                                    run again and list what changed since a saved --json run

To compare matching changes: `python scripts/e2e.py --json > before.json`, change the code,
then `python scripts/e2e.py --compare before.json`.
"""
import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import apple, config, resolve, youtube  # noqa: E402
from app.models import Track  # noqa: E402

TEST_URLS = [
    "https://www.youtube.com/watch?v=sunRCbqQ1CM",
    "https://www.youtube.com/watch?v=21dqyBIyDwo",
    "https://www.youtube.com/watch?v=rCagqfufIVk&t=354s",
    "https://www.youtube.com/watch?v=P6E5mLWj61Y",
]


def summarise(tracks: list[Track]) -> list[dict]:
    """One comparable row per song: what was found, and what it was matched to."""
    return [
        {
            "found": f"{t.found.artist or '?'} - {t.found.title}",
            "status": t.status,
            "match": f"{t.artist_name} - {t.track_name} | {t.album_name}" if t.apple_url else None,
            "url": t.apple_url,
        }
        for t in tracks
    ]


def diff_summaries(old: dict[str, list[dict]], new: dict[str, list[dict]]) -> list[str]:
    """Human-readable lines for every song whose result differs between two runs."""
    lines = []
    for video_id in sorted(old.keys() | new.keys()):
        before = {row["found"]: row for row in old.get(video_id, [])}
        after = {row["found"]: row for row in new.get(video_id, [])}
        for found in before.keys() | after.keys():
            a, b = before.get(found), after.get(found)
            if a is None:
                lines.append(f"{video_id}: NEW      {found} -> {b['status']} {b['match']}")
            elif b is None:
                lines.append(f"{video_id}: REMOVED  {found}")
            elif (a["status"], a["url"]) != (b["status"], b["url"]):
                lines.append(f"{video_id}: CHANGED  {found}\n    was {a['status']} {a['match']}\n    now {b['status']} {b['match']}")
    return sorted(lines)


async def run(url: str) -> tuple[str, str, list, list[Track], dict]:
    video_id = youtube.parse_video_id(url)
    video = await asyncio.to_thread(youtube.fetch_video, video_id)
    songs = await asyncio.to_thread(
        resolve.find_songs, video, lambda: youtube.fetch_comments(video_id, config.COMMENT_LIMIT)
    )
    tracks = await apple.match_all(songs)
    return video_id, video.title, songs, tracks, {"music": len(video.music_section), "chapters": len(video.chapters)}


def print_report(video_id: str, title: str, songs: list, tracks: list[Track], counts: dict) -> None:
    print(f"\n=== {video_id}: {title}")
    print(f"music section: {counts['music']} | chapters: {counts['chapters']}")
    print("sources:", dict(Counter(s.source for s in songs)) or "none")
    status = Counter(t.status for t in tracks)
    print(f"songs: {len(tracks)} | matched {status['matched']} | low_confidence {status['low_confidence']} | not_found {status['not_found']} | artist_unknown {status['artist_unknown']}")
    for n, t in enumerate(tracks, 1):
        found = f"{t.found.artist or '?'} - {t.found.title}"
        if t.status in ("not_found", "artist_unknown"):
            print(f"{n:>2}. [{t.status} {t.score:>5}] {found}")
        else:
            print(f"{n:>2}. [{t.status} {t.score:>5}] {found}  ->  {t.artist_name} - {t.track_name} | {t.album_name} | {t.release_date} | {t.apple_url}")


async def main(args: argparse.Namespace) -> None:
    summaries: dict[str, list[dict]] = {}
    for url in args.urls or TEST_URLS:
        try:
            video_id, title, songs, tracks, counts = await run(url)
        except Exception as exc:  # report and continue with the next video
            print(f"\n=== {url}\nFAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        summaries[video_id] = summarise(tracks)
        if not (args.json or args.compare):
            print_report(video_id, title, songs, tracks, counts)

    if args.json:
        print(json.dumps(summaries, indent=2, ensure_ascii=False))
    elif args.compare:
        old = json.loads(Path(args.compare).read_text(encoding="utf-8"))
        changes = diff_summaries(old, summaries)
        print("\n".join(changes) if changes else "No differences.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("urls", nargs="*", help="video URLs (default: the test videos)")
    parser.add_argument("--json", action="store_true", help="print a JSON summary instead of the report")
    parser.add_argument("--compare", metavar="OLD_JSON", help="compare this run with a saved --json run")
    asyncio.run(main(parser.parse_args()))
