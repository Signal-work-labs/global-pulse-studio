import React, { useState } from 'react';
import { levelAdvice, measureTake, TakeLevels } from '../../takeLevels';
import { toVoiceWav } from '../../voiceover';

type Result = { file: File; levels?: TakeLevels; error?: boolean };

export const TakeLevelCheck: React.FC<{ file: File; busy: boolean }> = ({ file, busy }) => {
  const [result, setResult] = useState<Result>();
  const [checking, setChecking] = useState(false);
  const current = result?.file === file ? result : undefined;
  const check = async () => {
    setChecking(true); setResult(undefined);
    try {
      const { wav } = await toVoiceWav(file);
      setResult({ file, levels: measureTake(wav) });
    } catch {
      setResult({ file, error: true });
    } finally {
      setChecking(false);
    }
  };
  const levels = current?.levels;
  const advice = levels ? levelAdvice(levels) : [];
  return <div className="border-t border-line pt-2 space-y-2">
    <button type="button" className="btn min-h-[44px]" disabled={busy || checking} onClick={check}>
      {checking ? 'Checking recording…' : levels ? 'Check levels again' : 'Check recording levels'}
    </button>
    {checking && <p role="status" className="meta">Checking the current take on this device…</p>}
    {current?.error && <p role="status" className="text-sm text-warn">Could not measure this take. Try a WAV file or listen to the preview.</p>}
    {levels && !checking && <div role="status" className="space-y-2">
      <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        <div><dt className="meta">Sample peak</dt><dd className="font-semibold tabular-nums">{levels.peakDb === null ? 'No signal' : levels.peakDb.toFixed(1) + ' dBFS'}</dd></div>
        <div><dt className="meta">Very quiet</dt><dd className="font-semibold tabular-nums">{Math.round(levels.quietFraction * 100)}%</dd></div>
      </dl>
      {advice.length ? <ul className="space-y-1 list-disc pl-4 text-sm text-warn">{advice.map(message => <li key={message}>{message}</li>)}</ul>
        : <p className="text-sm">No obvious level warning detected.</p>}
      <p className="meta">Estimates from the decoded mono take. Not a speech or audio-quality check. Listen before export. Nothing is uploaded or changed.</p>
    </div>}
  </div>;
};
