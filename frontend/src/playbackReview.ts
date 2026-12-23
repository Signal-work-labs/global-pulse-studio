export type PlaybackState = 'waiting' | 'partial' | 'complete' | 'error';
export type PlaybackProgress = { state: PlaybackState; percent: number; nextUnplayed: number };
export const emptyPlayback: PlaybackProgress = { state: 'waiting', percent: 0, nextUnplayed: 0 };

/** Browser-reported played ranges, not currentTime or ended, so scrubbing cannot mark a cut reviewed.
 * Permit only a tiny aggregate rounding gap (up to 1%, capped at 250ms).
 */
export function playbackProgress(duration: number, ranges: readonly (readonly [number, number])[]): PlaybackProgress {
  if (!Number.isFinite(duration) || duration <= 0) return emptyPlayback;
  const valid = ranges.filter(([start, end]) => Number.isFinite(start) && Number.isFinite(end) && end > start)
    .map(([start, end]) => [Math.max(0, start), Math.min(duration, end)] as const)
    .filter(([start, end]) => end > start).sort((a, b) => a[0] - b[0]);
  let end = 0, watched = 0, nextUnplayed: number | undefined;
  const tolerance = Math.min(.25, duration * .01);
  for (const [start, finish] of valid) {
    if (start > end) {
      if (nextUnplayed === undefined && start - end > .01) nextUnplayed = end;
      watched += finish - start;
    } else if (finish > end) watched += finish - end;
    end = Math.max(end, finish);
  }
  if (watched <= 0) return emptyPlayback;
  if (duration - watched <= tolerance) return { state: 'complete', percent: 100, nextUnplayed: 0 };
  return { state: 'partial', percent: Math.min(99, Math.floor(watched / duration * 100)),
    nextUnplayed: nextUnplayed ?? (end < duration ? end : 0) };
}

export function readPlayback(video: Pick<HTMLMediaElement, 'duration' | 'played' | 'error'>): PlaybackProgress {
  if (video.error) return { ...emptyPlayback, state: 'error' };
  const ranges: [number, number][] = Array.from({length:video.played.length}, (_,i) => [video.played.start(i), video.played.end(i)]);
  return playbackProgress(video.duration, ranges);
}
