/** Every user-facing text of the timed rehearsal, per language. `PT` is the defence rehearsal
 * as it has always read; `EN` is the JURIX run-through. Texts the backend sends (error details,
 * the crutch caveat, the feedback) are not here: the server owns them. Pure, no DOM. */

export interface RehearsalStrings {
  // static markup of the view
  clockLabel: string;
  reviewLink: string;
  start: string;
  preparing: string;
  download: string;
  deckTitle: string;
  pausedBadge: string;
  resume: string;
  finish: string;
  finishWithout: string;
  retry: string;
  /** HTML: the key hints under the controls. */
  keysHtml: string;

  // the take
  progress: (n: number, total: number, target: string, part: number) => string;
  slidesCount: (n: number) => string;
  summary: (slides: number, target: string, checkpoints: number) => string;
  noDeck: string;
  loadingScript: string;
  scriptUnavailable: (detail: string) => string;
  noSessions: string;
  sessionsFailed: string;
  reportUnavailable: (detail: string, retrying: boolean) => string;
  retryFeedbackFailed: (detail: string) => string;
  /** The slide picker on the setup screen. */
  pickLabel: string;
  wholeScript: string;
  slideOption: (n: number, title: string, target: string) => string;
  reanalyzeFailed: (detail: string) => string;
  waitingMic: string;
  micDenied: string;
  micUnavailable: (detail: string) => string;
  micReleased: string;
  echoCancellation: string;
  noiseSuppression: string;
  autoGainControl: string;
  processingKept: (list: string) => string;
  micReady: string;
  captureUnverified: (problems: string) => string;
  uploading: (n: number) => string;
  uploadFailed: (n: number, error: string | null) => string;
  recording: string;
  startFailed: (detail: string) => string;
  editing: string;
  blankEdit: string;
  pausedHint: string;
  recordingBlankEdit: string;
  sendingLast: string;
  uploadsFailed: (n: number) => string;
  finishing: string;
  finishFailed: (detail: string) => string;
  escAgain: string;
  /** The client's refusal of a text with a line that would start a new block. */
  blockBreakingLine: string;

  // report
  decimal: string;
  percent: (n: number) => string;
  crutches: string;
  slidesEdited: (n: number) => string;
  timeLabel: string;
  timeValue: (actual: string, target: string, delta: string) => string;
  paceLabel: string;
  paceValue: (wpm: string, target: number) => string;
  phonationLabel: string;
  phonationValue: (pct: string) => string;
  wordsLabel: string;
  wordsNote: string;
  pausesLabel: string;
  nucleiLabel: string;
  runLabel: string;
  runValue: (n: string) => string;
  checkpoints: string;
  thSlide: string;
  thPlanned: string;
  thActual: string;
  thDelta: string;
  reanalyze: string;
  notRecorded: string;
  skipped: string;
  noTranscript: string;
  analysing: string;
  editedNote: (count: number, when: string) => string;
  editAt: (clock: string, part: number) => string;
  notEdited: string;
  textBefore: string;
  textFinal: string;
  textSpoken: string;
  longPauses: string;
  listenSlide: (n: number) => string;
  maxPause: (seconds: string) => string;
  slides: string;
  thTitle: string;
  thActualPlanned: string;
  thWpm: string;
  thNuclei: string;
  thRun: string;
  thPauses: string;
  thEdges: string;
  thTimeline: string;
  feedback: string;
  feedbackPending: string;
  feedbackUnavailable: string;
  feedbackRetry: string;
  feedbackOff: string;
  /** A single-slide take: its report heading, the way back into it, feedback on demand. */
  slideTake: (n: number) => string;
  recordAgain: (n: number) => string;
  feedbackOnDemand: string;
  feedbackRequest: string;
  sessionRowSlide: (when: string, status: string, n: number, actual: string, target: string) => string;
  missed: string;
  digressions: string;
  strengths: string;
  issues: string;
  suggestions: string;
  coverage: Record<"completa" | "parcial" | "omitida", string>;
  status: Record<"recording" | "finished" | "abandoned", string>;
  shortDate: (d: Date) => string;
  sessionRow: (when: string, status: string, slides: string, actual: string, target: string) => string;

