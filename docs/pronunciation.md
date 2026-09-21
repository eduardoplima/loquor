# Local word pronunciation assessment

Loquor can assess an English spontaneous recording at phoneme and word level with the pinned
`Jianshu001/wavlm-phoneme-scorer` model. The model runs locally and the audio is never
sent to a hosted service.

French sessions use [CNAM’s French phonemizer](https://huggingface.co/Cnam-LMSSC/wav2vec2-french-phonemizer)
(MIT, revision `12cd9dbad43d19ccebfe89041a7aad2df7133230`). Install eSpeak NG
(`brew install espeak-ng` on macOS or `apt install espeak-ng` on Linux), then download
only the French model (approximately 378 MB of weights):

```sh
uv run python scripts/download_pronunciation_models.py --language fr
```

Use `--language all` to install both languages. Models load from local files only;
assessment never downloads weights or sends audio/text to a service. Set
`LOQUOR_PRONUNCIATION_MODELS` to override the model directory.

Select **Comparer les sons** on a French spontaneous recording. The session language
selects the model, including for saved sessions. English keeps its existing scorer.
The French CLI is:

```sh
uv run python scripts/assess_pronunciation.py recording.wav --language fr \
  --transcript-file transcript.txt --output assessment.json
```

French results contain `score_kind: phoneme_similarity`, `recognized_ipa`, and per-word
`expected_phones` / `heard_phones`. eSpeak NG generates references word by word; a global
Levenshtein alignment maps recognized sounds to word occurrences. Similarity is
`100 * max(0, 1 - edits / expected_phone_count)` per word, including insertions.
It is an uncalibrated comparison, not a learned pronunciation rating. Recognition
mistakes, liaison, optional schwa and regional variants can lower similarity.
Phoneme error probabilities, GOP and timestamps are not provided for French.

Empty recognition, silence, unsupported numeric transcripts, and sequences with over
50% normalized edit distance remain `not_assessed`. Fillers are aligned but unscored.
Both assessors accept normalized 16 kHz mono PCM16 WAVs lasting 0.25–30 seconds and
up to 150 transcript words. Review the transcript before interpreting mismatches.

The first run requires an explicit model download:

```sh
uv run python scripts/download_pronunciation_models.py
```

After a spontaneous recording finishes, select **Assess pronunciation** in the result
panel. The API endpoint is `POST /api/recordings/{recording_id}/pronunciation`. It uses
the stored transcript by default; a reviewed transcript can be supplied as JSON:

```json
{"transcript": "I want to practise this sentence."}
```

Each result includes phoneme spans, scores, error probabilities, GOP evidence, word
timings, model revision, accent target and an explicit experimental caveat. Fillers are
kept as fluency events and are not assigned a pronunciation score. Unsupported words or
failed alignments are marked `not_assessed`, never assigned zero.

The scorer was trained and evaluated on learner speech from children, so its outputs are
useful for local experimentation and trend tracking but are not validated TOEFL ratings
or calibrated judgments for every speaker. Pronunciation variants, stress, intonation
and connected-speech effects are intentionally limited in this first version.
