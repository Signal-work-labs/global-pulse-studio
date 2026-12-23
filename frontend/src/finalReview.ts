import type { PlaybackState } from './playbackReview';

export type ReviewScene = {
  number: number;
  sourceBlocked: boolean;
  hasVisual: boolean;
  credit?: string | null;
  hasTake: boolean;
};

export function reviewGaps(scenes: readonly ReviewScene[]) {
  return {
    evidence: scenes.filter(s => s.sourceBlocked).map(s => s.number),
    visuals: scenes.filter(s => !s.hasVisual).map(s => s.number),
    credits: scenes.filter(s => s.hasVisual && !s.credit?.trim()).map(s => s.number),
    takes: scenes.filter(s => !s.hasTake).map(s => s.number),
  };
}

export const confirmations = ['listen', 'captions', 'rights'] as const;

export function finalCutReady(
  gaps: ReturnType<typeof reviewGaps>, playState: PlaybackState,
  checks: Readonly<Partial<Record<typeof confirmations[number], boolean>>>,
) {
  // A gap-free source/credit inventory is NOT proof of the claims or the licence.
  return playState === 'complete' && !gaps.evidence.length && !gaps.visuals.length &&
    !gaps.credits.length && confirmations.every(k => checks[k] === true);
}