  // player
  noAudio: string;
  part: (n: number) => string;
  playing: (n: number, title: string, part: string, at: string, total: string) => string;
  play: string;
  playLabel: string;
  pause: string;
  audioFailed: (n: number) => string;

  // script review
  emptyText: string;
  saved: (time: string) => string;
  backLink: string;
  reviewSummary: (title: string, slides: number, total: string) => string;
  slideFrame: (n: number) => string;
  words: string;
}

const pad = (n: number) => String(n).padStart(2, "0");

export const PT: RehearsalStrings = {
  clockLabel: "Tempo gravado",
  reviewLink: "Revisar roteiro",
  start: "Começar",
  preparing: "Preparando…",
  download: "Baixar roteiro atual (.md)",
  deckTitle: "Apresentação",
  pausedBadge: "Pausado",
  resume: "Retomar",
  finish: "Encerrar",
  finishWithout: "Encerrar sem os trechos",
  retry: "Tentar de novo",
  keysHtml:
    "<kbd>Espaço</kbd> começar / pausar / retomar · <kbd>→</kbd> próximo slide · <kbd>Esc</kbd> sai da edição; duas vezes: encerrar",

  progress: (n, total, target, part) =>
    `S${n} de ${total} · alvo ${target}${part > 1 ? ` · parte ${part}` : ""}`,
  slidesCount: (n) => `${n} slides`,
  summary: (slides, target, checkpoints) => `${slides} slides · ⏱ ${target} · ${checkpoints} checkpoints`,
  noDeck: "Apresentação não configurada (LOQUOR_REHEARSAL_DECK): só o roteiro.",
  loadingScript: "Carregando o roteiro…",
  scriptUnavailable: (detail) =>
    detail.includes("LOQUOR_REHEARSAL_SCRIPT")
      ? `Roteiro indisponível: ${detail}`
      : `Roteiro indisponível: ${detail} (verifique LOQUOR_REHEARSAL_SCRIPT).`,
  noSessions: "Nenhum ensaio ainda.",
  sessionsFailed: "Não foi possível listar os ensaios.",
  reportUnavailable: (detail, retrying) =>
    `Relatório indisponível: ${detail}${retrying ? " (tentando de novo…)" : ""}`,
  retryFeedbackFailed: (detail) => `Não foi possível tentar de novo: ${detail}`,
  pickLabel: "Ensaiar",
  wholeScript: "Roteiro inteiro",
  slideOption: (n, title, target) => `S${n} — ${title} (${target})`,
  reanalyzeFailed: (detail) => `Não foi possível reprocessar: ${detail}`,
  waitingMic: "Aguardando o microfone…",
  micDenied: "Acesso ao microfone negado. Permita o microfone no navegador e tente de novo.",
  micUnavailable: (detail) => `Microfone indisponível: ${detail}`,
  micReleased: "microfone liberado antes de abrir",
  echoCancellation: "cancelamento de eco",
  noiseSuppression: "supressão de ruído",
  autoGainControl: "controle automático de ganho",
  processingKept: (list) => `O navegador manteve ${list}: as pausas podem sair imprecisas.`,
  micReady: "Microfone pronto. Espaço para começar.",
  captureUnverified: (problems) => `Captura não verificada: ${problems}`,
  uploading: (n) => `enviando ${n}`,
  uploadFailed: (n, error) => (error ? `falhou ${n}: ${error}` : `falhou ${n}`),
  recording: "Gravando.",
  startFailed: (detail) => `Não foi possível começar: ${detail}`,
  editing: "Pausado · editando. Esc sai da edição.",
  blankEdit: "Texto vazio: edição não salva.",
  pausedHint: "Pausado. Espaço para retomar.",
  recordingBlankEdit: "Gravando. Texto vazio: edição não salva.",
  sendingLast: "Enviando os últimos trechos…",
  uploadsFailed: (n) =>
    n === 1
      ? "1 envio falhou. Tente de novo, ou encerre sem ele."
      : `${n} envios falharam. Tente de novo, ou encerre sem eles.`,
  finishing: "Encerrando o ensaio…",
  finishFailed: (detail) => `Não foi possível encerrar: ${detail}`,
  escAgain: "Pressione Esc de novo para encerrar",
  blockBreakingLine: "o texto não pode ter linha começando com '## ' nem uma linha '---'",

  decimal: ",",
  percent: (n) => `${n} %`,
  crutches: "Muletas",
  slidesEdited: (n) =>
    n === 0
      ? "Nenhum slide editado nesta tomada"
      : n === 1
        ? "1 slide editado nesta tomada"
        : `${n} slides editados nesta tomada`,
  timeLabel: "Tempo",
  timeValue: (actual, target, delta) => `${actual} de ${target} (${delta})`,
  paceLabel: "Ritmo",
  paceValue: (wpm, target) => `ritmo ${wpm} ppm, alvo ${target}`,
  phonationLabel: "Fonação",
  phonationValue: (pct) => `fonação ${pct}`,
  wordsLabel: "Palavras",
  wordsNote: "ditas/roteiro",
  pausesLabel: "Pausas",
  nucleiLabel: "Núcleos/s",
  runLabel: "Corrida média",
  runValue: (n) => `${n} núcleos`,
  checkpoints: "Checkpoints",
  thSlide: "Slide",
  thPlanned: "Planejado",
  thActual: "Real",
  thDelta: "Desvio",
  reanalyze: "Reprocessar",
  notRecorded: "não gravado",
  skipped: "pulado",
  noTranscript: "sem transcrição",
  analysing: "analisando…",
  editedNote: (count, when) => `Editado ${count}× (${when})`,
  editAt: (clock, part) => `aos ${clock}, parte ${part}`,
  notEdited: "sem edição nesta tomada",
  textBefore: "Antes do ensaio",
  textFinal: "Roteiro final",
  textSpoken: "O que você disse",
  longPauses: "Pausas longas",
  listenSlide: (n) => `Ouvir S${n}`,
  maxPause: (seconds) => `máx ${seconds} s`,
  slides: "Slides",
  thTitle: "Título",
  thActualPlanned: "Real / planejado",
  thWpm: "ppm",
  thNuclei: "núcleos/s",
  thRun: "corrida",
  thPauses: "Pausas",
  thEdges: "Silêncio nas bordas",
  thTimeline: "Linha do tempo",
  feedback: "Parecer",
  feedbackPending: "Aguardando parecer…",
  feedbackUnavailable: "Parecer indisponível.",
  feedbackRetry: "Tentar de novo",
  feedbackOff: "Parecer desativado.",
  slideTake: (n) => `Ensaio só do S${n}`,
  recordAgain: (n) => `Gravar o S${n} de novo`,
  feedbackOnDemand: "No ensaio de um slide, o parecer só vem quando pedido.",
  feedbackRequest: "Pedir parecer",
  sessionRowSlide: (when, status, n, actual, target) =>
    `${when} · ${status} · só S${n} · ${actual} de ${target}`,
  missed: "Faltou:",
  digressions: "Digressões:",
  strengths: "Pontos fortes",
  issues: "Problemas",
  suggestions: "Sugestões",
  coverage: { completa: "completa", parcial: "parcial", omitida: "omitida" },
  status: { recording: "em andamento", finished: "concluído", abandoned: "abandonado" },
  shortDate: (d) => `${pad(d.getDate())}/${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`,
  sessionRow: (when, status, slides, actual, target) =>
    `${when} · ${status} · ${slides} slides · ${actual} de ${target}`,

  noAudio: "Sem áudio gravado nesta tomada.",
  part: (n) => ` · parte ${n}`,
  playing: (n, title, part, at, total) => `Tocando S${n} — ${title}${part} · ${at} / ${total}`,
  play: "▶ Tocar o ensaio",
  playLabel: "Tocar o ensaio",
  pause: "Pausar",
  audioFailed: (n) => `Falha ao carregar o áudio do S${n}.`,

  emptyText: "O texto não pode ficar vazio.",
  saved: (time) => `✓ salvo ${time}`,
  backLink: "← Ensaio",
  reviewSummary: (title, slides, total) => `${title} · ${slides} slides · ${total}`,
  slideFrame: (n) => `Slide ${n}`,
  words: "palavras",
};

