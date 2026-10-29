import json
from pathlib import Path

from app.models import FoundSong
from app.resolve import find_songs
from app.sources.music_section import extract_music_section
from app.youtube import VideoData

FIXTURES = Path(__file__).parent / "fixtures"


def music(*items: tuple[str, str, str | None]) -> list[FoundSong]:
    return [FoundSong(artist=a, title=t, album=al, source="music_section") for a, t, al in items]


def video(description: str = "", chapters=None, music_section=None, title: str = "Some Mix") -> VideoData:
    return VideoData(title=title, description=description, chapters=chapters or [], music_section=music_section or [])


class Fetcher:
    def __init__(self, comments: list[str]) -> None:
        self.comments, self.calls = comments, 0

    def __call__(self) -> list[str]:
        self.calls += 1
        return self.comments


TRACKLIST = "00:00 A1 - T1\n03:00 A2 - T2\n06:00 A3 - T3"


def pairs(songs):
    return [(s.artist, s.title) for s in songs]


def test_music_section_only() -> None:
    fetcher = Fetcher([])
    songs = find_songs(video(music_section=music(("A", "T", "Al"), ("B", "U", None))), fetcher)
    assert pairs(songs) == [("A", "T"), ("B", "U")]
    assert fetcher.calls == 0


def test_tracklist_only() -> None:
    fetcher = Fetcher([])
    songs = find_songs(video(description=TRACKLIST), fetcher)
    assert pairs(songs) == [("A1", "T1"), ("A2", "T2"), ("A3", "T3")]
    assert fetcher.calls == 0


def test_overlap_has_no_duplicates_and_tracklist_order_first() -> None:
    section = music(("A3", "T3", "Album3"), ("Z", "Extra", None), ("A1", "T1", None))
    songs = find_songs(video(description=TRACKLIST, music_section=section), Fetcher([]))
    assert pairs(songs) == [("A1", "T1"), ("A2", "T2"), ("A3", "T3"), ("Z", "Extra")]
    assert songs[2].album == "Album3"  # fields combined
    assert songs[2].timestamp_s == 360


def test_swapped_tracklist_order_collapses_with_music_section() -> None:
    description = "0:00 Title One - Artist One\n3:00 Title Two - Artist Two\n6:00 Title Three - Artist Three"
    section = music(("Artist Two", "Title Two", "Album"))
    songs = find_songs(video(description=description, music_section=section), Fetcher([]))
    assert len(songs) == 3
    assert (songs[1].artist, songs[1].title, songs[1].album, songs[1].timestamp_s) == ("Artist Two", "Title Two", "Album", 180)


def test_description_and_chapters_deduplicated() -> None:
    chapters = [(0, "A1 - T1"), (180, "A2 - T2"), (360, "A3 - T3"), (540, "A4 - T4")]
    songs = find_songs(video(description=TRACKLIST, chapters=chapters), Fetcher([]))
    assert pairs(songs) == [("A1", "T1"), ("A2", "T2"), ("A3", "T3"), ("A4", "T4")]


def test_comments_used_only_when_everything_else_is_empty() -> None:
    fetcher = Fetcher(["nice", "1. A - B\n2. C - D\n3. E - F"])
    songs = find_songs(video(), fetcher)
    assert pairs(songs) == [("A", "B"), ("C", "D"), ("E", "F")]
    assert songs[0].source == "comment"
    assert fetcher.calls == 1


def test_comments_not_fetched_when_earlier_steps_found_songs() -> None:
    fetcher = Fetcher(["1. A - B\n2. C - D\n3. E - F"])
    find_songs(video(description=TRACKLIST), fetcher)
    find_songs(video(music_section=music(("A", "T", None))), fetcher)
    assert fetcher.calls == 0


def test_title_parse_when_everything_else_is_empty() -> None:
    songs = find_songs(video(title="Daft Punk - One More Time (Official Video)"), Fetcher(["no tracklist here"]))
    assert pairs(songs) == [("Daft Punk", "One More Time")]
    assert songs[0].source == "title"


