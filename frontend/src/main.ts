import { pronunciationErrorMessage } from "./pronunciationError";
import { staticTranslator, t } from "./i18n";
import { stopPlayback } from "./wordPlayback";
import "./styles.css";
import {
  assessPronunciation,
  createPrompt,
  createSessionWithText,
  createSpontaneousSession,
  createText,
  getAnalysis,
  getReading,
  getSession,
  getSavedPronunciation,
  getSpeaking,
  listPrompts,
  listSessions,
  listTexts,
  uploadRecording,
  type AnalysisResult,
  type DrillMode,
  type Language,
  type Mode,
  type TextItem,
  type ReadingResult,
  type SpeakingResult,
  type PronunciationResult,
} from "./api";
import { closeMic, openMic, type MicCapture } from "./capture";
import { PcmRecorder } from "./recorder";
import { renderReading } from "./reading";
import { renderPronunciation, renderSpeaking } from "./speaking";
import { getTrends, renderTrends } from "./trends";
import { initGame } from "./game";
import { initRehearsal } from "./rehearsal";
import { initJurix } from "./jurix";
import { parseJurixHash } from "./jurixItems";

const el = <T extends HTMLElement = HTMLElement>(id: string) =>
  document.getElementById(id) as T;
const recordBtn = el<HTMLButtonElement>("record");
const textSelect = el<HTMLSelectElement>("text-select");
const promptSelect = el<HTMLSelectElement>("prompt-select");
const prepInput = el<HTMLInputElement>("prep-seconds");
const recordInput = el<HTMLInputElement>("record-seconds");
const analysisEl = el("analysis");
const languageSelect = el<HTMLSelectElement>("language-select");
const recorder = new PcmRecorder();
const game = initGame(() => language);
const rehearsal = initRehearsal();
const jurix = initJurix();
/** The JURIX hash on screen, so a refused departure can put it back. */
let jurixHash = "#jurix";
let mode: DrillMode = "read_aloud";
let language: Language = (localStorage.getItem("loquor-language") as Language) || "en";
let phase: "idle" | "prep" | "access" | "recording" | "processing" = "idle";
let texts: TextItem[] = [];
let prompts: TextItem[] = [];
let mic: MicCapture | null = null;
let timer: number | undefined;
let attempt: {
  mode: DrillMode;
  textId: number | null;
  promptId: number | null;
  seconds: number;
} | null = null;
let trendMode: Mode = "read_aloud";
let trendRequest = 0;

let lastPractice: {
  id: number;
  language: Language;
  analysis: AnalysisResult;
  reading?: ReadingResult;
  speaking?: SpeakingResult;
  pronunciation?: PronunciationResult;
} | null = null;

function renderPractice(): void {
  if (!lastPractice) return;
  const { id, analysis, reading, speaking, pronunciation } = lastPractice;
  renderAnalysis(analysis);
  const output = el("result");
  if (reading) renderReading(output, reading, analysis);
  if (speaking) {
    renderSpeaking(output, speaking, lastPractice.language);
    bindPronunciationButton(output, id);
    if (pronunciation)
      renderPronunciation(output.querySelector<HTMLElement>("#pronunciation-result")!, pronunciation, id);
  }
}

const translateStatic = staticTranslator(document.body);

function applyLanguage(): void {
  document.documentElement.lang = language;
  document.title = language === "fr" ? "Loquor — tableau de pratique" : "Loquor — speaking dashboard";
  languageSelect.value = language;
  translateStatic(language);
  updateModeUi();
}