const blocks = (n: number) => `${n} block${n === 1 ? "" : "s"}`;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export const EN: RehearsalStrings = {
  clockLabel: "Time recorded",
  reviewLink: "Review script",
  start: "Start",
  preparing: "Preparing…",
  download: "Download current script (.md)",
  deckTitle: "Slides",
  pausedBadge: "Paused",
  resume: "Resume",
  finish: "Finish",
  finishWithout: "Finish without them",
  retry: "Try again",
  keysHtml:
    "<kbd>Space</kbd> start / pause / resume · <kbd>→</kbd> next block · <kbd>Esc</kbd> leaves the edit; twice: finish",

  progress: (n, total, target, part) =>
    `S${n} of ${total} · target ${target}${part > 1 ? ` · part ${part}` : ""}`,
  slidesCount: blocks,
  summary: (slides, target, checkpoints) =>
    `${blocks(slides)} · ⏱ ${target} · ${checkpoints} checkpoint${checkpoints === 1 ? "" : "s"}`,
  noDeck: "No slide deck for this script: the text only.",
  loadingScript: "Loading the script…",
  scriptUnavailable: (detail) => `Script unavailable: ${detail}`,
  noSessions: "No run-throughs yet.",
  sessionsFailed: "The run-throughs could not be listed.",
  reportUnavailable: (detail, retrying) =>
    `Report unavailable: ${detail}${retrying ? " (trying again…)" : ""}`,
  retryFeedbackFailed: (detail) => `Could not try again: ${detail}`,
  pickLabel: "Rehearse",
  wholeScript: "Whole script",
  slideOption: (n, title, target) => `S${n} — ${title} (${target})`,
  reanalyzeFailed: (detail) => `Could not reanalyse: ${detail}`,
  waitingMic: "Waiting for the microphone…",
  micDenied: "Microphone access was denied. Allow it in the browser and try again.",
  micUnavailable: (detail) => `Microphone unavailable: ${detail}`,
  micReleased: "microphone released before it opened",
  echoCancellation: "echo cancellation",
  noiseSuppression: "noise suppression",
  autoGainControl: "automatic gain control",
  processingKept: (list) => `The browser kept ${list}: pauses may be inaccurate.`,
  micReady: "Microphone ready. Press Space to start.",
  captureUnverified: (problems) => `Capture not verified: ${problems}`,
  uploading: (n) => `sending ${n}`,
  uploadFailed: (n, error) => (error ? `failed ${n}: ${error}` : `failed ${n}`),
  recording: "Recording.",
  startFailed: (detail) => `Could not start: ${detail}`,
  editing: "Paused · editing. Esc leaves the edit.",
  blankEdit: "Empty text: edit not saved.",
  pausedHint: "Paused. Space to resume.",
  recordingBlankEdit: "Recording. Empty text: edit not saved.",
  sendingLast: "Sending the last parts…",
  uploadsFailed: (n) =>
    n === 1
      ? "1 upload failed. Try again, or finish without it."
      : `${n} uploads failed. Try again, or finish without them.`,
  finishing: "Finishing the run-through…",
  finishFailed: (detail) => `Could not finish: ${detail}`,
  escAgain: "Press Esc again to finish",
  blockBreakingLine: "the text cannot have a line starting with '## ' or a line '---'",

  decimal: ".",
  percent: (n) => `${n}%`,
  crutches: "Fillers",
  slidesEdited: (n) =>
    n === 0
      ? "No block edited in this take"
      : n === 1
        ? "1 block edited in this take"
        : `${n} blocks edited in this take`,
  timeLabel: "Time",
  timeValue: (actual, target, delta) => `${actual} of ${target} (${delta})`,
  paceLabel: "Pace",
  paceValue: (wpm, target) => `pace ${wpm} wpm, target ${target}`,
  phonationLabel: "Phonation",
  phonationValue: (pct) => `phonation ${pct}`,
  wordsLabel: "Words",
  wordsNote: "spoken/script",
  pausesLabel: "Pauses",
  nucleiLabel: "Nuclei/s",
  runLabel: "Mean run",
  runValue: (n) => `${n} nuclei`,
  checkpoints: "Checkpoints",
  thSlide: "Block",
  thPlanned: "Planned",
  thActual: "Actual",
  thDelta: "Off by",
  reanalyze: "Reanalyse",
  notRecorded: "not recorded",
  skipped: "skipped",
  noTranscript: "no transcript",
  analysing: "analysing…",
  editedNote: (count, when) => `Edited ${count}× (${when})`,
  editAt: (clock, part) => `at ${clock}, part ${part}`,
  notEdited: "not edited in this take",
  textBefore: "Before the take",
  textFinal: "Final script",
  textSpoken: "What you said",
  longPauses: "Long pauses",
  listenSlide: (n) => `Listen to S${n}`,
  maxPause: (seconds) => `max ${seconds} s`,
  slides: "Blocks",
  thTitle: "Title",
  thActualPlanned: "Actual / planned",
  thWpm: "wpm",
  thNuclei: "nuclei/s",
  thRun: "run",
  thPauses: "Pauses",
  thEdges: "Silence at the edges",
  thTimeline: "Timeline",
  feedback: "Feedback",
  feedbackPending: "Waiting for feedback…",
  feedbackUnavailable: "Feedback unavailable.",
  feedbackRetry: "Try again",
  feedbackOff: "Feedback is off.",
  slideTake: (n) => `Take of S${n} only`,
  recordAgain: (n) => `Record S${n} again`,
  feedbackOnDemand: "A single-block take gets feedback only when asked.",
  feedbackRequest: "Get feedback",
  sessionRowSlide: (when, status, n, actual, target) =>
    `${when} · ${status} · S${n} only · ${actual} of ${target}`,
  missed: "Missed:",
  digressions: "Digressions:",
  strengths: "Strengths",
  issues: "Issues",
  suggestions: "Suggestions",
  coverage: { completa: "complete", parcial: "partial", omitida: "omitted" },
  status: { recording: "in progress", finished: "finished", abandoned: "abandoned" },
  shortDate: (d) => `${d.getDate()} ${MONTHS[d.getMonth()]} ${pad(d.getHours())}:${pad(d.getMinutes())}`,
  sessionRow: (when, status, slides, actual, target) =>
    `${when} · ${status} · ${slides} blocks · ${actual} of ${target}`,

  noAudio: "No audio recorded in this take.",
  part: (n) => ` · part ${n}`,
  playing: (n, title, part, at, total) => `Playing S${n} — ${title}${part} · ${at} / ${total}`,
  play: "▶ Play the take",
  playLabel: "Play the take",
  pause: "Pause",
  audioFailed: (n) => `Could not load the audio of S${n}.`,

  emptyText: "The text cannot be empty.",
  saved: (time) => `✓ saved ${time}`,
  backLink: "← Timed rehearsal",
  reviewSummary: (title, slides, total) => `${title} · ${blocks(slides)} · ${total}`,
  slideFrame: (n) => `Slide ${n}`,
  words: "words",
};
