import {
  createPrompt,
  createSessionWithText,
  createSpontaneousSession,
  createText,
  getAnalysis,
  getReading,
  getSpeaking,
  listPrompts,
  listSessions,
  listTexts,
  uploadRecording,
  type AnalysisResult,
  type Mode,
} from "./api";
import { closeMic, openMic, type MicCapture } from "./capture";
import { PcmRecorder } from "./recorder";
import { renderReading } from "./reading";
import { renderSpeaking } from "./speaking";

const recordBtn = document.querySelector<HTMLButtonElement>("#record")!;
const modeSelect = document.querySelector<HTMLSelectElement>("#mode")!;
const textSelect = document.querySelector<HTMLSelectElement>("#text-select")!;
const referenceEl = document.querySelector<HTMLDivElement>("#reference")!;
const statusEl = document.querySelector<HTMLDivElement>("#status")!;
const resultEl = document.querySelector<HTMLDivElement>("#result")!;
const analysisEl = document.querySelector<HTMLDivElement>("#analysis")!;
const sessionsBody = document.querySelector<HTMLTableSectionElement>("#sessions tbody")!;
const textForm = document.querySelector<HTMLFormElement>("#text-form")!;
const promptSelect = document.querySelector<HTMLSelectElement>("#prompt-select")!;
const promptForm = document.querySelector<HTMLFormElement>("#prompt-form")!;
const prepInput = document.querySelector<HTMLInputElement>("#prep-seconds")!;
const recordInput = document.querySelector<HTMLInputElement>("#record-seconds")!;
const timerConfig = document.querySelector<HTMLSpanElement>("#timer-config")!;

let mic: MicCapture | null = null;
const recorder = new PcmRecorder();
let phase: "idle" | "prep" | "recording" = "idle";
let countdownTimer: number | null = null;

function clearCountdown(): void {
  if (countdownTimer !== null) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
}

function secondsFrom(input: HTMLInputElement, fallback: number): number {
  const v = Number(input.value);
  return Number.isFinite(v) && input.value !== "" ? Math.max(0, v) : fallback;
}

function countdown(seconds: number, label: string, done: () => void): void {
  clearCountdown();
  if (seconds <= 0) {
    done();
    return;
  }
  let remaining = seconds;
  setStatus(`${label}: ${remaining} s`);
  countdownTimer = window.setInterval(() => {
    remaining -= 1;
    if (remaining <= 0) {
      clearCountdown();
      done();
    } else {
      setStatus(`${label}: ${remaining} s`);
    }
  }, 1000);
}

function setStatus(html: string): void {
  statusEl.innerHTML = html;
}

function currentMode(): Mode {
  return modeSelect.value as Mode;
}

async function refreshTexts(): Promise<void> {
  const texts = await listTexts();
  textSelect.innerHTML = texts
    .map((t) => `<option value="${t.id}">${t.title}</option>`)
    .join("");
  updateModeUi();
}

async function refreshPrompts(): Promise<void> {
  const prompts = await listPrompts();
  promptSelect.replaceChildren(new Option("(no prompt)", ""));
  for (const p of prompts) {
    const opt = new Option(p.title, String(p.id));
    opt.dataset.body = p.body;
    promptSelect.add(opt);
  }
  updateModeUi();
}

function updateModeUi(): void {
  const isReading = currentMode() === "read_aloud";
  textSelect.hidden = !isReading;
  promptSelect.hidden = isReading;
  timerConfig.hidden = isReading;
  if (isReading) {
    const opt = textSelect.selectedOptions[0];
    if (opt) {
      void listTexts().then((texts) => {
        const t = texts.find((x) => x.id === Number(opt.value));
        referenceEl.textContent = t ? t.body : "";
        referenceEl.hidden = !t;
      });
      return;
    }
  }
  referenceEl.hidden = true;
}

async function refreshSessions(): Promise<void> {
  const sessions = await listSessions();
  sessionsBody.innerHTML = sessions
    .map(
      (s) =>
        `<tr><td>${s.id}</td><td>${s.mode}</td><td>${s.pause_threshold_ms} ms</td>` +
        `<td>${s.created_at.slice(0, 19)}</td></tr>`,
    )
    .join("");
}

function renderAnalysis(a: AnalysisResult): void {
  const fmt = (v: number | null, digits = 2) => (v === null ? "—" : v.toFixed(digits));
  const maxCount = Math.max(1, ...a.pause_stats.histogram.map((b) => b.count));
  const bars = a.pause_stats.histogram
    .map((b) => {
      const label = b.hi_ms === null ? `≥${b.lo_ms}` : `${b.lo_ms}–${b.hi_ms}`;
      const w = (b.count / maxCount) * 100;
      return (
        `<div class="histrow"><span class="histlabel">${label} ms</span>` +
        `<span class="histbar" style="width:${w}%"></span> ${b.count}</div>`
      );
    })
    .join("");
  analysisEl.innerHTML = `
    <h2>Acoustic analysis <small>(pause threshold ${a.threshold_ms} ms)</small></h2>
    <table>
      <tr><td>Duration</td><td>${(a.duration_ms / 1000).toFixed(1)} s</td></tr>
      <tr><td>Phonation time ratio</td><td>${fmt(a.phonation_time_ratio)}</td></tr>
      <tr><td>Articulation rate (acoustic)</td>
          <td>${fmt(a.articulation_rate_acoustic, 1)} syll/s
              (${a.syllable_nuclei_count} nuclei)</td></tr>
      <tr><td>Pauses</td><td>${a.pause_stats.count}
          (${fmt(a.pause_stats.per_minute, 1)}/min)</td></tr>
      <tr><td>Mean / max pause</td>
          <td>${fmt(a.pause_stats.mean_ms, 0)} / ${fmt(a.pause_stats.max_ms, 0)} ms</td></tr>
    </table>
    <div class="hist">${bars}</div>`;
}

