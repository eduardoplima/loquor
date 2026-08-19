// AudioWorklet processor: forwards raw Float32 PCM chunks (channel 0) to the main thread.
class PcmWriter extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0][0];
    if (channel) this.port.postMessage(channel.slice(0));
    return true;
  }
}
registerProcessor("pcm-writer", PcmWriter);
