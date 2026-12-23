import React, { useEffect, useState } from 'react';
import { PrimarySourceResults, Report } from '../../types';
import { api } from '../../api/client';
import { useFeatures } from '../../features';
import { PrimarySources } from '../research/ClaimFindings';
import { Alert, Ext, plural } from '../ui';
import { IndiaResearch } from './IndiaResearch';

// Below this much reporting a full-length script can't be written without padding.
const THIN_WORDS = 1500;

interface Props { projectId: string; topic: string; onAdded?: () => void; }

/** The reports the script is written from, with web search and a link field to add more. */
export const Reports: React.FC<Props> = ({ projectId, topic, onAdded }) => {
  const features = useFeatures();
  const [reports, setReports] = useState<Report[] | null>(null);
  const [found, setFound] = useState<PrimarySourceResults | null>(null);
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () => api.getReports(projectId).then(setReports).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [projectId]);

  const run = async (name: string, action: () => Promise<void>) => {
    setBusy(name);
    setError(null);
    try {
      await action();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  };
  const add = (link: string) => run('add', async () => {
    await api.addReport(projectId, link);
    setUrl('');
    await load();
    onAdded?.();
  });

  const articles = (reports || []).filter((r) => r.kind === 'article');
  const words = articles.reduce((n, r) => n + r.words, 0);

  return (
    <section className="space-y-3" aria-label="Reports">
      <h2>Reports the script is written from ({articles.length})</h2>
      <p className="meta max-w-prose">The writer may use only facts from these reports and your list of facts. More reports make a longer, better-sourced script.</p>
      {error && <Alert>{error}</Alert>}
      {reports && words < THIN_WORDS && (
        <Alert tone="warn">Only about {words} words of reporting: the script will come out short. Add reports first.</Alert>
      )}
      {!reports && !error && <p className="meta" role="status">Loading reports…</p>}
      {articles.length > 0 && (
        <ul className="divide-y divide-line text-sm">
          {articles.map((r) => (
            <li key={r.id} className="py-2">
              {r.url ? <Ext href={r.url}>{r.title}</Ext> : r.title} <span className="text-muted">{[r.outlet, r.published_at, r.publisher_kind === 'official' ? 'Official publisher statement' : ''].filter(Boolean).join(', ')}{r.words > 0 ? `, ${plural(r.words, 'word')}` : ''}</span>
            </li>
          ))}
        </ul>
      )}
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); if (url.trim()) add(url.trim()); }}>
        <label className="grow min-w-[16rem]"><span className="label">Add a report by link</span>
          <input className="field" type="url" required placeholder="https://" value={url} onChange={(e) => setUrl(e.target.value)} />
        </label>
        <button className="btn" disabled={busy !== null}>{busy === 'add' ? 'Reading the page…' : 'Add'}</button>
        <button type="button" className="btn" disabled={busy !== null || !features.ai} onClick={() => run('find', async () => setFound(await api.findReports(projectId, topic)))}>
          {busy === 'find' ? 'Searching…' : 'Find reports with AI'}
        </button>
      </form>
      <IndiaResearch />
      {found && <PrimarySources found={found} attached={articles.map((r) => r.url || '')} busy={busy !== null} onAdd={(link) => add(link)} add={['Add report', 'Added']} />}
    </section>
  );
};
