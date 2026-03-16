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
