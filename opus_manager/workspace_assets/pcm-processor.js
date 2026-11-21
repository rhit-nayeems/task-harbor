class HarborPCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.chunk = new Float32Array(2048);
    this.count = 0;
    this.port.onmessage = () => {
      this.flush();
      this.port.postMessage({finished: true});
    };
  }

  flush() {
    if (!this.count) return;
    const samples = this.chunk.slice(0, this.count);
    this.port.postMessage({samples}, [samples.buffer]);
    this.count = 0;
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    for (const sample of channel) {
      this.chunk[this.count++] = sample;
      if (this.count === this.chunk.length) this.flush();
    }
    return true;
  }
}

registerProcessor("harbor-pcm", HarborPCM);
