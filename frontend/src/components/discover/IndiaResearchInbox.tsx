import React, { useEffect, useState } from 'react';
import { ArrowUpRight, RotateCcw } from 'lucide-react';
import { api, IndiaResearchLead, ResearchSource } from '../../api/client';
import { officialResearchLink, researchSourceLabel } from '../../researchSources';
import { ApiError } from '../../errors';
import { Alert } from '../ui';

const PREVIEW = 5;

function dateLabel(value: IndiaResearchLead): string {
  if (value.publisher_date?.trim()) return value.publisher_date.trim();
  if (value.published_at) {
    const date = new Date(value.published_at);
    if (!Number.isNaN(date.getTime())) return date.toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric' });
  }
  return 'Publisher date unavailable';
}

export const IndiaResearchInbox: React.FC<{onOpenDraft: (id: string) => Promise<void>}> = ({ onOpenDraft }) => {
  const [status, setStatus] = useState<'new' | 'reviewed'>('new');
  const [source, setSource] = useState<ResearchSource>('all');
  const [items, setItems] = useState<IndiaResearchLead[]>([]);
  const [visible, setVisible] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [working, setWorking] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const [revision, setRevision] = useState(0);
  const [limit, setLimit] = useState(50);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    setLoading(true);
    setError('');
    api.listIndiaResearchLeads(status, source, controller.signal).then(result => {
      if (!live) return;
      setItems(result.items);
      setLimit(result.limit);
      setVisible(true);
      setLoading(false);
    }).catch((err: unknown) => {
      if (!live) return;
      setLoading(false);
      if (err instanceof ApiError && [403, 404, 503].includes(err.status)) {
        setItems([]);
        setVisible(false);
      } else {
        setVisible(true);
        setItems([]);
        setError('Could not load India research leads. Try again.');
      }
    });
    return () => { live = false; controller.abort(); };
  }, [status, source, revision]);

  const toggleReviewed = async (lead: IndiaResearchLead) => {
    setWorking(lead.id);
    setError('');
    setNotice('');
    try {
      await api.reviewIndiaResearchLead(lead.id, status === 'new');
      setItems(current => current.filter(item => item.id !== lead.id));
      setNotice(status === 'new' ? 'Lead marked reviewed.' : 'Lead returned to New.');
      // Refresh so another item may enter the bounded list.
      setRevision(value => value + 1);
    } catch (err) {
      if (err instanceof ApiError && [403, 404, 503].includes(err.status)) setRevision(value => value + 1);
      setError('Could not change this lead’s review state. Try again.');
    } finally { setWorking(null); }
  };

  const openDraft = async (lead: IndiaResearchLead) => {
    setWorking(lead.id);
    setError('');
    setNotice('');
    try {
      const {project_id} = await api.openIndiaResearchDraft(lead.id);
      await onOpenDraft(project_id);
    } catch {
      setError('Could not open the private draft. Try again; this will not create a duplicate.');
    } finally { setWorking(null); }
  };

  if (!visible) return null;
  return (
    <section className="panel space-y-3" aria-labelledby="india-inbox-heading" aria-busy={loading}>
      <header className="flex flex-wrap gap-3 items-start justify-between">
        <div className="min-w-0">
          <h2 id="india-inbox-heading" className="font-semibold">India research inbox</h2>
          <p className="meta mt-1">Public leads from official RBI, SEBI and ISRO sources. Review the original material before shaping a story; these leads are not verified claims.</p>
        </div>
        <button className="btn-text" onClick={() => setRevision(v => v + 1)} disabled={loading || !!working}><RotateCcw className="w-4 h-4" aria-hidden="true" /> Refresh</button>
      </header>
      <div role="group" aria-label="Research lead status" className="flex flex-wrap gap-2">
        {(['new', 'reviewed'] as const).map(value => (
          <button className={`btn ${status === value ? 'btn-primary' : ''}`} aria-pressed={status === value} key={value}
            disabled={!!working} onClick={() => { setStatus(value); setAll(false); setNotice(''); }}>
            {value === 'new' ? 'New leads' : 'Reviewed'}
          </button>
        ))}
      </div>
      <label className="flex flex-wrap gap-2 items-center text-sm">
        <span className="label">Publisher</span>
        <select className="field w-full sm:max-w-xs" value={source} disabled={!!working}
          onChange={event => { setSource(event.target.value as ResearchSource); setAll(false); setNotice(''); }}>
          <option value="all">All publishers</option>
          <option value="rbi">RBI</option>
          <option value="sebi">SEBI</option>
          <option value="isro">ISRO</option>
        </select>
      </label>
      {notice && <p role="status" className="meta">{notice}</p>}
      {error && <Alert>{error}</Alert>}
      {loading ? <p role="status" className="meta">Loading research leads…</p> :
        items.length === 0 ? (!error && <p className="meta">{status === 'new' ? 'No new leads.' : 'No reviewed leads yet.'}</p>) : (
          <>
            <ul className="divide-y divide-line border-y border-line">
              {items.slice(0, all ? items.length : PREVIEW).map(lead => {
                const url = officialResearchLink(lead.source, lead.url);
                return (
                  <li key={lead.id} className="py-3 flex flex-wrap sm:flex-nowrap gap-2 sm:gap-4 justify-between items-start">
                    <div className="min-w-0 space-y-1">
                      <p className="meta">{researchSourceLabel(lead.source)} · {dateLabel(lead)}</p>
                      {url ? <a className="font-medium hover:underline break-words inline-block" href={url} target="_blank" rel="noopener noreferrer">{lead.title} <ArrowUpRight className="inline w-4 h-4" aria-label="opens official source in a new tab" /></a> :
                        <p className="font-medium break-words">{lead.title} <span className="meta">(link unavailable)</span></p>}
                    </div>
                    <div className="flex flex-wrap gap-2 shrink-0">
                      {url && <button className="btn" aria-label={`Open story draft: ${lead.title}`} disabled={!!working}
                        onClick={() => void openDraft(lead)}>Open story draft</button>}
                    <button className="btn-text shrink-0" aria-label={`${status === 'new' ? 'Mark reviewed' : 'Return to New'}: ${lead.title}`}
                      disabled={!!working} onClick={() => void toggleReviewed(lead)}>
                      {working === lead.id ? 'Saving…' : status === 'new' ? 'Mark reviewed' : 'Return to New'}
                    </button>
                    </div>
                  </li>
                );
              })}
            </ul>
            <div className="flex items-center justify-between gap-3">
              <p className="meta">{Math.min(all ? items.length : PREVIEW, items.length)} of {items.length}{items.length >= limit ? ' latest' : ''} shown</p>
              {items.length > PREVIEW && <button className="btn-text" onClick={() => setAll(v => !v)}>{all ? 'Show fewer' : 'Show all'}</button>}
            </div>
          </>
        )}
    </section>
  );
};
