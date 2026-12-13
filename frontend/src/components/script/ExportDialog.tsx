import { VideoFormat, videoFormats } from '../../voiceover';
import React, { useEffect, useState } from 'react';
import { NarrationScript, Project, ProjectProductionPackage, ProductionShot } from '../../types';
import { api } from '../../api/client';
import { AI_DISABLED_HINT, useFeatures } from '../../features';
import { Alert, Dialog, plural, saveBlob } from '../ui';
import { Animatic } from './Animatic';

interface Props { project: Project; script: NarrationScript | null; pkg: ProjectProductionPackage | null; onClose: () => void; }
interface Item { name: string; use: string; ext: string; suffix: string; get: () => Promise<Blob | string>; text?: boolean; ai?: boolean; }

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'script';

const MIB = 1024 * 1024;

const VoiceoverTake: React.FC<{
  shot: ProductionShot; file?: File; disabled: boolean; onChange: (file?: File) => void;
}> = ({ shot, file, disabled, onChange }) => {
  const [url, setUrl] = useState('');
  const [seconds, setSeconds] = useState<number>();
  useEffect(() => {
    setSeconds(undefined);
    if (!file) {
      setUrl('');
      return;
    }
    const next = URL.createObjectURL(file);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [file]);
  const budget = Math.max(1, Math.ceil((shot.duration_seconds || 0) * 30 - 1e-6) / 30);
  const extra = seconds === undefined ? 0 : seconds - budget;
  return (
    <li className="py-3 space-y-2">
      <p className="text-sm font-semibold">Shot {shot.shot_number} · {budget.toFixed(1)} s planned</p>
      <p className="text-sm">{shot.narration}</p>
      <label className="block text-sm">Recording for shot {shot.shot_number}
        <input className="block mt-1 w-full text-sm" type="file"
          accept=".wav,.mp3,.m4a,audio/wav,audio/mpeg,audio/mp4,audio/x-m4a"
          disabled={disabled} onChange={e => { const chosen = e.currentTarget.files?.[0]; if (chosen) onChange(chosen); e.currentTarget.value = ''; }} />
      </label>
      {file && (
        <div className="space-y-1">
          <div className="flex flex-wrap gap-3 items-center">
            <span className="meta break-all">{file.name}</span>
            <button type="button" className="btn-text" disabled={disabled} aria-label={`Remove recording for shot ${shot.shot_number}`} onClick={() => onChange()}>Remove</button>
          </div>
          {url && file.size <= 8 * MIB && <audio key={url} className="w-full max-w-xs" controls preload="metadata" src={url}
            aria-label={`Preview recording for shot ${shot.shot_number}`}
            onLoadedMetadata={e => { if (Number.isFinite(e.currentTarget.duration)) setSeconds(e.currentTarget.duration); }} />}
          {file.size > 8 * MIB && <p className="text-sm text-warn">Use a recording no larger than 8 MB.</p>}
          {file.size === 0 && <p className="text-sm text-warn">This file is empty. Choose another recording.</p>}
          {extra > 0.034 && <p className="text-sm text-warn">This take is {extra.toFixed(1)} s longer. The shot will extend to fit it.</p>}
        </div>
      )}
    </li>
  );
};

export const ExportDialog: React.FC<Props> = ({ project, script, pkg, onClose }) => {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [animatic, setAnimatic] = useState(false);
  const [format, setFormat] = useState<VideoFormat>('short');
  const profile = videoFormats[format];
  const [firstShot, setFirstShot] = useState('1');
  const [lastShot, setLastShot] = useState('');
  const [withVoiceover, setWithVoiceover] = useState(false);
  const [takes, setTakes] = useState<Record<number, File>>({});
  const features = useFeatures();
  const id = project.id;

  const documents: Item[] = [
    { name: 'Script brief', use: 'For writers and editors', ext: 'md', suffix: 'brief', text: true, get: () => api.exportMarkdown(id) },
    { name: 'Source sheet', use: 'Every citation, for review', ext: 'md', suffix: 'source-sheet', text: true, get: async () => (await api.getSourceSheet(id)).markdown },
    { name: 'Source sheet PDF', use: 'For legal and editorial', ext: 'pdf', suffix: 'source-sheet', get: () => api.downloadSourceSheetPdf(id) },
  ];
  const production: Item[] = [
    { name: 'Shot list', use: 'Readable document', ext: 'md', suffix: 'shotlist', get: () => api.downloadShotlist(id, 'md') },
    { name: 'Shot list spreadsheet', use: 'For production tracking', ext: 'csv', suffix: 'shotlist', get: () => api.downloadShotlist(id, 'csv') },
    { name: 'Captions', use: 'Subtitle file', ext: 'srt', suffix: 'captions', get: () => api.downloadCaptions(id, 'srt') },
    { name: 'Narration audio', use: 'AI voice, timed like the rough cut', ext: 'wav', suffix: 'narration', ai: true, get: () => api.synthesizeNarration(id) },
    { name: 'Premiere timeline', use: 'Premiere Pro or Resolve', ext: 'xml', suffix: 'timeline', get: () => api.downloadTimelineExport(id, 'premiere', 30) },
    { name: 'Final Cut timeline', use: 'Final Cut Pro or Resolve', ext: 'fcpxml', suffix: 'timeline', get: () => api.downloadTimelineExport(id, 'fcpxml', 30) },
    { name: 'EDL timeline', use: 'Resolve or Avid', ext: 'edl', suffix: 'timeline', get: () => api.downloadTimelineExport(id, 'edl', 30) },
  ];

  const run = async (it: Item, copy: boolean) => {
    setBusy(it.name);
    setError(null);
    setDone(null);
    try {
      const out = await it.get();
      if (copy) await navigator.clipboard.writeText(out as string);
      else saveBlob(typeof out === 'string' ? new Blob([out], { type: 'text/markdown;charset=utf-8' }) : out, `${slug(script?.content.title || project.title)}-${it.suffix}.${it.ext}`);
      setDone(`${it.name} ${copy ? 'copied' : 'downloaded'}.`);
    } catch (err: any) {
      setError(`${it.name} failed: ${err.message}`);
    } finally {
      setBusy(null);
    }
  };

  const row = (it: Item) => (
    <li key={it.name} className="py-2 flex flex-wrap items-center justify-between gap-x-4">
      <div><p className="font-semibold text-sm">{it.name} <span className="meta font-normal">.{it.ext}</span></p><p className="meta">{it.use}</p></div>
      <div className="flex gap-5">
        {it.text && <button className="btn-text" disabled={busy !== null} onClick={() => run(it, true)} aria-label={`Copy ${it.name}`}>Copy</button>}
        <button className="btn-text" disabled={busy !== null || (it.ai && !features.ai)} onClick={() => run(it, false)} aria-label={`Download ${it.name}`}>{busy === it.name ? 'Preparing…' : 'Download'}</button>
      </div>
    </li>
  );
  const tools = pkg?.render_toolchain;
  const first = Number(firstShot);
  const last = Number(lastShot || pkg?.total_shots || 0);
  const validRange = Number.isInteger(first) && Number.isInteger(last) && first >= 1 && last >= first && last <= (pkg?.total_shots || 0);
  const canRenderKit = tools?.available !== false && !(project.language === 'hi' && tools?.hindi_text === false);
  const selected = validRange && last - first < profile.scenes ? pkg?.shots.slice(first - 1, last) || [] : [];
  const selectedTakes: Record<number, File> = {};
  for (const { shot_number } of selected) if (takes[shot_number]) selectedTakes[shot_number] = takes[shot_number];
  const chosen = Object.values(selectedTakes);
  const tooLarge = chosen.reduce((sum, file) => sum + file.size, 0) > profile.totalMB * MIB;
  const canAddVoice = selected.length > 0 && chosen.length === selected.length
    && !tooLarge && chosen.every(file => file.size > 0 && file.size <= 8 * MIB);
  const kit: Item = {
    name: withVoiceover ? 'Narrated YouTube recording kit' : 'YouTube recording kit',
    use: '', ext: 'zip', suffix: `${withVoiceover ? 'narrated-' : ''}youtube-${format}-kit`,
    get: () => api.downloadRecordingKit(id, first, last, withVoiceover ? selectedTakes : undefined, format),
  };

  return (
    <Dialog title="Export" onClose={onClose}>
      <div className="space-y-6">
        {error && <Alert>{error}</Alert>}
        <p role="status" className="text-sm text-ok">{done}</p>
        <section><h3>Documents</h3><ul className="divide-y divide-line">{documents.map(row)}</ul></section>
        {pkg && pkg.total_shots > 0 && (
          <section className="space-y-3">
            <h3>YouTube recording kit</h3>
            <p className="meta">An MP4, timed script, draft captions and source credits. Choose up to {profile.scenes} shots and {profile.minutes} minutes, including credits.</p>
            <div className="flex flex-wrap items-end gap-3">
              <label className="text-sm">Video format
                <select className="field mt-1 block" value={format} disabled={busy !== null}
                  onChange={e => { setFormat(e.target.value as VideoFormat); setError(null); }}>
                  <option value="short">Short · 9:16</option>
                  <option value="long">Long-form · 16:9</option>
                </select>
              </label>
              <label className="text-sm">First shot
                <input className="field mt-1 block w-24" type="number" min={1} max={pkg.total_shots} value={firstShot} disabled={busy !== null} onChange={e => setFirstShot(e.target.value)} />
              </label>
              <label className="text-sm">Last shot
                <input className="field mt-1 block w-24" type="number" min={first || 1} max={pkg.total_shots} value={lastShot === '' ? '' : lastShot} placeholder={String(pkg.total_shots)} disabled={busy !== null} onChange={e => setLastShot(e.target.value)} />
              </label>
            </div>
            <label className="flex items-center gap-2 text-sm font-semibold">
              <input type="checkbox" checked={withVoiceover} disabled={busy !== null} onChange={e => setWithVoiceover(e.target.checked)} />
              Add my voiceover
            </label>
            {withVoiceover && selected.length > 0 && (
              <div className="space-y-2">
                <p className="meta">Add one WAV, MP3 or M4A take per shot. Trim leading silence before adding it. Longer takes extend the shot without speeding up your voice.</p>
                <p className="meta">Recordings are used only for this export. Captions are timed from the script, not transcribed, so review them before uploading.</p>
                <ul className="divide-y divide-line">
                  {selected.map(shot => <VoiceoverTake key={shot.shot_number} shot={shot} file={takes[shot.shot_number]} disabled={busy !== null}
                    onChange={file => setTakes(previous => {
                      const next = { ...previous };
                      if (file) next[shot.shot_number] = file;
                      else delete next[shot.shot_number];
                      return next;
                    })} />)}
                </ul>
                <p className="meta">{chosen.length} of {selected.length} takes added. Up to 8 MB per take, {profile.totalMB} MB total.</p>
                {tooLarge && <p className="text-sm text-warn">These recordings exceed {profile.totalMB} MB total. Use smaller files or select fewer shots.</p>}
              </div>
            )}
            <button className="btn" disabled={!selected.length || !canRenderKit || busy !== null || (withVoiceover && !canAddVoice)} onClick={() => run(kit, false)}>
              {busy === kit.name ? 'Rendering…' : withVoiceover ? 'Download narrated kit' : 'Download recording kit'}
            </button>
            {!canRenderKit && <p className="meta">Recording kits need the server’s video and language rendering tools.</p>}
          </section>
        )}
        <section>
          <h3>Production</h3>
          {!pkg ? (
            <p className="meta mt-1">{script ? 'Production files are not available for this script right now.' : 'Write the script to unlock these.'}</p>
          ) : (
            <>
              <p className="meta mt-1">
                {pkg.included_shots} of {plural(pkg.total_shots, 'shot')} timed, about {pkg.narration.estimated_runtime_timecode} at {pkg.narration.words_per_minute} words a minute
                {pkg.narration.voice && `, voice ${pkg.narration.voice}`}.
                {pkg.needs_source_shots > 0 && ` ${pkg.needs_source_shots} left out because they need a source.`}
              </p>
              {pkg.warnings.length > 0 && <ul className="mt-2 pl-5 list-disc text-sm text-warn">{pkg.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
              <ul className="mt-2 divide-y divide-line">{production.map(row)}</ul>
              {!features.ai && <p className="meta">{AI_DISABLED_HINT}</p>}
              <div className="pt-4 border-t border-line">
                {tools && !tools.available ? (
                  <p className="meta">The rough cut needs {tools.missing.join(' and ')} on the server.</p>
                ) : project.language === 'hi' && tools && tools.hindi_text === false ? (
                  <p className="meta">Hindi rough cuts need the FriBiDi library on the server (for example <code>apt-get install libfribidi0</code>), then a restart.</p>
                ) : animatic ? (
                  <Animatic projectId={id} filename={`${slug(pkg.title) === 'script' ? project.working_slug : slug(pkg.title)}-rough-cut.mp4`} hasAi={features.ai} />
                ) : (
                  <button className="btn" onClick={() => setAnimatic(true)}>Make a rough cut</button>
                )}
              </div>
            </>
          )}
        </section>
      </div>
    </Dialog>
  );
};
