/** The JURIX tab: terms, number phrases and script sentences, each heard (model voice),
 * recorded and scored per word and per phoneme; and a timed English run-through per script
 * (the rehearsal view, one instance per slug, against `/api/jurix/rehearsal/<slug>`). JURIX
 * scores and runs are their own axis: nothing here feeds, or is read from, any other mode's
 * trends or the defence rehearsal's sessions. All copy is English. */

import { closeMic, openMic, type MicCapture } from "./capture";
import { PcmRecorder } from "./recorder";
import { initRehearsal, rehearsalMarkup, type RehearsalViewHandle } from "./rehearsal";
import { RehearsalError } from "./rehearsalApi";
import { jurixRehearsalContext } from "./rehearsalContext";
import { formatClock } from "./rehearsalReport";
import { renderPronunciation } from "./speaking";
import { escapeHtml } from "./ui";
import { playAudio, stopPlayback } from "./wordPlayback";
import {
  attemptClipUrl,
  attemptErrorMessage,
  getAttempt,
  getContent,
  getWeakWords,
  JurixError,
  modelUrl,
  uploadAttempt,
  type AttemptReceipt,
  type JurixContent,
  type JurixItem,
} from "./jurixApi";
import {
  filterWeakWords,
  groupsFor,
  itemForWord,
  itemsOf,
  KIND_LABEL,
  listHash,
  nextWeakest,
  progress,
  rehearsalUnavailableMessage,
  scriptTargetSeconds,
  specOf,
  type JurixTarget,
  type ListSpec,
  type Progress,
} from "./jurixItems";

export interface JurixViewHandle {
  show(target: JurixTarget): void;
  /** Hides the tab and drops a recording in progress. */
  hide(): void;
  /** Recording or scoring: leaving would lose the take. */
  isBusy(): boolean;
}

type Phase = "idle" | "opening" | "recording" | "paused" | "processing";

const SOURCE_FALLBACK_TITLE: Record<string, string> = {
  talk: "Talk",
  "pitch-1": "Pitch, 1 min",
  "pitch-3": "Pitch, 3 min",
  qa: "Q&A",
};

const scoreClass = (score: number | null): string =>
  score === null
    ? "pronunciation-unrated"
    : score >= 80
      ? "pronunciation-good"
      : score >= 60
        ? "pronunciation-review"
        : "pronunciation-low";

const fmt = (score: number | null): string => (score === null ? "—" : score.toFixed(0));

function progressText(p: Progress): string {
  return `${p.done} / ${p.total} done · mean best ${p.meanBest === null ? "—" : p.meanBest.toFixed(0)}`;
}

