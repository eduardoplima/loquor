/** Mic access with all audio processing disabled (CLAUDE.md trap #6), plus readback. */

export interface MicCapture {
  stream: MediaStream;
  /** What the browser reports it actually applied — sent to the server for verification. */
  settings: MediaTrackSettings;
}

export async function openMic(): Promise<MicCapture> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: false,
      noiseSuppression: false,
      autoGainControl: false,
      channelCount: 1,
    },
  });
  const settings = stream.getAudioTracks()[0].getSettings();
  return { stream, settings };
}

export function closeMic(capture: MicCapture): void {
  for (const track of capture.stream.getTracks()) track.stop();
}
