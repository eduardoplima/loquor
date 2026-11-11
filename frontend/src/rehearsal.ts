/** The rehearsal view: the script block for the current slide beside the reveal.js deck,
 * one recorded segment per slide (or per part, when a pause splits a slide), uploaded in the
 * background while the talk goes on. Keyboard-driven so the hands stay off the mouse. All
 * copy is Portuguese and lives here, never in i18n.ts. */

import { closeMic, openMic, type MicCapture } from "./capture";
import { PcmRecorder } from "./recorder";
import {
  abandonRehearsal,
  BLOCK_BREAKING_LINE,
  blockBreakingLine,
  createRehearsal,
  finishRehearsal,
  getRehearsalReport,
  getScript,
  isRetryableUpload,
  listRehearsals,
  normalizeScriptText,
  reanalyzeSegment,
  retryFeedback,
  saveEdit,
  saveScriptSlide,
  uploadSegment,
  type RehearsalReport,
  type Script,
} from "./rehearsalApi";
import { clearRehearsalReport, formatClock, renderRehearsalReport, sessionRowHtml } from "./rehearsalReport";
import {
  initialRehearsalState,
  transition,
  type RehearsalEvent,
  type RehearsalState,
} from "./rehearsalPhase";
import { DECK_URL, deckAvailable, showDeckSlide } from "./rehearsalDeck";
import { renderScriptReview } from "./rehearsalScriptView";
import { escapeHtml } from "./ui";
import { UploadQueue, type QueueItem } from "./uploadQueue";

const PAUSE_THRESHOLD_MS = 250;
const CLOCK_TICK_MS = 500;
const ESC_WINDOW_MS = 2000;

export interface RehearsalViewHandle {
  /** Show the rehearsal; with a session id, that session's report; with "script", the
   * script review page. */
  show(target?: number | "script"): void;
  hide(): void;
  isBusy(): boolean;
}

const REPORT_POLL_MS = 2000;
const REPORT_MAX_FAILURES = 10; // consecutive failed polls before giving up
const now = () => Math.round(performance.now());

function message(error: unknown): string {
  return error instanceof Error && error.message ? error.message : String(error);
}

