import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api, RenderJob, renderJobFile } from '../../api/client';
import { Alert } from '../ui';

interface Props {
  projectId: string;
  disabled: boolean;
}

const statusLabel: Record<RenderJob['status'], string> = {
  queued: 'Queued', running: 'Rendering', ready: 'Ready to download', failed: 'Failed',
};
function timestamp(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

export const RenderHistory: React.FC<Props> = ({ projectId, disabled }) => {
  const [jobs, setJobs] = useState<RenderJob[] | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);
  const [action, setAction] = useState('');
  const sequence = useRef(0);
  const active = useRef(false);
  const inFlight = useRef(false);
  const mutating = useRef(false);
  const pending = jobs?.some(j => j.status === 'queued' || j.status === 'running') ?? false;

  const refresh = useCallback(async (force = false) => {
    if (inFlight.current && !force) return;
    const token = ++sequence.current;
    inFlight.current = true;
    setLoading(true);
    try {
      const list = await api.listRenderJobs(projectId);
      if (active.current && token === sequence.current) {
        setJobs(list);
        setError('');
      }
    } catch (e) {
      if (active.current && token === sequence.current)
        setError(e instanceof Error ? e.message : 'Could not load render history.');
    } finally {
      if (active.current && token === sequence.current) {
        inFlight.current = false;
        setLoading(false);
      }
    }
  }, [projectId]);

  useEffect(() => {
    active.current = true;
    void refresh(true);
    return () => {
      active.current = false;
      sequence.current++;
      inFlight.current = false;
    };
  }, [refresh]);

  useEffect(() => {
    if (!pending) return;
    const poll = () => {
      if (document.visibilityState === 'visible' && !mutating.current) void refresh();
    };
    const timer = window.setInterval(poll, 5000);
    document.addEventListener('visibilitychange', poll);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', poll);
    };
  }, [pending, refresh]);

  const submit = async (jobId?: string) => {
    if (mutating.current) return;
    mutating.current = true;
    setAction(jobId || 'queue');
    setNotice('');
    setError('');
    try {
      if (jobId) await api.retryRenderJob(projectId, jobId);
      else await api.queueRenderJob(projectId);
      if (!active.current) return;
      setNotice('Render request accepted. See its status below.');
      await refresh(true);
    } catch (e) {
      if (active.current) setError(e instanceof Error ? e.message : 'Could not queue the rough render.');
    } finally {
      mutating.current = false;
      if (active.current) setAction('');
    }
  };

  return <section aria-label="Background renders" className="rounded-lg border border-line p-4 space-y-3 min-w-0">
    <div className="flex flex-wrap justify-between gap-3 items-start">
      <div className="min-w-0">
        <h3 className="font-semibold">Background renders</h3>
        <p className="meta">Save timeline and voiceover first. Queueing uses the last saved edit, not unsaved changes here; you can leave this screen.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button className="btn min-h-[44px]" type="button" disabled={disabled || !!action} onClick={() => void submit()}>
          {action === 'queue' ? 'Queueing…' : 'Render last saved cut'}
        </button>
        <button className="btn-text min-h-[44px]" type="button" disabled={loading || !!action} onClick={() => void refresh()}>
          Refresh history
        </button>
      </div>
    </div>
    <p className="meta">Downloads here are rough exports. Review the video, captions, evidence and rights separately before publishing.</p>
    {notice && <p role="status" className="meta">{notice}</p>}
    {error && <Alert>{error}</Alert>}
    {jobs === null && !error && <p role="status" className="meta">Loading render history…</p>}
    {jobs?.length === 0 && <p className="meta">No background renders yet.</p>}
    {jobs && jobs.length > 0 && <ul className="divide-y divide-line border-t border-line" aria-live="polite" aria-relevant="text additions">
      {jobs.map(job => <li key={job.id} className="flex flex-wrap justify-between items-center gap-2 py-3">
        <div className="min-w-0">
          <p className="text-sm font-medium">{job.format === 'long' ? 'Long-form' : 'Short'} rough export · {statusLabel[job.status]}</p>
          <p className="meta">Requested {timestamp(job.created_at)}</p>
          {job.status === 'ready' && job.expires_at && <p className="meta">Available until {timestamp(job.expires_at)}</p>}
          {job.status === 'failed' && job.error && <p className="text-sm text-warn break-words">{job.error}</p>}
        </div>
        {job.status === 'ready' && <a className="btn min-h-[44px]" href={renderJobFile(projectId, job.id)} download>Download rough ZIP</a>}
        {job.status === 'failed' && <button className="btn min-h-[44px]" type="button" disabled={disabled || !!action}
          onClick={() => void submit(job.id)}>{action === job.id ? 'Retrying…' : 'Retry render'}</button>}
      </li>)}
    </ul>}
  </section>;
};
