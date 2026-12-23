export type CaptionCue = { id: number; start: string; end: string; text: string };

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

/** Studio SRT only: ordered, non-overlapping cues with plain text, no new timing claims. */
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

export function exportCaptionGuide(cues: readonly CaptionCue[], edits: Readonly<Record<number, string>>): string {
  return cues.map(cue => {
    const text = normalized(edits[cue.id] ?? cue.text);
    if (!validCaptionText(text)) throw new Error('Every caption must have text and no blank lines.');
    return `${cue.id}\n${cue.start} --> ${cue.end}\n${text}\n`;
  }).join('\n');
}
