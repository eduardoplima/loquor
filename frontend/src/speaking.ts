import { t, uiLanguage } from "./i18n";
import { bindWordPlayback, playAudio, stopPlayback } from "./wordPlayback";
import { escapeHtml } from "./ui";
import { audioUrl, type RepairMetric, type SpeakingResult } from "./api";

function repairRow(name: string, m: RepairMetric): string {
  const badge = `<span class="conf conf-${m.confidence}" title="${escapeHtml(t(m.caveat))}">${t(m.confidence)}</span>`;
  const acoustic = m.acoustic_candidates
    ? ` <small title="${t("phonation with no aligned word — possible dropped fillers")}">
        (+${m.acoustic_candidates.count} ${t("acoustic candidates")},
        ${m.acoustic_candidates.total_ms} ms)</small>`
    : "";
  return `<tr><td>${name}</td>
    <td>${m.count} (${m.per_minute.toFixed(1)}/min)${acoustic}</td>
    <td>${badge}</td></tr>`;
}

export interface TimelineData {
  duration_ms: number;
  threshold_ms: number;
  intervals: { kind: "speech" | "silence"; start_ms: number; end_ms: number }[];
  pause_locations: { start_ms: number; end_ms: number; location: string }[];
}

/** Pause timeline: full-width track; pauses >= threshold coloured by clause location. */
export function timelineHtml(r: TimelineData): string {
  const total = r.duration_ms;
  const locationOf = (iv: {
    start_ms: number;
    end_ms: number;
  }): string | null => {
    const mid = (iv.start_ms + iv.end_ms) / 2;
    const p = r.pause_locations.find(
      (x) => x.start_ms <= mid && mid <= x.end_ms,
    );
    return p ? p.location : null;
  };
  const segs = r.intervals
    .map((iv) => {
      const left = (iv.start_ms / total) * 100;
      const width = ((iv.end_ms - iv.start_ms) / total) * 100;
      let cls = "tl-gap";
      let extra = "";
      if (iv.kind === "speech") {
        cls = "tl-speech";
      } else if (iv.end_ms - iv.start_ms >= r.threshold_ms) {
        const loc = locationOf(iv);
        cls =
          loc === "mid_clause"
            ? "tl-mid"
            : loc === "end_clause"
              ? "tl-end"
              : "tl-edge";
        extra = loc ? ` (${t(loc === "mid_clause" ? "mid-clause pause" : loc === "end_clause" ? "clause-boundary pause" : "edge silence")})` : "";
      }
      const title = `${t(iv.kind)} ${iv.start_ms}–${iv.end_ms} ms${extra}`;
      return `<span class="${cls}" style="left:${left}%;width:${width}%" title="${title}"></span>`;
    })
    .join("");
  return `<div class="timeline">${segs}</div>`;
}

