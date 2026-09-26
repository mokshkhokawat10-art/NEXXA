// AudioWorklet processor: runs on the audio thread.
//
// Takes Float32 mono audio at the context sample rate, resamples to
// 16 kHz if needed, converts to Int16, and posts fixed-size chunks
// (plus an RMS level) to the main thread.

const TARGET_RATE = 16000;
const CHUNK_SAMPLES = 1024; // 64 ms @ 16 kHz

class MicProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / TARGET_RATE; // `sampleRate` is a worklet global
    this.pos = 0;                          // fractional read position for resampling
    this.chunk = new Int16Array(CHUNK_SAMPLES);
    this.filled = 0;
    this.sumSq = 0;
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (!input) return true;

    if (this.ratio === 1) {
      for (let i = 0; i < input.length; i++) this.push(input[i]);
    } else {
      // Linear-interpolation resample.
      while (this.pos < input.length - 1) {
        const i = Math.floor(this.pos);
        const frac = this.pos - i;
        this.push(input[i] + (input[i + 1] - input[i]) * frac);
        this.pos += this.ratio;
      }
      this.pos -= input.length;
    }
    return true;
  }

  push(sample) {
    const s = Math.max(-1, Math.min(1, sample));
    this.chunk[this.filled++] = s < 0 ? s * 0x8000 : s * 0x7fff;
    this.sumSq += s * s;

    if (this.filled === CHUNK_SAMPLES) {
      const rms = Math.sqrt(this.sumSq / CHUNK_SAMPLES);
      const buf = this.chunk.buffer.slice(0);
      this.port.postMessage({ pcm: buf, rms }, [buf]);
      this.filled = 0;
      this.sumSq = 0;
    }
  }
}

registerProcessor('mic-processor', MicProcessor);
