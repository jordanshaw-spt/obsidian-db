import os
import pytest
from unittest.mock import patch, MagicMock
import obsidian_rest


@pytest.fixture
def mock_env():
    with patch.dict(os.environ, {
        "OBSIDIAN_REST_API_KEY": "test-key",
        "OBSIDIAN_REST_URL": "https://127.0.0.1:27124",
    }):
        yield


class TestCheckConnection:
    def test_returns_true_when_reachable(self, mock_env):
        with patch("obsidian_rest.requests.get") as mock_get:
            mock_get.return_value = MagicMock(status_code=200)
            assert obsidian_rest.check_connection() is True
            mock_get.assert_called_once_with(
                "https://127.0.0.1:27124/",
                headers={"Authorization": "Bearer test-key"},
                verify=False,
                timeout=5,
            )

    def test_returns_false_on_connection_error(self, mock_env):
        with patch("obsidian_rest.requests.get") as mock_get:
            mock_get.side_effect = obsidian_rest.requests.ConnectionError
            assert obsidian_rest.check_connection() is False


class TestGetNote:
    def test_returns_content(self, mock_env):
        with patch("obsidian_rest.requests.get") as mock_get:
            mock_get.return_value = MagicMock(status_code=200, text="# Hello")
            result = obsidian_rest.get_note("Meetings/test.md")
            assert result == "# Hello"
            mock_get.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/test.md",
                headers={
                    "Authorization": "Bearer test-key",
                    "Accept": "text/markdown",
                },
                verify=False,
                timeout=10,
            )

    def test_returns_none_on_404(self, mock_env):
        with patch("obsidian_rest.requests.get") as mock_get:
            mock_get.return_value = MagicMock(status_code=404)
            result = obsidian_rest.get_note("nonexistent.md")
            assert result is None


class TestCreateNote:
    def test_creates_note(self, mock_env):
        with patch("obsidian_rest.requests.put") as mock_put:
            mock_put.return_value = MagicMock(status_code=204)
            obsidian_rest.create_note("Meetings/new.md", "# New Note")
            mock_put.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/new.md",
                headers={
                    "Authorization": "Bearer test-key",
                    "Content-Type": "text/markdown",
                },
                data="# New Note".encode("utf-8"),
                verify=False,
                timeout=10,
            )


class TestUpdateNote:
    def test_updates_note(self, mock_env):
        with patch("obsidian_rest.requests.put") as mock_put:
            mock_put.return_value = MagicMock(status_code=204)
            obsidian_rest.update_note("Meetings/existing.md", "# Updated")
            mock_put.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/existing.md",
                headers={
                    "Authorization": "Bearer test-key",
                    "Content-Type": "text/markdown",
                },
                data="# Updated".encode("utf-8"),
                verify=False,
                timeout=10,
            )


class TestAppendToNote:
    def test_appends_content(self, mock_env):
        with patch("obsidian_rest.requests.post") as mock_post:
            mock_post.return_value = MagicMock(status_code=204)
            obsidian_rest.append_to_note("Meetings/existing.md", "\n## New Section")
            mock_post.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/existing.md",
                headers={
                    "Authorization": "Bearer test-key",
                    "Content-Type": "text/markdown",
                },
                data="\n## New Section".encode("utf-8"),
                verify=False,
                timeout=10,
            )


class TestNoteExists:
    def test_returns_true_when_exists(self, mock_env):
        with patch("obsidian_rest.requests.head") as mock_head:
            mock_head.return_value = MagicMock(status_code=200)
            assert obsidian_rest.note_exists("Meetings/test.md") is True
            mock_head.assert_called_once_with(
                "https://127.0.0.1:27124/vault/Meetings/test.md",
                headers={"Authorization": "Bearer test-key"},
                verify=False,
                timeout=10,
            )

    def test_returns_false_on_404(self, mock_env):
        with patch("obsidian_rest.requests.head") as mock_head:
            mock_head.return_value = MagicMock(status_code=404)
            assert obsidian_rest.note_exists("Meetings/test.md") is False


class TestFindNote:
    def test_finds_exact_match(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = [
                {"filename": "Meetings/2026-03-16 - Najee & Jordan Biweekly.md", "score": 1.0}
            ]
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan", "Biweekly"]
            )
            assert result == "Meetings/2026-03-16 - Najee & Jordan Biweekly.md"

    def test_returns_none_when_no_match(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = [
                {"filename": "Meetings/2026-03-16 - Unrelated Meeting.md", "score": 1.0}
            ]
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan", "Biweekly"]
            )
            assert result is None

    def test_ignores_notes_outside_folder(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = [
                {"filename": "Other/2026-03-16 - Najee & Jordan Biweekly.md", "score": 1.0}
            ]
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan", "Biweekly"]
            )
            assert result is None

    def test_fuzzy_match_with_75_percent_overlap(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = [
                {"filename": "Meetings/2026-03-16 - Najee Jordan 1on1.md", "score": 1.0}
            ]
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan"]
            )
            assert result == "Meetings/2026-03-16 - Najee Jordan 1on1.md"

    def test_returns_none_on_empty_results(self, mock_env):
        with patch("obsidian_rest.search") as mock_search:
            mock_search.return_value = []
            result = obsidian_rest.find_note(
                "Meetings", "2026-03-16", ["Najee", "Jordan"]
            )
            assert result is None
