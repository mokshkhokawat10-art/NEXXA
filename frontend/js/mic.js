// Microphone capture (frontend side of voice input).
//
// Acquires a *physical* microphone via getUserMedia — never a system-audio
// loopback like "Stereo Mix" — runs it through an AudioWorklet that produces
// 16 kHz Int16 PCM, and hands each chunk to a callback.
// Speech-to-text happens on the backend, not here.
//
// Start sequence:
//   1. getUserMedia({audio:true})      -> permission + unlocks device labels
//   2. enumerateDevices()              -> full list with labels
//   3. classify + pick                 -> reject loopbacks, prefer real mics
//   4. reuse the permission stream if it already IS the chosen device,
//      otherwise open the chosen device by exact id and stop the temp stream
//   5. feed the chosen stream into the worklet

import {
  classifyDevices, pickMicrophone, rankInputDevices, rejectedDevices, isLoopbackDevice,
} from './mic-select.js';

const WORKLET_URL = new URL('./mic-worklet.js', import.meta.url);
const TAG = '[NEXXA mic]';

/** Thrown when there is no usable audio input at all. */
export class NoMicrophoneError extends Error {
  constructor(rejected) {
    const list = rejected.map((d) => `"${d.label}"`).join(', ') || 'none';
    super(`No usable microphone found. Rejected loopback devices: ${list}.`);
    this.name = 'NoMicrophoneError';
    this.rejected = rejected;
  }
}

/** Thrown when inputs exist but none is recognisably a physical microphone. */
export class AmbiguousMicrophoneError extends Error {
  constructor(candidates) {
    super('Could not identify a physical microphone automatically. '
        + 'Please select one from the list.');
    this.name = 'AmbiguousMicrophoneError';
    this.candidates = candidates;
  }
}

export class Microphone {
  #stream = null;
  #ctx = null;
  #node = null;
  #device = null;
  #onChunk;
  #onLevel;

  /**
   * @param {(pcm: ArrayBuffer) => void} onChunk  16 kHz mono Int16 PCM
   * @param {(rms: number) => void} [onLevel]     0..1 loudness, ~15x per second
   */
  constructor(onChunk, onLevel) {
    this.#onChunk = onChunk;
    this.#onLevel = onLevel;
  }

  get active() {
    return this.#stream !== null;
  }

  /** The device actually opened: { deviceId, label, score, ... }. */
  get device() {
    return this.#device;
  }

  get sampleRate() {
    return this.#ctx?.sampleRate ?? 0;
  }

  /**
   * Enumerate and classify inputs. Logs every device with its verdict.
   * Labels may be empty before permission is granted — such devices are
   * still listed as usable, just not preferred.
   */
  static async listDevices() {
    const all = await navigator.mediaDevices.enumerateDevices();
    const classified = classifyDevices(all);

    console.groupCollapsed(TAG, `enumerateDevices(): ${all.length} devices, ${classified.length} audioinput`);
    for (const d of all) console.debug('  ', d.kind, JSON.stringify(d.label), d.deviceId.slice(0, 8));
    for (const d of classified) {
      const verdict = d.accepted ? `ACCEPTED score=${d.score}` : 'REJECTED';
      console.info(`  ${verdict}${d.alias ? ' (alias)' : ''}: ${JSON.stringify(d.label)} — ${d.reason}`);
    }
    console.groupEnd();

    return {
      usable: rankInputDevices(all),
      rejected: rejectedDevices(all),
      labelsAvailable: classified.some((d) => d.label),
    };
  }

  /**
   * Start capturing.
   * @param {string|null} preferredId  deviceId chosen by the user, if any
   * @throws NoMicrophoneError         only loopback devices (or none) exist
   * @throws AmbiguousMicrophoneError  inputs exist but none is a recognisable mic
   * @throws DOMException              permission denied etc. (from getUserMedia)
   */
  async start(preferredId = null) {
    if (this.active) return;

    // 1. Permission first. This also unlocks labels for enumerateDevices().
    const permStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const permTrack = permStream.getAudioTracks()[0];
    const permDeviceId = permTrack.getSettings().deviceId;
    console.info(TAG, 'permission granted; browser default input is:', JSON.stringify(permTrack.label));

    let stream = null;
    try {
      // 2 + 3. Enumerate with labels available, then choose.
      const { usable, rejected } = await Microphone.listDevices();
      const { device: chosen, confident } = pickMicrophone(usable, preferredId);

      if (!chosen) throw new NoMicrophoneError(rejected);
      if (!confident) throw new AmbiguousMicrophoneError(usable);

      // 4. Get a stream for the chosen device.
      if (chosen.deviceId === permDeviceId) {
        console.info(TAG, 'permission stream already uses the chosen device; reusing it');
        stream = permStream;
      } else {
        console.info(TAG, 'opening chosen device by exact id:', JSON.stringify(chosen.label));
        stream = await navigator.mediaDevices.getUserMedia({
          audio: {
            deviceId: { exact: chosen.deviceId },
            channelCount: 1,
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        });
        permStream.getTracks().forEach((t) => t.stop());
      }

      // Belt and braces: confirm the browser gave us what we asked for.
      const track = stream.getAudioTracks()[0];
      if (isLoopbackDevice(track.label)) {
        throw new NoMicrophoneError([{ label: track.label }]);
      }

      this.#device = { ...chosen, label: track.label || chosen.label };
      this.#stream = stream;
    } catch (err) {
      // Never leave a mic open on failure.
      permStream.getTracks().forEach((t) => t.stop());
      stream?.getTracks().forEach((t) => t.stop());
      throw err;
    }

    // 5. Pipe into the worklet.
    await this.#startWorklet();

    const s = this.#stream.getAudioTracks()[0].getSettings();
    console.info(TAG, 'SELECTED deviceId:', s.deviceId);
    console.info(TAG, 'SELECTED label   :', this.#device.label);
    console.info(TAG, 'audio config:', {
      contextSampleRate: this.#ctx.sampleRate,
      trackSampleRate: s.sampleRate,
      channelCount: s.channelCount,
      echoCancellation: s.echoCancellation,
      noiseSuppression: s.noiseSuppression,
      autoGainControl: s.autoGainControl,
    });
  }

  async stop() {
    if (!this.active) return;
    this.#node?.disconnect();
    this.#stream.getTracks().forEach((t) => t.stop());
    await this.#ctx?.close();
    this.#node = this.#ctx = this.#stream = this.#device = null;
    this.#onLevel?.(0);
  }

  async #startWorklet() {
    // Ask for 16 kHz directly; the browser resamples the hardware rate for us.
    // If it refuses, the worklet resamples instead.
    this.#ctx = new AudioContext({ sampleRate: 16000 });
    await this.#ctx.audioWorklet.addModule(WORKLET_URL);

    const source = this.#ctx.createMediaStreamSource(this.#stream);
    this.#node = new AudioWorkletNode(this.#ctx, 'mic-processor', {
      numberOfInputs: 1,
      numberOfOutputs: 0,
      channelCount: 1,
    });
    this.#node.port.onmessage = ({ data }) => {
      this.#onChunk(data.pcm);
      this.#onLevel?.(data.rms);
    };
    source.connect(this.#node);

    if (this.#ctx.state === 'suspended') await this.#ctx.resume();
  }
}
