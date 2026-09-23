# G2 spikes: local TTS and the Anthropic SDK

Run 2026-09-21 on an M3 Pro, 18 GB, in a throwaway venv (`.venv-spike`, since deleted).
The project's `pyproject.toml` and `uv.lock` were not touched. Nothing here was written from
memory: APIs were read with `inspect` from the installed packages, and voice names were
listed from the model hub. No production code depends on the spike scripts.

## Decisions for the owner

1. **English TTS engine.** Recommendation: Kokoro-82M on CPU.
2. **French TTS.** Kokoro has one French voice. Recommendation: Piper for French games, if
   its voices sound acceptable to you.
3. **Default game master model.** Not measured: there were no API credentials in the
   environment. Run `scripts/spike_gm_latency.py` with a key and pick from the numbers.

Listening samples are in `data/spike-tts/` (gitignored): five Kokoro English voices, the
Kokoro French voice, five Piper French voices, and an eSpeak baseline for each language.
Voice quality is a judgement only your ears can make; I measured speed and compatibility.

## Dependency compatibility

Each candidate was resolved against a copy of the real lock with `uv add --no-sync`.

| Package | Version | New packages | Existing versions changed |
|---|---|---|---|
| `kokoro` | 0.9.4 | 32 | none |
| `kokoro-onnx` | 0.6.1 | 10 | none |
| `piper-tts` | 1.8.0 | 5 | none |
| `anthropic` | 1.7.0 | not counted separately | none |

`anthropic`, `kokoro` and `piper-tts` also resolve together with no version changes.

Licences, read from package metadata:

- `kokoro` and `misaki` are Apache-2.0, and the Kokoro-82M weights are Apache-2.0.
- `kokoro` depends on `phonemizer-fork`, which is GPLv3+.
- `piper-tts` is GPL-3.0-or-later.
- Either engine therefore brings a GPL component. That is fine for a personal local app
  that is not distributed; it would matter if loquor were ever published as a package.

## Kokoro-82M

Model `hexgrad/Kokoro-82M`, revision `f3ff3571791e39611d31c381e3a41a3af07b4987`, 327 MB of
weights plus about 0.5 MB per voice. Output is 24 kHz mono float.

Verified API (kokoro 0.9.4):

- `KPipeline(lang_code, repo_id=None, model=True, trf=False, en_callable=None, device=None)`
- `pipeline(text, voice=None, speed=1, split_pattern=r"\n+", model=None)` yields results
  with `.audio`, `.tokens`, `.pred_dur`, `.text_index`, `.output`.
- Language codes: `a` American English, `b` British English, `f` French (via espeak-ng).
- A second pipeline can share the first one's weights through `model=first.model`.

Voices listed from the hub: 28 English (11 `af_`, 9 `am_`, 4 `bf_`, 4 `bm_`) and exactly one
French, `ff_siwis`.

Speed, voices cached, "RTF" = synthesis time divided by audio duration:

| Case | CPU | MPS |
|---|---|---|
| Pipeline load | 2.1 s | 2.2 s |
| First line after load (15 words) | 1.15 s | 5.38 s |
| 15 words, same voice and length as before | 0.87 s (RTF 0.14) | 0.34 s (RTF 0.05) |
| 45 words | 2.41 s (RTF 0.14) | 1.55 s (RTF 0.09) |
| 15 words, a different voice | 1.0–1.1 s (RTF 0.18) | 1.05–1.15 s (RTF 0.18) |
| French, `ff_siwis` | 1.29 s (RTF 0.17) | 1.30 s (RTF 0.17) |

Use CPU. MPS is only faster when the input length repeats; a new length pays a warm-up that
brings it back to CPU speed, game lines never repeat, and MPS is where CrisperWhisper runs.

A three-segment reply of about 40 words costs roughly 2.5 s on CPU. Segments are
synthesised one by one, so the first segment can start playing after about 1 s while the
rest are produced; the per-segment audio endpoint in the design already allows that.

Operational findings:

- **espeak data path length.** The `espeakng-loader` wheel's library fails to initialise
  when its data directory path is long: 169 characters failed, a short path to the same
  directory succeeded (`espeak_Initialize` returned 22050). On failure it silently falls
  back to a path baked in on the wheel's build machine and the process exits with
  `Error processing file '/Users/runner/...phontab'`. In the project's own `.venv` the path
  is 91 characters, so it works here, but a deeply nested checkout would break.
- **Runtime downloads.** On first use `misaki` tries to download `en_core_web_sm` with
  spaCy's CLI if it is missing, and each Kokoro voice file is fetched from the hub on first
  use. In this project the spaCy model is already a pinned dependency. The weights and the
  chosen voice files should get an explicit download script with pinned revisions, like
  `scripts/download_pronunciation_models.py`, and the synthesiser should load local files
  only. The spike left Kokoro's weights and five voices in `~/.cache/huggingface`.

## Piper (French)

`piper-tts` 1.8.0, ONNX on CPU. Verified API:

- `PiperVoice.load(model_path, config_path=None, use_cuda=False, espeak_data_dir=...,
  download_dir=None, include_alignments=False)`
- `voice.synthesize_wav(text, wav_file, syn_config=None, set_wav_format=True, ...)`
- `SynthesisConfig(speaker_id=None, length_scale=None, noise_scale=None,
  noise_w_scale=None, normalize_audio=True, volume=1.0)`
- `piper.download_voices.download_voice(voice, download_dir, force_redownload=False)`

