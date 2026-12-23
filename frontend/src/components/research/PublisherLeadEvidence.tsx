import React, { useEffect, useState } from 'react';
import { api } from '../../api/client';
import type { Project, Report } from '../../types';
import { officialResearchLink, researchSourceLabel } from '../../researchSources';
import { Alert, Ext } from '../ui';

export const PublisherLeadEvidence: React.FC<{projectId: string; lead: NonNullable<Project['lead_provenance']>}> = ({projectId, lead}) => {
  const [report, setReport] = useState<Report | null>(null);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const official = officialResearchLink(lead.source, lead.url);

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError('');
    api.getReports(projectId).then(reports => {
      if (!current) return;
      setReport(reports.find(r => r.url === lead.url) ?? null);
    }).catch(() => {
      if (current) setError('Could not check saved reports. Retry to see whether the publisher source is already attached.');
    }).finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [projectId, lead.url, attempt]);

  const attach = async () => {
    if (!official || working || report) return;
    setError('');
    setWorking(true);
    try {
      setReport(await api.importPublisherLead(projectId));
    } catch {
      setError('Could not attach the publisher report. Open the original source or try again. This does not verify the lead.');
    } finally { setWorking(false); }
  };

  return <div className="space-y-2 border-b border-line pb-3" role="region" aria-label="Original publisher lead">
    <p className="meta">Original publisher lead · Not an independently verified claim</p>
    {official ? <Ext href={official}>{lead.title}</Ext> : <p>{lead.title}</p>}
    <p className="meta">{researchSourceLabel(lead.source)} · {lead.publisher_date || lead.published_at || 'Publisher date unavailable'}</p>
    {report ? <p className="text-sm" role="status"><strong>Report attached</strong> · {report.words} words available to the script writer. Read the source and check claims before recording.</p> :
      loading ? <p className="meta" role="status">Checking saved reports…</p> : official ? <>
        <button type="button" className="btn" disabled={working} onClick={() => void attach()}>
          {working ? 'Reading publisher page…' : 'Attach original report'}
        </button>
        <p className="meta">Reads the public link and saves up to 5,000 characters of readable text with your project. No AI call, no claim verdict.</p>
      </> : <p className="meta">Original link is unavailable for import.</p>}
    {error && <Alert>{error} {!working && !report && <button type="button" className="btn-text" onClick={() => setAttempt(n => n + 1)}>Check saved reports</button>}</Alert>}
  </div>;
};
