import json
from pathlib import Path

from app.sources.tracklist import parse_chapters, parse_tracklist

FIXTURES = Path(__file__).parent / "fixtures"


def lines(*items: str) -> str:
    return "\n".join(items)


def pairs(songs):
    return [(s.artist, s.title) for s in songs]


def test_leading_timestamp() -> None:
    songs = parse_tracklist(lines("00:00 Artist - Title", "03:10 B - C", "06:00 D - E"), "description")
    assert pairs(songs)[0] == ("Artist", "Title")
    assert [s.timestamp_s for s in songs] == [0, 190, 360]
    assert songs[0].source == "description"


def test_numbered_en_dash() -> None:
    songs = parse_tracklist(lines("1. Artist – Title", "2. B – C", "3. D – E"), "comment")
    assert pairs(songs) == [("Artist", "Title"), ("B", "C"), ("D", "E")]


def test_bracketed_timestamp_em_dash() -> None:
    songs = parse_tracklist(lines("[12:34] Artist — Title", "(13:00) B — C", "[14:00] D — E"), "description")
    assert songs[0].timestamp_s == 12 * 60 + 34
    assert pairs(songs)[:2] == [("Artist", "Title"), ("B", "C")]


def test_trailing_timestamp() -> None:
    songs = parse_tracklist(lines("Artist - Title 3:45", "B - C 4:00", "D - E 5:00"), "description")
    assert pairs(songs)[0] == ("Artist", "Title")
    assert songs[0].timestamp_s == 3 * 60 + 45


def test_paren_index_and_feat_kept() -> None:
    songs = parse_tracklist(lines("01) Artist - Title (feat. X)", "02) B - C", "03) D - E"), "description")
    assert songs[0].title == "Title (feat. X)"


def test_hour_timestamp() -> None:
    songs = parse_tracklist(lines("1:02:03 Artist - Title", "1:05:00 B - C", "1:10:00 D - E"), "description")
    assert songs[0].timestamp_s == 3723


def test_prose_ignored() -> None:
    text = lines(
        "Thanks for watching! Subscribe for more.",
        "Follow me - on Instagram https://instagram.com/x",
        "",
        "00:00 Artist - Title",
        "02:00 B - C",
        "04:00 D - E",
        "",
        "Business: me@example.com",
    )
    assert len(parse_tracklist(text, "description")) == 3


def test_two_lines_is_not_a_tracklist() -> None:
    assert parse_tracklist(lines("00:00 A - B", "02:00 C - D", "some prose"), "description") == []


def test_hyphen_in_title_splits_on_first_separator() -> None:
    songs = parse_tracklist(lines("Artist - Song - Remix", "B - C", "D - E"), "description")
    assert pairs(songs)[0] == ("Artist", "Song - Remix")


def test_noise_stripped_and_decoration_removed() -> None:
    songs = parse_tracklist(lines("🎵 00:00 Artist - Title (Official Video)", "* 02:00 B - C", "> 04:00 D - E"), "description")
    assert pairs(songs)[:2] == [("Artist", "Title"), ("B", "C")]


def test_index_dash_form() -> None:
    songs = parse_tracklist(lines("1 - Artist - Title", "2 - B - C", "3 - D - E"), "description")
    assert pairs(songs)[0] == ("Artist", "Title")


def test_plain_consecutive_lines_without_markers() -> None:
    songs = parse_tracklist(lines("Intro text", "A - B", "C - D", "E - F", "outro"), "description")
    assert pairs(songs) == [("A", "B"), ("C", "D"), ("E", "F")]


def test_isolated_plain_dash_lines_are_not_a_tracklist() -> None:
    text = lines("Booking - email me", "", "Merch - see link", "", "Thanks - bye")
    assert parse_tracklist(text, "description") == []


def test_chapters() -> None:
    songs = parse_chapters([(0, "A - B"), (60, "C - D"), (120, "E - F"), (180, "Outro")])
    assert pairs(songs) == [("A", "B"), ("C", "D"), ("E", "F")]
    assert [s.timestamp_s for s in songs] == [0, 60, 120]
    assert songs[0].source == "chapters"


def test_chapters_below_minimum() -> None:
    assert parse_chapters([(0, "A - B"), (60, "C - D"), (120, "Outro")]) == []


