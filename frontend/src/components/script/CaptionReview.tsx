import React, { useState } from 'react';
import { CaptionCue, captionSeconds, exportCaptionGuide, validCaptionText } from '../../captions';
import { saveBlob } from '../ui';

interface Props {
  cues: readonly CaptionCue[];
  filename: string;
  busy: boolean;
  onSeek: (seconds: number) => void;
  onChanged: (changed: boolean) => void;
  onDownloaded: () => void;
}

export const CaptionReview: React.FC<Props> = ({ cues, filename, busy, onSeek, onChanged, onDownloaded }) => {
  const [index, setIndex] = useState(0);
  const [edits, setEdits] = useState<Record<number, string>>({});
  const [notice, setNotice] = useState('');
  const cue = cues[index];
  const value = edits[cue.id] ?? cue.text;
  const changed = Object.keys(edits).length;
  const valid = Object.values(edits).every(validCaptionText);
  const setCue = (text: string) => {
    const next = { ...edits };
    if (text === cue.text) delete next[cue.id];
    else next[cue.id] = text;
    setEdits(next);
    setNotice('');
    onChanged(Object.keys(next).length > 0);
  };
  return <details className="space-y-3 border-t border-line pt-3" onToggle={() => setNotice('')}>
    <summary className="cursor-pointer py-2 font-semibold">Review caption wording <span className="meta font-normal">· {cues.length} cues</span></summary>
    <p className="meta">Draft text follows the script, not the recording. Listen and correct the wording; timestamps stay unchanged.</p>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <button type="button" className="btn min-h-[44px]" disabled={busy || index === 0} onClick={() => setIndex(n => n - 1)}>Previous cue</button>
      <label className="min-w-0"><span className="sr-only">Jump to caption cue</span>
        <select className="field min-h-[44px] text-sm" value={index} disabled={busy} onChange={e => setIndex(Number(e.target.value))}>
          {cues.map((item, i) => <option key={item.id} value={i}>{i + 1} of {cues.length}</option>)}
        </select>
      </label>
      <button type="button" className="btn min-h-[44px]" disabled={busy || index === cues.length - 1} onClick={() => setIndex(n => n + 1)}>Next cue</button>
    </div>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="meta tabular-nums">{cue.start} – {cue.end}</span>
      <button type="button" className="btn min-h-[44px]" disabled={busy} onClick={() => onSeek(captionSeconds(cue.start))}>Listen from cue</button>
    </div>
    <label className="block space-y-1">
      <span className="label">Caption {index + 1} text</span>
      <textarea className="field w-full min-w-0 resize-y" rows={3} maxLength={2000} disabled={busy}
        value={value} onChange={e => setCue(e.target.value)} aria-invalid={!validCaptionText(value)} />
    </label>
    {!validCaptionText(value) && <p className="text-sm text-ink" role="alert">Enter caption text with no blank lines.</p>}
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="meta" aria-live="polite">{changed} edited {changed === 1 ? 'cue' : 'cues'}</span>
      <button type="button" className="btn min-h-[44px]" disabled={busy || value === cue.text} onClick={() => setCue(cue.text)}>Restore original cue</button>
    </div>
    <p className="meta">Edits stay in this review only. Download the separate SRT before leaving or rendering again. The video’s embedded draft is unchanged; replace captions in your upload or video editor.</p>
    {!valid && <p className="meta" role="status">Correct all blank or invalid edited cues before downloading.</p>}
    <button type="button" className={`btn ${changed && !notice ? "btn-primary" : ""} min-h-[44px] w-full sm:w-auto`} disabled={busy || !valid} onClick={() => {
      const srt = exportCaptionGuide(cues, edits);
      saveBlob(new Blob([srt], { type: 'text/plain;charset=utf-8' }), filename);
      onDownloaded();
      setNotice((changed ? 'Corrected SRT' : 'Draft SRT') + ' downloaded. The original rough kit and video remain unchanged.');
    }}>Download {changed ? 'corrected' : 'draft'} SRT</button>
    {notice && <p role="status" className="meta">{notice}</p>}
  </details>;
};
