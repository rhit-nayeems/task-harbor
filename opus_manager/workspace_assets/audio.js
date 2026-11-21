const RATE = 16000;
const LIMIT = 120;

function wav(samples) {
  const bytes = new ArrayBuffer(44 + samples.length * 2);
  const data = new DataView(bytes);
  const label = (offset, value) => [...value].forEach((character, index) => data.setUint8(offset + index, character.charCodeAt(0)));
  label(0, "RIFF");
  data.setUint32(4, bytes.byteLength - 8, true);
  label(8, "WAVE");
  label(12, "fmt ");
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true);
  data.setUint16(22, 1, true);
  data.setUint32(24, RATE, true);
  data.setUint32(28, RATE * 2, true);
  data.setUint16(32, 2, true);
  data.setUint16(34, 16, true);
  label(36, "data");
  data.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, index) => data.setInt16(44 + 2 * index,
    Math.round(Math.max(-1, Math.min(1, sample)) * 32767), true));
  return bytes;
}

export async function normalizeAudio(file) {
  if (file.size > 32 * 1024 * 1024) throw new Error("Choose an audio file smaller than 32 MB.");
  const context = new AudioContext();
  try {
    const audio = await context.decodeAudioData(await file.arrayBuffer());
    if (audio.duration > LIMIT) throw new Error("Choose an audio clip of up to two minutes.");
    const converter = new OfflineAudioContext(1, Math.max(1, Math.round(audio.duration * RATE)), RATE);
    const source = converter.createBufferSource();
    source.buffer = audio;
    source.connect(converter.destination);
    source.start();
    return wav((await converter.startRendering()).getChannelData(0));
  } finally {
    await context.close();
  }
}

export async function recordAudio() {
  if (!navigator.mediaDevices?.getUserMedia || !globalThis.AudioWorkletNode) {
    throw new Error("Microphone capture is unavailable in this window. Choose an audio file instead.");
  }
  const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1}});
  let context;
  const close = () => {
    stream.getTracks().forEach((track) => track.stop());
    if (context?.state !== "closed") context?.close().catch(() => {});
  };
  try {
    context = new AudioContext({sampleRate: RATE});
    await context.audioWorklet.addModule("/pcm-processor.js");
    const node = new AudioWorkletNode(context, "harbor-pcm", {channelCount: 1, outputChannelCount: [1]});
    context.createMediaStreamSource(stream).connect(node);
    node.connect(context.destination);
    await context.resume();
    const samples = new Float32Array(LIMIT * RATE);
    let count = 0, finished;
    node.port.onmessage = ({data}) => {
      if (data.samples) {
        const piece = data.samples.subarray(0, samples.length - count);
        samples.set(piece, count);
        count += piece.length;
      }
      if (data.finished) finished?.();
    };
    return {
      close,
      async wav() {
        try {
          await new Promise((resolve) => {
            finished = resolve;
            node.port.postMessage("finish");
            setTimeout(resolve, 350);
          });
          if (!count) throw new Error("No microphone audio was recorded.");
          return wav(samples.subarray(0, count));
        } finally { close(); }
      },
    };
  } catch (error) {
    close();
    throw error;
  }
}
