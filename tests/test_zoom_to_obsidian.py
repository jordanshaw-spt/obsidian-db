import json
import os
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock, call
import zoom_to_obsidian


@pytest.fixture
def mock_env():
    with patch.dict(os.environ, {
        "OBSIDIAN_REST_API_KEY": "test-key",
        "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
    }):
        yield


@pytest.fixture
def zoom_dir(tmp_path):
    folder = tmp_path / "2026-03-16 11.30.00 Najee & Jordan - Biweekly 1 on 1"
    folder.mkdir()
    transcript = folder / "meeting_saved_closed_caption.txt"
    transcript.write_text(
        "[Jordan Shaw] 00:00:00\nHey how's it going\n"
        "[Najee Shuman] 00:00:05\nGood man\n"
    )
    return tmp_path


class TestParseTranscript:
    def test_parses_speakers_and_text(self):
        text = (
            "[Jordan Shaw] 00:00:00\nHey how's it going\n"
            "[Najee Shuman] 00:00:05\nGood man\n"
        )
        segments = zoom_to_obsidian.parse_transcript(text)
        assert len(segments) == 2
        assert segments[0] == ("Jordan Shaw", "Hey how's it going")
        assert segments[1] == ("Najee Shuman", "Good man")

    def test_merges_consecutive_same_speaker(self):
        text = (
            "[Jordan Shaw] 00:00:00\nFirst part\n"
            "[Jordan Shaw] 00:00:10\nSecond part\n"
        )
        segments = zoom_to_obsidian.parse_transcript(text)
        assert len(segments) == 1
        assert segments[0] == ("Jordan Shaw", "First part Second part")


class TestSyncCreatesNewNote:
    def test_creates_note_via_rest_api(self, mock_env, zoom_dir, tmp_path):
        state_file = tmp_path / "state.json"
        with (
            patch.object(zoom_to_obsidian, "ZOOM_DIR", zoom_dir),
            patch.object(zoom_to_obsidian, "STATE_FILE", state_file),
            patch("zoom_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True
            mock_rest.find_note.return_value = None

            zoom_to_obsidian.sync()

            mock_rest.create_note.assert_called_once()
            path_arg = mock_rest.create_note.call_args[0][0]
            assert path_arg.startswith("Meetings/")
            assert "2026-03-16" in path_arg

            content_arg = mock_rest.create_note.call_args[0][1]
            assert "source: zoom" in content_arg
            assert "Jordan Shaw" in content_arg


class TestSyncUpdatesExistingNote:
    def test_updates_existing_note_via_rest_api(self, mock_env, zoom_dir, tmp_path):
        state_file = tmp_path / "state.json"
        with (
            patch.object(zoom_to_obsidian, "ZOOM_DIR", zoom_dir),
            patch.object(zoom_to_obsidian, "STATE_FILE", state_file),
            patch("zoom_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = True
            mock_rest.find_note.return_value = "Meetings/2026-03-16 - Najee & Jordan.md"
            mock_rest.get_note.return_value = (
                "---\ndate: 2026-03-16\n---\n\n# Najee & Jordan\n\nSome notes here\n"
            )

            zoom_to_obsidian.sync()

            mock_rest.update_note.assert_called_once()
            path_arg = mock_rest.update_note.call_args[0][0]
            assert path_arg == "Meetings/2026-03-16 - Najee & Jordan.md"


class TestSyncExitsWhenUnreachable:
    def test_exits_cleanly_when_obsidian_unreachable(self, mock_env, zoom_dir, tmp_path):
        state_file = tmp_path / "state.json"
        with (
            patch.object(zoom_to_obsidian, "ZOOM_DIR", zoom_dir),
            patch.object(zoom_to_obsidian, "STATE_FILE", state_file),
            patch("zoom_to_obsidian.obsidian_rest") as mock_rest,
        ):
            mock_rest.check_connection.return_value = False

            zoom_to_obsidian.sync()

            mock_rest.create_note.assert_not_called()
            mock_rest.update_note.assert_not_called()
