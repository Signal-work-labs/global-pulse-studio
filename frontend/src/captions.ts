export type CaptionCue = { id: number; start: string; end: string; text: string };
export type CaptionTiming = Pick<CaptionCue, 'start' | 'end'>;

export function captionTimecode(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0 || seconds > 3600) throw new Error('Time must be inside the rendered cut.');
  const ms = Math.round(seconds * 1000);
  const pad = (n: number, size = 2) => String(n).padStart(size, '0');
  return `${pad(Math.floor(ms / 3600000))}:${pad(Math.floor(ms / 60000) % 60)}:${pad(Math.floor(ms / 1000) % 60)},${pad(ms % 1000, 3)}`;
}

export function validateCaptionTiming(cues: readonly CaptionCue[], timing: Readonly<Record<number, CaptionTiming>>, duration: number): void {
  if (!Number.isFinite(duration) || duration <= 0 || duration > 3600) throw new Error('Wait for the rendered video to load.');
  const limit = Math.floor(duration * 1000 + 1e-7);
  let previousEnd = 0;
  for (const cue of cues) {
    const value = timing[cue.id] ?? cue;
    const start = Math.round(captionSeconds(value.start) * 1000);
    const end = Math.round(captionSeconds(value.end) * 1000);
    if (start < previousEnd) throw new Error('Captions cannot overlap. Adjust the neighbouring cue first.');
    if (end <= start) throw new Error('The end must be after the start.');
    if (end > limit) throw new Error('Captions cannot extend past the rendered video.');
    previousEnd = end;
  }
}

const clock = /^\d{2}:[0-5]\d:[0-5]\d,\d{3}$/;
export function captionSeconds(value: string): number {
  if (!clock.test(value)) throw new Error('The caption guide has an invalid timecode.');
  const [h, m, s, ms] = value.split(/[:,]/).map(Number);
  return h * 3600 + m * 60 + s + ms / 1000;
}

const normalized = (s: string) => s.replace(/\r\n?/g, '\n');
export function validCaptionText(text: string): boolean {
  const value = normalized(text);
  return value.length <= 2000 && !!value.trim() &&
    !value.split('\n').some(line => !line.trim()) &&
    !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(value);
}

/** Studio SRT only: ordered, non-overlapping cues with plain text; edits are validated separately against the render. */
export function parseCaptionGuide(source: string): CaptionCue[] {
  const value = normalized(source).replace(/^\uFEFF/, '').trim();
  if (!value) throw new Error('This render has no caption cues.');
  if (value.length > 512 * 1024) throw new Error('The caption guide is too large to edit here.');
  const blocks = value.split(/\n[ \t]*\n+/);
  if (blocks.length > 2000) throw new Error('The caption guide has too many cues to edit here.');
  let previousEnd = 0;
  return blocks.map((block, i) => {
    const [number, timing, ...lines] = block.split('\n');
    const match = timing?.match(/^(\d{2}:[0-5]\d:[0-5]\d,\d{3}) --> (\d{2}:[0-5]\d:[0-5]\d,\d{3})$/);
    const text = lines.join('\n');
    if (number !== String(i + 1) || !match || !validCaptionText(text)) throw new Error('The caption guide could not be read safely.');
    const start = captionSeconds(match[1]), end = captionSeconds(match[2]);
    if (start < previousEnd || end <= start || end > 3600) throw new Error('The caption guide has invalid or overlapping timing.');
    previousEnd = end;
    return { id: i + 1, start: match[1], end: match[2], text };
  });
}

export function exportCaptionGuide(cues: readonly CaptionCue[], edits: Readonly<Record<number, string>>,
  timing: Readonly<Record<number, CaptionTiming>> = {}, duration = NaN): string {
  if (Object.keys(timing).length) validateCaptionTiming(cues, timing, duration);
  return cues.map(cue => {
    const text = normalized(edits[cue.id] ?? cue.text);
    if (!validCaptionText(text)) throw new Error('Every caption must have text and no blank lines.');
    const time = timing[cue.id] ?? cue;
    return `${cue.id}\n${time.start} --> ${time.end}\n${text}\n`;
  }).join('\n');
}