export function renderSpeaking(
  container: HTMLElement,
  r: SpeakingResult,
  language: "en" | "fr" = "en",
): void {
  const fmt = (v: number | null, d = 2) => (v === null ? "—" : v.toFixed(d));
  const m = r.metrics;
  const fallbackNote =
    r.syllable_fallback_rate > 0
      ? ` <small>(${(r.syllable_fallback_rate * 100).toFixed(0)}% ${t("of words used the rule-based syllable fallback")})</small>`
      : "";
  container.innerHTML = `
    <h2>${t("Speaking")} — ${escapeHtml(r.prompt?.title ?? t("no prompt"))}</h2>
    <p><button id="play-speaking">${t("▶ play")}</button></p>
    ${timelineHtml(r)}
    <p class="legend">
      <span class="tl-key tl-speech"></span> ${t("speech")}
      <span class="tl-key tl-mid"></span> ${t("mid-clause pause")}
      <span class="tl-key tl-end"></span> ${t("clause-boundary pause")}
      <span class="tl-key tl-edge"></span> ${t("edge silence")}
      <span class="tl-key tl-gap"></span> ${t("sub-threshold gap")}
    </p>
    <p class="transcript">${escapeHtml(r.transcript) || `<em>${t("no speech recognised")}</em>`}</p>
    <div class="summary-strip"><div class="metric"><span>${t("Speech rate")}</span><strong>${fmt(m.speech_rate, 1)}</strong> <small>syll/s</small></div><div class="metric"><span>${t("Time speaking")}</span><strong>${fmt(m.phonation_time_ratio * 100, 0)}%</strong></div><div class="metric"><span>${t("Mean run")}</span><strong>${fmt(m.mean_length_of_run, 1)}</strong> <small>${t("syllables")}</small></div></div>
    <section class="pronunciation-section" aria-labelledby="pronunciation-title">
      <div class="pronunciation-heading"><div><h3 id="pronunciation-title">${t(language === "fr" ? "Phoneme comparison" : "Word pronunciation")}</h3><p class="caveat">${t(language === "fr" ? "Experimental local comparison with CNAM. Sound similarity is not a pronunciation or fluency score." : "Experimental local phoneme assessment. It does not measure fluency or provide a TOEFL score.")}</p></div><button type="button" id="assess-pronunciation">${t(language === "fr" ? "Compare sounds" : "Score words")}</button></div>
      <div id="pronunciation-result"></div>
    </section>
    <h3>${t("Utterance fluency (speed)")}${fallbackNote}</h3>
    <table>
      <tr><td>${t("Speech rate")}</td><td>${fmt(m.speech_rate)} syll/s</td></tr>
      <tr><td>${t("Articulation rate (text syllables)")}</td>
          <td>${fmt(m.articulation_rate_text)} syll/s</td></tr>
      <tr><td>${t("Articulation rate (acoustic nuclei)")}</td>
          <td>${fmt(m.articulation_rate_acoustic)} syll/s</td></tr>
      <tr><td>${t("Phonation time ratio")}</td><td>${fmt(m.phonation_time_ratio)}</td></tr>
      <tr><td>${t("Mean length of run")}</td><td>${fmt(m.mean_length_of_run)} ${t("syllables")}</td></tr>
      <tr><td>${t("Pauses")}</td><td>${r.pause_stats.count}
          (${fmt(r.pause_stats.per_minute, 1)}/min, ${t("mean")} ${fmt(r.pause_stats.mean_ms, 0)} ms)</td></tr>
    </table>
    <h3>${t("Breakdown — pause location")}
        <small title="${escapeHtml(t(r.breakdown.caveat))}">${t("(heuristic ⓘ)")}</small></h3>
    <table>
      <tr><td>${t("Mid-clause pauses")}</td>
          <td><strong>${r.breakdown.mid_clause_pause_count}</strong>
              (${r.breakdown.mid_clause_pause_rate_per_min.toFixed(1)}/min)
              — ${t("formulation breakdown signal")}</td></tr>
      <tr><td>${t("Clause-boundary pauses")}</td>
          <td><strong>${r.breakdown.end_clause_pause_count}</strong>
              (${r.breakdown.end_clause_pause_rate_per_min.toFixed(1)}/min)
              — ${t("native-like")}</td></tr>
    </table>
    <p class="caveat">${escapeHtml(t(r.breakdown.caveat))}</p>
    <h3>${t("Repair")} <small>${t("(estimated from the transcript)")}</small></h3>
    <table>
      ${repairRow(t("Filled pauses (um/uh)"), r.repair.filled_pauses)}
      ${repairRow(t("Repetitions"), r.repair.repetitions)}
      ${repairRow(t("False starts"), r.repair.false_starts)}
    </table><p class="caveat">${t("Filled pauses:")} ${escapeHtml(t(r.repair.filled_pauses.caveat))}<br />${t("Repetitions:")} ${escapeHtml(t(r.repair.repetitions.caveat))}<br />${t("False starts:")} ${escapeHtml(t(r.repair.false_starts.caveat))}</p>
`;

  const audio = new Audio(audioUrl(r.recording_id));
  container.addEventListener("dispose-audio", () => stopPlayback(), {
    once: true,
  });
  container
    .querySelector<HTMLButtonElement>("#play-speaking")!
    .addEventListener("click", () => playAudio(audio));
}

