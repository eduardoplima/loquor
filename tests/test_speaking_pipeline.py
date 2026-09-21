"""Mode B pipeline split: annotation works from a transcript that already exists, so the
game's fast path can transcribe once and the deferred worker can annotate later."""

from pathlib import Path

from fakes import FakeAligner, FakeAnnotator, FakeTranscriber

from loquor.asr import TranscriptWord
from loquor.modeb.pipeline import analyze_speaking, annotate_transcript

WAV = Path("unused.wav")  # the fakes never open it
WORDS = [("so", 100, 300), ("i", 350, 420), ("think", 450, 800), ("because", 900, 1400),
         ("umbrella", 1500, 2100)]


def test_annotate_transcript_attaches_timings_syllables_and_clause_evidence() -> None:
    transcript = [TranscriptWord(t, s, e) for t, s, e in WORDS]
    rows = annotate_transcript(WAV, transcript, FakeAligner(), FakeAnnotator())
    assert [r.text for r in rows] == [w[0] for w in WORDS]
    assert [r.position for r in rows] == [0, 1, 2, 3, 4]
    assert (rows[0].start_ms, rows[0].end_ms) == (5, 85)  # aligner span wins over ASR timing
    assert rows[4].syllables == 3 and rows[4].syllable_method == "cmudict"
    assert rows[3].is_clause_start and not rows[2].is_clause_start
    assert rows[4].punct_label == "." and rows[0].punct_label == "0"


def test_annotate_transcript_falls_back_to_asr_timing_when_alignment_has_none() -> None:
    transcript = [TranscriptWord("hello", 120, 480)]
    rows = annotate_transcript(
        WAV, transcript, FakeAligner(spans=[(None, None, None)]), FakeAnnotator()
    )
    assert (rows[0].start_ms, rows[0].end_ms) == (120, 480)


def test_analyze_speaking_is_transcription_followed_by_annotation() -> None:
    transcriber = FakeTranscriber(WORDS)
    whole = analyze_speaking(WAV, transcriber, FakeAligner(), FakeAnnotator())
    split = annotate_transcript(
        WAV, transcriber.transcribe(WAV), FakeAligner(), FakeAnnotator()
    )
    assert whole == split
