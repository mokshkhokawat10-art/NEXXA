// Microphone device selection policy.
//
// Pure functions, no browser APIs — so the policy can be unit-tested.
// Given the list from `enumerateDevices()`, decide which audio input is a
// real physical microphone and which is a system-audio loopback that must
// never be used for voice input.
//
// NOTE: MediaDeviceInfo exposes its fields as prototype getters, so
// `{...device}` yields an empty object. Always go through `toPlain()`.

// Loopback / system-audio capture devices. Rejected ONLY when the label
// clearly says so. An empty or unknown label is never treated as loopback.
const LOOPBACK_PATTERNS = [
  /stereo\s*mix/i,
  /what\s*u\s*hear/i,
  /loopback/i,
  /\bmonitor\b/i,
  /wave\s*out\s*mix/i,
  /cable\s*output/i,   // VB-Audio Virtual Cable
  /voicemeeter/i,
];

// Higher score = preferred. First match wins.
const PREFERENCE = [
  { score: 100, re: /microphone\s*array/i },
  { score: 90,  re: /internal\s*microphone/i },
  { score: 80,  re: /built[-\s]*in\s*(microphone|mic)/i },
  { score: 70,  re: /\bmicrophone\b/i },
  { score: 60,  re: /\bmic\b/i },
  { score: 50,  re: /headset|earphone|earbuds|airpods/i },
];

// Below this score we can't be sure it's a physical mic: list it, but let
// the user confirm rather than auto-starting on it.
export const CONFIDENT_SCORE = 50;
export const UNKNOWN_SCORE = 10;

// Browser pseudo-devices that alias whatever the OS default is. We want the
// concrete device so the label we show is the real one.
const ALIAS_IDS = new Set(['default', 'communications']);

/** Copy a MediaDeviceInfo (or plain object) into a plain object. */
export function toPlain(d) {
  return {
    deviceId: d.deviceId ?? '',
    kind: d.kind ?? '',
    label: d.label ?? '',
    groupId: d.groupId ?? '',
  };
}

export function isLoopbackDevice(label) {
  return LOOPBACK_PATTERNS.some((re) => re.test(label ?? ''));
}

export function scoreDevice(label) {
  for (const { score, re } of PREFERENCE) {
    if (re.test(label ?? '')) return score;
  }
  return UNKNOWN_SCORE; // unknown or empty label: usable, not preferred
}

/**
 * Classify every audio input. Nothing is dropped here; each entry says
 * whether it was accepted and why. Aliases ("default"/"communications")
 * are marked so the UI can hide the duplicates.
 * @returns {Array<{deviceId,kind,label,groupId,score,accepted,reason,alias}>}
 */
export function classifyDevices(devices) {
  return devices.map(toPlain)
    .filter((d) => d.kind === 'audioinput')
    .map((d) => {
      const alias = ALIAS_IDS.has(d.deviceId);
      if (isLoopbackDevice(d.label)) {
        return { ...d, score: 0, accepted: false, alias, reason: 'loopback/system-audio device' };
      }
      const score = scoreDevice(d.label);
      const reason = score >= CONFIDENT_SCORE ? 'physical microphone'
                   : d.label ? 'unknown device type (label not recognised)'
                   : 'label unavailable (permission not yet granted)';
      return { ...d, score, accepted: true, alias, reason };
    });
}

/**
 * Usable inputs, best first. Loopbacks and alias entries excluded.
 * Deterministic: score desc, then label asc, then deviceId asc.
 */
export function rankInputDevices(devices) {
  return classifyDevices(devices)
    .filter((d) => d.accepted && !d.alias)
    .sort((a, b) =>
      b.score - a.score ||
      a.label.localeCompare(b.label) ||
      a.deviceId.localeCompare(b.deviceId));
}

/** Loopback devices (concrete, not aliases), for showing what was rejected. */
export function rejectedDevices(devices) {
  return classifyDevices(devices).filter((d) => !d.accepted && !d.alias);
}

/**
 * Choose the microphone to open.
 * @param devices        result of enumerateDevices()
 * @param preferredId    a deviceId the user picked explicitly (optional)
 * @returns {{device, confident}}  device is null if no usable input exists.
 *          confident=false means the pick is a guess the user should confirm.
 */
export function pickMicrophone(devices, preferredId = null) {
  const ranked = rankInputDevices(devices);
  if (preferredId) {
    const chosen = ranked.find((d) => d.deviceId === preferredId);
    if (chosen) return { device: chosen, confident: true }; // explicit choice
    // A stale/loopback preference is ignored, never honoured.
  }
  const best = ranked[0] ?? null;
  return { device: best, confident: best !== null && best.score >= CONFIDENT_SCORE };
}
