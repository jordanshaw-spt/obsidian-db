import pytest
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


import os
from unittest.mock import patch, MagicMock


class TestLoadGoogleCredentials:
    def test_raises_when_no_credentials_file(self):
        with patch.dict(os.environ, {"GOOGLE_CREDENTIALS_FILE": "/nonexistent"}):
            with pytest.raises(RuntimeError, match="credentials"):
                gmeet_to_obsidian.load_google_credentials()


class TestDiscoverTranscripts:
    def test_finds_meet_transcripts(self):
        mock_service = MagicMock()
        mock_files = MagicMock()
        mock_service.files.return_value = mock_files
        mock_files.list.return_value.execute.return_value = {
            "files": [
                {
                    "id": "abc123",
                    "name": "Najee & Jordan - Biweekly 1:1 - 2026/03/16 11:30 EDT - Transcript",
                    "modifiedTime": "2026-03-16T16:30:00.000Z",
                }
            ],
            "nextPageToken": None,
        }
        results = gmeet_to_obsidian.discover_transcripts(mock_service, None)
        assert len(results) == 1
        assert results[0]["id"] == "abc123"


class TestExportTranscript:
    def test_exports_as_plain_text(self):
        mock_service = MagicMock()
        mock_files = MagicMock()
        mock_service.files.return_value = mock_files
        mock_files.export.return_value.execute.return_value = b"Some transcript text"
        text = gmeet_to_obsidian.export_transcript(mock_service, "abc123")
        assert text == "Some transcript text"
        mock_files.export.assert_called_once_with(
            fileId="abc123", mimeType="text/plain"
        )


class TestSync:
    def test_creates_note_for_new_transcript(self, tmp_path):
        state_file = tmp_path / "state.json"
        mock_service = MagicMock()
        mock_files = MagicMock()
        mock_service.files.return_value = mock_files
        mock_files.list.return_value.execute.return_value = {
            "files": [
                {
                    "id": "abc123",
                    "name": "Test Meeting - 2026/03/16 11:30 EDT - Transcript",
                    "modifiedTime": "2026-03-16T16:30:00.000Z",
                }
            ],
            "nextPageToken": None,
        }
        mock_files.export.return_value.execute.return_value = (
            "Test Meeting - 2026/03/16 11:30 EDT - Transcript\n"
            "Attendees\nJordan Shaw, Najee Shuman\n"
            "Transcript\n"
            "Jordan Shaw: Hello\n"
            "Meeting ended after 00:01:00 👋\n"
        ).encode("utf-8")

        with (
            patch.dict(os.environ, {
                "OBSIDIAN_REST_API_KEY": "test-key",
                "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
            }),
            patch.object(gmeet_to_obsidian, "STATE_FILE", state_file),
            patch("gmeet_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True
            mock_rest.find_note.return_value = None

            gmeet_to_obsidian.sync(mock_service)

            mock_rest.create_note.assert_called_once()
            path_arg = mock_rest.create_note.call_args[0][0]
            assert path_arg.startswith("Meetings/")
            assert "2026-03-16" in path_arg

    def test_skips_when_obsidian_unreachable(self, tmp_path):
        state_file = tmp_path / "state.json"
        mock_service = MagicMock()

        with (
            patch.dict(os.environ, {
                "OBSIDIAN_REST_API_KEY": "test-key",
                "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
            }),
            patch.object(gmeet_to_obsidian, "STATE_FILE", state_file),
            patch("gmeet_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = False

            gmeet_to_obsidian.sync(mock_service)

            mock_rest.create_note.assert_not_called()
