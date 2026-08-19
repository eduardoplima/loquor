import { createSession, listSessions, uploadRecording, type Mode } from "./api";
import { closeMic, openMic, type MicCapture } from "./capture";
import { PcmRecorder } from "./recorder";

const recordBtn = document.querySelector<HTMLButtonElement>("#record")!;
const modeSelect = document.querySelector<HTMLSelectElement>("#mode")!;
const statusEl = document.querySelector<HTMLDivElement>("#status")!;
const sessionsBody = document.querySelector<HTMLTableSectionElement>("#sessions tbody")!;

let mic: MicCapture | null = null;
const recorder = new PcmRecorder();

function setStatus(html: string): void {
  statusEl.innerHTML = html;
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

async function startRecording(): Promise<void> {
  mic = await openMic();
  await recorder.start(mic.stream);
  recordBtn.textContent = "Stop";
  recordBtn.classList.add("recording");
  setStatus("Recording…");
}

async function stopRecording(): Promise<void> {
  if (!mic) return;
  const wav = await recorder.stop();
  const settings = mic.settings;
  closeMic(mic);
  mic = null;
  recordBtn.textContent = "Record";
  recordBtn.classList.remove("recording");

  setStatus("Uploading…");
  const session = await createSession(modeSelect.value as Mode);
  const result = await uploadRecording(session.id, wav, settings);

  const v = result.capture_verification;
  const verdict = v.ok
    ? `<span class="ok">capture verified: processing disabled</span>`
    : `<span class="warn">capture problems:\n${v.problems.join("\n")}</span>`;
  setStatus(
    `Recording ${result.id} stored (${(result.duration_ms / 1000).toFixed(1)} s).\n${verdict}`,
  );
  await refreshSessions();
}

recordBtn.addEventListener("click", () => {
  const action = mic ? stopRecording() : startRecording();
  action.catch((err: unknown) => setStatus(`<span class="warn">${String(err)}</span>`));
});

refreshSessions().catch((err: unknown) => setStatus(`<span class="warn">${String(err)}</span>`));
