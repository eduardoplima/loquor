/** The game view. During play the screen shows who is speaking, the turn count and the
 * controls, never the lines or what the player said: the script appears once the scene is
 * over. Turn-taking is tap to start, tap to stop; there is no automatic end-of-speech
 * detection, because it would cut off the mid-clause pauses this app measures. */

import type { Language } from "./api";
import { closeMic, openMic, type MicCapture } from "./capture";
import {
  GameError,
  advanceGame,
  characterId,
  createScenario,
  endGame,
  getGameReport,
  getGameStatus,
  listScenarios,
  startGame,
  submitTurn,
  type GameReport,
  type GameSegment,
  type GameView,
  type Scenario,
} from "./gameApi";
import { initialGameState, transition, type GameEvent, type GameState } from "./gamePhase";
import { renderGameReport } from "./gameReport";
import { t } from "./i18n";
import { PcmRecorder } from "./recorder";
import { ThinkingSound } from "./thinkingSound";
import { escapeHtml } from "./ui";
import { playSequence, stopPlayback } from "./wordPlayback";

const MAX_TURN_SECONDS = 90; // a length cap, not end-of-speech detection
const REPORT_POLL_MS = 2000;
const REPORT_POLL_LIMIT = 60;

export interface GameViewHandle {
  /** Show the game; with a session id, show that finished scene's report instead. */
  show(reportSessionId?: number): void;
  hide(): void;
  languageChanged(): void;
  isBusy(): boolean;
}