def test_fixture_bossa_nova_description_and_chapters() -> None:
    text = (FIXTURES / "21dqyBIyDwo_description.txt").read_text(encoding="utf-8")
    songs = parse_tracklist(text, "description")
    assert len(songs) == 15
    # The video lists "Title - Artist", so the first-separator split yields them swapped;
    # swapped-order scoring in app.apple (D-012) and the music-section merge handle it.
    assert (songs[0].artist, songs[0].title) == ("(Take Me To) Aruanda", "Astrud Gilberto")
    chapters = [tuple(c) for c in json.loads((FIXTURES / "21dqyBIyDwo_chapters.json").read_text(encoding="utf-8"))]
    assert len(parse_chapters(chapters)) == 15


def test_fixtures_with_title_only_lines_yield_nothing() -> None:
    for video_id in ("sunRCbqQ1CM", "rCagqfufIVk"):
        text = (FIXTURES / f"{video_id}_description.txt").read_text(encoding="utf-8")
        assert parse_tracklist(text, "description") == []
        chapters = [tuple(c) for c in json.loads((FIXTURES / f"{video_id}_chapters.json").read_text(encoding="utf-8"))]
        assert parse_chapters(chapters) == []


def test_parse_titles_timestamped_lines_without_artist() -> None:
    from app.sources.tracklist import parse_titles

    songs = parse_titles(lines("Intro text", "00:00 Gossip", "00:56 New Person, Same Old Mistakes", "1:07:00 Patience"), "description")
    assert [s.title for s in songs] == ["Gossip", "New Person, Same Old Mistakes", "Patience"]
    assert all(s.artist is None for s in songs)
    assert songs[2].timestamp_s == 4020


def test_parse_titles_numbered_and_noise() -> None:
    from app.sources.tracklist import parse_titles

    songs = parse_titles(lines("1. One (Official Video)", "2. Two", "3. Three"), "description")
    assert [s.title for s in songs] == ["One", "Two", "Three"]


def test_parse_titles_needs_markers_and_three_lines() -> None:
    from app.sources.tracklist import parse_titles

    assert parse_titles(lines("Gossip", "Patience", "Borderline"), "description") == []
    assert parse_titles(lines("00:00 One", "01:00 Two"), "description") == []


def test_parse_titles_ignores_artist_title_lines_and_links() -> None:
    from app.sources.tracklist import parse_titles

    text = lines("00:00 A - B", "01:00 C - D", "02:00 E - F", "Spotify 03:00 https://open.spotify.com/x")
    assert parse_titles(text, "description") == []


def test_parse_chapter_titles_skips_non_songs() -> None:
    from app.sources.tracklist import parse_chapter_titles

    songs = parse_chapter_titles([(0, "Intro"), (60, "Go Away"), (120, "Sweet Time"), (180, "Outro"), (240, "Focus")])
    assert [s.title for s in songs] == ["Go Away", "Sweet Time", "Focus"]
    assert [s.timestamp_s for s in songs] == [60, 120, 240]


def test_title_only_fixtures() -> None:
    from app.sources.tracklist import parse_chapter_titles, parse_titles

    text = (FIXTURES / "rCagqfufIVk_description.txt").read_text(encoding="utf-8")
    assert len(parse_titles(text, "description")) == 15
    chapters = [tuple(c) for c in json.loads((FIXTURES / "sunRCbqQ1CM_chapters.json").read_text(encoding="utf-8"))]
    assert len(parse_chapter_titles(chapters)) == 17  # 18 chapters minus "Intro"


def test_numbered_list_with_trailing_timestamps_and_no_artists() -> None:
    from app.sources.tracklist import parse_titles

    songs = parse_titles(lines("[ Timeline ]", "", "01 Ocho Rios 00:01", "02 Get You (ft. Kali Uchis) 02:34", "03 Take Me Away 07:04",
                               "04 Best Part (ft. H.E.R) 01:01:09"), "comment")
    assert [s.title for s in songs] == ["Ocho Rios", "Get You (ft. Kali Uchis)", "Take Me Away", "Best Part (ft. H.E.R)"]
    assert songs[3].timestamp_s == 3669


def test_list_numbers_are_removed_only_from_a_real_numbered_run() -> None:
    from app.sources.tracklist import parse_titles

    songs = parse_titles(lines("00:10 21 Savage Intro", "01:10 99 Problems", "02:10 3 Doors Down"), "description")
    assert [s.title for s in songs] == ["21 Savage Intro", "99 Problems", "3 Doors Down"]  # timestamps lead: nothing stripped


def test_numbered_artist_title_lines() -> None:
    songs = parse_tracklist(lines("01 Artist A - Song A 00:01", "02 Artist B - Song B 02:34", "03 Artist C - Song C 05:00"), "comment")
    assert pairs(songs) == [("Artist A", "Song A"), ("Artist B", "Song B"), ("Artist C", "Song C")]
