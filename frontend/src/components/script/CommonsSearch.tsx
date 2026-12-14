import React, { useEffect, useRef, useState } from 'react';
import { api, CommonsStill } from '../../api/client';
import { Alert, Ext } from '../ui';

interface Props {
  projectId: string;
  disabled: boolean;
  replacing: boolean;
  inline?: boolean;
  onStage: (title: string) => void;
}

export function CommonsSearch({ projectId, disabled, replacing, inline, onStage }: Props) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<CommonsStill[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState('');
  const [pick, setPick] = useState<CommonsStill | null>(null);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);

  async function search(event: React.FormEvent) {
    event.preventDefault();
    if (query.trim().length < 2 || searching) return;
    const request = new AbortController();
    controller.current = request;
    setSearching(true);
    setError('');
    setResults(null);
    setPick(null);
    try {
      const data = await api.searchCommons(projectId, query.trim(), request.signal);
      if (!request.signal.aborted) setResults(data);
    } catch (e) {
      if (!request.signal.aborted) setError(e instanceof Error ? e.message : 'Image search failed.');
    } finally {
      if (!request.signal.aborted) setSearching(false);
    }
  }

  return (
    <details className={inline ? "space-y-3" : "space-y-3 rounded-md border border-line p-3"}>
      <summary className="cursor-pointer text-sm font-semibold text-accent">Find real images</summary>
      <form className="space-y-2" onSubmit={search}>
        <label className="block text-sm font-medium">
          Search Wikimedia Commons
          <input className="field mt-1 w-full" value={query} maxLength={100}
            placeholder="Event, location, year" onChange={(e) => setQuery(e.target.value)} />
        </label>
        <p className="meta">Only the words you type are sent to Commons. Verify the date, place and usage terms on the source page.</p>
        <button className="btn" disabled={disabled || searching || query.trim().length < 2}>
          {searching ? 'Searching…' : 'Search images'}
        </button>
      </form>
      <div aria-live="polite">
        {error && <Alert>{error}</Alert>}
        {results?.length === 0 && <p className="meta">No images with supported reuse terms. Try a more specific phrase or upload a cleared image.</p>}
      </div>
      {!!results?.length && <ul className="space-y-3">
        {results.map((item) => (
          <li key={item.title} className="grid grid-cols-[5rem_1fr] gap-3 border-t border-line pt-3">
            {item.preview_url ? <img src={item.preview_url} alt="" loading="lazy" referrerPolicy="no-referrer"
              className="aspect-square w-20 rounded object-contain bg-surface" /> : <span aria-hidden />}
            <div className="min-w-0 space-y-1">
              <Ext href={item.page_url}>{item.title.slice(5)}</Ext>
              {item.description && <p className="meta line-clamp-3">{item.description}</p>}
              <p className="meta"><Ext href={item.license_url}>{item.license}</Ext></p>
              <button type="button" className="btn-text" disabled={disabled}
                onClick={() => setPick(item)}>Review image</button>
            </div>
          </li>
        ))}
      </ul>}
      {pick && <div className="space-y-2 rounded border border-line p-2 text-sm">
        <p><strong>{pick.title.slice(5)}</strong></p>
        <p className="meta break-words">{pick.credit}</p>
        <p>Use this only if the source page confirms what the image shows and that you can use it. {replacing && 'This replaces the scene’s current image.'}</p>
        <div className="flex flex-wrap gap-2">
          <button className="btn" type="button" disabled={disabled} onClick={() => {
            onStage(pick.title);
            setPick(null);
          }}>Use this image</button>
          <button className="btn-text" type="button" onClick={() => setPick(null)}>Cancel</button>
        </div>
      </div>}
    </details>
  );
}
