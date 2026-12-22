import React, { useState } from 'react';
import { EventCluster, Source } from '../../types';
import { useUrlState } from '../../useUrlState';
import { X } from 'lucide-react';
import { Alert, Empty, Skeleton } from '../ui';
import { IndiaResearchInbox } from './IndiaResearchInbox';
import { StoryDetail } from './StoryDetail';
import { StoryMap } from './StoryMap';
import { STORY_GRID, StoryRow } from './StoryRow';
import { formatFilters, NO_FILTERS, parseFilters, StoryFilters, useStories } from './useStories';

interface Props {
  version: number; // bump to refetch after a scan or a feed deletion
  sources: Source[];
  onResearch: (story: EventCluster) => void;
  onOpenDraft: (id: string) => Promise<void>;
  onNewProject: () => void;
  isCreating: boolean;
  onScan: () => void;
  isScanning: boolean;
}

export const Discover: React.FC<Props> = ({ version, sources, onResearch, onOpenDraft, onNewProject, isCreating, onScan, isScanning }) => {
  const [link, setLink] = useUrlState('stories', '');
  const filters = parseFilters(link);
  const setFilters = (f: StoryFilters) => setLink(formatFilters(f));
  const [showFilters, setShowFilters] = useState(false);
  const [open, setOpen] = useState<EventCluster | null>(null);
  const { stories, loading, loadingMore, hasMore, error, reload, loadMore } = useStories(filters, version);
  const [view, setView] = useUrlState('view', 'list');
  const map = view === 'map';
  const set = (patch: Partial<StoryFilters>) => setFilters({ ...filters, ...patch });
  const { q, ...rest } = filters;
  const active = [rest.severity, rest.minScore, rest.minOutlets > 1, rest.india, rest.place].filter(Boolean).length;
  const filtered = active > 0 || q.trim() !== '';
  const empty = !loading && !error && stories.length === 0;

  const status = loading ? (
        <Skeleton label="Loading stories" />
      ) : empty ? (
        filtered ? (
          <Empty title="No stories match">
            <p>Try a shorter search or fewer filters.</p>
            <button className="btn" onClick={() => setFilters(NO_FILTERS)}>Clear search and filters</button>
          </Empty>
        ) : (
          <Empty title="No stories yet">
            <p>Fetch the latest news from your feeds to get started.</p>
            <button className="btn btn-primary" onClick={onScan} disabled={isScanning}>{isScanning ? 'Fetching news…' : 'Fetch news'}</button>
          </Empty>
        )
      ) : null;
  const more = !loading && hasMore && <button className="btn" disabled={loadingMore} onClick={loadMore}>{loadingMore ? 'Loading…' : 'Show more stories'}</button>;

  return (
    <div className="space-y-6">
      <header className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
        <div>
          <h1>Discover stories</h1>
          <p className="mt-1 text-sm text-muted max-w-prose">Pick a story to research. Those reported by more than one outlet come first.</p>
        </div>
        <div className="flex flex-wrap gap-3 shrink-0">
          <button className="btn" onClick={onNewProject}>New project</button>
          <button className="btn" onClick={onScan} disabled={isScanning}>{isScanning ? 'Fetching news…' : 'Fetch news'}</button>
        </div>
      </header>

      <IndiaResearchInbox onOpenDraft={onOpenDraft} />

      <div className="space-y-4">
        <div className="flex flex-wrap sm:flex-nowrap gap-3">
          <input type="search" className="field sm:flex-1 min-w-0" aria-label="Search all stories" placeholder="Search by headline, place, actor or outlet" value={q} maxLength={200} onChange={(e) => set({ q: e.target.value })} />
          <button className="btn" aria-expanded={showFilters} aria-controls="story-filters" onClick={() => setShowFilters((v) => !v)}>
            Filters{active > 0 && ` (${active})`}
          </button>
          <div role="group" aria-label="Show stories as" className="flex shrink-0">
            {(['list', 'map'] as const).map((v) => (
              <button key={v} className={`btn capitalize ${v === 'list' ? 'rounded-r-none' : 'rounded-l-none border-l-0'} ${(v === 'map') === map ? 'btn-primary' : ''}`} aria-pressed={(v === 'map') === map} onClick={() => setView(v)}>{v}</button>
            ))}
          </div>
        </div>
        {filters.place && <button className="btn" onClick={() => set({ place: '' })}>Place: {filters.place} <X className="w-4 h-4" aria-label="(clear)" /></button>}
        {showFilters && (
          <div id="story-filters" className="panel grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <label><span className="label">Severity</span>
              <select className="field" value={filters.severity} onChange={(e) => set({ severity: e.target.value })}>
                <option value="">Any</option><option value="crisis">Crisis</option><option value="escalating">Escalating</option><option value="routine">Routine</option>
              </select>
            </label>
            <label><span className="label">Outlets</span>
              <select className="field" value={filters.minOutlets} onChange={(e) => set({ minOutlets: Number(e.target.value) })}>
                <option value={1}>Any</option><option value={2}>2 or more</option><option value={3}>3 or more</option>
              </select>
            </label>
            <label><span className="label">Video potential</span>
              <select className="field" value={filters.minScore} onChange={(e) => set({ minScore: Number(e.target.value) })}>
                <option value={0}>Any</option><option value={35}>35 or more</option><option value={50}>50 or more</option><option value={70}>70 or more</option>
              </select>
            </label>
            <label><span className="label">Region</span>
              <select className="field" value={filters.india ? 'india' : ''} onChange={(e) => set({ india: e.target.value === 'india' })}>
                <option value="">Everywhere</option><option value="india">India focus</option>
              </select>
            </label>
            {active > 0 && <button className="btn-text justify-self-start" onClick={() => setFilters({ ...NO_FILTERS, q })}>Clear filters</button>}
          </div>
        )}
      </div>

      {error && <Alert>Could not load stories: {error} <button className="btn-text" onClick={stories.length ? loadMore : reload}>Try again</button></Alert>}
      {map ? (
        <StoryMap filters={filters} version={version} stories={loading ? [] : stories} sources={sources} busy={isCreating} onPlace={(place) => set({ place })} onResearch={onResearch}>
          {status}
          {more}
        </StoryMap>
      ) : (
        <>
          {status ?? (
        <div className="rounded-lg border border-line bg-surface overflow-hidden">
        <div aria-hidden className={`hidden px-6 py-2.5 border-b border-line bg-raised text-sm font-medium text-muted ${STORY_GRID}`}>
          <span>Story</span><span>Coverage</span><span>Severity</span><span>Updated</span><span />
        </div>
        <ul className="divide-y divide-line">
          {stories.map((s) => <StoryRow key={s.id} story={s} busy={isCreating} onResearch={() => onResearch(s)} onOpen={() => setOpen(s)} />)}
        </ul>
        </div>
          )}
          {more}
        </>
      )}
      {open && <StoryDetail story={open} sources={sources} busy={isCreating} onClose={() => setOpen(null)} onResearch={() => { setOpen(null); onResearch(open); }} />}
    </div>
  );
};
