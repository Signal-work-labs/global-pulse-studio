// Measure the mono PCM preview produced by toVoiceWav, not the original file's encoding.
// This is a sample-level estimate, not a loudness, speech, or true-peak certification.
export interface TakeLevels {
  peakDb: number | null;
  quietFraction: number;
  leadingQuiet: number;
  trailingQuiet: number;
  nearLimit: boolean;
  duration: number;
}

export function measureTake(wav: ArrayBuffer): TakeLevels {
  const view = new DataView(wav);
  const id = (offset: number) => String.fromCharCode(...new Uint8Array(wav, offset, 4));
  if (wav.byteLength < 46 || id(0) !== 'RIFF' || id(8) !== 'WAVE' ||
      id(12) !== 'fmt ' || id(36) !== 'data' || view.getUint32(16, true) !== 16 ||
      view.getUint16(20, true) !== 1 || view.getUint16(22, true) !== 1 ||
      view.getUint16(34, true) !== 16 || view.getUint32(40, true) !== wav.byteLength - 44 ||
      (wav.byteLength - 44) % 2 !== 0) throw new Error('Invalid mono PCM preview.');
  const rate = view.getUint32(24, true);
  if (rate !== 24000) throw new Error('Unexpected preview sample rate.');
  const samples = (wav.byteLength - 44) / 2;
  const windowSize = rate / 10;
  const quietRms = 10 ** (-45 / 20);
  let peak = 0, quiet = 0, leading = 0, trailing = 0, heard = false;
  for (let start = 0; start < samples; start += windowSize) {
    const n = Math.min(windowSize, samples - start);
    let squares = 0;
    for (let i = 0; i < n; i++) {
      const value = view.getInt16(44 + 2 * (start + i), true) / 32768;
      peak = Math.max(peak, Math.abs(value));
      squares += value * value;
    }
    if (Math.sqrt(squares / n) < quietRms) {
      quiet += n;
      if (!heard) leading += n;
      trailing += n;
    } else {
      heard = true;
      trailing = 0;
    }
  }
  return { peakDb: peak ? 20 * Math.log10(peak) : null,
    quietFraction: quiet / samples, leadingQuiet: leading / rate, trailingQuiet: trailing / rate,
    nearLimit: peak >= .995, duration: samples / rate };
}

export function levelAdvice(levels: TakeLevels): string[] {
  const warnings = [];
  if (levels.peakDb === null) return ['No audible signal in the decoded take. Check the microphone or choose a different file.'];
  if (levels.nearLimit) warnings.push('Peaks are close to the digital limit. Listen for distortion; lower microphone gain and retake if needed.');
  if (levels.peakDb < -28) warnings.push('Recording level is very low. Move closer to the microphone or raise its input level.');
  if (levels.quietFraction >= .8) warnings.push('Most of this take is very quiet. Listen to check that the intended narration was captured.');
  else if (levels.leadingQuiet >= 1 || levels.trailingQuiet >= 1) {
    const pauses = [levels.leadingQuiet >= 1 ? `${levels.leadingQuiet.toFixed(1)} s at the start` : '',
      levels.trailingQuiet >= 1 ? `${levels.trailingQuiet.toFixed(1)} s at the end` : ''].filter(Boolean);
    warnings.push(`About ${pauses.join(' and ')} is very quiet. Preview and trim if the pause is unintended.`);
  }
  return warnings;
}
