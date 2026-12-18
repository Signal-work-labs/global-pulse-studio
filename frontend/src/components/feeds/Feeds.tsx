import React, { useState } from 'react';
import { Source, SourceCreate } from '../../types';
import { Empty, Ext, Menu, Skeleton, Status } from '../ui';
import { FeedDialog } from './FeedDialog';

interface Props {
  sources: Source[];
  loading: boolean;
  onSeedDefaults: () => void;
  isSeeding: boolean;
  onCreate: (s: SourceCreate) => Promise<void>;
  onUpdate: (id: string, s: SourceCreate) => Promise<void>;
  onToggle: (s: Source) => void;
  onDelete?: (s: Source) => void; // admins only
}

const GOVERNANCE: Record<string, string> = {
  state_controlled: 'State-controlled media',
  public_broadcaster: 'Public broadcaster',
  independent_investigative: 'Independent investigative',
};

const GRID = 'xl:grid xl:grid-cols-[minmax(0,1fr)_7rem_12rem_6rem_11rem_2.5rem] xl:gap-x-6';

export const Feeds: React.FC<Props> = (p) => {
  const [dialog, setDialog] = useState<Source | 'new' | null>(null);
  const editing = dialog === 'new' ? null : dialog;
  return (
    <div className="space-y-6">
      <header className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
        <div>
          <h1>News feeds</h1>
          <p className="mt-1 text-sm text-muted max-w-prose">The outlets stories are gathered from. Changes affect the whole team. Reliability is a rating set for each feed, not a measurement.</p>
        </div>
        <div className="flex flex-wrap gap-3 shrink-0">
          <button className="btn" onClick={p.onSeedDefaults} disabled={p.isSeeding}>{p.isSeeding ? 'Adding…' : 'Add default feeds'}</button>
          {p.onDelete && <button className="btn btn-primary" onClick={() => setDialog('new')}>Add feed</button>}
        </div>
      </header>

      {p.loading ? <Skeleton label="Loading feeds" /> : p.sources.length === 0 ? (
        <Empty title="No feeds yet"><p>{p.onDelete ? "Add the default feeds, or add your own with an RSS link." : "Add the default feeds, or ask an admin to add a custom feed."}</p></Empty>
      ) : (
        <div className="rounded-lg border border-line bg-surface">
          <div aria-hidden className={`hidden px-6 py-2.5 border-b border-line bg-raised rounded-t-lg text-sm font-medium text-muted ${GRID}`}>
            <span>Outlet</span><span>Status</span><span>Ownership</span><span>Reliability</span><span>Last fetched</span><span />
          </div>
          <ul className="divide-y divide-line">
            {p.sources.map((s) => (
              <li key={s.id} className={`relative px-4 sm:px-6 py-4 pr-16 xl:pr-6 flex flex-wrap items-center gap-x-4 gap-y-1 hover:bg-page ${GRID}`}>
                <div className="min-w-0 w-full">
                  <h2 className="break-words">{s.name}</h2>
                  <p className="meta">{s.region}. <Ext href={s.feed_url}>View feed</Ext></p>
                  {s.last_error && <p className="text-sm text-bad mt-1 break-words">{s.last_error}</p>}
                </div>
                <div>{!s.is_active ? <Status label="Paused" tone="none" /> : s.last_error ? <Status label="Failed" tone="bad" /> : <Status label="Active" tone="ok" />}</div>
                <p className="meta">{GOVERNANCE[s.governance_type || ''] || 'Commercial'}</p>
                <p className="meta tabular-nums"><span className="xl:sr-only">Reliability </span>{Math.round(s.reliability_score * 100)}%</p>
                <p className="meta"><span className="xl:sr-only">Last fetched </span>{s.last_fetched_at ? new Date(s.last_fetched_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : 'Not yet'}</p>
                {p.onDelete && <div className="absolute top-3 right-4 xl:static">
                  <Menu
                    label={`Actions for ${s.name}`}
                    items={[
                      { label: 'Edit', onSelect: () => setDialog(s) },
                      { label: s.is_active ? 'Pause' : 'Resume', onSelect: () => p.onToggle(s) },
                      ...(p.onDelete ? [{ label: 'Delete', danger: true, onSelect: () => p.onDelete!(s) }] : []),
                    ]}
                  />
                </div>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {dialog && <FeedDialog initial={editing} onClose={() => setDialog(null)} onSubmit={editing ? (d) => p.onUpdate(editing.id, d) : p.onCreate} />}
    </div>
  );
};
