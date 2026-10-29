import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from e2e import diff_summaries, summarise  # noqa: E402

from app.models import FoundSong, Track  # noqa: E402


def track(title: str, status: str = "matched", url: str | None = "https://music.apple.com/a") -> Track:
    return Track(
        found=FoundSong(artist="A", title=title, source="music_section"), status=status, score=99.0,
        track_name=title, artist_name="A", album_name="Al", apple_url=url if status != "not_found" else None,
    )


def test_summarise() -> None:
    rows = summarise([track("One"), track("Two", "not_found")])
    assert rows[0] == {"found": "A - One", "status": "matched", "match": "A - One | Al", "url": "https://music.apple.com/a"}
    assert rows[1]["status"] == "not_found" and rows[1]["url"] is None and rows[1]["match"] is None


def test_diff_reports_changed_new_and_removed_songs() -> None:
    old = {"v1": summarise([track("One"), track("Two"), track("Gone")])}
    new = {"v1": summarise([track("One"), track("Two", url="https://music.apple.com/b"), track("Fresh")])}
    lines = diff_summaries(old, new)
    text = "\n".join(lines)
    assert "CHANGED  A - Two" in text
    assert "NEW      A - Fresh" in text
    assert "REMOVED  A - Gone" in text
    assert "A - One" not in text


def test_diff_of_identical_runs_is_empty() -> None:
    run = {"v1": summarise([track("One")])}
    assert diff_summaries(run, run) == []
