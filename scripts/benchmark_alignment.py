"""M2 verify-first experiment: compare word timestamps from CrisperWhisper 2.0
(transformers path, Apple Silicon) against torchaudio MMS_FA forced alignment,
judged against the exactly-known silence gaps in tests/fixtures/speech_gaps.wav.

The fixture speaks: "testing one two" | 600 ms gap | "three four five" | 400 ms gap
| "six seven", with 300 ms edges. A good aligner must place "two"→end before gap 1,
"three"→start after gap 1, etc.
"""

import json
import time
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
WAV = FIXTURES / "speech_gaps.wav"
META = json.loads((FIXTURES / "speech_gaps.json").read_text())
REFERENCE = "testing one two three four five six seven"

# word index boundaries around each inserted gap: (last word before, first word after)
GAP_NEIGHBOURS = [(2, 3), (5, 6)]  # two|three, five|six


def report(name: str, words: list[tuple[str, float, float]]) -> None:
    print(f"\n=== {name} ===")
    for w, s, e in words:
        print(f"  {w:10s} {s*1000:6.0f} – {e*1000:6.0f} ms")
    for gap_idx, (before, after) in enumerate(GAP_NEIGHBOURS):
        gap_start, gap_end = META["gaps_ms"][gap_idx]
        if before >= len(words) or after >= len(words):
            print(f"  gap {gap_idx}: NOT ENOUGH WORDS")
            continue
        end_err = words[before][2] * 1000 - gap_start
        start_err = words[after][1] * 1000 - gap_end
        print(
            f"  gap {gap_idx} ({gap_start}-{gap_end}): "
            f"end('{words[before][0]}') err {end_err:+.0f} ms, "
            f"start('{words[after][0]}') err {start_err:+.0f} ms"
        )


def crisper() -> None:
    from crisperwhisper import CrisperWhisperModel

    t0 = time.time()
    model = CrisperWhisperModel("nyralabs/CrisperWhisper2.0_turbo")
    print(f"crisper load: {time.time()-t0:.1f}s")

    t0 = time.time()
    res = model.transcribe(str(WAV), word_timestamps=True)
    print(f"crisper transcribe: {time.time()-t0:.1f}s -> {res.text!r}")
    report("CrisperWhisper transcribe", [(w.word, w.start, w.end) for w in res.words])

    t0 = time.time()
    res = model.forced_align(str(WAV), REFERENCE)
    print(f"crisper forced_align: {time.time()-t0:.1f}s")
    report("CrisperWhisper forced_align", [(w.word, w.start, w.end) for w in res.words])


def torchaudio_mms() -> None:
    import torch
    import torchaudio
    import torchaudio.functional as F

    t0 = time.time()
    bundle = torchaudio.pipelines.MMS_FA
    model = bundle.get_model(with_star=False)
    dictionary = bundle.get_dict(star=None)
    print(f"mms load: {time.time()-t0:.1f}s")

    import wave

    with wave.open(str(WAV), "rb") as w:
        frames = w.readframes(w.getnframes())
    waveform = (
        torch.frombuffer(bytearray(frames), dtype=torch.int16).to(torch.float32) / 32768.0
    ).unsqueeze(0)

    t0 = time.time()
    with torch.inference_mode():
        emission, _ = model(waveform)
    transcript = REFERENCE.split()
    tokens = [dictionary[c] for word in transcript for c in word]
    targets = torch.tensor([tokens], dtype=torch.int32)
    alignments, scores = F.forced_align(emission, targets, blank=0)
    alignments, scores = alignments[0], scores[0].exp()
    token_spans = F.merge_tokens(alignments, scores)
    print(f"mms align: {time.time()-t0:.1f}s")

    ratio = waveform.shape[1] / emission.shape[1] / 16000  # seconds per frame
    words = []
    i = 0
    for word in transcript:
        spans = token_spans[i : i + len(word)]
        words.append((word, spans[0].start * ratio, spans[-1].end * ratio))
        i += len(word)
        score = sum(s.score * (s.end - s.start) for s in spans) / max(
            1, sum(s.end - s.start for s in spans)
        )
        print(f"    conf {word}: {score:.2f}")
    report("torchaudio MMS_FA", words)


if __name__ == "__main__":
    torchaudio_mms()
    crisper()
