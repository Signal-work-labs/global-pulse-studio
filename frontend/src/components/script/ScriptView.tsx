import React, { useEffect, useState } from 'react';
import { NarrationScript, Project } from '../../types';
import { LANGUAGES } from '../../languages';
import { changedSourceIds, countTrust, lineTrust, MEANINGS, nextLine, Tone } from '../../trust';
import { useUrlState } from '../../useUrlState';
import { Alert, day, Help, plural, Status } from '../ui';
import { LinePanel } from './LinePanel';
import { Reports } from './Reports';
import { ScriptState } from './useScript';

const SUMMARY: [string, Tone][] = [['Source changed', 'warn'], ['Supported', 'ok'], ['Weak', 'warn'], ['Needs source', 'bad'], ['Contradicted', 'bad'], ['Not checked', 'none']];

interface Props { script: NarrationScript; project: Project; state: ScriptState; canAct: boolean; onRewrite: () => void; focusLine?: string; onFocusHandled?: () => void; }

const languageName = (id: string) => LANGUAGES.find((l) => l.id === id)?.label ?? id;

export const ScriptView: React.FC<Props> = ({ script, project, state, canAct, onRewrite, focusLine, onFocusHandled }) => {
  const changed = changedSourceIds(script.sources);
  const [line, setLine] = useUrlState('line', '');
  const selected = line || null;
  useEffect(() => {
    if (focusLine) { setLine(focusLine); onFocusHandled?.(); }
  }, [focusLine, setLine, onFocusHandled]);
  const setSelected = (next: string | null | ((from: string | null) => string | null)) =>
    setLine((from) => (typeof next === 'function' ? next(from || null) : next) ?? '');
  const [draft, setDraft] = useState(false); // an open edit: switching lines would discard it
  const { content, stats } = script;
  const counts = countTrust(script);
  const anyChecked = content.acts.some((act) => act.beats.some((bt) => bt.support));
  const short = stats.word_count < 0.8 * stats.target_words;
  const written = content.language || 'en';
  const [a, b] = (selected || '').split('-').map(Number);
  const beat = selected ? content.acts[a]?.beats[b] : undefined;
  const shotFor = (ai: number, bi: number) => state.pkg?.shots.find((s) => s.act_index === ai + 1 && s.beat_index === bi + 1);
  // On small screens the panel covers the lower half, so keep the chosen line above it.
  useEffect(() => {
    if (selected) document.getElementById(`line-${selected}`)?.parentElement?.scrollIntoView({ block: 'nearest' });
  }, [selected]);
  const close = () => {
    const id = selected;
    setSelected(null);
    document.getElementById(`line-${id}`)?.focus();
  };

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          {SUMMARY.filter(([l]) => counts[l]).map(([l, tone]) => tone === 'ok' ? <Status key={l} label={`${counts[l]} ${l.toLowerCase()}`} tone={tone} /> : (
            <button key={l} className="btn-text" disabled={draft} aria-label={`${counts[l]} ${l.toLowerCase()}: go to the next one`} onClick={() => setSelected((from) => nextLine(script, from, l) ?? from)}>
              <Status label={`${counts[l]} ${l.toLowerCase()}`} tone={tone} /> Show
            </button>
          ))}
          {counts['Not checked'] > 0 && <button className="btn" disabled={!canAct} onClick={() => state.check(anyChecked)}>{anyChecked ? 'Check unchecked lines' : 'Check lines with AI'}</button>}
        </div>
        <p className="meta max-w-prose">
          About {stats.word_count} words
          (target {stats.target_words}), written by {script.model} on {day(script.created_at)}.
        </p>
        <Help items={MEANINGS} />
        {written !== (project.language || 'en') && (
          <Alert tone="warn">
            <p>This script is in {languageName(written)}, but the project is set to {languageName(project.language || 'en')}.</p>
            <button className="btn mt-2" disabled={!canAct || draft} onClick={onRewrite}>Rewrite in {languageName(project.language || 'en')}</button>
          </Alert>
        )}
        {short && (
          <Alert tone="warn">
            <p>The script is about {stats.word_count} of {stats.target_words} words. Add reports below, then make it longer. Existing lines and their checks are kept.</p>
            <button className="btn mt-2" disabled={!canAct || draft} onClick={state.extend}>Make it longer</button>
          </Alert>
        )}
      </div>

      <div className={beat ? 'lg:grid lg:grid-cols-[minmax(0,1fr)_22rem] lg:gap-10 pb-[55vh] lg:pb-0' : ''}>
        <div className="space-y-8 max-w-3xl">
          <div>
            {content.title !== project.title && <h2 className="text-lg">{content.title}</h2>}
            <p className="mt-1 text-muted">{content.logline}</p>
          </div>
          {content.acts.map((act, ai) => (
            <section key={ai}>
              <h2>{act.title} <span className="meta tabular-nums font-normal">{act.timecode}</span></h2>
              {act.beats.map((bt, bi) => {
                const key = `${ai}-${bi}`;
                const trust = lineTrust(bt, changed);
                const on = selected === key;
                const sources = bt.citations?.length || 0;
                const sourceChanged = bt.citations?.some((id) => changed.has(id));
                return (
                  <div key={key} className={`mt-3 pl-4 border-l-2 scroll-mt-32 scroll-mb-[55vh] lg:scroll-mb-4 ${on ? 'border-accent' : 'border-transparent'}`}>
                    <p className="leading-relaxed">{bt.narration}</p>
                    <button id={`line-${key}`} className="min-h-[44px] sm:min-h-[32px] inline-flex flex-wrap items-center gap-x-3 text-left hover:underline underline-offset-4" aria-expanded={on} aria-label={`Evidence for line ${bi + 1} of ${act.title}: ${trust?.label || bt.kind}`} disabled={draft && !on} onClick={() => (on ? !draft && close() : setSelected(key))}>
                      {trust ? <Status {...trust} plain={trust.tone === 'ok'} /> : <span className="meta capitalize">{bt.kind}</span>}
                      <span className="meta">{sources > 0 && plural(sources, 'source')}{shotFor(ai, bi)?.media_asset && `${sources > 0 ? ', ' : ''}has visual`}</span>
                      {sourceChanged && trust?.label !== 'Source changed' && <span className="text-sm text-warn">Source changed</span>}
                    </button>
                  </div>
                );
              })}
            </section>
          ))}
          {content.open_questions?.length > 0 && (
            <section>
              <h2>Answer before recording</h2>
              <ul className="mt-2 list-disc pl-5 space-y-1">{content.open_questions.map((q, i) => <li key={i}>{q}</li>)}</ul>
            </section>
          )}
          <Reports projectId={project.id} topic={project.title} onAdded={state.reload} />
        </div>
        {beat && <LinePanel key={`${script.id}-${selected}`} act={a} line={b} beat={beat} sources={script.sources} shot={shotFor(a, b)} state={state} onDraft={setDraft} onNext={nextLine(script, selected) ? () => setSelected((from) => nextLine(script, from)) : undefined} onClose={close} />}
      </div>
    </div>
  );
};