def test_everything_empty() -> None:
    assert find_songs(video(title="No separator"), Fetcher([])) == []


def test_real_video_bossa_nova_merges_swapped_and_bracketed_duplicates() -> None:
    def load(name: str):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    renderer = load("21dqyBIyDwo_music_section.json")
    section = extract_music_section({"horizontalCardListRenderer": renderer})
    data = video(
        description=(FIXTURES / "21dqyBIyDwo_description.txt").read_text(encoding="utf-8"),
        chapters=[tuple(c) for c in load("21dqyBIyDwo_chapters.json")],
        music_section=section,
    )
    songs = find_songs(data, Fetcher([]))
    # 15 listed in the description + "Concierto de Aranjuez", which only the Music section has
    assert len(songs) == 16
    assert sum(1 for s in songs if s.source == "music_section") == 10


def real_video(video_id: str) -> VideoData:
    def load(name: str):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    section = extract_music_section({"horizontalCardListRenderer": load(f"{video_id}_music_section.json")})
    return VideoData(
        title="t",
        description=(FIXTURES / f"{video_id}_description.txt").read_text(encoding="utf-8"),
        chapters=[tuple(c) for c in load(f"{video_id}_chapters.json")],
        music_section=section,
    )


def test_title_only_tracklist_borrows_the_shared_music_section_artist() -> None:
    songs = find_songs(real_video("rCagqfufIVk"), Fetcher([]))
    assert len(songs) == 15
    assert {s.artist for s in songs} == {"Tame Impala"}
    assert [s.title for s in songs[:2]] == ["Gossip", "New Person, Same Old Mistakes"]
    assert songs[0].source == "music_section" and songs[0].timestamp_s == 0
    assert songs[-1].title == "It Might Be Time" and songs[-1].source == "description"


def test_title_only_tracklist_with_mixed_artists_is_listed_without_artists() -> None:
    songs = find_songs(real_video("sunRCbqQ1CM"), Fetcher([]))
    with_artist = [s for s in songs if s.artist]
    without = [s for s in songs if s.artist is None]
    assert len(songs) == 23
    assert len(with_artist) == 10 and {s.source for s in with_artist} == {"music_section"}
    assert len(without) == 13 and {s.source for s in without} == {"chapters"}
    assert all(s.timestamp_s is not None for s in without)  # so the user can find them in the video
    assert [s.title for s in without][:3] == ["Go Away", "Dance With Me", "Strawberry Face"]  # video order
    assert "Intro" not in {s.title for s in songs}
    assert len([s for s in songs if s.title == "Sweet Time"]) == 1  # chapter and Music section merged


def test_title_only_lines_ignored_without_a_music_section() -> None:
    data = video(description="00:00 One\n01:00 Two\n02:00 Three")
    assert find_songs(data, Fetcher([])) == []


def test_original_recording_link_survives_merging_with_a_tracklist() -> None:
    section = [FoundSong(artist="A2", title="T2", source="music_section", youtube_url="https://www.youtube.com/watch?v=0XCQNpjWmRE")]
    songs = find_songs(video(description=TRACKLIST, music_section=section), Fetcher([]))
    assert [s.youtube_url for s in songs] == [None, "https://www.youtube.com/watch?v=0XCQNpjWmRE", None]
    assert songs[1].timestamp_s == 180  # and the tracklist timestamp is kept


def test_cover_art_survives_merging_with_a_tracklist() -> None:
    section = [FoundSong(artist="A2", title="T2", source="music_section", image_url="https://yt3.googleusercontent.com/abc=s200-c")]
    songs = find_songs(video(description=TRACKLIST, music_section=section), Fetcher([]))
    assert [s.image_url for s in songs] == [None, "https://yt3.googleusercontent.com/abc=s200-c", None]
