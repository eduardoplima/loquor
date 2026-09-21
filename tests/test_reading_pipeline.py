"""Pure Mode A pipeline pieces: merging diff ops with aligned word timings."""

from loquor.modea.pipeline import AlignedWord, merge_reading
from loquor.modea.word_diff import diff_words


def aligned(text: str, start: int, end: int, conf: float | None = 0.9) -> AlignedWord:
    return AlignedWord(text=text, start_ms=start, end_ms=end, confidence=conf)


class TestMergeReading:
    def test_match_inherits_spoken_timing_and_confidence(self) -> None:
        ops = diff_words(["the", "cat"], ["the", "cat"])
        spoken = [aligned("the", 0, 200, 0.95), aligned("cat", 250, 600, 0.7)]
        rows = merge_reading(ops, spoken)
        assert rows[0].start_ms == 0 and rows[0].end_ms == 200
        assert rows[0].confidence == 0.95
        assert rows[1].op == "match" and rows[1].confidence == 0.7

    def test_skip_has_no_timing(self) -> None:
        ops = diff_words(["the", "big", "cat"], ["the", "cat"])
        spoken = [aligned("the", 0, 200), aligned("cat", 250, 600)]
        rows = merge_reading(ops, spoken)
        skip = rows[1]
        assert skip.op == "skip" and skip.ref_word == "big"
        assert skip.start_ms is None and skip.confidence is None

    def test_insert_carries_spoken_word_timing(self) -> None:
        ops = diff_words(["the", "cat"], ["the", "small", "cat"])
        spoken = [aligned("the", 0, 200), aligned("small", 210, 500), aligned("cat", 510, 800)]
        rows = merge_reading(ops, spoken)
        ins = rows[1]
        assert ins.op == "insert" and ins.spoken_word == "small"
        assert (ins.start_ms, ins.end_ms) == (210, 500)

    def test_positions_are_sequential_render_order(self) -> None:
        ops = diff_words(["a", "b", "c"], ["a", "x", "c"])
        spoken = [aligned("a", 0, 100), aligned("x", 100, 200), aligned("c", 200, 300)]
        rows = merge_reading(ops, spoken)
        assert [r.position for r in rows] == [0, 1, 2]

    def test_mismatched_spoken_length_raises(self) -> None:
        import pytest

        ops = diff_words(["a"], ["a"])
        with pytest.raises(ValueError):
            merge_reading(ops, [])


class FakeTranscriber:
    def __init__(self, words: list[tuple[str, int, int]]) -> None:
        from loquor.asr import TranscriptWord

        self.words = [TranscriptWord(t, s, e) for t, s, e in words]

    def transcribe(self, wav_path, language="en"):  # type: ignore[no-untyped-def]
        return self.words


class FakeAligner:
    def __init__(self, spans: list[tuple[int | None, int | None, float | None]]) -> None:
        from loquor.modea.align import AlignmentSpan

        self.spans = [AlignmentSpan(s, e, c) for s, e, c in spans]

    def align(self, wav_path, words):  # type: ignore[no-untyped-def]
        assert len(words) == len(self.spans)
        return self.spans


class TestAnalyzeReading:
    def test_full_flow_prefers_aligner_timing(self) -> None:
        from pathlib import Path

        from loquor.modea.pipeline import analyze_reading

        transcriber = FakeTranscriber([("the", 0, 210), ("cat", 240, 610)])
        aligner = FakeAligner([(5, 200, 0.9), (250, 600, 0.4)])
        rows = analyze_reading(Path("x.wav"), "the cat", transcriber, aligner)
        assert [(r.op, r.start_ms, r.end_ms, r.confidence) for r in rows] == [
            ("match", 5, 200, 0.9),
            ("match", 250, 600, 0.4),
        ]

    def test_unalignable_word_falls_back_to_transcript_timing(self) -> None:
        from pathlib import Path

        from loquor.modea.pipeline import analyze_reading

        transcriber = FakeTranscriber([("42", 0, 300)])
        aligner = FakeAligner([(None, None, None)])
        rows = analyze_reading(Path("x.wav"), "42", transcriber, aligner)
        assert rows[0].start_ms == 0 and rows[0].end_ms == 300
        assert rows[0].confidence is None
