import { encodeWav } from "./wav";

/** Records lossless PCM from a MediaStream via an AudioWorklet, producing a WAV blob. */
export class PcmRecorder {
  private context: AudioContext | null = null;
  private chunks: Float32Array[] = [];

  async start(stream: MediaStream): Promise<void> {
    this.chunks = [];
    this.context = new AudioContext();
    await this.context.audioWorklet.addModule("/pcm-worklet.js");
    const source = this.context.createMediaStreamSource(stream);
    const worklet = new AudioWorkletNode(this.context, "pcm-writer");
    worklet.port.onmessage = (e: MessageEvent<Float32Array>) => {
      this.chunks.push(e.data);
    };
    source.connect(worklet);
  }

  async cancel(): Promise<void> {
    if (this.context && this.context.state !== "closed")
      await this.context.close();
    this.context = null;
    this.chunks = [];
  }

  async stop(): Promise<Blob> {
    if (!this.context) throw new Error("recorder not started");
    const sampleRate = this.context.sampleRate;
    await this.context.close();
    this.context = null;

    const total = this.chunks.reduce((n, c) => n + c.length, 0);
    const samples = new Float32Array(total);
    let offset = 0;
    for (const chunk of this.chunks) {
      samples.set(chunk, offset);
      offset += chunk.length;
    }
    this.chunks = [];
    return new Blob([encodeWav(samples, sampleRate)], { type: "audio/wav" });
  }
}
