import React, { useState } from 'react';
import { api } from '../../api/client';
import type { EditorialBriefNotes, Project, ProjectReadiness } from '../../types';
import { Alert, Ext } from '../ui';

const empty: EditorialBriefNotes = { angle: '', source_notes: '', unknowns: '', next_check: '' };
const fields = [
  ['angle', 'Working angle', 'What question should this story answer?'],
  ['source_notes', 'What the source actually says', 'Note the wording, page or section and who said it. This is not a verdict.'],
  ['unknowns', 'What is still unknown', 'What does this source not establish? Note conflicting evidence or missing context.'],
  ['next_check', 'Next check before scripting', 'Name the document or independent source you need to check next.'],
] as const;

export const EditorialBrief: React.FC<{project: Project; readiness: ProjectReadiness | null}> = ({project, readiness}) => {
  const [saved, setSaved] = useState(project.editorial_brief ?? empty);
  const [draft, setDraft] = useState(saved);
  const [saving, setSaving] = useState(false);
  const [state, setState] = useState('');
  const [error, setError] = useState(false);
  const changed = fields.some(([key]) => draft[key] !== saved[key]);
  const lead = project.lead_provenance;
  const unresolved = readiness ? readiness.unverified_claims + readiness.disputed_claims : null;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (saving || !changed) return;
    setSaving(true); setError(false); setState('');
    try {
      const result = await api.updateProject(project.id, {editorial_brief: draft});
      const notes = result.editorial_brief ?? empty;
      setSaved(notes); setDraft(notes); setState('Editorial brief saved.');
    } catch {
      setError(true);
    } finally { setSaving(false); }
  }

  return <section className="panel space-y-3" aria-labelledby="editorial-brief-heading">
    <h2 id="editorial-brief-heading">Editorial brief</h2>
    <p className="meta">Plan the story before scripting. These are your notes, not verified facts, and are not copied into the script.</p>
    {lead && <div className="space-y-1" role="region" aria-label="Original publisher lead">
      <p className="meta">Original publisher lead · Not an independently verified claim</p>
      <Ext href={lead.url}>{lead.title}</Ext>
      <p className="meta">{lead.publisher_date || lead.published_at || 'Publisher date unavailable'}</p>
    </div>}
    {readiness && <p className="meta">{readiness.total_claims === 0 ? 'No facts logged yet. Add specific assertions under Facts to check.' :
      `${unresolved} unresolved · ${readiness.false_claims} marked false · ${readiness.total_claims} tracked. Review verdicts under Facts to check.`}</p>}
    <details className="border-t border-line pt-3">
      <summary className="cursor-pointer font-medium">{fields.some(([key]) => saved[key]) ? 'Read or edit brief' : 'Write a brief'}</summary>
      <form className="mt-3 space-y-3" onSubmit={save}>
        <div className="grid gap-3 sm:grid-cols-2">
          {fields.map(([key, title, hint]) => <label key={key} className="grid gap-1 text-sm min-w-0">
            <span className="font-medium">{title}</span>
            <textarea className="field w-full" rows={3} maxLength={1000} value={draft[key]} disabled={saving}
              placeholder={hint} onChange={e => {setDraft({...draft, [key]: e.target.value}); setState('');}} />
          </label>)}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" disabled={!changed || saving}>{saving ? 'Saving…' : 'Save brief'}</button>
          <span className="meta" role="status">{state || (changed && !saving ? 'Unsaved changes' : '')}</span>
        </div>
        {error && <Alert>Could not save the brief. Your notes are still here; try again.</Alert>}
      </form>
    </details>
  </section>;
};
