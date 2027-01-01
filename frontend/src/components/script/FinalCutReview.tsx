import React, { useEffect, useState } from 'react';
import { confirmations, finalCutReady, reviewGaps } from '../../finalReview';
import type { PlaybackProgress } from '../../playbackReview';
import type { CaptionCue } from '../../captions';
import { CaptionReview } from './CaptionReview';

interface Props {
  gaps: ReturnType<typeof reviewGaps>;
  playback: PlaybackProgress;
  onResumeReview: () => void;
  busy: boolean;
  onHandoff: () => void;
  handoffLabel?: string;
  onDownload: () => void;
  captionCues?: CaptionCue[];
  captionError?: string;
  captionFilename: string;
  videoDuration: number;
  readPlayhead: () => number;
  onSeekCaption: (time: number) => void;
}

const list = (numbers: number[]) => numbers.slice(0, 12).join(', ') +
  (numbers.length > 12 ? ` and ${numbers.length - 12} more` : '');

export const FinalCutReview: React.FC<Props> = ({ gaps, playback, busy, onHandoff, handoffLabel = "Continue to Prepare post", onDownload, onResumeReview, captionCues, captionError, captionFilename, videoDuration, readPlayhead, onSeekCaption }) => {
  const [checked, setChecked] = useState<Partial<Record<typeof confirmations[number], boolean>>>({});
  const [unsavedCaptionEdits, setUnsavedCaptionEdits] = useState(false);
  useEffect(() => { if (playback.state !== 'complete') setChecked({}); }, [playback.state]);
  const ready = !busy && !unsavedCaptionEdits && finalCutReady(gaps, playback.state, checked);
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
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold">Playback reviewed</span><span className="meta tabular-nums">{playback.percent}%</span>
      </div>
      <progress value={playback.percent} max={100} aria-label="Rendered video playback coverage" className="w-full h-2 accent-accent" />
      <p className="meta">{playback.state === 'error' ? 'This browser could not play the render. Download and inspect the rough cut or render again.'
        : playback.state === 'complete' ? 'Playback coverage is complete. Confirm your own checks below.'
        : 'Play the whole render, including credits. Skipping ahead does not count as watched.'}</p>
      {playback.state !== 'complete' && playback.state !== 'error' &&
        <button className="btn min-h-[44px]" disabled={busy} onClick={onResumeReview}>{playback.state === 'waiting' ? 'Watch from start' : 'Continue at unreviewed section'}</button>}
    </div>
    {captionCues?.length ? <CaptionReview cues={captionCues} filename={captionFilename} busy={busy} duration={videoDuration} readPlayhead={readPlayhead}
      onSeek={onSeekCaption}
      onChanged={changed => { setUnsavedCaptionEdits(changed); setChecked(all => ({ ...all, captions: false })); }}
      onDownloaded={() => setUnsavedCaptionEdits(false)} />
      : captionError && <p className="meta">{captionError} You can still download the original rough kit for manual review.</p>}
    {unsavedCaptionEdits && <p role="status" className="meta">Download the corrected SRT, then confirm the captions below before preparing a post.</p>}
    <fieldset className="space-y-2" disabled={busy || playback.state !== 'complete'}>
      <legend className="label">Your review</legend>
      {confirmations.map(key => <label key={key} className="flex min-h-[44px] items-center gap-2 text-sm">
        <input type="checkbox" checked={!!checked[key]} disabled={key === 'captions' && unsavedCaptionEdits} onChange={e => setChecked(all => ({ ...all, [key]: e.target.checked }))} />{labels[key]}
      </label>)}
    </fieldset>
    <div className="flex flex-wrap gap-2">
      <button className="btn" onClick={onDownload}>Download video, captions and credits</button>
      <button className="btn btn-primary" disabled={!ready} onClick={onHandoff}>{handoffLabel}</button>
    </div>
    {!ready && <p className="meta">Continue after adding missing media or credits and confirming all checks. This does not certify accuracy or rights.</p>}
  </section>;
};
