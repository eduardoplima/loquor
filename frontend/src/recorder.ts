import { encodeWav } from "./wav";

/** Records lossless PCM from a MediaStream via an AudioWorklet, producing a WAV blob. */
export class PcmRecorder {
  private context: AudioContext | null = null;
  private chunks: Float32Array[] = [];
  private paused = false;
  protected sampleRate = 48000;

  async start(stream: MediaStream): Promise<void> {
    this.chunks = [];
    this.paused = false;
    this.context = new AudioContext();
    this.sampleRate = this.context.sampleRate;
    await this.context.audioWorklet.addModule("/pcm-worklet.js");
    const source = this.context.createMediaStreamSource(stream);
    const worklet = new AudioWorkletNode(this.context, "pcm-writer");
    worklet.port.onmessage = (e: MessageEvent<Float32Array>) => {
      this.pushChunk(e.data);
    };
    source.connect(worklet);
  }

  protected pushChunk(chunk: Float32Array): void {
    if (!this.paused) this.chunks.push(chunk);
  }

  /** Stops keeping audio, with the microphone still open; resume() takes up where it left,
   * so the take has no gap for the time spent paused. */
  pause(): void {
    this.paused = true;
  }

  resume(): void {
    this.paused = false;
  }

  protected started(): boolean {
    return this.context !== null;
  }

  async cancel(): Promise<void> {
    if (this.context && this.context.state !== "closed")
      await this.context.close();
    this.context = null;
    this.chunks = [];
    this.paused = false;
  }

  /** Encodes what has been captured since start()/the last cut() and keeps recording. */
  cut(): Blob {
    if (!this.started()) throw new Error("recorder not started");
    return this.encodeChunks();
  }

  async stop(): Promise<Blob> {
    if (!this.context) throw new Error("recorder not started");
    const blob = this.encodeChunks();
    await this.context.close();
    this.context = null;
    this.paused = false;
    return blob;
  }

  private encodeChunks(): Blob {
    const total = this.chunks.reduce((n, c) => n + c.length, 0);
    const samples = new Float32Array(total);
    let offset = 0;
    for (const chunk of this.chunks) {
      samples.set(chunk, offset);
      offset += chunk.length;
    }
    this.chunks = [];
    return new Blob([encodeWav(samples, this.sampleRate)], { type: "audio/wav" });
  }
}
