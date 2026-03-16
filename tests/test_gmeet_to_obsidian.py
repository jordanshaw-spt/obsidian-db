import os
import pytest
from unittest.mock import patch, MagicMock
import gmeet_to_obsidian


SAMPLE_HEADER = "Najee & Jordan - Biweekly 1:1 - 2026/03/16 11:30 EDT - Transcript"

SAMPLE_TRANSCRIPT = """Najee & Jordan - Biweekly 1:1 - 2026/03/16 11:30 EDT - Transcript
Attendees
Jordan Shaw, Najee Shuman
Transcript
Najee Shuman: Sorry, I'm just open up a message. All right, how's it going?
Jordan Shaw: Good, man.
Jordan Shaw: How was your weekend?
Najee Shuman: It was pretty good. I played a video game all weekend. It was awesome.
00:05:00
Najee Shuman: And then there's a couple of other things.
Meeting ended after 00:27:46 👋
This editable transcript was computer generated and might contain errors. People can also change the text after it was created.
"""


class TestParseHeader:
    def test_parses_title_date_time(self):
        meta = gmeet_to_obsidian.parse_header(SAMPLE_HEADER)
        assert meta["title"] == "Najee & Jordan - Biweekly 1:1"
        assert meta["date"] == "2026-03-16"
        assert meta["time"] == "11:30"
        assert meta["timezone"] == "EDT"

    def test_returns_none_on_bad_header(self):
        assert gmeet_to_obsidian.parse_header("Not a valid header") is None


class TestParseAttendees:
    def test_parses_comma_separated_names(self):
        names = gmeet_to_obsidian.parse_attendees("Jordan Shaw, Najee Shuman")
        assert names == ["Jordan Shaw", "Najee Shuman"]


class TestParseTranscript:
    def test_parses_full_transcript(self):
        meta, attendees, segments = gmeet_to_obsidian.parse_gmeet_transcript(
            SAMPLE_TRANSCRIPT
        )
        assert meta["title"] == "Najee & Jordan - Biweekly 1:1"
        assert meta["date"] == "2026-03-16"
        assert attendees == ["Jordan Shaw", "Najee Shuman"]
        assert len(segments) >= 3

    def test_merges_consecutive_same_speaker(self):
        meta, attendees, segments = gmeet_to_obsidian.parse_gmeet_transcript(
            SAMPLE_TRANSCRIPT
        )
        speakers = [s for s, _ in segments]
        for i in range(len(speakers) - 1):
            if speakers[i] == speakers[i + 1]:
                pytest.fail(f"Consecutive segments from same speaker: {speakers[i]}")

    def test_strips_timestamp_markers(self):
        meta, attendees, segments = gmeet_to_obsidian.parse_gmeet_transcript(
            SAMPLE_TRANSCRIPT
        )
        all_text = " ".join(t for _, t in segments)
        assert "00:05:00" not in all_text

    def test_strips_footer(self):
        meta, attendees, segments = gmeet_to_obsidian.parse_gmeet_transcript(
            SAMPLE_TRANSCRIPT
        )
        all_text = " ".join(t for _, t in segments)
        assert "Meeting ended" not in all_text
        assert "editable transcript" not in all_text


class TestSyncCreatesNewNote:
    def test_creates_note_for_new_transcript(self, tmp_path):
        transcript_file = tmp_path / "Najee & Jordan - Biweekly 1-1 - Transcript.md"
        transcript_file.write_text(SAMPLE_TRANSCRIPT)

        with (
            patch.dict(os.environ, {
                "OBSIDIAN_REST_API_KEY": "test-key",
                "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
            }),
            patch.object(gmeet_to_obsidian, "DOWNLOADS_DIR", tmp_path),
            patch("gmeet_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True
            mock_rest.find_note.return_value = None

            gmeet_to_obsidian.sync()

            mock_rest.create_note.assert_called_once()
            path_arg = mock_rest.create_note.call_args[0][0]
            assert path_arg.startswith("Meetings/")
            assert "2026-03-16" in path_arg
            assert not transcript_file.exists()


class TestSyncUpdatesExistingNote:
    def test_updates_existing_note(self, tmp_path):
        transcript_file = tmp_path / "Najee & Jordan - Biweekly 1-1 - Transcript.md"
        transcript_file.write_text(SAMPLE_TRANSCRIPT)

        with (
            patch.dict(os.environ, {
                "OBSIDIAN_REST_API_KEY": "test-key",
                "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
            }),
            patch.object(gmeet_to_obsidian, "DOWNLOADS_DIR", tmp_path),
            patch("gmeet_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True
            mock_rest.find_note.return_value = "Meetings/2026-03-16 - Najee & Jordan.md"
            mock_rest.get_note.return_value = (
                "---\ndate: 2026-03-16\n---\n\n# Najee & Jordan\n\nSome notes\n"
            )

            gmeet_to_obsidian.sync()

            mock_rest.update_note.assert_called_once()
            assert not transcript_file.exists()


class TestSyncSkipsNonTranscripts:
    def test_ignores_non_transcript_md_files(self, tmp_path):
        other_file = tmp_path / "random_notes.md"
        other_file.write_text("# Just some random notes\n\nNothing to see here.")

        with (
            patch.dict(os.environ, {
                "OBSIDIAN_REST_API_KEY": "test-key",
                "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
            }),
            patch.object(gmeet_to_obsidian, "DOWNLOADS_DIR", tmp_path),
            patch("gmeet_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True

            gmeet_to_obsidian.sync()

            mock_rest.create_note.assert_not_called()
            assert other_file.exists()


class TestSyncExitsWhenUnreachable:
    def test_skips_when_obsidian_unreachable(self, tmp_path):
        transcript_file = tmp_path / "Transcript.md"
        transcript_file.write_text(SAMPLE_TRANSCRIPT)

        with (
            patch.dict(os.environ, {
                "OBSIDIAN_REST_API_KEY": "test-key",
                "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
            }),
            patch.object(gmeet_to_obsidian, "DOWNLOADS_DIR", tmp_path),
            patch("gmeet_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = False

            gmeet_to_obsidian.sync()

            mock_rest.create_note.assert_not_called()
            assert transcript_file.exists()
