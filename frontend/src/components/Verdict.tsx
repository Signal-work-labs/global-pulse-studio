import React from 'react';
import { SupportResult } from '../types';
import { VERDICTS } from '../trust';
import { Ext, Status } from './ui';

interface Props {
  result: SupportResult;
  sources: Record<string, { outlet?: string; url?: string }>;
}

/** AI evidence check: verdict, reason, and the verbatim (code-verified) quotes it rests on. */
export const Verdict: React.FC<Props> = ({ result, sources }) => (
  <div className="space-y-2 text-sm">
    <p><span className="text-muted">AI check: </span><Status {...(VERDICTS[result.verdict] ?? VERDICTS.not_checked)} /></p>
    {result.verdict === 'unverifiable' && <p>The quote the AI gave was not found in the source.</p>}
    {result.explanation && <p>{result.explanation}</p>}
    {result.numerical_warning && <p className="text-warn">{result.numerical_warning}</p>}
    {result.detail_warnings?.map((w) => <p key={w} className="text-warn">{w}</p>)}
    {(result.quotes ?? []).map((q, i) => (
      <blockquote key={i} className="pl-3 border-l border-edge">
        “{q.quote}” <span className="text-muted"><Ext href={sources[q.source_id]?.url}>{sources[q.source_id]?.outlet || q.source_id}</Ext></span>
      </blockquote>
    ))}
  </div>
);