function status(message: string, error = false): void {
  el("status").textContent = message;
  el("status").classList.toggle("warn", error);
}
function clearTimer(): void {
  window.clearInterval(timer);
  timer = undefined;
}
function clock(seconds: number): void {
  el("elapsed").textContent = `${Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0")}:${(seconds % 60).toString().padStart(2, "0")}`;
}
function updateControls(): void {
  document.body.dataset.phase = phase;
  const busy = phase !== "idle";
  for (const control of document.querySelectorAll<
    | HTMLButtonElement
    | HTMLInputElement
    | HTMLSelectElement
    | HTMLTextAreaElement
  >(
    "#language-select, [id^=mode-][data-mode], #text-select, #prompt-select, #timer-config input, .library-card input, .library-card textarea, .library-card button",
  ))
    control.disabled = busy;
  recordBtn.disabled =
    phase === "access" ||
    phase === "processing" ||
    (phase === "idle" && mode === "read_aloud" && !textSelect.value);
  recordBtn.textContent =
    phase === "prep"
      ? t("Cancel preparation")
      : phase === "recording"
        ? t("Stop recording")
        : phase === "access"
          ? t("Opening microphone…")
          : phase === "processing"
            ? t("Analysing…")
            : mode === "read_aloud"
              ? t("Start reading")
              : t("Start speaking");
  recordBtn.classList.toggle("recording", phase === "recording");
  el("recording-label").textContent = {
    idle: t("Ready when you are"),
    prep: t("Time to gather your thoughts"),
    access: t("Waiting for your microphone"),
    recording: t("Recording your voice"),
    processing: t("Listening to the details"),
  }[phase];
  el("result").setAttribute("aria-busy", String(phase === "processing"));
}
function updateModeUi(): void {
  const french = language === "fr";
  const reading = mode === "read_aloud";
  for (const btn of document.querySelectorAll<HTMLButtonElement>(
    "[id^=mode-][data-mode]",
  ))
    btn.setAttribute("aria-pressed", String(btn.dataset.mode === mode));
  el("reading-picker").hidden = !reading;
  el("speaking-picker").hidden = reading;
  el("timer-config").hidden = reading;
  const item = reading
    ? texts.find((t) => t.id === Number(textSelect.value))
    : prompts.find((p) => p.id === Number(promptSelect.value));
  el("reference").textContent =
    item?.body ??
    (reading
      ? ""
      : french
        ? "Parlez du sujet de votre choix. Prenez un moment pour réfléchir, puis exprimez vos idées."
        : "Speak about a topic of your choice. Take a moment to think, then let your ideas unfold.");
  el("reference").hidden = reading && !item;
  el("empty-reading").hidden = !reading || !!item;
  el("passage-title").textContent =
    item?.title ??
    (reading
      ? french ? "Un texte pour votre prochaine lecture" : "A place for your next read"
      : french ? "À quoi pensez-vous ?" : "What’s on your mind?");
  el("passage-label").textContent = reading
    ? french ? "Votre texte" : "Your reading passage"
    : french ? "Votre sujet" : "Your speaking prompt";
  el("word-count").textContent = item
    ? `${item.body.trim().split(/\s+/).length} ${t("words")}`
    : "";
  el("mode-hint").textContent = reading
    ? french ? "Partez des mots et faites-les vôtres." : "Start with the words. Make them your own."
    : french ? "Un moment pour réfléchir, puis vous exprimer." : "A moment to think. A little room to speak.";
  el("session-title").textContent = reading
    ? french ? "Un texte à la fois." : "One passage at a time."
    : french ? "Laissez vos idées s’exprimer." : "Let your thoughts flow.";
  el("session-description").textContent = reading
    ? french ? "Lisez le texte à voix haute. Nous vous aiderons à entendre les détails." : "Read the text aloud. We’ll help you hear the details."
    : french ? "Rassemblez vos idées, puis parlez pendant le temps imparti." : "Gather your ideas, then speak against the clock.";
  el("sheet-tip").textContent = reading
    ? french ? "Lisez à votre rythme. Les pauses font partie de l’entraînement." : "Read at your own pace. Pauses are part of the practice."
    : french ? "Exprimez vos idées, une pensée à la fois." : "Focus on expressing your ideas, one thought at a time.";
  el("mode-reading").textContent = french ? "Lecture à voix haute" : t("Read aloud");
  el("mode-speaking").textContent = french ? "Expression spontanée" : t("Spontaneous");
  updateControls();
}
async function refreshTexts(
  selected = Number(textSelect.value),
): Promise<void> {
  texts = await listTexts(language);
  textSelect.replaceChildren(
    ...texts.map((t) => new Option(t.title, String(t.id))),
  );
  if (!texts.length) textSelect.add(new Option(t("No texts yet"), ""));
  if (texts.some((t) => t.id === selected)) textSelect.value = String(selected);
  updateModeUi();
}
async function refreshPrompts(
  selected = Number(promptSelect.value),
): Promise<void> {
  prompts = await listPrompts(language);
  promptSelect.replaceChildren(
    new Option(t("Free speaking — no prompt"), ""),
    ...prompts.map((p) => new Option(p.title, String(p.id))),
  );
  if (prompts.some((p) => p.id === selected))
    promptSelect.value = String(selected);
  updateModeUi();
}
async function refreshSessions(): Promise<void> {
  const sessions = await listSessions();
  const body = el<HTMLTableElement>("sessions").tBodies[0];
  body.replaceChildren();
  for (const s of sessions) {
    const row = body.insertRow();
    row.className = "session-row";
    row.tabIndex = 0;
    row.dataset.sessionId = String(s.id);
    const open = () => {
      window.location.hash = s.mode === "dialogue" ? `report=${s.id}` : `session=${s.id}`;
    };
    row.addEventListener("click", open);
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
    for (const value of [
      `#${s.id}`,
      t(s.language === "fr" ? "French" : "English"),
      t(MODE_LABELS[s.mode]),
      `${s.pause_threshold_ms} ms`,
      new Date(s.created_at).toLocaleString(language === "fr" ? "fr-FR" : "en-US", {
        dateStyle: "medium",
        timeStyle: "short",
      }),
    ])
      row.insertCell().textContent = value;
  }
  if (!sessions.length) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = 5;
    cell.textContent = t("Your completed practice sessions will appear here.");
  }
}

