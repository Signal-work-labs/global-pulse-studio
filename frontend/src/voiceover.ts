export const FPS = 30;
export const MAX_TAKE = 8 * 1024 * 1024;
export const MAX_TAKE_SECONDS = 175;
export type VideoFormat = 'short' | 'long';
export const videoFormats = {
  short: { label: 'Short', aspect: '9:16', minutes: 3, scenes: 24, totalMB: 32 },
  long: { label: 'Long-form', aspect: '16:9', minutes: 15, scenes: 80, totalMB: 48 },
} as const;

export type CutScene = [shotNumber: number, frames: number | null];

export function moveScene(order: number[], from: number, to: number) {
  if (from < 0 || from >= order.length || to < 0 || to >= order.length || to === from) return order;
  const next = [...order];
  next.splice(to, 0, ...next.splice(from, 1));
  return next;
}

interface TimedShot { shot_number: number; duration_seconds?: number | null; }
export function layoutVoiceover<T extends TimedShot>(shots: T[], durations: Record<number, number>, overrides: Record<number, number> = {}) {
  let start = 0;
  return shots.map(shot => {
    const planned = overrides[shot.shot_number] ?? Math.max(FPS, Math.ceil((shot.duration_seconds || 0) * FPS - 1e-6));
    const take = Math.max(0, Math.ceil((durations[shot.shot_number] || 0) * FPS - 1e-6));
    const frames = Math.max(planned, take);
    const scene = { shot, start, frames, planned, take };
    start += frames;
    return scene;
  });
}

export const frameLabel = (frames: number) => {
  const whole = Math.floor(frames / FPS);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}.${String(Math.floor(frames % FPS * 10 / FPS))}`;
};

export function monoWav(channels: Float32Array[], sampleRate: number, first = 0, last = channels[0]?.length || 0) {
  const count = last - first;
  const data = new ArrayBuffer(44 + 2 * count);
  const view = new DataView(data);
  const id = (at: number, text: string) => [...text].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  id(0, 'RIFF'); view.setUint32(4, data.byteLength - 8, true); id(8, 'WAVE');
  id(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  id(36, 'data'); view.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i++) {
    const mixed = channels.reduce((sum, ch) => sum + ch[first + i], 0) / channels.length;
    const sample = Math.max(-1, Math.min(1, mixed));
    view.setInt16(44 + 2 * i, Math.round(sample * (sample < 0 ? 32768 : 32767)), true);
  }
  return data;
}

export async function toVoiceWav(input: Blob, startSeconds = 0, trimEndSeconds = 0) {
  // Decode to a fixed rate and keep a portable mono PCM track.
  const context = new OfflineAudioContext(1, 1, 24_000);
  const audio = await context.decodeAudioData(await input.arrayBuffer());
  const first = Math.round(startSeconds * audio.sampleRate);
  const last = audio.length - Math.round(trimEndSeconds * audio.sampleRate);
  if (first < 0 || last - first < audio.sampleRate / 5) throw new Error('Leave at least 0.2 seconds of audio.');
  const channels = Array.from({ length: audio.numberOfChannels }, (_, i) => audio.getChannelData(i));
  return { wav: monoWav(channels, audio.sampleRate, first, last), seconds: (last - first) / audio.sampleRate };
}

/** Read only known, stored entries in a recording kit produced by Studio. */
async function storedKitEntry(kit: Blob, expected: string, type: string, maxBytes: number): Promise<Blob | undefined> {
  let offset = 0;
  for (let entry = 0; entry < 8 && offset + 30 <= kit.size; entry++) {
    const head = new DataView(await kit.slice(offset, offset + 30).arrayBuffer());
    if (head.getUint32(0, true) !== 0x04034b50 || head.getUint16(6, true) & 9) break;
    const size = head.getUint32(18, true);
    const nameLen = head.getUint16(26, true);
    const start = offset + 30 + nameLen + head.getUint16(28, true);
    if (!nameLen || nameLen > 512 || start + size > kit.size) break;
    const name = await kit.slice(offset + 30, offset + 30 + nameLen).text();
    if (name === expected) {
      return head.getUint16(8, true) === 0 && size > 0 && size <= maxBytes
        ? kit.slice(start, start + size, type) : undefined;
    }
    offset = start + size;
  }
}

/** The app ZIP writes the MP4 uncompressed; do not extract arbitrary archives. */
export async function kitVideo(kit: Blob, format: VideoFormat = 'short', narrated = true): Promise<Blob> {
  const video = await storedKitEntry(kit, `${narrated ? "narrated" : "silent"}-${format}.mp4`, 'video/mp4', kit.size);
  if (video) return video;
  throw new Error('Couldn’t open the video preview. Download the recording kit and open the MP4 inside it.');
}

/** New kits store the small caption guide uncompressed; old kits remain downloadable. */
export async function kitCaptionGuide(kit: Blob): Promise<string> {
  const guide = await storedKitEntry(kit, 'caption-guide.srt', 'text/plain;charset=utf-8', 512 * 1024);
  if (!guide) throw new Error('No editable caption guide in this render. Download the recording kit or render again.');
  return new TextDecoder('utf-8', { fatal: true }).decode(await guide.arrayBuffer());
}


export type RunningScene = {
  start: number;
  frames: number;
  shot: { shot_number: number; narration: string; broll?: string | null; citations?: { text?: string | null; url?: string | null }[] };
};

export function sceneAtFrame<T extends RunningScene>(scenes: readonly T[], frame: number): T | undefined {
  return scenes.find(scene => frame >= scene.start && frame < scene.start + scene.frames);
}

export function timelineTicks(total: number, pixelsPerSecond: number): number[] {
  const stride = [1, 2, 5, 10, 20, 30, 60, 120, 300].find(seconds => seconds * pixelsPerSecond >= 70) ?? 300;
  return Array.from({ length: Math.ceil(total / (stride * FPS)) }, (_, i) => i * stride * FPS);
}

export function sceneScript(title: string, scenes: readonly RunningScene[]): string {
  return [title, ...scenes.map((scene, i) => [
    "Scene " + scene.shot.shot_number + " · cut position " + (i + 1),
    frameLabel(scene.start) + " → " + frameLabel(scene.start + scene.frames),
    "",
    scene.shot.narration.trim() || "No narration written for this scene.",
    ...(scene.shot.broll?.trim() ? ["", "Picture cue: " + scene.shot.broll.trim()] : []),
    ...(scene.shot.citations?.length ? ["", ...scene.shot.citations.map(c => {
      const url = c.url && /^https?:\/\//i.test(c.url) ? c.url : "";
      return "Source: " + (c.text?.trim() || url || "See script evidence") + (url && c.text?.trim() ? " — " + url : "");
    })] : []),
  ].join("\n"))].join("\n\n") + "\n";
}

export function narrationSeconds(text: string, wordsPerMinute = 145): number {
  const wordCount = text.trim().split(/\s+/).filter(Boolean).length;
  return Math.ceil(wordCount / (wordsPerMinute > 0 ? wordsPerMinute : 145) * 60);
}


export function sceneReadiness(visual: boolean, take: boolean, sources: 'blocked' | 'unchecked' | 'ok') {
  const gaps: { label: string; blocksExport?: boolean }[] = [];
  if (sources === 'blocked') gaps.push({ label: 'Sources need review', blocksExport: true });
  else if (sources === 'unchecked') gaps.push({ label: 'Sources not checked' });
  if (!visual) gaps.push({ label: 'No visual' });
  if (!take) gaps.push({ label: 'No take' });
  return gaps;
}