export function initJurix(): JurixViewHandle {
  const el = <T extends HTMLElement = HTMLElement>(id: string) =>
    document.getElementById(id) as T;
  const section = el("jurix");
  const body = el("jurix-body");
  const statusEl = el("jurix-status");

  const recorder = new PcmRecorder();
  let phase: Phase = "idle";
  let mic: MicCapture | null = null;
  /** Bumped by every show() and hide(): async work from before must not touch the view. */
  let generation = 0;
  let content: JurixContent | null = null;
  let target: JurixTarget = { view: "overview" };
  let spec: ListSpec | null = null;
  let listItems: JurixItem[] = [];
  let selected: JurixItem | null = null;
  let pendingItemId: string | null = null;
  let modelUrlObject: string | null = null;
  /** One timed-rehearsal view per script, made on first visit and kept (its take survives a
   * visit to its own report or script review). At most one is on screen and holds the mic. */
  const rehearsals = new Map<string, { root: HTMLElement; view: RehearsalViewHandle }>();
  let activeRehearsal: { root: HTMLElement; view: RehearsalViewHandle } | null = null;

  const taking = () => phase === "recording" || phase === "paused";
  const drillBusy = () => taking() || phase === "processing";
  const busy = () => drillBusy() || (activeRehearsal?.view.isBusy() ?? false);

  function say(text: string, warn = false): void {
    statusEl.textContent = text;
    statusEl.classList.toggle("warn", warn);
  }

  function releaseModelAudio(): void {
    if (modelUrlObject) URL.revokeObjectURL(modelUrlObject);
    modelUrlObject = null;
  }

  function cancelRecording(): void {
    if (mic) closeMic(mic);
    mic = null;
    void recorder.cancel();
    phase = "idle";
  }

  // --- content states ----------------------------------------------------------------------

  /** The states that replace the drills: not configured, or lint errors. True when shown. */
  function renderBlocked(): boolean {
    if (!content) return false;
    if (!content.configured) {
      body.innerHTML = `<p class="jurix-note-box">JURIX content is not configured. Set <code>LOQUOR_JURIX_DIR</code> to the directory with the scripts, terms and lexicon, then restart Loquor.</p>`;
      return true;
    }
    if (content.lint_errors.length) {
      const rows = content.lint_errors
        .map(
          (e) =>
            `<tr><td>${escapeHtml(e.file)}</td><td>${escapeHtml(e.item)}</td><td>${escapeHtml(e.tokens.join(", "))}</td><td>${escapeHtml(e.message)}</td></tr>`,
        )
        .join("");
      body.innerHTML = `<div class="jurix-lint"><h2>The content has errors</h2>
        <p>Fix these in the content directory, then reload. No drills are shown until the lint passes.</p>
        <div class="table-scroll"><table><thead><tr><th>File</th><th>Item</th><th>Tokens</th><th>Message</th></tr></thead><tbody>${rows}</tbody></table></div>
        <button type="button" id="jurix-reload" class="primary">Reload content</button></div>`;
      el("jurix-reload").addEventListener("click", () => void reloadContent());
      return true;
    }
    return false;
  }

  async function reloadContent(): Promise<void> {
    if (drillBusy()) return;
    const run = ++generation;
    say("Reloading content…");
    try {
      const loaded = await getContent(true);
      if (run !== generation) return;
      content = loaded;
      say("");
      render();
    } catch (error) {
      if (run === generation) say(attemptErrorMessage(error), true);
    }
  }

  // --- overview ----------------------------------------------------------------------------

  function listRow(label: string, items: JurixItem[], hash: string): string {
    return `<a class="jurix-list" href="${hash}"><strong>${escapeHtml(label)}</strong><span>${progressText(progress(items))}</span></a>`;
  }

  function renderOverview(): void {
    const all = content!.items;
    const rows: string[] = [];
    if (itemsOf(all, { kind: "term" }).length)
      rows.push(listRow("Terms", itemsOf(all, { kind: "term" }), "#jurix-terms"));
    if (itemsOf(all, { kind: "number" }).length)
      rows.push(listRow("Numbers", itemsOf(all, { kind: "number" }), "#jurix-numbers"));
    const sources = [...new Set(all.filter((i) => i.kind === "sentence").map((i) => i.source))];
    for (const source of sources) {
      const title = content!.scripts.find((s) => s.slug === source)?.title;
      rows.push(
        listRow(
          `Sentences — ${title ?? SOURCE_FALLBACK_TITLE[source] ?? source}`,
          itemsOf(all, { kind: "sentence", source }),
          listHash({ kind: "sentence", source }),
        ),
      );
    }
    const timed = content!.scripts.filter((s) => s.rehearsal);
    const timedRows = timed.map((s) => {
      const total = scriptTargetSeconds(s.blocks);
      const length = `${s.blocks.length} block${s.blocks.length === 1 ? "" : "s"}${total === null ? "" : ` · ⏱ ${formatClock(total)}`}`;
      return `<a class="jurix-list jurix-rehearsal-link" href="#jurix-rehearsal=${encodeURIComponent(s.slug)}"><strong>${escapeHtml(s.title || SOURCE_FALLBACK_TITLE[s.slug] || s.slug)}</strong><span>${length}</span></a>`;
    });
    const timedHtml = timedRows.length
      ? `<section class="jurix-rehearsals" aria-labelledby="jurix-rehearsals-title"><h2 id="jurix-rehearsals-title">Timed rehearsal</h2>
        <div class="jurix-lists">${timedRows.join("")}</div></section>`
      : "";
    body.innerHTML = `<div class="jurix-lists">${rows.join("") || "<p>No drills yet.</p>"}</div>${timedHtml}
      <section class="jurix-weak" aria-labelledby="jurix-weak-title"><h2 id="jurix-weak-title">Weak words</h2>
        <p class="muted">Lowest recent scores, function words left out, seen at least twice.</p>
        <div id="jurix-weak-words" class="jurix-weak-words">Loading…</div></section>`;
    el("jurix-progress").textContent = progressText(progress(all));
    void loadWeakWords(generation);
  }

  async function loadWeakWords(run: number): Promise<void> {
    const box = el("jurix-weak-words");
    try {
      const words = filterWeakWords(await getWeakWords());
      if (run !== generation) return;
      if (!words.length) {
        box.textContent = "Nothing yet. Score a few items and the words you struggle with will appear here.";
        return;
      }
      box.replaceChildren();
      for (const word of words) {
        const linked = itemForWord(word, content!.items);
        const chip = document.createElement(linked ? "a" : "span");
        chip.className = `jurix-weak-word ${scoreClass(word.mean_score)}`;
        chip.innerHTML = `${escapeHtml(word.word)} <b>${word.mean_score.toFixed(0)}</b>`;
        chip.title = `${word.n} recent attempts`;
        if (linked) {
          const link = chip as HTMLAnchorElement;
          link.href = listHash(specOf(linked));
          link.addEventListener("click", () => {
            pendingItemId = linked.id;
          });
        }
        box.append(chip);
      }
    } catch {
      if (run === generation) box.textContent = "Weak words could not be loaded.";
    }
  }

  // --- list view ---------------------------------------------------------------------------

  function listTitle(s: ListSpec): string {
    if (s.kind !== "sentence") return KIND_LABEL[s.kind];
    const title = content!.scripts.find((x) => x.slug === s.source)?.title;
    return `Sentences — ${title ?? SOURCE_FALLBACK_TITLE[s.source] ?? s.source}`;
  }

  function renderList(s: ListSpec): void {
    spec = s;
    listItems = itemsOf(content!.items, s);
    body.innerHTML = `<div class="jurix-listhead"><a href="#jurix">← JURIX</a><h2>${escapeHtml(listTitle(s))}</h2></div>
      ${
        listItems.length
          ? `<article class="jurix-card" aria-live="off">
        <p class="jurix-position" id="jurix-position"></p>
        <p class="jurix-display" id="jurix-display"></p>
        <p class="jurix-spoken" id="jurix-spoken"></p>
        <p class="jurix-item-note" id="jurix-item-note"></p>
        <p class="jurix-attempts" id="jurix-attempts"></p>
        <div class="jurix-actions">
          <button type="button" id="jurix-listen">Listen</button>
          <button type="button" id="jurix-record" class="primary">Record</button>
          <button type="button" id="jurix-pause" disabled>Pause</button>
          <button type="button" id="jurix-restart" disabled>Start over</button>
          <button type="button" id="jurix-last" hidden>Show last attempt</button>
        </div>
        <div class="jurix-nav-buttons">
          <button type="button" id="jurix-prev">← Previous</button>
          <button type="button" id="jurix-next">Next →</button>
          <button type="button" id="jurix-weakest">Next weakest</button>
        </div>
        <div id="jurix-result" class="jurix-result"></div>
      </article>
      <div id="jurix-items" class="jurix-items"></div>`
          : "<p>No items in this list.</p>"
      }`;
    if (!listItems.length) {
      el("jurix-progress").textContent = "";
      return;
    }
    el("jurix-listen").addEventListener("click", () => void listen());
    el("jurix-record").addEventListener("click", () => void toggleRecording());
    el("jurix-pause").addEventListener("click", togglePause);
    el("jurix-restart").addEventListener("click", () => void restartRecording());
    el("jurix-last").addEventListener("click", () => void showLastAttempt());
    el("jurix-prev").addEventListener("click", () => step(-1));
    el("jurix-next").addEventListener("click", () => step(1));
    el("jurix-weakest").addEventListener("click", () => {
      const next = nextWeakest(listItems, selected?.id);
      if (next) select(next);
    });
    renderItemList();
    const wanted = pendingItemId && listItems.find((i) => i.id === pendingItemId);
    pendingItemId = null;
    select(wanted || listItems[0]);
  }

  function renderItemList(): void {
    if (!spec) return;
    const box = document.getElementById("jurix-items");
    if (!box) return;
    box.innerHTML = groupsFor(content!.items, spec)
      .map(
        (g) => `<section class="jurix-group"><h3>${escapeHtml(g.title)}</h3>
        <div class="jurix-group-items">${g.items
          .map(
            (i) =>
              `<button type="button" class="jurix-item ${i.id === selected?.id ? "is-selected" : ""} ${i.attempts ? scoreClass(i.best_score) : ""}" data-item-id="${escapeHtml(i.id)}" aria-pressed="${i.id === selected?.id}"><span>${escapeHtml(i.display)}</span>${i.attempts ? `<b>${fmt(i.best_score)}</b>` : ""}</button>`,
          )
          .join("")}</div></section>`,
      )
      .join("");
    for (const button of box.querySelectorAll<HTMLButtonElement>("[data-item-id]"))
      button.addEventListener("click", () => {
        const item = listItems.find((i) => i.id === button.dataset.itemId);
        if (item) select(item);
      });
    setControls();
  }

  function renderCard(): void {
    const item = selected;
    if (!item) return;
    const index = listItems.indexOf(item);
    const where = item.category ?? (item.block_n != null ? `S${item.block_n}${item.block_title ? ` — ${item.block_title}` : ""}` : "");
    el("jurix-position").textContent = `${index + 1} / ${listItems.length}${where ? ` · ${where}` : ""}`;
    el("jurix-display").textContent = item.display;
    const spoken = el("jurix-spoken");
    spoken.hidden = item.spoken === item.display;
    spoken.textContent = `Said as: ${item.spoken}`;
    const note = el("jurix-item-note");
    note.hidden = !item.note;
    note.textContent = item.note ?? "";
    el("jurix-attempts").textContent = item.attempts
      ? `${item.attempts} attempt${item.attempts === 1 ? "" : "s"} · last ${fmt(item.last_score)} · best ${fmt(item.best_score)}`
      : "Not attempted yet.";
    el("jurix-last").hidden = item.last_attempt_id === null;
    el("jurix-progress").textContent = progressText(progress(listItems));
  }

  function select(item: JurixItem): void {
    if (drillBusy()) return;
    stopPlayback();
    selected = item;
    el("jurix-result").replaceChildren();
    say("");
    renderCard();
    renderItemList();
  }

  function step(delta: number): void {
    if (!selected) return;
    const next = listItems[listItems.indexOf(selected) + delta];
    if (next) select(next);
  }

  function setControls(): void {
    const recordBtn = document.getElementById("jurix-record") as HTMLButtonElement | null;
    if (!recordBtn) return;
    const locked = phase !== "idle";
    for (const button of section.querySelectorAll<HTMLButtonElement>(
      "#jurix-listen, #jurix-last, #jurix-prev, #jurix-next, #jurix-weakest, .jurix-item",
    ))
      button.disabled = locked;
    if (!locked && selected) {
      const index = listItems.indexOf(selected);
      el<HTMLButtonElement>("jurix-prev").disabled = index <= 0;
      el<HTMLButtonElement>("jurix-next").disabled = index >= listItems.length - 1;
    }
    recordBtn.disabled = phase === "opening" || phase === "processing";
    recordBtn.textContent = taking() ? "Stop" : phase === "processing" ? "Scoring…" : "Record";
    recordBtn.classList.toggle("recording", phase === "recording");
    recordBtn.setAttribute("aria-pressed", String(taking()));
    // Always on screen, usable only during a take.
    const pauseBtn = el<HTMLButtonElement>("jurix-pause");
    pauseBtn.disabled = !taking();
    pauseBtn.textContent = phase === "paused" ? "Resume" : "Pause";
    pauseBtn.setAttribute("aria-pressed", String(phase === "paused"));
    el<HTMLButtonElement>("jurix-restart").disabled = !taking();
  }

  // --- listen ------------------------------------------------------------------------------

  async function listen(): Promise<void> {
    const item = selected;
    const button = el<HTMLButtonElement>("jurix-listen");
    if (!item || phase !== "idle") return;
    if (button.getAttribute("aria-pressed") === "true") {
      stopPlayback();
      return;
    }
    const run = generation;
    say("");
    button.disabled = true;
    button.textContent = "Preparing…";
    try {
      const resp = await fetch(modelUrl(item.id));
      if (!resp.ok) {
        const detail = (await resp.json().catch(() => null))?.detail;
        throw new JurixError(
          typeof detail?.code === "string" ? detail.code : "failed",
          typeof detail?.message === "string" ? detail.message : `Request failed (${resp.status})`,
          resp.status,
        );
      }
      const blob = await resp.blob();
      if (run !== generation) return;
      if (phase !== "idle" || selected !== item) {
        // a take started, or another item was opened, while the model audio was being made
        if (button.textContent === "Preparing…") {
          button.disabled = false;
          button.textContent = "Listen";
        }
        return;
      }
      releaseModelAudio();
      modelUrlObject = URL.createObjectURL(blob);
      const reset = () => {
        button.setAttribute("aria-pressed", "false");
        button.textContent = "Listen";
      };
      button.disabled = false;
      button.setAttribute("aria-pressed", "true");
      button.textContent = "Stop";
      playAudio(new Audio(modelUrlObject), reset, () => say("Playback failed. Try again.", true));
    } catch (error) {
      if (run !== generation) return;
      say(attemptErrorMessage(error), true);
      button.disabled = false;
      button.textContent = "Listen";
    }
  }

  // --- record and score --------------------------------------------------------------------

  async function toggleRecording(): Promise<void> {
    if (taking()) return void finishRecording();
    if (phase !== "idle" || !selected) return;
    const run = generation;
    stopPlayback();
    say("");
    phase = "opening";
    setControls();
    let opened: MicCapture;
    try {
      opened = await openMic();
    } catch (error) {
      if (run !== generation) return;
      phase = "idle";
      setControls();
      say(
        error instanceof DOMException && error.name === "NotAllowedError"
          ? "Microphone access was denied. Allow it in the browser and try again."
          : "The microphone could not be opened.",
        true,
      );
      return;
    }
    if (run !== generation) return closeMic(opened);
    try {
      await recorder.start(opened.stream);
    } catch {
      closeMic(opened);
      phase = "idle";
      setControls();
      if (run === generation) say("The recorder could not start.", true);
      return;
    }
    if (run !== generation) {
      closeMic(opened);
      void recorder.cancel();
      return;
    }
    mic = opened;
    phase = "recording";
    el("jurix-result").replaceChildren();
    say("Recording. Say the item, then press Stop.");
    setControls();
  }

  /** Holds the take: nothing is kept while paused, and Resume continues the same take. */
  function togglePause(): void {
    if (phase === "recording") {
      recorder.pause();
      phase = "paused";
      say("Paused. Resume to continue the take, Stop to score it, or Start over.");
    } else if (phase === "paused") {
      recorder.resume();
      phase = "recording";
      say("Recording. Say the item, then press Stop.");
    } else return;
    setControls();
  }

  /** Throws the running take away (nothing is uploaded) and records again on the same mic. */
  async function restartRecording(): Promise<void> {
    const captured = mic;
    if (!taking() || !captured) return;
    const run = generation;
    phase = "opening";
    setControls();
    try {
      await recorder.cancel();
      await recorder.start(captured.stream);
    } catch {
      closeMic(captured);
      mic = null;
      phase = "idle";
      setControls();
      if (run === generation) say("The recorder could not start.", true);
      return;
    }
    if (run !== generation) {
      // the view moved on meanwhile and already released the mic it knew about
      closeMic(captured);
      void recorder.cancel();
      return;
    }
    phase = "recording";
    say("Take discarded. Recording again. Say the item, then press Stop.");
    setControls();
  }

  async function finishRecording(): Promise<void> {
    const item = selected;
    const captured = mic;
    if (!item || !captured) return;
    const run = generation;
    phase = "processing";
    setControls();
    say("Scoring…");
    let receipt: AttemptReceipt | null = null;
    let failure: unknown = null;
    try {
      const wav = await recorder.stop();
      closeMic(captured);
      mic = null;
      receipt = await uploadAttempt(item.id, wav, captured.settings);
    } catch (error) {
      failure = error;
      closeMic(captured);
      mic = null;
    }
    if (run !== generation) return;
    phase = "idle";
    if (receipt) {
      record(item, receipt);
      say("");
      showResult(receipt);
    } else {
      if (failure instanceof JurixError && failure.code === "lint_errors" && content) {
        content.lint_errors = failure.lintErrors;
        render();
      }
      say(attemptErrorMessage(failure), true);
    }
    setControls();
  }

  /** Folds a new attempt into the item's counters, no reload. */
  function record(item: JurixItem, receipt: AttemptReceipt): void {
    item.attempts += 1;
    item.last_score = receipt.score;
    item.last_attempt_id = receipt.attempt_id;
    if (receipt.score !== null && (item.best_score === null || receipt.score > item.best_score))
      item.best_score = receipt.score;
    renderCard();
    renderItemList();
  }

  function showResult(receipt: AttemptReceipt): void {
    const box = el("jurix-result");
    box.innerHTML = `<p class="jurix-score ${scoreClass(receipt.score)}">${
      receipt.score === null ? "No word could be scored." : `Score <b>${fmt(receipt.score)}</b>`
    }</p>${
      receipt.capture_verification.ok
        ? ""
        : `<p class="warn">The microphone settings were not as expected (${escapeHtml(receipt.capture_verification.problems.join("; "))}). Scores may be off.</p>`
    }<div class="jurix-pronunciation"></div>`;
    renderPronunciation(
      box.querySelector<HTMLElement>(".jurix-pronunciation")!,
      receipt.result,
      receipt.attempt_id,
      { clipUrl: attemptClipUrl, language: "en" },
    );
  }

  async function showLastAttempt(): Promise<void> {
    const item = selected;
    if (!item || item.last_attempt_id === null) return;
    const run = generation;
    try {
      const receipt = await getAttempt(item.last_attempt_id);
      if (run === generation && selected === item) showResult(receipt);
    } catch (error) {
      if (run === generation) say(attemptErrorMessage(error), true);
    }
  }

  // --- show / hide -------------------------------------------------------------------------

  function render(): void {
    if (renderBlocked()) {
      el("jurix-progress").textContent = "";
      return;
    }
    selected = null;
    spec = null;
    if (target.view === "list") renderList(target.spec);
    else renderOverview();
  }

  // --- timed rehearsal ---------------------------------------------------------------------

  function rehearsalHead(slug: string): string {
    const title = content?.scripts.find((s) => s.slug === slug)?.title || SOURCE_FALLBACK_TITLE[slug] || slug;
    return `<div class="jurix-listhead"><a href="#jurix">← JURIX</a><h2>Timed rehearsal — ${escapeHtml(title)}</h2></div>`;
  }

  /** The script's rehearsal view, made on first use. Its root is a `.rehearsal` element of
   * its own, filled with the view's markup; nothing in it has an id. */
  function rehearsalFor(slug: string): { root: HTMLElement; view: RehearsalViewHandle } {
    const existing = rehearsals.get(slug);
    if (existing) return existing;
    const context = jurixRehearsalContext(slug);
    const root = document.createElement("div");
    root.className = "rehearsal jurix-rehearsal";
    root.lang = "en";
    root.hidden = true;
    root.innerHTML = rehearsalMarkup(context);
    const instance = {
      root,
      view: initRehearsal({
        root,
        context,
        deck: false,
        onUnavailable: (error) => {
          const text =
            error instanceof RehearsalError ? rehearsalUnavailableMessage(error.status, error.message) : null;
          if (text === null || activeRehearsal !== instance) return false;
          // In place of the view; the next visit to this script's hash tries again.
          const box = document.createElement("p");
          box.className = "jurix-note-box jurix-rehearsal-unavailable";
          box.textContent = text;
          root.replaceWith(box);
          return true;
        },
      }),
    };
    rehearsals.set(slug, instance);
    return instance;
  }

  function showRehearsal(slug: string, at: JurixTarget & { view: "rehearsal" }): void {
    el("jurix-progress").textContent = "";
    const instance = rehearsalFor(slug);
    if (activeRehearsal && activeRehearsal !== instance) activeRehearsal.view.hide();
    activeRehearsal = instance;
    if (instance.root.parentElement !== body) {
      body.innerHTML = rehearsalHead(slug);
      body.append(instance.root);
    }
    instance.view.show(at.target);
  }

  /** Hides the script's rehearsal on screen, if any: a take in progress is abandoned. */
  function leaveRehearsal(): void {
    activeRehearsal?.view.hide();
    activeRehearsal = null;
  }

  async function load(next: JurixTarget): Promise<void> {
    const run = ++generation;
    target = next;
    stopPlayback();
    releaseModelAudio();
    cancelRecording();
    if (next.view === "rehearsal") {
      say("");
      showRehearsal(next.slug, next);
      return;
    }
    leaveRehearsal();
    body.replaceChildren();
    say("Loading…");
    try {
      const loaded = await getContent();
      if (run !== generation) return;
      content = loaded;
      say("");
      render();
    } catch (error) {
      if (run === generation) say(attemptErrorMessage(error), true);
    }
  }

  window.addEventListener("beforeunload", (event) => {
    if (!drillBusy()) return; // a rehearsal view asks for itself
    event.preventDefault();
    event.returnValue = "";
  });
  window.addEventListener("pagehide", () => {
    if (phase !== "idle") cancelRecording();
  });

  return {
    show(next) {
      section.hidden = false;
      if (busy()) return; // a re-entry (the guard restoring the hash) must not drop the take
      void load(next);
    },
    hide() {
      section.hidden = true;
      generation += 1;
      stopPlayback();
      releaseModelAudio();
      cancelRecording();
      leaveRehearsal();
    },
    isBusy: busy,
  };
}