const MODE_LABELS: Record<Mode, string> = {
  read_aloud: "Read aloud",
  spontaneous: "Spontaneous",
  dialogue: "Game",
};

function showDashboard(): void {
  game.hide();
  rehearsal.hide();
  jurix.hide();
  el("practice").hidden = false;
  el("library").hidden = false;
  el("session-page").hidden = true;
}

function bindPronunciationButton(
  container: HTMLElement,
  recordingId: number,
): void {
  const french = language === "fr";
  const button = container.querySelector<HTMLButtonElement>(
    "#assess-pronunciation",
  );
  if (!button) return;
  button.addEventListener("click", async () => {
    const output = container.querySelector<HTMLElement>(
      "#pronunciation-result",
    );
    if (!output) return;
    button.disabled = true;
    output.classList.remove("warn");
    button.textContent = french ? "Chargement du modèle local…" : "Loading local model…";
    try {
      const assessment = await assessPronunciation(recordingId);
      if (lastPractice?.id === recordingId) lastPractice.pronunciation = assessment;
      renderPronunciation(output, assessment, recordingId);
      button.textContent = french ? "Comparer à nouveau" : "Score words again";
    } catch (error) {
      const message = pronunciationErrorMessage(error);
      output.textContent = `${french ? "Comparaison impossible" : "Pronunciation assessment could not be completed"}: ${message}`;
      output.classList.add("warn");
      button.textContent = french ? "Réessayer" : "Try scoring again";
    } finally {
      button.disabled = false;
    }
  });
}

async function openSession(sessionId: number): Promise<void> {
  stopPlayback();
  showDashboard();
  el("practice").hidden = true;
  el("library").hidden = true;
  const page = el("session-page");
  page.hidden = false;
  const detail = await getSession(sessionId);
  if (detail.mode === "dialogue") {
    // A game session has no drill view; its report lives in the game.
    window.location.hash = `report=${detail.id}`;
    return;
  }
  el("session-page-title").textContent = `Session #${detail.id}`;
  el("session-page-meta").textContent =
    `${t(detail.language === "fr" ? "French" : "English")} · ${t(MODE_LABELS[detail.mode])} · ${new Date(detail.created_at).toLocaleString(language === "fr" ? "fr-FR" : "en-US", { dateStyle: "medium", timeStyle: "short" })}${detail.duration_ms ? ` · ${(detail.duration_ms / 1000).toFixed(1)} s` : ""}`;
  el("session-page-status").textContent = detail.recording_id
    ? t("Analysed")
    : t("No recording");
  const result = el("session-result");
  result.replaceChildren();
  if (!detail.recording_id) {
    result.textContent = t("This session has no recording yet.");
    return;
  }
  const analysis = await getAnalysis(detail.recording_id);
  renderAnalysis(analysis);
  const pageAnalysis = el("session-analysis");
  pageAnalysis.innerHTML = analysisEl.innerHTML;
  el("session-acoustic-details").hidden = false;
  if (detail.mode === "read_aloud") {
    renderReading(result, await getReading(detail.recording_id), analysis);
  } else {
    renderSpeaking(result, await getSpeaking(detail.recording_id), detail.language);
    bindPronunciationButton(result, detail.recording_id);
    const saved = await getSavedPronunciation(detail.recording_id);
    if (saved) {
      const pronunciation = result.querySelector<HTMLElement>("#pronunciation-result");
      if (pronunciation) renderPronunciation(pronunciation, saved, detail.recording_id);
    }
  }
}

