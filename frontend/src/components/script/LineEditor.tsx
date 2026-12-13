import React, { useState } from 'react';
import { InfrastructureStage, ScriptBeat, ScriptLine, ScriptSource } from '../../types';
import { Alert } from '../ui';
import { ScriptState } from './useScript';

interface Props { act: number; line: number; beat: ScriptBeat; sources: ScriptSource[]; state: ScriptState; onDone: () => void; suggested?: string; }

const asLine = (b: ScriptBeat): ScriptLine => ({ kind: b.kind, narration: b.narration, citations: b.citations || [], claim_stage: b.claim_stage || null });

export const LineEditor: React.FC<Props> = ({ act, line, beat, sources, state, onDone, suggested }) => {
  const [original, setOriginal] = useState(() => asLine(beat)); // what this edit is based on
  const [draft, setDraft] = useState(() => suggested ? {
    ...original, narration: suggested,
    claim_stage: original.claim_stage ? { stage: original.claim_stage.stage, source_id: '', quote: '' } : null,
  } : original);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const known = new Set(sources.map((s) => s.id));
  const current = asLine(beat);
  const changed = JSON.stringify(current) !== JSON.stringify(original);

  const run = async (action: () => Promise<void>, after?: () => void) => {
    setSaving(true);
    setError(null);
    try {
      await action();
      after?.();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    run(() => state.editLine(act, line, { ...draft, citations: draft.citations.filter((c) => known.has(c)) }, original), onDone);
  };
  const toggle = (id: string) => setDraft(d => {
    const removing = d.citations.includes(id);
    return { ...d, citations: removing ? d.citations.filter(c => c !== id) : [...d.citations, id],
      claim_stage: removing && d.claim_stage?.source_id === id ? { ...d.claim_stage, source_id: '', quote: '' } : d.claim_stage };
  });

  return (
    <form onSubmit={save} className="space-y-4">
      {error && (
        <Alert>
          <p>{error}</p>
          <button type="button" className="btn-text" disabled={saving} onClick={() => run(state.reload)}>Load the latest version</button>
        </Alert>
      )}
      {changed && (
        <Alert tone="warn">
          <p>This line now reads: “{current.narration}”. Your text below is not saved.</p>
          <button type="button" className="btn-text" onClick={() => { setOriginal(current); setError(null); }}>Replace it with mine</button>
        </Alert>
      )}
      <label className="block"><span className="label">Narration</span>
        <textarea className="field" rows={6} required maxLength={5000} autoFocus value={draft.narration} onChange={e => setDraft({ ...draft, narration: e.target.value, claim_stage: draft.claim_stage ?
          { stage: draft.claim_stage.stage, source_id: '', quote: '' } : null })} />
      </label>
      <label className="block"><span className="label">Line type</span>
        <select className="field" value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value as ScriptLine['kind'] })}>
          <option value="fact">Fact (needs a source)</option><option value="analysis">Analysis</option><option value="transition">Transition</option>
        </select>
      </label>
      <details>
        <summary className="min-h-[44px] text-sm font-semibold">Sources cited ({draft.citations.filter((c) => known.has(c)).length})</summary>
        <ul className="max-h-60 overflow-y-auto">
          {sources.map((s) => (
            <li key={s.id}>
              <label className="flex items-start gap-2 py-2 text-sm">
                <input type="checkbox" className="mt-0.5 w-5 h-5 shrink-0 accent-accent" checked={draft.citations.includes(s.id)} onChange={() => toggle(s.id)} />
                <span className="min-w-0 break-words">{s.kind === 'article' ? `${s.title} (${s.outlet})` : `Your fact (${s.status}): ${s.text}`}</span>
              </label>
            </li>
          ))}
        </ul>
      </details>
      {draft.kind === 'fact' && (
        <details open={draft.claim_stage ? true : undefined}>
          <summary className="min-h-[44px] text-sm font-semibold">Infrastructure stage</summary>
          <div className="space-y-2">
            <label className="block"><span className="label">Claim stage</span>
              <select className="field" value={draft.claim_stage?.stage || ''} onChange={e => {
                const stage = e.target.value as InfrastructureStage | '';
                setDraft({ ...draft, claim_stage: stage ? { stage, source_id: '', quote: '' } : null });
              }}>
                <option value="">Not an infrastructure milestone</option>
                <option value="announced">Announced</option>
                <option value="approved">Approved</option>
                <option value="awarded">Contract awarded</option>
                <option value="completed">Completed</option>
              </select>
            </label>
            {draft.claim_stage && <>
              <label className="block"><span className="label">Cited report</span>
                <select className="field" value={draft.claim_stage.source_id}
                  onChange={e => setDraft({ ...draft, claim_stage: { ...draft.claim_stage!, source_id: e.target.value, quote: '' } })}>
                  <option value="">Choose a cited report</option>
                  {sources.filter(s => s.kind === 'article' && draft.citations.includes(s.id)).map(s => (
                    <option value={s.id} key={s.id}>{s.id}: {s.title}</option>
                  ))}
                </select>
              </label>
              <label className="block"><span className="label">Exact passage from the report</span>
                <textarea className="field" rows={3} maxLength={600} value={draft.claim_stage.quote}
                  onChange={e => setDraft({ ...draft, claim_stage: { ...draft.claim_stage!, quote: e.target.value } })} />
              </label>
              <p className="meta">Paste one sentence that names the project and states this stage. An approval is not an award or completion. You can save a draft with evidence missing, but that shot won’t export in the recording kit.</p>
            </>}
          </div>
        </details>
      )}
      <p className="meta">Saving clears this line’s AI check.</p>
      <div className="flex flex-wrap gap-3">
        <button className="btn btn-primary" disabled={saving || state.busy !== null || changed || !draft.narration.trim()}>{saving ? 'Saving…' : 'Save line'}</button>
        <button type="button" className="btn" disabled={saving} onClick={onDone}>Cancel</button>
      </div>
    </form>
  );
};
