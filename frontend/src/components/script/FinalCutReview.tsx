import React, { useState } from 'react';
import { confirmations, finalCutReady, reviewGaps } from '../../finalReview';

interface Props {
  gaps: ReturnType<typeof reviewGaps>;
  playState: 'waiting' | 'played' | 'error';
  busy: boolean;
  onHandoff: () => void;
  onDownload: () => void;
}

const list = (numbers: number[]) => numbers.slice(0, 12).join(', ') +
  (numbers.length > 12 ? ` and ${numbers.length - 12} more` : '');

export const FinalCutReview: React.FC<Props> = ({ gaps, playState, busy, onHandoff, onDownload }) => {
  const [checked, setChecked] = useState<Partial<Record<typeof confirmations[number], boolean>>>({});
  const ready = !busy && finalCutReady(gaps, playState, checked);
  const labels = {
    listen: 'I played the whole cut and checked that each scene’s audio or intentional silence is right.',
    captions: 'I compared the captions to the actual voice (or checked that a silent cut is intentional).',
    rights: 'I checked the claims against original sources and confirmed the media rights and required credits.',
  };
  return <section tabIndex={-1} id="final-cut-review" className="space-y-3 rounded border border-line p-3" aria-labelledby="final-cut-title">
    <h3 id="final-cut-title">Review final cut</h3>
    <p className="meta">Download a rough cut anytime after rendering. Before the publishing handoff, play this render and make these checks yourself.</p>
    {gaps.evidence.length > 0 && <p role="status">Evidence to review in scenes {list(gaps.evidence)}.</p>}
    {gaps.visuals.length > 0 && <p role="status">Add visuals to scenes {list(gaps.visuals)}. The rough cut can still be downloaded.</p>}
    {gaps.credits.length > 0 && <p role="status">Add media credits to scenes {list(gaps.credits)}. A credit does not prove permission.</p>}
    {gaps.takes.length > 0 && <p className="meta">Scenes without a recorded take: {list(gaps.takes)}. Check that this is intentional.</p>}
    <p role="status" className="meta">{playState === 'error' ? 'This browser could not play the render. Download and inspect the rough cut or render again.'
      : playState === 'played' ? 'Playback started. Watch the rest before confirming.' : 'Play the rendered cut above to start review.'}</p>
    <fieldset className="space-y-2" disabled={busy || playState !== 'played'}>
      <legend className="label">Your review</legend>
      {confirmations.map(key => <label key={key} className="flex min-h-[44px] items-center gap-2 text-sm">
        <input type="checkbox" checked={!!checked[key]} onChange={e => setChecked(all => ({ ...all, [key]: e.target.checked }))} />{labels[key]}
      </label>)}
    </fieldset>
    <div className="flex flex-wrap gap-2">
      <button className="btn" onClick={onDownload}>Download video, captions and credits</button>
      <button className="btn btn-primary" disabled={!ready} onClick={onHandoff}>Continue to Prepare post</button>
    </div>
    {!ready && <p className="meta">Continue after adding missing media or credits and confirming all checks. This does not certify accuracy or rights.</p>}
  </section>;
};