export function initRehearsal(): RehearsalViewHandle {
  const el = <T extends HTMLElement = HTMLElement>(id: string) =>
    document.getElementById(id) as T;
  const section = el("rehearsal");
  const setupEl = el("rehearsal-setup");
  const takeEl = el("rehearsal-take");
  const scriptEl = el("rehearsal-script-pane");
  const deck = el<HTMLIFrameElement>("rehearsal-deck");
  const deckNote = el("rehearsal-deck-note");
  const progressEl = el("rehearsal-progress");
  const clockEl = el("rehearsal-clock");
  const statusEl = el("rehearsal-status");
  const startBtn = el<HTMLButtonElement>("rehearsal-start");
  const finishBtn = el<HTMLButtonElement>("rehearsal-finish");
  const resumeBtn = el<HTMLButtonElement>("rehearsal-resume");
  const retryBtn = el<HTMLButtonElement>("rehearsal-retry");
  const controlsEl = el("rehearsal-controls");
  const reportEl = el("rehearsal-report");
  const reviewEl = el("rehearsal-script-review");
  const reviewLink = el("rehearsal-review");
  const summaryEl = document.createElement("p");
  summaryEl.id = "rehearsal-summary";
  summaryEl.className = "muted";
  const sessionsEl = document.createElement("ul");
  sessionsEl.id = "rehearsal-sessions";
  sessionsEl.className = "rehearsal-sessions";
  // The links under the summary.
  setupEl.append(summaryEl, el("rehearsal-download"), sessionsEl);

  const recorder = new PcmRecorder();
  let state: RehearsalState = initialRehearsalState;
  let script: Script | null = null;
  let mic: MicCapture | null = null;
  let micRequest: Promise<MicCapture> | null = null;
  /** Bumped by releaseMic(): a request issued before it closes its stream when it lands. */
  let micEpoch = 0;
  let sessionId: number | null = null;
  let queue: UploadQueue<QueueItem> | null = null;
  /** The current slide's script in a textarea, while paused; null once resumed. */
  let editor: HTMLTextAreaElement | null = null;
  /** Bumped by hide(): async work started before it must not touch the view after. */
  let generation = 0;
  let loading = false;
  let starting = false;
  let completing = false;
  let viewingReport = false;
  let viewingScript = false;
  let review: { dispose(): void } | null = null;
  let pollTimer: number | undefined;
  let reportRun = 0; // bumped to drop a stale report fetch or poll
  let reportFailures = 0; // consecutive failed fetches of the report on screen

  // Elapsed recording time: the sum of closed stretches plus the open one.
  let elapsedMs = 0;
  let runningSince: number | null = null;
  let clockTimer: number | undefined;
  let partStartedMs: number | null = null;

  // Deck: whether it exists, and whether the iframe has loaded and can take commands.
  let hasDeck = false;
  let deckLoaded = false;

  // Status line pieces.
  let notice = "";
  let noticeError = false;
  let uploadText = "";
  let captureText = "";
  let captureShown = false;
  let escArmedAt: number | null = null;
  let escTimer: number | undefined;
  let skipFailed = false;

  function say(text: string, error = false): void {
    notice = text;
    noticeError = error;
    renderStatus();
  }

  function renderStatus(): void {
    statusEl.textContent = [notice, captureText, uploadText].filter(Boolean).join(" · ");
    statusEl.classList.toggle("error", noticeError || uploadText.startsWith("falhou"));
  }

  /** Read after a dispatch, where TypeScript's narrowing of `state.phase` is stale. */
  const phaseNow = () => state.phase;

  function dispatch(event: RehearsalEvent): boolean {
    const next = transition(state, event);
    const changed = next !== state;
    state = next;
    render();
    return changed;
  }

  function render(): void {
    const { phase } = state;
    section.dataset.phase = phase;
    reportEl.hidden = !viewingReport;
    reviewEl.hidden = !viewingScript;
    reviewLink.hidden = busy(); // in the header: setup, report and sessions list, never a take
    const away = viewingReport || viewingScript; // the take's parts stay out of sight
    setupEl.hidden = away || phase !== "ready";
    takeEl.hidden = away || phase === "idle" || phase === "done";
    controlsEl.hidden = away;
    progressEl.hidden = away;
    clockEl.hidden = away;
    startBtn.disabled = phase !== "ready" || starting;
    startBtn.textContent = starting ? "Preparando…" : "Começar";
    const halted = phase === "paused" || phase === "editing";
    finishBtn.hidden = !(phase === "recording" || halted || (phase === "finishing" && skipFailed));
    finishBtn.textContent = phase === "finishing" ? "Encerrar sem os trechos" : "Encerrar";
    finishBtn.disabled = phase === "finishing" && completing;
    resumeBtn.hidden = away || !halted;
    retryBtn.hidden = !(phase === "finishing" && !completing);
    retryBtn.disabled = completing;
    if (script && state.slide > 0) {
      const slide = script.slides[state.slide - 1];
      const part = state.part > 1 ? ` · parte ${state.part}` : "";
      progressEl.textContent = `S${slide.n} de ${script.slides.length} · alvo ${formatClock(slide.target_s)}${part}`;
    } else progressEl.textContent = script ? `${script.slides.length} slides` : "";
    renderClock();
  }

  // --- clock -------------------------------------------------------------------------------

  function currentElapsed(): number {
    return elapsedMs + (runningSince === null ? 0 : performance.now() - runningSince);
  }

  function renderClock(): void {
    clockEl.textContent = formatClock(Math.floor(currentElapsed() / 1000));
  }

  function startClock(): void {
    runningSince = performance.now();
    window.clearInterval(clockTimer);
    clockTimer = window.setInterval(renderClock, CLOCK_TICK_MS);
    renderClock();
  }

  function stopClock(): void {
    elapsedMs = currentElapsed();
    runningSince = null;
    window.clearInterval(clockTimer);
    clockTimer = undefined;
    renderClock();
  }

  // --- script and deck ---------------------------------------------------------------------

  function showSlide(n: number): void {
    if (!script) return;
    const slide = script.slides[n - 1];
    const paragraphs = slide.text
      .split(/\n\s*\n/)
      .map((p) => `<p>${escapeHtml(p.trim()).replace(/\n/g, "<br>")}</p>`)
      .join("");
    editor = null;
    scriptEl.innerHTML = `<h2>S${slide.n} — ${escapeHtml(slide.title)}</h2>${paragraphs}`;
    scriptEl.scrollTop = 0;
    driveDeck(n);
  }

  function driveDeck(n: number): void {
    if (!hasDeck || !deckLoaded) return;
    showDeckSlide(deck, n);
  }

  async function setupDeck(run: number): Promise<void> {
    if (hasDeck) return;
    const ok = await deckAvailable();
    if (run !== generation) return;
    hasDeck = ok;
    deck.hidden = !ok;
    deckNote.hidden = ok;
    if (!ok) {
      deckNote.textContent =
        "Apresentação não configurada (LOQUOR_REHEARSAL_DECK): só o roteiro.";
      return;
    }
    deckLoaded = false;
    deck.src = DECK_URL;
  }

  deck.addEventListener("load", () => {
    if (!hasDeck) return;
    deckLoaded = true;
    driveDeck(Math.max(state.slide, 1));
  });

  // --- report and sessions list ------------------------------------------------------------

  function stopPolling(): void {
    window.clearTimeout(pollTimer);
    pollTimer = undefined;
  }

  /** Fetches and renders the report; keeps polling while analysis or feedback is pending.
   * A failed fetch leaves the last report on screen and tries again, up to a limit; a 4xx
   * (no such session) would only repeat, so it stops at once. */
  async function showReport(id: number, run: number): Promise<void> {
    stopPolling();
    let report: RehearsalReport;
    try {
      report = await getRehearsalReport(id);
    } catch (error) {
      if (run !== reportRun) return;
      reportFailures += 1;
      const retry = isRetryableUpload(error) && reportFailures < REPORT_MAX_FAILURES;
      say(`Relatório indisponível: ${message(error)}${retry ? " (tentando de novo…)" : ""}`, true);
      if (retry) pollTimer = window.setTimeout(() => void showReport(id, run), REPORT_POLL_MS);
      return;
    }
    if (run !== reportRun) return;
    reportFailures = 0;
    say("");
    renderRehearsalReport(reportEl, report, {
      retryFeedback: () => {
        void retryFeedback(id)
          .then(() => showReport(id, run))
          .catch((error) => {
            if (run === reportRun) say(`Não foi possível tentar de novo: ${message(error)}`, true);
          });
      },
      reanalyze: (segmentId) => {
        void reanalyzeSegment(id, segmentId)
          .then(() => showReport(id, run)) // pending again: the report polls until it is done
          .catch((error) => {
            if (run === reportRun) say(`Não foi possível reprocessar: ${message(error)}`, true);
          });
      },
    });
    if (report.analysis_pending > 0 || report.feedback_status === "pending")
      pollTimer = window.setTimeout(() => void showReport(id, run), REPORT_POLL_MS);
  }

  function renderSummary(): void {
    summaryEl.textContent = script
      ? `${script.slides.length} slides · ⏱ ${formatClock(script.total_target_s)} · ${script.checkpoints.length} checkpoints`
      : "";
  }

  async function refreshSessions(): Promise<void> {
    const run = generation;
    try {
      const rows = await listRehearsals();
      if (run !== generation) return;
      sessionsEl.innerHTML = rows.length
        ? rows.map((r) => sessionRowHtml(r, script ? script.slides.length : null)).join("")
        : "<li>Nenhum ensaio ainda.</li>";
    } catch {
      if (run === generation) sessionsEl.innerHTML = "<li>Não foi possível listar os ensaios.</li>";
    }
  }

  // --- loading -----------------------------------------------------------------------------

  async function load(): Promise<void> {
    if (loading) return;
    loading = true;
    const run = generation;
    say("Carregando o roteiro…");
    try {
      const loaded = await getScript();
      if (run !== generation) return;
      script = loaded;
    } catch (error) {
      if (run !== generation) return;
      const text = message(error);
      say(
        text.includes("LOQUOR_REHEARSAL_SCRIPT")
          ? `Roteiro indisponível: ${text}`
          : `Roteiro indisponível: ${text} (verifique LOQUOR_REHEARSAL_SCRIPT).`,
        true,
      );
      return;
    } finally {
      loading = false;
    }
    renderSummary();
    void refreshSessions();
    dispatch({ type: "LOADED", totalSlides: script.slides.length });
    showSlide(1);
    void setupDeck(run);
    say("");
    await acquireMic(run);
  }

  /** Opens the mic if it is not open yet. Returns false (with the reason on screen) if not. */
  async function acquireMic(run: number): Promise<boolean> {
    if (mic) return true;
    say("Aguardando o microfone…");
    let opened: MicCapture;
    try {
      opened = await requestMic();
      if (run !== generation) return false;
    } catch (error) {
      if (run !== generation) return false;
      const denied = error instanceof DOMException && error.name === "NotAllowedError";
      say(
        denied
          ? "Acesso ao microfone negado. Permita o microfone no navegador e tente de novo."
          : `Microfone indisponível: ${message(error)}`,
        true,
      );
      return false;
    }
    const s = opened.settings;
    const processing = [
      s.echoCancellation && "cancelamento de eco",
      s.noiseSuppression && "supressão de ruído",
      s.autoGainControl && "controle automático de ganho",
    ].filter(Boolean);
    say(
      processing.length
        ? `O navegador manteve ${processing.join(", ")}: as pausas podem sair imprecisas.`
        : "Microfone pronto. Espaço para começar.",
      processing.length > 0,
    );
    return true;
  }

  // --- the take ----------------------------------------------------------------------------

  function makeQueue(id: number, settings: MediaTrackSettings): UploadQueue<QueueItem> {
    const opts = { isRetryable: isRetryableUpload };
    const q = new UploadQueue<QueueItem>(async (item) => {
      if (item.kind === "edit") {
        await saveEdit(id, {
          slide_n: item.slide,
          part: item.part,
          elapsed_ms: item.elapsedMs,
          text: item.text,
        });
        return;
      }
      const receipt = await uploadSegment(id, item.blob, settings, {
        slide_n: item.slide,
        part: item.part,
        client_started_ms: item.startedMs,
        client_ended_ms: item.endedMs,
      });
      if (receipt && !captureShown && q === queue) {
        captureShown = true;
        const v = receipt.capture_verification;
        if (!v.ok) {
          captureText = `Captura não verificada: ${v.problems.join("; ")}`;
          renderStatus();
        }
      }
    }, opts);
    q.onStatus = (pending, failed, lastError) => {
      if (q !== queue) return;
      const failedText = lastError ? `falhou ${failed}: ${lastError}` : `falhou ${failed}`;
      uploadText = [pending > 0 && `enviando ${pending}`, failed > 0 && failedText]
        .filter(Boolean)
        .join(" · ");
      renderStatus();
    };
    return q;
  }

  async function start(): Promise<void> {
    if (state.phase !== "ready" || starting) return;
    starting = true;
    render();
    const run = generation;
    let created: number | null = null;
    try {
      if (!(await acquireMic(run)) || !mic) return;
      const session = await createRehearsal(PAUSE_THRESHOLD_MS);
      created = session.id;
      if (run !== generation) {
        void abandonRehearsal(session.id).catch(() => {});
        return;
      }
      await recorder.start(mic.stream);
      if (run !== generation) {
        void abandonRehearsal(session.id).catch(() => {});
        return;
      }
      sessionId = session.id;
      script = session.script; // the session's frozen copy is what the report measures against
      queue = makeQueue(session.id, mic.settings);
      captureShown = false;
      captureText = "";
      uploadText = "";
      elapsedMs = 0;
      partStartedMs = now();
      startClock();
      starting = false;
      // Count slides from the frozen copy the server stored, not the script loaded earlier.
      dispatch({ type: "RESET" });
      dispatch({ type: "LOADED", totalSlides: session.script.slides.length });
      dispatch({ type: "START" });
      showSlide(1);
      say("Gravando.");
    } catch (error) {
      if (created !== null) void abandonRehearsal(created).catch(() => {});
      await recorder.cancel();
      if (run === generation) say(`Não foi possível começar: ${message(error)}`, true);
    } finally {
      starting = false;
      if (run === generation) render();
    }
  }

  /** Closes the current part: its audio goes to the upload queue. */
  function cutAndPush(): void {
    if (!queue) return;
    const blob = recorder.cut();
    queue.push({
      kind: "segment",
      slide: state.slide,
      part: state.part,
      blob,
      startedMs: partStartedMs,
      endedMs: now(),
    });
    partStartedMs = null;
  }

  function next(): void {
    if (state.phase !== "recording") return;
    cutAndPush();
    dispatch({ type: "NEXT" });
    if (phaseNow() === "finishing") {
      stopClock();
      void complete();
      return;
    }
    partStartedMs = now();
    showSlide(state.slide);
  }

  function pause(): void {
    if (state.phase !== "recording") return;
    cutAndPush();
    stopClock();
    dispatch({ type: "PAUSE" });
    openEditor();
  }

  /** Replaces the slide's rendered text with a textarea holding it, focused, caret at the end. */
  function openEditor(): void {
    if (!script || state.phase !== "paused") return;
    const slide = script.slides[state.slide - 1];
    const h2 = document.createElement("h2");
    h2.textContent = `S${slide.n} — ${slide.title}`;
    const textarea = document.createElement("textarea");
    textarea.id = "rehearsal-editor";
    textarea.className = "rehearsal-editor";
    textarea.lang = "pt-BR";
    textarea.spellcheck = false;
    textarea.value = slide.text;
    textarea.addEventListener("keydown", (event) => {
      if (event.repeat && (event.key === " " || event.code === "Space")) {
        event.preventDefault(); // a Space held down to pause must not type spaces
        return;
      }
      if (event.key !== "Escape") return; // everything else is typing
      event.stopPropagation(); // not an Esc towards finishing the take
      event.preventDefault();
      closeEditor();
    });
    textarea.addEventListener("focus", () => {
      if (editor !== textarea || state.phase !== "paused") return;
      dispatch({ type: "EDIT" }); // clicked back into the text
      say("Pausado · editando. Esc sai da edição.");
    });
    scriptEl.replaceChildren(h2, textarea);
    scriptEl.scrollTop = 0;
    editor = textarea;
    textarea.focus();
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    dispatch({ type: "EDIT" }); // in case focus() did not fire (window not focused)
    say("Pausado · editando. Esc sai da edição.");
  }

  /** Leaves the textarea (it stays on screen): a changed, non-blank text is queued as an edit
   * and becomes the slide's text; a blank one is put back. A text the server would refuse
   * keeps the textarea open and focused, phase `editing`: "refused", and the caller stops.
   * Safe with no editor open, and a no-op outside `paused`/`editing` (nothing is queued once
   * the take is finishing). */
  function closeEditor(): "closed" | "blank" | "refused" {
    const textarea = editor;
    if (!textarea || !script) return "closed";
    if (state.phase !== "paused" && state.phase !== "editing") return "closed";
    const slide = script.slides[state.slide - 1];
    if (blockBreakingLine(textarea.value)) { // the raw text, as the server checks it
      textarea.focus(); // back to `editing` through the focus listener, if it had left
      if (phaseNow() === "paused") dispatch({ type: "EDIT" });
      say(BLOCK_BREAKING_LINE, true);
      return "refused";
    }
    const text = normalizeScriptText(textarea.value); // as the server will store it
    const blank = text === "";
    if (blank) textarea.value = slide.text;
    else if (text !== slide.text && queue) {
      queue.push({
        kind: "edit",
        slide: state.slide,
        part: state.part,
        elapsedMs: Math.round(elapsedMs), // the clock is stopped while paused
        text,
      });
      slide.text = text; // already normalised, as the server stores it
    }
    textarea.blur();
    escArmedAt = null; // the Esc that left the edit is not the first of two to finish
    if (state.phase === "editing") dispatch({ type: "EDIT_DONE" });
    say(blank ? "Texto vazio: edição não salva." : "Pausado. Espaço para retomar.", blank);
    return blank ? "blank" : "closed";
  }

  function resume(): void {
    if (state.phase !== "paused" && state.phase !== "editing") return;
    const closed = closeEditor();
    if (closed === "refused") return; // the status line says why; fix the text first
    recorder.cut(); // what the mic heard while paused is dropped
    partStartedMs = now();
    startClock();
    dispatch({ type: "RESUME" });
    showSlide(state.slide); // the rendered (perhaps edited) text replaces the textarea
    say(closed === "blank" ? "Gravando. Texto vazio: edição não salva." : "Gravando.");
  }

  function finish(): void {
    if (state.phase === "editing" || state.phase === "paused") {
      if (closeEditor() === "refused") return; // saves first; a refused text stops the finish
      showSlide(state.slide); // the rendered final text, no live textarea while finishing
    }
    if (state.phase === "recording") cutAndPush();
    if (state.phase !== "recording" && state.phase !== "paused") return;
    stopClock();
    dispatch({ type: "FINISH" });
    void complete();
  }

  /** Sends what is left, closes the session server-side and goes to the report. Repeatable:
   * "Tentar de novo" calls it again after a failure. */
  async function complete(ignoreFailed = false): Promise<void> {
    if (state.phase !== "finishing" || completing || !queue || sessionId === null) return;
    completing = true;
    render();
    const run = generation;
    const id = sessionId;
    let finished = false;
    try {
      say("Enviando os últimos trechos…");
      const { failed } = await queue.drain();
      if (run !== generation) return;
      if (failed.length > 0 && !ignoreFailed) {
        skipFailed = true;
        say(
          failed.length === 1
            ? "1 envio falhou. Tente de novo, ou encerre sem ele."
            : `${failed.length} envios falharam. Tente de novo, ou encerre sem eles.`,
          true,
        );
        return;
      }
      say("Encerrando o ensaio…");
      await finishRehearsal(id);
      finished = run === generation;
    } catch (error) {
      if (run === generation) say(`Não foi possível encerrar: ${message(error)}`, true);
    } finally {
      completing = false;
      if (!finished) {
        // Nothing more will be cut: stop listening now, so a failure (perhaps while the user
        // is on another view) does not leave the mic open and the recorder buffering.
        releaseCapture();
        if (run === generation) render();
      }
    }
    if (!finished) return;
    // Leave "finishing" before any await, so "Tentar de novo" cannot run a second finish.
    skipFailed = false;
    dispatch({ type: "FINISHED" });
    releaseCapture(); // the tail after the last cut is discarded
    if (!section.hidden) location.hash = `#rehearsal-report=${id}`; // not if the user left
  }

  function releaseCapture(): void {
    void recorder.cancel();
    releaseMic();
  }

  function releaseMic(): void {
    micEpoch += 1; // a request still waiting on the permission prompt closes on arrival
    micRequest = null;
    if (mic) closeMic(mic);
    mic = null;
  }

  /** The one getUserMedia request in flight; later callers share it instead of opening a
   * second stream that would overwrite the first and leak it. */
  function requestMic(): Promise<MicCapture> {
    if (micRequest) return micRequest;
    const epoch = micEpoch;
    const request = openMic()
      .then((opened) => {
        if (epoch !== micEpoch) {
          closeMic(opened);
          throw new Error("microfone liberado antes de abrir");
        }
        mic = opened;
        return opened;
      })
      .finally(() => {
        if (micRequest === request) micRequest = null;
      });
    micRequest = request;
    return request;
  }

  /** Back to a blank view; an unfinished session is abandoned (with `keepalive` when the
   * page is going away, so the request outlives it). */
  function reset(keepalive = false): void {
    generation += 1;
    stopPolling();
    const { phase } = state;
    if ((phase === "recording" || phase === "paused" || phase === "editing") && sessionId !== null)
      void abandonRehearsal(sessionId, { keepalive }).catch(() => {});
    if (phase !== "finishing") void recorder.cancel();
    releaseMic();
    window.clearInterval(clockTimer);
    clockTimer = undefined;
    window.clearTimeout(escTimer);
    runningSince = null;
    elapsedMs = 0;
    partStartedMs = null;
    sessionId = null;
    queue = null;
    script = null;
    loading = false;
    starting = false;
    completing = false;
    skipFailed = false;
    escArmedAt = null;
    notice = "";
    noticeError = false;
    uploadText = "";
    captureText = "";
    editor = null; // an unsent edit is lost with the take, as its audio is
    scriptEl.replaceChildren();
    dispatch({ type: "RESET" });
  }

  // --- input -------------------------------------------------------------------------------

  function onEscape(): void {
    if (state.phase !== "recording" && state.phase !== "paused") return;
    const t = performance.now();
    if (escArmedAt !== null && t - escArmedAt <= ESC_WINDOW_MS) {
      escArmedAt = null;
      window.clearTimeout(escTimer);
      finish();
      return;
    }
    escArmedAt = t;
    const before = notice;
    say("Pressione Esc de novo para encerrar");
    window.clearTimeout(escTimer);
    escTimer = window.setTimeout(() => {
      escArmedAt = null;
      if (notice === "Pressione Esc de novo para encerrar") say(before);
    }, ESC_WINDOW_MS);
  }

  function ignoredTarget(target: EventTarget | null): boolean {
    return (
      target instanceof HTMLElement &&
      (target.closest("input, textarea, select") !== null || target.isContentEditable)
    );
  }

  window.addEventListener("keydown", (event) => {
    if (section.hidden || viewingReport || viewingScript || ignoredTarget(event.target)) return;
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === " " || event.code === "Space") {
      event.preventDefault(); // no page scroll, and no click on a focused button
      if (event.repeat) return;
      if (state.phase === "ready") void start();
      else if (state.phase === "recording") pause();
      else if (state.phase === "paused" || state.phase === "editing") resume();
    } else if (event.key === "ArrowRight") {
      if (state.phase !== "recording") return;
      event.preventDefault();
      if (!event.repeat) next();
    } else if (event.key === "Escape") {
      // Editing with the focus elsewhere (the textarea handles its own Esc): leave the edit.
      if (state.phase === "editing") closeEditor();
      else onEscape();
    }
  });
  // A focused button is clicked by Space on keyup; the keydown handler already acted.
  window.addEventListener("keyup", (event) => {
    if (section.hidden || viewingReport || viewingScript || ignoredTarget(event.target)) return;
    if (event.key === " " || event.code === "Space") event.preventDefault();
  });

  const blurred = (action: () => void) => (event: Event) => {
    (event.currentTarget as HTMLElement).blur();
    action();
  };
  startBtn.addEventListener("click", blurred(() => void start()));
  finishBtn.addEventListener(
    "click",
    blurred(() => {
      if (state.phase === "finishing") void complete(true);
      else finish();
    }),
  );
  resumeBtn.addEventListener("click", blurred(resume));
  retryBtn.addEventListener("click", blurred(() => void complete()));
  window.addEventListener("beforeunload", (event) => {
    if (state.phase !== "recording" && state.phase !== "paused" && state.phase !== "editing") return;
    event.preventDefault(); // ask before a reload or close throws the take away
    event.returnValue = "";
  });
  window.addEventListener("pagehide", () => {
    if (state.phase === "recording" || state.phase === "paused" || state.phase === "editing")
      reset(true);
    else releaseMic();
  });

  function busy(): boolean {
    const { phase } = state;
    return phase === "recording" || phase === "paused" || phase === "editing" || phase === "finishing";
  }

  // --- script review -----------------------------------------------------------------------

  function closeReview(): void {
    viewingScript = false;
    review?.dispose();
    review = null;
    reviewEl.replaceChildren();
  }

  async function showReview(run: number): Promise<void> {
    say("Carregando o roteiro…");
    let loaded: Script;
    try {
      loaded = await getScript();
    } catch (error) {
      if (run !== reportRun) return;
      const text = message(error);
      say(
        text.includes("LOQUOR_REHEARSAL_SCRIPT")
          ? `Roteiro indisponível: ${text}`
          : `Roteiro indisponível: ${text} (verifique LOQUOR_REHEARSAL_SCRIPT).`,
        true,
      );
      return;
    }
    const deckOk = await deckAvailable();
    if (run !== reportRun) return;
    say("");
    review = renderScriptReview(reviewEl, loaded, deckOk, { save: saveScriptSlide });
  }

  render();

  return {
    show(target?: number | "script") {
      section.hidden = false;
      if (target === "script") {
        if (busy()) return; // never interrupt a take
        // Nothing to abandon outside a take. Drops a load or mic request in flight, and the
        // way back reloads the script with the texts saved here.
        reset();
        closeReview();
        clearRehearsalReport(reportEl); // its player stops
        viewingReport = false;
        viewingScript = true;
        reportRun += 1;
        render();
        progressEl.textContent = "";
        void showReview(reportRun);
        return;
      }
      closeReview();
      const reportId = target;
      if (reportId !== undefined) {
        if (busy()) return; // never interrupt a take
        viewingReport = true;
        releaseMic();
        uploadText = "";
        captureText = "";
        say("");
        reportRun += 1;
        reportFailures = 0;
        clearRehearsalReport(reportEl);
        render();
        void showReport(reportId, reportRun);
        return;
      }
      viewingReport = false;
      clearRehearsalReport(reportEl); // its player stops
      stopPolling();
      reportRun += 1;
      if (state.phase === "done" || state.phase === "error") reset();
      render();
      if (state.phase === "idle") void load();
      else if (state.phase === "ready") {
        void refreshSessions();
        void acquireMic(generation);
      }
    },
    hide() {
      section.hidden = true;
      closeReview();
      clearRehearsalReport(reportEl); // its player stops
      stopPolling();
      reportRun += 1;
      if (state.phase === "finishing") {
        // Let the upload and finish complete; if they already failed, stop listening.
        if (!completing) releaseCapture();
        return;
      }
      reset();
    },
    isBusy: busy,
  };
}