export function initGame(getLanguage: () => Language): GameViewHandle {
  const el = <T extends HTMLElement = HTMLElement>(id: string) =>
    document.getElementById(id) as T;
  const section = el("game");
  const select = el<HTMLSelectElement>("scenario-select");
  const brief = el("scenario-brief");
  const engines = el("game-engines");
  const startBtn = el<HTMLButtonElement>("game-start");
  const recordBtn = el<HTMLButtonElement>("game-record");
  const replayBtn = el<HTMLButtonElement>("game-replay");
  const retryBtn = el<HTMLButtonElement>("game-retry");
  const quitBtn = el<HTMLButtonElement>("game-quit");
  const againBtn = el<HTMLButtonElement>("game-again");
  const statusEl = el("game-status");
  const speakerEl = el("game-speaker");
  const turnsEl = el("game-turns");
  const reportEl = el("game-report");

  const recorder = new PcmRecorder();
  const thinking = new ThinkingSound();
  let state: GameState = initialGameState;
  let scenarios: Scenario[] = [];
  let enginesReady = false;
  let mic: MicCapture | null = null;
  let sessionId: number | null = null;
  let lastSegments: GameSegment[] = [];
  let turnsUsed = 0;
  let turnsMax = 0;
  /** When the last line ended by itself, on the browser clock; null if that is unknown. */
  let lineEndedAt: number | null = null;
  let replayCount = 0;
  let pendingGapMs: number | null = null;
  let retry: (() => Promise<GameView>) | null = null;
  let capTimer: number | undefined;
  let reportRun = 0;

  const say = (message: string, error = false) => {
    statusEl.textContent = message;
    statusEl.classList.toggle("error", error);
  };

  function dispatch(event: GameEvent): boolean {
    const next = transition(state, event);
    const changed = next !== state;
    state = next;
    // Audible waiting: the game master takes several seconds, and the screen is meant to
    // stay quiet.
    if (next.phase === "thinking" || next.phase === "starting") thinking.start();
    else thinking.stop();
    render();
    return changed;
  }

  function render(): void {
    const { phase } = state;
    document.body.dataset.gamePhase = phase;
    const choosing = phase === "idle" || (phase === "error" && state.resume === "idle");
    el("game-setup").hidden = !choosing && phase !== "starting";
    el("game-stage").hidden = choosing || phase === "starting" || phase === "ended";
    el("game-over").hidden = phase !== "ended";
    select.disabled = phase !== "idle";
    startBtn.disabled = phase !== "idle" || !enginesReady || !select.value;
    startBtn.textContent = phase === "starting" ? t("Setting the scene…") : t("Start the scene");
    recordBtn.disabled = phase !== "awaiting" && phase !== "recording";
    recordBtn.textContent = phase === "recording" ? t("Stop — I'm done") : t("Speak");
    recordBtn.setAttribute("aria-pressed", String(phase === "recording"));
    replayBtn.disabled = phase !== "awaiting" || lastSegments.length === 0;
    retryBtn.hidden = phase !== "error";
    turnsEl.textContent = turnsMax ? `${t("Turn")} ${turnsUsed} / ${turnsMax}` : "";
    if (phase === "awaiting") speakerEl.textContent = t("Your turn");
    if (phase === "recording") speakerEl.textContent = t("Listening to you…");
    if (phase === "thinking") speakerEl.textContent = t("…");
  }

  // --- setup -------------------------------------------------------------------------------

  function showBrief(): void {
    const scenario = scenarios.find((s) => String(s.id) === select.value);
    if (!scenario) {
      brief.replaceChildren();
      return;
    }
    const cast = scenario.characters
      .map((c) => `<li><strong>${escapeHtml(c.name)}</strong> — ${escapeHtml(c.description)}</li>`)
      .join("");
    brief.innerHTML = `
      <p>${escapeHtml(scenario.setting)}</p>
      <dl>
        <dt>${t("You are")}</dt><dd>${escapeHtml(scenario.player_role)}</dd>
        <dt>${t("Your goal")}</dt><dd>${escapeHtml(scenario.goal)}</dd>
      </dl>
      <p class="brief-cast-title">${t("You will meet")}</p><ul>${cast}</ul>
      <p class="game-note">${t("Up to")} ${scenario.max_player_turns} ${t("turns. Once the scene starts, everything is spoken: nothing is shown until it ends.")}</p>`;
  }

  async function refresh(): Promise<void> {
    try {
      const [status, list] = await Promise.all([getGameStatus(), listScenarios(getLanguage())]);
      scenarios = list;
      select.replaceChildren(...list.map((s) => new Option(s.title, String(s.id))));
      enginesReady = status.gm.available && status.tts.available;
      const missing = [status.gm, status.tts].find((e) => !e.available);
      engines.textContent = missing
        ? `${t("The game cannot start yet:")} ${missing.reason ?? ""}`
        : `${t("Narrated by")} ${status.gm.name} · ${t("voices by")} ${status.tts.engine}`;
      engines.classList.toggle("error", Boolean(missing));
    } catch {
      enginesReady = false;
      engines.textContent = t("The game service could not be reached. Is the local server running?");
      engines.classList.add("error");
    }
    showBrief();
    render();
  }

  // --- play --------------------------------------------------------------------------------

  function narrate(view: GameView): void {
    lastSegments = view.turn?.segments ?? [];
    turnsUsed = view.player_turns_used;
    turnsMax = view.max_player_turns;
    replayCount = 0;
    if (view.capture_verification && !view.capture_verification.ok)
      say(t("Your microphone is still applying audio processing, so pause timings may be off."), true);
    else say("");
    dispatch({ type: "REPLY_READY", ended: view.game_status !== "ongoing" });
    playLines();
  }

  function playLines(): void {
    lineEndedAt = null;
    playSequence(
      lastSegments.map((s) => s.audio_url),
      {
        onSegment: (i) => {
          speakerEl.textContent = lastSegments[i].name ?? t("Narrator");
        },
        onDone: (result) => {
          if (result === "interrupted") return; // quitting: nothing more to do here
          if (result === "finished") lineEndedAt = performance.now();
          else say(t("A line could not be played. You can replay it."), true);
          dispatch({ type: "PLAYBACK_DONE" });
          if (state.phase === "ended") void finish();
        },
      },
    );
  }

  async function attempt(action: () => Promise<GameView>): Promise<void> {
    retry = null;
    try {
      const view = await action();
      if (view.result === "no_speech") {
        say(t("I didn't catch that. Tap Speak and try again."));
        dispatch({ type: "NO_SPEECH" });
      } else narrate(view);
    } catch (error) {
      if (state.phase === "ended") return; // the player quit while this was in flight
      const id = sessionId;
      if (error instanceof GameError && error.retryable && id !== null)
        retry = () => advanceGame(id); // the server kept the turn: ask again, no re-recording
      else if (!(error instanceof GameError)) retry = action; // never reached the server
      say(
        error instanceof GameError && error.message
          ? `${t("The game master could not answer:")} ${error.message}`
          : t("Something went wrong. Try again."),
        true,
      );
      // Nothing to retry (the server refused the turn for good): back to the microphone.
      dispatch({ type: "FAIL", resume: retry ? undefined : "awaiting" });
    }
  }

  async function start(): Promise<void> {
    const scenarioId = Number(select.value);
    if (!dispatch({ type: "START" })) return;
    say(t("Allow microphone access to begin."));
    try {
      mic = await openMic(); // asked for before the story starts, not in the middle of it
    } catch {
      say(t("Microphone access was denied. Allow microphone access in your browser, then try again."), true);
      dispatch({ type: "FAIL" });
      return;
    }
    say("");
    await attempt(async () => {
      const view = await startGame(scenarioId);
      sessionId = view.session_id;
      return view;
    });
  }

  async function toggleRecording(): Promise<void> {
    if (state.phase === "awaiting" && mic) {
      if (!dispatch({ type: "TAP_RECORD" })) return;
      say("");
      try {
        await recorder.start(mic.stream);
      } catch {
        say(t("The recording could not start. Try again."), true);
        dispatch({ type: "FAIL" });
        return;
      }
      // Half of response latency: from the line's natural end to the recorder being ready.
      // The server adds the silence before the first detected speech.
      pendingGapMs = lineEndedAt === null ? null : Math.round(performance.now() - lineEndedAt);
      capTimer = window.setTimeout(() => void toggleRecording(), MAX_TURN_SECONDS * 1000);
    } else if (state.phase === "recording" && mic && sessionId !== null) {
      window.clearTimeout(capTimer);
      if (!dispatch({ type: "TAP_STOP" })) return;
      const wav = await recorder.stop();
      const [id, settings] = [sessionId, mic.settings];
      const meta = { pre_record_gap_ms: pendingGapMs, replay_count: replayCount };
      await attempt(() => submitTurn(id, wav, settings, meta));
    }
  }

  async function quit(): Promise<void> {
    if (state.phase === "idle" || state.phase === "ended") return;
    window.clearTimeout(capTimer);
    dispatch({ type: "QUIT" });
    stopPlayback();
    await recorder.cancel();
    if (sessionId !== null) await endGame(sessionId).catch(() => {});
    await finish();
  }

  function releaseMic(): void {
    if (mic) closeMic(mic);
    mic = null;
  }

  // --- after play --------------------------------------------------------------------------

  async function finish(): Promise<void> {
    releaseMic();
    const run = ++reportRun;
    if (sessionId === null) return;
    for (let tries = 0; tries < REPORT_POLL_LIMIT && run === reportRun; tries++) {
      let report: GameReport;
      try {
        report = await getGameReport(sessionId);
      } catch {
        reportEl.textContent = t("The script could not be loaded.");
        return;
      }
      if (run !== reportRun) return;
      renderGameReport(reportEl, report);
      if (!report.partial) return;
      await new Promise((resolve) => window.setTimeout(resolve, REPORT_POLL_MS));
    }
  }

  function reset(): void {
    reportRun++;
    stopPlayback();
    sessionId = null;
    lastSegments = [];
    turnsUsed = turnsMax = 0;
    reportEl.replaceChildren();
    say("");
    dispatch({ type: "RESET" });
    void refresh();
  }

  // --- wiring ------------------------------------------------------------------------------

  select.addEventListener("change", () => {
    showBrief();
    render();
  });
  startBtn.addEventListener("click", () => void start());
  recordBtn.addEventListener("click", () => void toggleRecording());
  replayBtn.addEventListener("click", () => {
    if (!dispatch({ type: "REPLAY" })) return;
    replayCount++;
    playLines();
  });
  retryBtn.addEventListener("click", () => {
    const action = retry;
    if (!dispatch({ type: "RETRY" })) return;
    say("");
    if (state.phase === "idle") releaseMic();
    else if (state.phase === "thinking" && action) void attempt(action);
  });
  quitBtn.addEventListener("click", () => void quit());
  const form = el<HTMLFormElement>("scenario-form");
  const formStatus = el("scenario-form-status");
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const data = new FormData(form);
    const names = data.getAll("char_name").map(String);
    const voices = data.getAll("char_voice").map(String);
    const descriptions = data.getAll("char_description").map(String);
    const characters = names
      .map((name, i) => ({ name: name.trim(), voice_slot: voices[i], description: descriptions[i].trim() }))
      .filter((c) => c.name)
      .map((c, i) => ({ ...c, id: characterId(c.name, i), description: c.description || c.name }));
    if (new Set(characters.map((c) => c.voice_slot)).size !== characters.length) {
      formStatus.textContent = t("Give each character a different voice.");
      formStatus.classList.add("error");
      return;
    }
    formStatus.classList.remove("error");
    formStatus.textContent = t("Saving…");
    void createScenario({
      title: String(data.get("title")).trim(),
      language: getLanguage(),
      setting: String(data.get("setting")).trim(),
      player_role: String(data.get("player_role")).trim(),
      goal: String(data.get("goal")).trim(),
      characters,
      max_player_turns: Number(data.get("max_player_turns")) || 12,
    })
      .then(async ({ id }) => {
        form.reset();
        formStatus.textContent = t("Scene saved.");
        await refresh();
        select.value = String(id);
        showBrief();
        render();
      })
      .catch((error: unknown) => {
        formStatus.textContent =
          error instanceof GameError && error.message ? error.message : t("The scene could not be saved.");
        formStatus.classList.add("error");
      });
  });
  againBtn.addEventListener("click", reset);
  window.addEventListener("pagehide", releaseMic);
  render();

  async function showReport(id: number): Promise<void> {
    if (state.phase !== "idle" && state.phase !== "ended") return; // never interrupt a scene
    if (state.phase === "ended") dispatch({ type: "RESET" });
    sessionId = id;
    dispatch({ type: "START" });
    dispatch({ type: "REPLY_READY", ended: true });
    dispatch({ type: "PLAYBACK_DONE" }); // straight to "ended": nothing plays
    await finish();
  }

  return {
    show(reportSessionId?: number) {
      section.hidden = false;
      if (reportSessionId !== undefined) void showReport(reportSessionId);
      else if (state.phase === "idle") void refresh();
    },
    hide() {
      section.hidden = true;
    },
    languageChanged() {
      if (state.phase === "idle") void refresh();
    },
    isBusy: () => state.phase !== "idle" && state.phase !== "ended",
  };
}
