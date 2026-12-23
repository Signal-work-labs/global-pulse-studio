import React, { useEffect, useState } from 'react';
import { ArrowUpRight, RotateCcw } from 'lucide-react';
import { api, IndiaResearchLead, ResearchSource, ResearchStatus } from '../../api/client';
import { officialResearchLink, researchSourceLabel } from '../../researchSources';
import { ApiError } from '../../errors';
import { Alert } from '../ui';

const PAGE_SIZE = 5;
const VIEWS: [ResearchStatus, string][] = [['new', 'New leads'], ['drafts', 'Story drafts'], ['reviewed', 'Reviewed']];

function dateLabel(value: IndiaResearchLead): string {
  if (value.publisher_date?.trim()) return value.publisher_date.trim();
  if (value.published_at) {
    const date = new Date(value.published_at);
    if (!Number.isNaN(date.getTime())) return date.toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric' });
  }
  return 'Publisher date unavailable';
}

function addedLabel(value: IndiaResearchLead): string {
  const date = new Date(value.first_seen_at);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric' });
}

export const IndiaResearchInbox: React.FC<{onOpenDraft: (id: string) => Promise<void>}> = ({ onOpenDraft }) => {
  const [status, setStatus] = useState<ResearchStatus>('new');
  const [source, setSource] = useState<ResearchSource>('all');
  const [items, setItems] = useState<IndiaResearchLead[]>([]);
  const [visible, setVisible] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [working, setWorking] = useState<{id: string; action: 'open' | 'review'} | null>(null);
  const [revision, setRevision] = useState(0);
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    setLoading(true);
    setError('');
    api.listIndiaResearchLeads(status, source, controller.signal, {q: query, offset, pageSize: PAGE_SIZE}).then(result => {
      if (!live) return;
      setVisible(true);
      // Reviewing the last result on a page should return to the preceding valid page.
      if (offset && result.items.length === 0 && result.total <= offset) {
        setOffset(Math.floor(Math.max(0, result.total - 1) / PAGE_SIZE) * PAGE_SIZE);
        return;
      }
      setItems(result.items);
      setTotal(result.total);
      setHasMore(result.has_more);
      setLoading(false);
    }).catch((err: unknown) => {
      if (!live) return;
      setLoading(false);
      setItems([]);
      setTotal(0);
      setHasMore(false);
      if (err instanceof ApiError && [403, 404, 503].includes(err.status)) {
        setVisible(false);
      } else {
        setVisible(true);
        setError('Could not load India research leads. Try again.');
      }
    });
    return () => { live = false; controller.abort(); };
  }, [status, source, revision, offset, query]);

  const changeView = (value: ResearchStatus) => {
    setStatus(value); setOffset(0); setNotice('');
  };
  const toggleReviewed = async (lead: IndiaResearchLead) => {
    const reviewed = !lead.reviewed_at;
    setWorking({id: lead.id, action: 'review'});
    setError('');
    setNotice('');
    try {
      await api.reviewIndiaResearchLead(lead.id, reviewed);
      setNotice(reviewed ? 'Lead marked reviewed. Any story draft is unchanged.' : 'Lead returned to New.');
      setRevision(value => value + 1);
    } catch (err) {
      if (err instanceof ApiError && [403, 404, 503].includes(err.status)) setRevision(value => value + 1);
      setError('Could not change this lead’s review state. Try again.');
    } finally { setWorking(null); }
  };

  const openDraft = async (lead: IndiaResearchLead) => {
    setWorking({id: lead.id, action: 'open'});
    setError('');
    setNotice('');
    try {
      const {project_id} = await api.openIndiaResearchDraft(lead.id);
      await onOpenDraft(project_id);
      setRevision(value => value + 1);
    } catch {
      setError('Could not open the private draft. Try again; this will not create a duplicate.');
    } finally { setWorking(null); }
  };

  if (!visible) return null;
  const empty = query ? 'No leads match this search.' : status === 'drafts' ? 'No story drafts yet. Open a lead to start one.' : status === 'new' ? 'No new leads.' : 'No reviewed leads yet.';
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
        {VIEWS.map(([value, label]) => (
          <button className={`btn ${status === value ? 'btn-primary' : ''}`} aria-pressed={status === value} key={value}
            disabled={!!working} onClick={() => changeView(value)}>{label}</button>
        ))}
      </div>
      <p className="meta">{status === 'drafts' ? 'Resume private story drafts, including reviewed leads.' : 'A story draft and review status are separate. New leads stay here until marked reviewed.'}</p>
      <form className="flex flex-col sm:flex-row gap-2 sm:items-end" onSubmit={event => {event.preventDefault(); setQuery(search.trim()); setOffset(0); setNotice('');}}>
        <label className="min-w-0 flex-1">
          <span className="label">Search publisher titles</span>
          <input type="search" className="field w-full" maxLength={200} value={search} disabled={!!working} placeholder="e.g. satellite, lending, inflation" onChange={e => setSearch(e.target.value)} />
        </label>
        <div className="flex gap-2">
          <button className="btn" type="submit" disabled={!!working}>Search</button>
          {query && <button className="btn-text" type="button" disabled={!!working} onClick={() => {setSearch(''); setQuery(''); setOffset(0); setNotice('');}}>Clear search</button>}
        </div>
      </form>
      <label className="flex flex-wrap gap-2 items-center text-sm">
        <span className="label">Publisher</span>
        <select className="field w-full sm:max-w-xs" value={source} disabled={!!working}
          onChange={event => { setSource(event.target.value as ResearchSource); setOffset(0); setNotice(''); }}>
          <option value="all">All publishers</option>
          <option value="rbi">RBI</option>
          <option value="sebi">SEBI</option>
          <option value="isro">ISRO</option>
        </select>
      </label>
      {notice && <p role="status" className="meta">{notice}</p>}
      {error && <Alert>{error}</Alert>}
      {loading ? <p role="status" className="meta">Loading research leads…</p> :
        items.length === 0 ? (!error && <p className="meta">{empty}</p>) : (
          <>
            <p className="meta">Newest added first · {total} {total === 1 ? 'lead' : 'leads'}{query ? ' matching your search' : ''}</p>
            <ul className="divide-y divide-line border-y border-line">
              {items.map(lead => {
                const url = officialResearchLink(lead.source, lead.url);
                const added = addedLabel(lead);
                const draftAction = lead.has_draft ? 'Continue draft' : 'Open story draft';
                const reviewAction = lead.reviewed_at ? 'Return to New' : 'Mark reviewed';
                return (
                  <li key={lead.id} className="py-3 flex flex-wrap sm:flex-nowrap gap-2 sm:gap-4 justify-between items-start">
                    <div className="min-w-0 space-y-1">
                      <p className="meta">{researchSourceLabel(lead.source)} · {dateLabel(lead)}{added ? ` · Added ${added}` : ''}</p>
                      {url ? <a className="font-medium hover:underline break-words inline-block" href={url} target="_blank" rel="noopener noreferrer">{lead.title} <ArrowUpRight className="inline w-4 h-4" aria-label="opens official source in a new tab" /></a> :
                        <p className="font-medium break-words">{lead.title} <span className="meta">(link unavailable)</span></p>}
                      <p className="meta">{lead.has_draft ? 'Story draft exists' : 'No story draft'} · {lead.reviewed_at ? 'Reviewed' : 'Not reviewed'}</p>
                    </div>
                    <div className="flex flex-wrap gap-2 shrink-0">
                      {url && <button className="btn" aria-label={`${draftAction}: ${lead.title}`} disabled={!!working}
                        onClick={() => void openDraft(lead)}>{working?.id === lead.id && working.action === 'open' ? 'Opening…' : draftAction}</button>}
                      <button className="btn-text shrink-0" aria-label={`${reviewAction}: ${lead.title}`}
                        disabled={!!working} onClick={() => void toggleReviewed(lead)}>
                        {working?.id === lead.id && working.action === 'review' ? 'Saving…' : reviewAction}
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
            <nav aria-label="Research inbox pages" className="flex flex-wrap items-center justify-between gap-3">
              <p className="meta" role="status">{offset + 1}–{offset + items.length} of {total} leads</p>
              <div className="flex gap-2">
                <button className="btn" disabled={!offset || !!working} onClick={() => setOffset(n => Math.max(0, n - PAGE_SIZE))}>Previous</button>
                <button className="btn" disabled={!hasMore || !!working} onClick={() => setOffset(n => n + PAGE_SIZE)}>Next</button>
              </div>
            </nav>
          </>
        )}
    </section>
  );
};
