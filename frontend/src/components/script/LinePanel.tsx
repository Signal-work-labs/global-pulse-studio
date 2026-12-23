import React, { useContext, useEffect, useRef, useState } from 'react';
import { IsAdmin } from '../../me';
import { X } from 'lucide-react';
import { PrimarySourceResults, ProductionShot, ScriptBeat, ScriptSource } from '../../types';
import { api } from '../../api/client';
import { useFeatures } from '../../features';
import { PrimarySources } from '../research/ClaimFindings';
import { changedSourceIds, hasChangedSource, lineTrust, VERDICTS } from '../../trust';
import { Alert, day, Ext, Status, useConfirm } from '../ui';
import { Verdict } from '../Verdict';
import { DetailChecks } from '../DetailChecks';
import { CommonsSearch } from './CommonsSearch';
import { LineEditor } from './LineEditor';
import { ScriptState } from './useScript';

interface Props { act: number; line: number; beat: ScriptBeat; sources: ScriptSource[]; shot?: ProductionShot; state: ScriptState; onDraft: (open: boolean) => void; onNext?: () => void; onClose: () => void; }

/** Sticky side panel on wide screens, bottom panel on small ones. */
export const LinePanel: React.FC<Props> = ({ act, line, beat, sources, shot, state, onDraft, onNext, onClose }) => {
  const isAdmin = useContext(IsAdmin);
  const byId = Object.fromEntries(sources.map((s) => [s.id, s]));
  const changed = changedSourceIds(sources);
  const stale = hasChangedSource(beat, changed);
  const trust = lineTrust(beat, changed);
  const ref = useRef<HTMLElement>(null);
  const { ask, dialog } = useConfirm();
  const [editing, setEditing] = useState(false);
  const features = useFeatures();
  const [found, setFound] = useState<PrimarySourceResults | null>(null);
  const [fix, setFix] = useState<{ narration: string | null; reason: string } | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const runAi = async (name: string, action: () => Promise<void>) => {
    setAsking(name);
    setAskError(null);
    try { await action(); } catch (e: any) { setAskError(e.message); } finally { setAsking(null); }
  };
  const idle = state.busy === null && asking === null;
  // Weak or missing support on a fact: these lines can be helped by a better source or a more careful wording.
  const needsHelp = beat.kind === 'fact' && trust !== null && trust.tone !== 'ok' && trust.label !== 'Not checked';
  const canFix = !!beat.support && beat.support.verdict !== 'supported' && beat.citations?.length > 0;
  const uploading = shot && state.busy === `shot-${shot.shot_number}`;
  useEffect(() => { onDraft(editing); return () => onDraft(false); }, [editing]);
  useEffect(() => { ref.current?.focus({ preventScroll: true }); }, []);

  return (
    <aside
      ref={ref}
      tabIndex={-1}
      aria-label="Evidence for the selected line"
      onKeyDown={(e) => {
        // Escape must not throw away a draft, or close the panel behind a dialog.
        if (e.key === 'Escape' && !editing && !(e.target as HTMLElement).closest('dialog')) onClose();
      }}
      className="fixed inset-x-0 bottom-0 z-30 max-h-[50vh] overflow-y-auto p-4 border-t border-edge bg-surface shadow-xl lg:shadow-none lg:bg-page lg:sticky lg:top-6 lg:self-start lg:max-h-[calc(100vh-3rem)] lg:border lg:border-line lg:rounded-lg outline-none"
    >
      {dialog}
      <div className="flex items-center justify-between gap-3">
        <h2>Evidence</h2>
        <button className="btn-icon" disabled={editing} onClick={onClose} aria-label="Close evidence"><X className="w-5 h-5" /></button>
      </div>
      {editing ? (
        <>
        {fix?.narration && <p className="meta mb-3">AI suggestion: {fix.reason} Check it against the source before saving.</p>}
        <LineEditor act={act} line={line} beat={beat} sources={sources} state={state} suggested={fix?.narration ?? undefined} onDone={() => { setEditing(false); setFix(null); ref.current?.focus(); }} />
        </>
      ) : (
      <div className="space-y-5">
        <div className="flex flex-wrap gap-3">
          <button className="btn" disabled={state.busy !== null} onClick={() => setEditing(true)}>Edit line</button>
          {onNext && <button className="btn" onClick={onNext}>Next line to fix</button>}
          {needsHelp && (
            <button className="btn" disabled={!idle || !features.ai} onClick={() => runAi('find', async () => setFound(await api.findReports(state.projectId, beat.narration)))}>
              {asking === 'find' ? 'Searching…' : 'Find a source'}
            </button>
          )}
          {canFix && (
            <button className="btn" disabled={!idle || !features.ai} onClick={() => runAi('fix', async () => {
              const s = await api.suggestLineFix(state.projectId, act, line);
              setFix(s);
              if (s.narration) setEditing(true);
            })}>
              {asking === 'fix' ? 'Thinking…' : 'Suggest a fix'}
            </button>
          )}
        </div>
        {askError && <Alert>{askError}</Alert>}
        {fix && !fix.narration && <Alert tone="warn">{fix.reason} Find a better source, change it to analysis, or remove the claim.</Alert>}
        {found && (
          <PrimarySources
            found={found} attached={[]} busy={!idle} add={['Add and cite', 'Added']}
            onAdd={(url) => { state.addAndCite(act, line, beat, url); setFound(null); }}
          />
        )}
        <div className="space-y-2 text-sm">
          {trust ? (trust !== (beat.support && VERDICTS[beat.support.verdict]) && <Status {...trust} />) : <p className="text-muted">{beat.kind === 'analysis' ? 'Analysis: say it as a viewpoint.' : 'Transition: no source needed.'}</p>}
          {beat.issues?.map((x, i) => <p key={i} className="text-warn">{x}</p>)}
          {beat.claim_stage && <div className="space-y-1 rounded border border-line p-3">
            <p className="font-semibold capitalize">Infrastructure stage: {beat.claim_stage.stage}</p>
            {beat.claim_stage.quote && <blockquote className="border-l border-edge pl-2">{beat.claim_stage.quote}</blockquote>}
            {beat.claim_stage.source_id && <p className="meta">Passage from {beat.claim_stage.source_id}. Check that the full passage refers to the same project.</p>}
          </div>}
          {stale && <Alert tone="warn">A cited report changed or disappeared. Any previous AI check describes the saved copy, not the current report. Replace the citation or revise the line.</Alert>}
          {beat.support && !stale && <Verdict result={beat.support} sources={byId} />}
        </div>
        {!!beat.history?.length && (
          <details className="text-sm">
            <summary className="min-h-[44px] sm:min-h-[32px] inline-flex items-center font-medium text-accent">Edited {beat.history.length === 1 ? 'once' : `${beat.history.length} times`}: show history</summary>
            <ol className="divide-y divide-line">
              {[...beat.history].reverse().map((h, i) => (
                <li key={i} className="py-2"><p className="text-muted">{h.by || 'Someone'}, {day(h.at)}, replaced:</p><p>{h.narration}</p></li>
              ))}
            </ol>
          </details>
        )}
        {beat.citations?.length > 0 && (
          <ul className="divide-y divide-line text-sm">
            {beat.citations.map((id) => {
              const s = byId[id];
              return (
                <li key={id} className="py-2">
                  {!s ? <span className="text-bad">Cites “{id}”, which does not exist</span>
                    : s.kind === 'article' ? <>
                      <Ext href={s.url}>{s.title}</Ext><p className="text-muted">{s.outlet}, {s.published_at}</p>
                      {s.watch?.status === 'gone' && <p className="text-warn">This page is gone (checked {day(s.watch.checked_at)}). Use the archived copy or find another source.</p>}
                      {s.watch?.status === 'changed' && (
                        <div className="text-warn space-y-1">
                          <p>Changed since the script was written (checked {day(s.watch.checked_at)}).</p>
                          {s.watch.correction && <p>New note on the page: “{s.watch.correction}”</p>}
                          {s.watch.removed.map((r) => <p key={r}>No longer says: “{r}”</p>)}
                        </div>
                      )}
                      {s.archive_url ? <Ext href={s.archive_url}>Archived copy</Ext>
                        : s.url && <button className="btn-text" disabled={state.busy !== null} onClick={() => state.archive(s.url!)}>{state.busy === `archive-${s.url}` ? 'Saving…' : 'Save to archive'}</button>}
                    </>
                    : <>Your fact ({s.status}): {s.text}</>}
                </li>
              );
            })}
          </ul>
        )}
        <DetailChecks load={() => api.checkLineDetails(state.projectId, act, line)} />
        <section className="space-y-2">
          <h2>Visual</h2>
          {beat.broll && <p className="text-sm">Suggested: {beat.broll}</p>}
          {!shot && <p className="meta">Visuals are not available for this line yet.</p>}
          {shot?.media_asset && (
            <figure>
              <img src={shot.media_asset.url} alt={shot.media_asset.caption || `Visual for this line: ${shot.media_asset.filename}`} className="w-full rounded-md border border-line" />
              <figcaption className="meta break-words">{shot.media_asset.filename}{shot.media_asset.source_credit && `. ${shot.media_asset.source_credit}`}</figcaption>
            </figure>
          )}
          {shot && <CommonsSearch projectId={state.projectId} disabled={state.busy !== null}
            replacing={!!shot.media_asset} onStage={(title) => state.stageCommons(shot.shot_number, title)} />}
          {shot && (
            <div className="flex flex-wrap gap-3">
              <label className={`btn focus-within:outline focus-within:outline-2 focus-within:outline-accent ${state.busy ? 'opacity-50' : ''}`}>
                {uploading ? 'Working…' : shot.media_asset ? 'Replace image' : 'Upload image'}
                <input
                  type="file" className="sr-only" accept="image/png,image/jpeg,image/webp" disabled={state.busy !== null}
                  onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) state.uploadVisual(shot.shot_number, f); }}
                />
              </label>
              <button className="btn" disabled={state.busy !== null} onClick={() => state.makeMap(shot.shot_number)}>Make map</button>
              {beat.kind !== 'fact' && features.ai && <button className="btn" disabled={state.busy !== null} title="Draws a labeled illustration, not real footage." onClick={() => state.makeImage(shot.shot_number)}>Generate illustration</button>}
              {shot.media_asset && isAdmin && (
                <button className="btn" disabled={state.busy !== null} onClick={() => ask({
                  title: 'Remove this visual?', body: 'The image is deleted for everyone on the team.', action: 'Remove visual',
                  run: () => state.removeVisual(shot.shot_number, shot.media_asset!.id),
                })}>Remove</button>
              )}
            </div>
          )}
        </section>
      </div>
      )}
    </aside>
  );
};