export function renderPronunciation(
  container: HTMLElement,
  result: import("./api").PronunciationResult,
  recordingId: number,
  options: {
    /** Where a word's clip of the learner's voice is served; defaults to the recording's. */
    clipUrl?: (id: number, startMs: number, endMs: number) => string;
    /** The language of the copy around the scores; defaults to the page's. */
    language?: "en" | "fr";
  } = {},
): void {
  const french = (options.language ?? uiLanguage()) === "fr";
  const clipUrl =
    options.clipUrl ??
    ((id, start, end) => `/api/recordings/${id}/audio/clip?start_ms=${start}&end_ms=${end}`);
  const rows = result.words
    .map((word) => {
      const comparison = result.score_kind === "phoneme_similarity";
      const score = word.score === null ? "—" : `${word.score.toFixed(0)}${comparison ? `% ${t("similarity")}` : ""}`;
      const cls =
        word.score === null || comparison
          ? "pronunciation-unrated"
          : word.score >= 80
            ? "pronunciation-good"
            : word.score >= 60
              ? "pronunciation-review"
              : "pronunciation-low";
      const phones = word.phones
        .map(
          (phone) =>
            `<span title="${t("error probability")} ${(phone.error_probability * 100).toFixed(0)}%">/${escapeHtml(phone.ipa)}/ <b>${phone.score.toFixed(0)}</b></span>`,
        )
        .join(" ");
      const evidence = comparison
        ? `${t("Expected:")} /${escapeHtml((word.expected_phones ?? []).join(" "))}/<br>${t("Recognized:")} /${escapeHtml((word.heard_phones ?? []).join(" "))}/`
        : phones;
      const playable = /^[\p{L}]+(?:['’\-][\p{L}]+)*$/u.test(word.word);
      const personal = word.playback_start_ms != null && word.playback_end_ms != null;
      const unavailable = french ? "Repères audio indisponibles pour ce mot." : "Audio timing unavailable for this word.";
      const listen = `<div class="word-playback-buttons"><button type="button" class="word-listen" data-pronounce-word="${escapeHtml(word.word)}" ${playable ? "" : "disabled"} aria-pressed="false">${french ? "Écouter le modèle" : "Listen to model"}</button>
        <button type="button" class="word-listen" data-word-clip="${escapeHtml(clipUrl(recordingId, word.playback_start_ms!, word.playback_end_ms!))}" ${personal ? "" : "disabled"} aria-pressed="false">${french ? "Écouter ma voix" : "Listen to my voice"}</button></div>${personal ? "" : `<small>${unavailable}</small>`}`;
      return `<div class="pronunciation-word ${cls}"><strong>${escapeHtml(word.word)}</strong>${listen}<b>${score}</b><small>${evidence}${word.reason ? `<br>${escapeHtml(t(word.reason))}` : ""}</small></div>`;
    })
    .join("");
  container.innerHTML = `<p class="pronunciation-caveat">${escapeHtml(t(result.caveat))}</p><p class="pronunciation-caveat">${french ? "Comparez le modèle eSpeak NG à votre voix. Les limites des extraits sont approximatives." : "Compare the eSpeak NG model with your voice. Clip boundaries are approximate."}</p><p class="word-playback-status" role="status"></p><div class="pronunciation-words">${rows}</div><p class="pronunciation-model">${escapeHtml(result.model_version)} · ${t("target")} ${escapeHtml(result.target_accent)}</p>`;
  bindWordPlayback(container, french, result.target_accent.startsWith("fr") ? "fr" : "en");
}
