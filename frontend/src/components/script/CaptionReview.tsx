import React, { useState } from 'react';
import { CaptionCue, CaptionTiming, captionSeconds, captionTimecode, validateCaptionTiming, exportCaptionGuide, validCaptionText } from '../../captions';
import { saveBlob } from '../ui';

interface Props {
  cues: readonly CaptionCue[];
  filename: string;
  busy: boolean;
  duration: number;
  readPlayhead: () => number;
  onSeek: (seconds: number) => void;
  onChanged: (changed: boolean) => void;
  onDownloaded: () => void;
}

export const CaptionReview: React.FC<Props> = ({ cues, filename, busy, duration, readPlayhead, onSeek, onChanged, onDownloaded }) => {
  const [index, setIndex] = useState(0);
  const [edits, setEdits] = useState<Record<number, string>>({});
  const [notice, setNotice] = useState('');
  const [timing, setTiming] = useState<Record<number, CaptionTiming>>({});
  const [timingError, setTimingError] = useState('');
  const cue = cues[index];
  const value = edits[cue.id] ?? cue.text;
  const time = timing[cue.id] ?? cue;
  const changed = new Set([...Object.keys(edits), ...Object.keys(timing)]).size;
  const timingReady = Number.isFinite(duration) && duration > 0;
  let timingValid = true;
  if (Object.keys(timing).length) {
    try { validateCaptionTiming(cues, timing, duration); } catch { timingValid = false; }
  }
  const updateTiming = (nextValue: CaptionTiming) => {
    const next = { ...timing };
    if (nextValue.start === cue.start && nextValue.end === cue.end) delete next[cue.id];
    else next[cue.id] = nextValue;
    try {
      if (Object.keys(next).length) validateCaptionTiming(cues, next, duration);
      setTiming(next); setTimingError(''); setNotice('');
      onChanged(Object.keys(edits).length > 0 || Object.keys(next).length > 0);
    } catch (error) { setTimingError(error instanceof Error ? error.message : 'Invalid timing.'); }
  };
  const moveBoundary = (boundary: 'start' | 'end', seconds: number) => {
    try { updateTiming({ start: time.start, end: time.end, [boundary]: captionTimecode(seconds) }); }
    catch (error) { setTimingError(error instanceof Error ? error.message : 'Invalid timing.'); }
  };
  const valid = Object.values(edits).every(validCaptionText);
  const setCue = (text: string) => {
    const next = { ...edits };
    if (text === cue.text) delete next[cue.id];
    else next[cue.id] = text;
    setEdits(next);
    setNotice('');
    onChanged(Object.keys(next).length > 0 || Object.keys(timing).length > 0);
  };
  return <details className="space-y-3 border-t border-line pt-3" onToggle={() => setNotice('')}>
    <summary className="cursor-pointer py-2 font-semibold">Review captions <span className="meta font-normal">· {cues.length} cues</span></summary>
    <p className="meta">Draft text follows the script, not the recording. Listen to your voice, correct the wording and adjust when each caption appears.</p>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <button type="button" className="btn min-h-[44px]" disabled={busy || index === 0} onClick={() => { setIndex(n => n - 1); setTimingError(''); }}>Previous cue</button>
      <label className="min-w-0"><span className="sr-only">Jump to caption cue</span>
        <select className="field min-h-[44px] text-sm" value={index} disabled={busy} onChange={e => { setIndex(Number(e.target.value)); setTimingError(''); }}>
          {cues.map((item, i) => <option key={item.id} value={i}>{i + 1} of {cues.length}</option>)}
        </select>
      </label>
      <button type="button" className="btn min-h-[44px]" disabled={busy || index === cues.length - 1} onClick={() => { setIndex(n => n + 1); setTimingError(''); }}>Next cue</button>
    </div>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="meta tabular-nums">{time.start} – {time.end}</span>
      <button type="button" className="btn min-h-[44px]" disabled={busy} onClick={() => onSeek(captionSeconds(time.start))}>Listen from cue</button>
    </div>
    <fieldset className="space-y-2 rounded border border-line p-2" disabled={busy || !timingReady}>
      <legend className="label">Timing</legend>
      <p className="meta">Pause or scrub the video, then set a boundary to the playhead. Nudge by 0.1 seconds for fine adjustments.</p>
      {(['start', 'end'] as const).map(boundary => <div key={boundary} className="space-y-1">
        <div className="flex items-center justify-between"><span className="text-sm font-semibold">{boundary === 'start' ? 'Start' : 'End'}</span><span className="meta tabular-nums">{time[boundary]}</span></div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn min-h-[44px]" aria-label={`Move ${boundary} earlier by 0.1 seconds`} onClick={() => moveBoundary(boundary, captionSeconds(time[boundary]) - .1)}>−0.1s</button>
          <button type="button" className="btn min-h-[44px]" aria-label={`Move ${boundary} later by 0.1 seconds`} onClick={() => moveBoundary(boundary, captionSeconds(time[boundary]) + .1)}>+0.1s</button>
          <button type="button" className="btn min-h-[44px]" onClick={() => moveBoundary(boundary, readPlayhead())}>Set {boundary} to playhead</button>
        </div>
      </div>)}
    </fieldset>
    {!timingReady && <p className="meta">Timing controls become available when the video loads.</p>}
    {timingError && <p role="alert" className="text-sm text-ink">{timingError}</p>}
    {Object.keys(timing).length > 0 && <button type="button" className="btn min-h-[44px]" disabled={busy} onClick={() => {
      setTiming({}); setTimingError(''); setNotice(''); onChanged(Object.keys(edits).length > 0);
    }}>Reset all timing edits</button>}
    <label className="block space-y-1">
      <span className="label">Caption {index + 1} text</span>
      <textarea className="field w-full min-w-0 resize-y" rows={3} maxLength={2000} disabled={busy}
        value={value} onChange={e => setCue(e.target.value)} aria-invalid={!validCaptionText(value)} />
    </label>
    {!validCaptionText(value) && <p className="text-sm text-ink" role="alert">Enter caption text with no blank lines.</p>}
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="meta" aria-live="polite">{changed} edited {changed === 1 ? 'cue' : 'cues'}</span>
      <button type="button" className="btn min-h-[44px]" disabled={busy || value === cue.text} onClick={() => setCue(cue.text)}>Restore original wording</button>
    </div>
    <p className="meta">Edits stay in this review only. Download the separate SRT before leaving or rendering again. The video’s embedded draft is unchanged; replace captions in your upload or video editor.</p>
    {!timingValid && <p role="status" className="meta">Timing edits are outside this video. Reset timing edits before exporting.</p>}
    {!valid && <p className="meta" role="status">Correct all blank or invalid edited cues before downloading.</p>}
    <button type="button" className={`btn ${changed && !notice ? "btn-primary" : ""} min-h-[44px] w-full sm:w-auto`} disabled={busy || !valid || !timingValid} onClick={() => {
      const srt = exportCaptionGuide(cues, edits, timing, duration);
      saveBlob(new Blob([srt], { type: 'text/plain;charset=utf-8' }), filename);
      onDownloaded();
      setNotice((changed ? 'Corrected SRT' : 'Draft SRT') + ' downloaded. The original rough kit and video remain unchanged.');
    }}>Download {changed ? 'corrected' : 'draft'} SRT</button>
    {notice && <p role="status" className="meta">{notice}</p>}
  </details>;
};