French voices in the catalogue: `siwis` (low, medium), `tom` (medium), `gilles` (low),
`upmc` (medium, two speakers), `mls` (medium, 125 speakers), `mls_1840` (low). Each model
is 28–77 MB.

| Voice | Load | Synthesis of a 7 s line | RTF | Sample rate |
|---|---|---|---|---|
| `fr_FR-siwis-medium` | 0.48 s | 0.18 s | 0.025 | 22050 Hz |
| `fr_FR-tom-medium` | 0.56 s | 0.35 s | 0.046 | 44100 Hz |
| `fr_FR-gilles-low` | 0.51 s | 0.16 s | 0.018 | 16000 Hz |
| `fr_FR-upmc-medium` speaker 0 | 0.51 s | 0.17 s | 0.024 | 22050 Hz |
| `fr_FR-upmc-medium` speaker 1 | 0.47 s | 0.16 s | 0.025 | 22050 Hz |

Piper covers the four voice slots in French with distinct speakers, and it is roughly four
to seven times faster than Kokoro's French voice (RTF 0.02–0.05 against 0.17). Two
cautions: sample rates differ per voice, so the synthesiser must not assume one; and
synthesis printed `Missing phoneme from id map: ̃` (the combining
tilde that marks nasal vowels) for at least one voice, so listen for nasal vowels such as
"capitaine", "enfin", "son" in the samples.

`kokoro-onnx` was resolved but not measured, since `kokoro` passed and already shares the
project's torch.

## Anthropic SDK

`anthropic` 1.7.0 on `httpx2` 2.13.0. Verified with `inspect`:

- `client.messages.parse(...)` exists and takes `output_format` (a Pydantic model) and
  `output_config`; the result's `.parsed_output` holds the validated model.
- `Message` has `stop_reason`, `stop_details`, `usage`, `content`, `model`.
- Exceptions present: `AuthenticationError`, `PermissionDeniedError`, `RateLimitError`,
  `BadRequestError`, `NotFoundError` (all `APIStatusError`), and `APIConnectionError`.
  `APITimeoutError` subclasses `APIConnectionError`, so it must be caught first.
- **No credentials.** `anthropic.Anthropic()` constructs without error. The first call
  raises a builtin `TypeError` ("Could not resolve authentication method..."), not an SDK
  exception. `AnthropicGameMaster` must map that `TypeError` to `GMUnavailable` (503), and
  `/api/game/status` cannot learn availability from construction alone.
- Credentials can come from `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` or an `ant auth
  login` profile, so the code must not test the environment variable itself.

Not measured: latency. `scripts/spike_gm_latency.py` sends a game-master-shaped structured
request to `claude-fable-5-1`, `claude-opus-5`, `claude-sonnet-5` and `claude-haiku-4-5`
(three runs each, about 400 input and 100 output tokens per call) and prints the median.
It omits `effort` for Haiku 4.5, which rejects it. Without credentials it exits with a
clear message, which was checked.

For G5: the Claude API guidance is to enable server-side refusal fallbacks by default when
calling `claude-opus-5` or `claude-fable-5-1`. That needs the beta messages endpoint, so
G5 must check that it composes with `parse` before adopting it.

## Latency budget so far

Measured on this machine, per game turn:

| Step | Time |
|---|---|
| Warm Mode B upload with the full pipeline inline (from G0) | 4.7 s |
| TTS, first segment ready (Kokoro CPU) | about 1 s |
| TTS, whole 40-word reply (Kokoro CPU) | about 2.5 s |
| Game master round trip | not yet measured |

The fast path drops alignment, clause annotation and nuclei detection from the turn
request, so its ASR share should be under the 4.7 s figure; G3 and G4 will measure it.

## Addendum: loading Kokoro from local files (checked when the voices were built)

Read from kokoro 0.9.4 with `inspect`:

- `KModel(repo_id, config=<path>, model=<path>)` downloads nothing when both paths are given,
  and loads the weights with `weights_only=True`.
- A `voice` argument ending in `.pt` is read from disk; any other name is fetched from the hub.
- `KPipeline` accepts a `KModel` instance, so all pipelines share one set of weights.
- For espeak-based languages (French) `KPipeline` warns that chunking is not implemented and
  long text may be truncated. `KokoroSynthesizer` therefore feeds French one sentence at a
  time and joins the audio.

So the game loads everything from `data/tts-models` and never touches the Hugging Face cache.
The real-model test runs with `HF_HUB_OFFLINE=1` and passes.

## Addendum: where a turn's time goes (measured in the running game, 2026-09-22)

With the Claude narrator and Kokoro voices, a warm turn is about 10-11 s: ingest 0.2 s,
ASR 3.4-3.8 s, narrator 4-4.6 s, first voice line 1.7-2.9 s. Two things were checked:

- ASR is slower inside the server (3.4 s) than in a fresh process (2.2-2.4 s). Runs in one
  process with every model resident ranged 2.5-3.4 s for identical input, so this is machine
  load with several models resident, not contention between requests. Torch thread counts
  (4, 5, 6) gave no consistent change. CPU float32 was measured against MPS to be sure the
  M2 device choice still holds: 15 s against 2.4 s. MPS stays.
- The narrator is the largest and least compressible share. `claude -p` with `sonnet` spends
  about 2.5 s in the API and the rest in the CLI's own start-up.

The floor for a turn on this machine is therefore roughly 2.4 (ASR) + 3.5 (narrator) + 1
(first line) = 7 s. Anything below that needs a different ASR model or a streaming narrator.