async function startCapture(): Promise<void> {
  mic = await openMic();
  await recorder.start(mic.stream);
  phase = "recording";
  recordBtn.textContent = "Stop";
  recordBtn.classList.add("recording");
}

function beginModeB(): void {
  // TOEFL-like flow: show the prompt, prep countdown, then record against the clock.
  phase = "prep";
  recordBtn.textContent = "Cancel";
  const prompt = promptSelect.selectedOptions[0];
  if (prompt && prompt.value) {
    referenceEl.textContent = prompt.dataset.body ?? "";
    referenceEl.hidden = false;
  }
  countdown(secondsFrom(prepInput, 15), "Prep", () => {
    startCapture()
      .then(() => {
        countdown(secondsFrom(recordInput, 45), "Recording", () => {
          void stopRecording().catch((err: unknown) =>
            setStatus(`<span class="warn">${String(err)}</span>`),
          );
        });
      })
      .catch((err: unknown) => setStatus(`<span class="warn">${String(err)}</span>`));
  });
}

async function stopRecording(): Promise<void> {
  if (!mic) return;
  clearCountdown();
  const wav = await recorder.stop();
  const settings = mic.settings;
  closeMic(mic);
  mic = null;
  phase = "idle";
  recordBtn.textContent = "Record";
  recordBtn.classList.remove("recording");

  const mode = currentMode();
  const textId = mode === "read_aloud" ? Number(textSelect.value) : null;
  const promptId = mode === "spontaneous" ? Number(promptSelect.value) || null : null;
  setStatus("Uploading & analysing…");
  const session =
    mode === "read_aloud"
      ? await createSessionWithText(mode, textId || null)
      : await createSpontaneousSession(promptId);
  const result = await uploadRecording(session.id, wav, settings);

  const v = result.capture_verification;
  const verdict = v.ok
    ? `<span class="ok">capture verified: processing disabled</span>`
    : `<span class="warn">capture problems:\n${v.problems.join("\n")}</span>`;
  setStatus(
    `Recording ${result.id} stored (${(result.duration_ms / 1000).toFixed(1)} s).\n${verdict}`,
  );

  const analysis = await getAnalysis(result.id);
  renderAnalysis(analysis);
  resultEl.innerHTML = "";
  if (mode === "read_aloud" && textId) {
    renderReading(resultEl, await getReading(result.id), analysis);
  } else if (mode === "spontaneous") {
    renderSpeaking(resultEl, await getSpeaking(result.id));
  }
  await refreshSessions();
}

function cancelModeB(): void {
  clearCountdown();
  if (mic) {
    closeMic(mic);
    mic = null;
  }
  phase = "idle";
  recordBtn.textContent = "Record";
  recordBtn.classList.remove("recording");
  setStatus("Cancelled.");
}

recordBtn.addEventListener("click", () => {
  if (phase === "prep") {
    cancelModeB();
    return;
  }
  if (phase === "recording") {
    stopRecording().catch((err: unknown) =>
      setStatus(`<span class="warn">${String(err)}</span>`),
    );
    return;
  }
  if (currentMode() === "spontaneous") {
    beginModeB();
  } else {
    startCapture()
      .then(() => setStatus("Recording…"))
      .catch((err: unknown) => setStatus(`<span class="warn">${String(err)}</span>`));
  }
});
modeSelect.addEventListener("change", updateModeUi);
textSelect.addEventListener("change", updateModeUi);

textForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const data = new FormData(textForm);
  createText(
    String(data.get("title") ?? ""),
    String(data.get("body") ?? ""),
    String(data.get("difficulty") ?? "") || null,
  )
    .then(() => {
      textForm.reset();
      return refreshTexts();
    })
    .catch((err: unknown) => setStatus(`<span class="warn">${String(err)}</span>`));
});

promptForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const data = new FormData(promptForm);
  createPrompt(
    String(data.get("title") ?? ""),
    String(data.get("body") ?? ""),
    String(data.get("difficulty") ?? "") || null,
  )
    .then(() => {
      promptForm.reset();
      return refreshPrompts();
    })
    .catch((err: unknown) => setStatus(`<span class="warn">${String(err)}</span>`));
});

refreshTexts().catch(() => undefined);
refreshPrompts().catch(() => undefined);
refreshSessions().catch((err: unknown) => setStatus(`<span class="warn">${String(err)}</span>`));

// --- Trends (M6): one mode at a time, never a combined view ---
import { getTrends, renderTrends } from "./trends";

const trendsEl = document.querySelector<HTMLDivElement>("#trends")!;
const trendThreshold = document.querySelector<HTMLInputElement>("#trend-threshold")!;
let trendMode: Mode = "read_aloud";

function loadTrends(): void {
  const t = trendThreshold.value === "" ? undefined : Number(trendThreshold.value);
  getTrends(trendMode, t)
    .then((r) => renderTrends(trendsEl, r))
    .catch((err: unknown) => {
      trendsEl.innerHTML = `<span class="warn">${String(err)}</span>`;
    });
}

for (const btn of document.querySelectorAll<HTMLButtonElement>("#trend-a, #trend-b")) {
  btn.addEventListener("click", () => {
    trendMode = btn.dataset.mode as Mode;
    loadTrends();
  });
}
trendThreshold.addEventListener("change", loadTrends);
loadTrends();
