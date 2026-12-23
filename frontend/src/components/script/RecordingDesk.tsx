import React, { useLayoutEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { Alert } from '../ui';

interface Props {
  number: number; position: number; total: number; recorded: number; blocked: boolean;
  chapter: string; narration: string; seconds: number; plannedSeconds: number;
  takeUrl: string; takeSeconds?: number; busy: boolean;
  mic: { state: 'idle' | 'permission' | 'recording' | 'saving'; elapsed: number; error: string; stop: () => void; cancel: () => void };
  onRecord: () => void; onClose: () => void; onPrevious?: () => void; onNext?: () => void; onNextMissing?: () => void;
}

/** A private, distraction-free reading surface using the timeline's existing microphone and take state. */
export const RecordingDesk: React.FC<Props> = (p) => {
  const dialog = useRef<HTMLDialogElement>(null);
  const reading = useRef<HTMLDivElement>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const [large, setLarge] = useState(false);
  useLayoutEffect(() => {
    const node = dialog.current!;
    const opener = document.activeElement as HTMLElement | null;
    node.showModal();
    reading.current?.focus();
    return () => { node.close(); opener?.focus(); };
  }, []);
  useLayoutEffect(() => {
    if (reading.current) reading.current.scrollTop = 0;
  }, [p.number, p.narration]);
  const ready = !p.busy && !p.blocked && !!p.narration.trim();
  return <dialog ref={dialog} aria-labelledby="recording-desk-title"
    onCancel={e => { if (e.target === dialog.current) { e.preventDefault(); if (!p.busy) p.onClose(); } }}
    className="m-auto w-[calc(100%-1rem)] max-w-3xl max-h-[94dvh] p-0 rounded-lg border border-line bg-surface text-ink shadow-xl open:flex flex-col">
    <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-3 sm:px-6">
      <div className="min-w-0">
        <p className="meta">Recording desk · {p.recorded}/{p.total} takes</p>
        <h2 id="recording-desk-title" className="text-xl">Scene {p.number} <span className="meta font-normal">· {p.position} of {p.total}</span></h2>
        <p className="text-sm text-muted break-words">{p.chapter}</p>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <button className="btn" aria-pressed={large} onClick={() => setLarge(v => !v)}>Larger text</button>
        <button className="btn-icon" disabled={p.busy} onClick={p.onClose} aria-label="Close recording desk"><X size={20} aria-hidden /></button>
      </div>
    </header>
    <div ref={reading} tabIndex={0} aria-label="Narration to read" className="min-h-0 overflow-y-auto px-5 py-5 sm:px-8 sm:py-8 space-y-4">
      <p className="meta tabular-nums">About {p.seconds}s to read · {p.plannedSeconds.toFixed(1)}s planned</p>
      <p className={`whitespace-pre-wrap break-words font-medium leading-relaxed ${large ? 'text-3xl sm:text-4xl' : 'text-2xl sm:text-3xl'}`}>{p.narration || 'No narration written for this scene.'}</p>
      {p.blocked && <Alert tone="warn">Resolve this scene’s evidence or narration in Script before recording.</Alert>}
    </div>
    <footer className="border-t border-line bg-page px-4 py-3 sm:px-6 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        {p.mic.state === 'recording' ? <button className="btn btn-primary" onClick={p.mic.stop}>Stop recording</button>
          : p.mic.state === 'permission' ? <button className="btn" onClick={p.mic.cancel}>Cancel mic request</button>
          : <button className="btn btn-primary" disabled={!ready} onClick={() => { audio.current?.pause(); p.onRecord(); }}>{p.takeUrl ? 'Record replacement' : 'Record take'}</button>}
        {p.mic.state === 'recording' ? <span role="status" className="text-bad text-sm tabular-nums">Recording · {p.mic.elapsed}s / 120s</span>
          : p.mic.state === 'permission' ? <span role="status" className="meta">Waiting for microphone permission…</span>
          : p.mic.state === 'saving' ? <span role="status" className="meta">Preparing take…</span>
          : <span className="meta">{p.takeSeconds !== undefined ? `${p.takeSeconds.toFixed(1)}s take added` : 'No take yet'}</span>}
      </div>
      {p.mic.error && <Alert tone="warn">{p.mic.error}</Alert>}
      {p.takeUrl && p.mic.state === 'idle' && <audio ref={audio} key={p.takeUrl} src={p.takeUrl} controls preload="metadata" className="w-full max-w-sm" aria-label="Listen to this take" />}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-2">
          <button className="btn" disabled={p.busy || !p.onPrevious} onClick={p.onPrevious}>Previous</button>
          <button className="btn" disabled={p.busy || !p.onNext} onClick={p.onNext}>Next scene</button>
        </div>
        <button className="btn" disabled={p.busy || !p.onNextMissing} onClick={p.onNextMissing}>Next missing take</button>
      </div>
      <p className="meta">Nothing advances automatically. Takes stay in your timeline; close and save the timeline when finished.</p>
    </footer>
  </dialog>;
};