function handleLocation(): void {
  const hash = window.location.hash;
  // Leaving the rehearsal mid-take ends it: ask first, and stay if the answer is no.
  const toRehearsal =
    hash === "#rehearsal" || hash === "#rehearsal-script" || /^#rehearsal-report=\d+$/.test(hash);
  if (!toRehearsal && rehearsal.isBusy() && !confirm("Encerrar o ensaio em andamento?")) {
    location.hash = "#rehearsal";
    return;
  }
  // Leaving JURIX mid-take loses the recording: ask first, and stay if the answer is no.
  if (jurix.isBusy() && hash !== jurixHash) {
    if (!confirm("Discard the recording in progress?")) {
      location.hash = jurixHash;
      return;
    }
    jurix.hide();
  }
  const jurixTarget = parseJurixHash(hash);
  if (jurixTarget) {
    for (const id of ["practice", "library", "session-page"]) el(id).hidden = true;
    game.hide();
    rehearsal.hide();
    jurixHash = hash;
    jurix.show(jurixTarget);
    return;
  }
  // The game is the landing view; the drills live behind #drills (and #practice, #library
  // for existing links and tests).
  const report = hash.match(/^#report=(\d+)$/);
  if (hash === "" || hash === "#" || hash === "#game" || report) {
    for (const id of ["practice", "library", "session-page"]) el(id).hidden = true;
    rehearsal.hide();
    jurix.hide();
    game.show(report ? Number(report[1]) : undefined);
    return;
  }
  if (hash === "#rehearsal-script") {
    for (const id of ["practice", "library", "session-page"]) el(id).hidden = true;
    game.hide();
    jurix.hide();
    rehearsal.show("script");
    return;
  }
  const rehearsalReport = hash.match(/^#rehearsal-report=(\d+)$/);
  if (hash === "#rehearsal" || rehearsalReport) {
    for (const id of ["practice", "library", "session-page"]) el(id).hidden = true;
    game.hide();
    jurix.hide();
    rehearsal.show(rehearsalReport ? Number(rehearsalReport[1]) : undefined);
    return;
  }
  game.hide();
  rehearsal.hide();
  const match = hash.match(/^#session=(\d+)$/);
  if (match)
    void openSession(Number(match[1])).catch(() => {
      showDashboard();
      status(t("Could not open this session. Please try again."), true);
    });
  else showDashboard();
}
async function loadTrends(): Promise<void> {
  const request = ++trendRequest;
  const input = el<HTMLInputElement>("trend-threshold");
  if (!input.reportValidity()) return;
  for (const btn of document.querySelectorAll<HTMLButtonElement>(
    "#trend-a, #trend-b, #trend-c",
  ))
    btn.setAttribute("aria-pressed", String(btn.dataset.mode === trendMode));
  try {
    const result = await getTrends(
      trendMode,
      input.value === "" ? undefined : Number(input.value),
    );
    if (request === trendRequest) renderTrends(el("trends"), result);
  } catch {
    if (request === trendRequest)
      el("trends").textContent =
        t("Progress could not be loaded. Try changing the mode to retry.");
  }
}
async function recover(error: unknown): Promise<void> {
  clearTimer();
  if (mic) {
    closeMic(mic);
    mic = null;
  }
  await recorder.cancel();
  phase = "idle";
  attempt = null;
  updateControls();
  const denied =
    error instanceof DOMException && error.name === "NotAllowedError";
  status(
    denied
      ? t("Microphone access was denied. Allow microphone access in your browser, then try again.")
      : t("We couldn’t finish this attempt. Please try again."),
    true,
  );
}
async function startCapture(): Promise<void> {
  phase = "access";
  updateControls();
  status(t("Allow microphone access to begin."));
  mic = await openMic();
  await recorder.start(mic.stream);
  phase = "recording";
  updateControls();
  status(t("Recording… Read or speak at your own pace."));
  const started = Date.now();
  clock(0);
  timer = window.setInterval(() => {
    const elapsed = Math.floor((Date.now() - started) / 1000);
    clock(elapsed);
    if (attempt?.mode === "spontaneous" && elapsed >= attempt.seconds)
      void stopRecording().catch(recover);
  }, 250);
}
async function begin(): Promise<void> {
  if (mode === "read_aloud" && !textSelect.value) return;
  if (
    mode === "spontaneous" &&
    (!prepInput.reportValidity() || !recordInput.reportValidity())
  )
    return;
  attempt = {
    mode,
    textId: Number(textSelect.value) || null,
    promptId: Number(promptSelect.value) || null,
    seconds: Number(recordInput.value) || 45,
  };
  lastPractice = null;
  el("result").dispatchEvent(new Event("dispose-audio"));
  el("result").replaceChildren();
  analysisEl.replaceChildren();
  el("acoustic-details").hidden = true;
  if (mode === "spontaneous" && Number(prepInput.value) > 0) {
    phase = "prep";
    updateControls();
    const deadline = Date.now() + Number(prepInput.value) * 1000;
    const tick = () => {
      const remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      clock(remaining);
      status(
        `${t("Preparation:")} ${remaining} s. ${t("Your recording will start automatically.")}`,
      );
      if (remaining === 0) {
        clearTimer();
        void startCapture().catch(recover);
      }
    };
    timer = window.setInterval(tick, 250);
    tick();
  } else await startCapture();
}
async function stopRecording(): Promise<void> {
  if (!mic || !attempt || phase !== "recording") return;
  const snapshot = attempt;
  const capture = mic;
  clearTimer();
  phase = "processing";
  updateControls();
  status(t("Uploading & analysing… This can take a moment."));
  const wav = await recorder.stop();
  closeMic(capture);
  mic = null;
  const session =
    snapshot.mode === "read_aloud"
      ? await createSessionWithText(snapshot.mode, snapshot.textId, language)
      : await createSpontaneousSession(snapshot.promptId, language);
  const result = await uploadRecording(session.id, wav, capture.settings);
  const analysis = await getAnalysis(result.id);
  lastPractice = { id: result.id, language, analysis };
  if (snapshot.mode === "read_aloud")
    lastPractice.reading = await getReading(result.id);
  else lastPractice.speaking = await getSpeaking(result.id);
  renderPractice();
  el("acoustic-details").hidden = false;
  phase = "idle";
  attempt = null;
  updateControls();
  const v = result.capture_verification;
  status(
    `${t("Recording")} ${result.id} ${t("stored")} (${(result.duration_ms / 1000).toFixed(1)} s).\n${t(v.ok ? "Capture verified: audio processing disabled." : "Capture settings could not be verified. Check your microphone settings.")}`,
    !v.ok,
  );
  const refreshed = await Promise.allSettled([refreshSessions(), loadTrends()]);
  if (refreshed[0].status === "rejected")
    status(
      t("Recording stored and analysed. Session history could not refresh; reload to try again."),
      true,
    );
}
recordBtn.addEventListener("click", () => {
  if (phase === "prep") {
    clearTimer();
    phase = "idle";
    attempt = null;
    clock(0);
    updateControls();
    status(t("Preparation cancelled. Ready when you are."));
  } else if (phase === "recording") void stopRecording().catch(recover);
  else if (phase === "idle") void begin().catch(recover);
});
for (const btn of document.querySelectorAll<HTMLButtonElement>(
  "[id^=mode-][data-mode]",
))
  btn.addEventListener("click", () => {
    if (phase !== "idle") return;
    mode = btn.dataset.mode as DrillMode;
    clock(0);
    updateModeUi();
    lastPractice = null;
    el("result").dispatchEvent(new Event("dispose-audio"));
    el("result").replaceChildren();
    el("acoustic-details").hidden = true;
    status(
      mode === "read_aloud" && !textSelect.value
        ? t("Choose a text to begin.")
        : t("Ready when you are."),
    );
  });
textSelect.addEventListener("change", updateModeUi);
promptSelect.addEventListener("change", updateModeUi);
for (const kind of ["text", "prompt"] as const) {
  const form = el<HTMLFormElement>(`${kind}-form`);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (phase !== "idle") return;
    const data = new FormData(form);
    const title = String(data.get("title") ?? "").trim(),
      body = String(data.get("body") ?? "").trim();
    if (!title || !body) {
      status(t("Please enter a title and some text."), true);
      return;
    }
    const submit = form.querySelector<HTMLButtonElement>("button")!;
    submit.disabled = true;
    try {
      const created = await (kind === "text" ? createText : createPrompt)(
        title,
        body,
        String(data.get("difficulty") ?? "").trim() || null,
        language,
      );
      form.reset();
      await (kind === "text"
        ? refreshTexts(created.id)
        : refreshPrompts(created.id));
      if (phase === "idle") {
        mode = kind === "text" ? "read_aloud" : "spontaneous";
        updateModeUi();
        status(
          t(kind === "text" ? "Text added. Ready when you are." : "Prompt added. Ready when you are."),
        );
        el("practice").scrollIntoView();
        recordBtn.focus({ preventScroll: true });
      }
    } catch {
      status(t("Could not save this content. Please try again."), true);
    } finally {
      submit.disabled = phase !== "idle";
    }
  });
}
for (const btn of document.querySelectorAll<HTMLButtonElement>(
  "#trend-a, #trend-b, #trend-c",
))
  btn.addEventListener("click", () => {
    trendMode = btn.dataset.mode as Mode;
    void loadTrends();
  });
el("trend-threshold").addEventListener("change", () => void loadTrends());
languageSelect.addEventListener("change", () => {
  if (phase !== "idle" || game.isBusy()) {
    languageSelect.value = language; // a scene in progress keeps its language
    return;
  }
  language = languageSelect.value as Language;
  localStorage.setItem("loquor-language", language);
  stopPlayback();
  applyLanguage();
  renderPractice();
  handleLocation();
  game.languageChanged();
  void Promise.all([refreshTexts(), refreshPrompts(), refreshSessions(), loadTrends()]).catch(() =>
    status(t("Some data could not be loaded. Check that the local server is running and reload."), true));
  status(language === "fr" ? "Prêt à pratiquer en français." : "Ready to practise in English.");
});
el("back-to-dashboard").addEventListener("click", () => {
  window.location.hash = "#drills";
});
window.addEventListener("hashchange", handleLocation);
applyLanguage();
updateModeUi();
void Promise.allSettled([
  refreshTexts(),
  refreshPrompts(),
  refreshSessions(),
  loadTrends(),
]).then((results) => {
  if (results.some((r) => r.status === "rejected"))
    status(
      t("Some data could not be loaded. Check that the local server is running and reload."),
      true,
    );
  else if (phase === "idle")
    status(
      textSelect.value ? t("Ready when you are.") : t("Choose a text to begin."),
    );
});
handleLocation();
function renderAnalysis(a: AnalysisResult): void {
  const fmt = (v: number | null, digits = 2) =>
    v === null ? "—" : v.toFixed(digits);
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
    <h2>${t("Acoustic analysis")} <small>${t("(pause threshold")} ${a.threshold_ms} ms)</small></h2>
    <table>
      <tr><td>${t("Duration")}</td><td>${(a.duration_ms / 1000).toFixed(1)} s</td></tr>
      <tr><td>${t("Phonation time ratio")}</td><td>${fmt(a.phonation_time_ratio)}</td></tr>
      <tr><td>${t("Articulation rate (acoustic)")}</td>
          <td>${fmt(a.articulation_rate_acoustic, 1)} syll/s
              (${a.syllable_nuclei_count} ${t("nuclei")})</td></tr>
      <tr><td>${t("Pauses")}</td><td>${a.pause_stats.count}
          (${fmt(a.pause_stats.per_minute, 1)}/min)</td></tr>
      <tr><td>${t("Mean / max pause")}</td>
          <td>${fmt(a.pause_stats.mean_ms, 0)} / ${fmt(a.pause_stats.max_ms, 0)} ms</td></tr>
    </table>
    <div class="hist">${bars}</div>`;
}
