export type Mode = "read_aloud" | "spontaneous";

export interface SessionInfo {
  id: number;
  mode: Mode;
  pause_threshold_ms: number;
  created_at: string;
}

export interface UploadResult {
  id: number;
  wav_path: string;
  duration_ms: number;
  capture_verification: { ok: boolean; problems: string[] };
}

async function checkOk(resp: Response): Promise<Response> {
  if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`);
  return resp;
}

export async function createSession(mode: Mode): Promise<{ id: number }> {
  const resp = await fetch("/api/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode }),
  });
  return (await checkOk(resp)).json();
}

export async function listSessions(): Promise<SessionInfo[]> {
  return (await checkOk(await fetch("/api/sessions"))).json();
}

export async function uploadRecording(
  sessionId: number,
  wav: Blob,
  captureSettings: MediaTrackSettings,
): Promise<UploadResult> {
  const form = new FormData();
  form.append("audio", wav, "recording.wav");
  form.append("capture_meta", JSON.stringify(captureSettings));
  const resp = await fetch(`/api/sessions/${sessionId}/recordings`, {
    method: "POST",
    body: form,
  });
  return (await checkOk(resp)).json();
}
