import React, { useEffect, useRef, useState } from 'react';
import { api } from '../../api/client';
import { NarrationScript, ProductionShot, Project, ProjectProductionPackage } from '../../types';
import { CutScene, FPS, frameLabel, kitVideo, layoutVoiceover, MAX_TAKE, MAX_TAKE_SECONDS, moveScene, toVoiceWav, VideoFormat, videoFormats } from '../../voiceover';
import { Alert, saveBlob } from '../ui';
import { useMicrophone } from './useMicrophone';

interface Take {
  original: File; file: File; originalSeconds: number; seconds: number; narration: string;
}
interface Props {
  open: boolean; project: Project; script: NarrationScript | null; pkg: ProjectProductionPackage | null;
  onScript: () => void; onPublish: (video: File) => void; onCutChange: () => void;
}

const review = new Set(['contradicted','not_addressed','partly_supported','unverifiable']);
const blockReason = (shot: ProductionShot, script: NarrationScript | null) => {
  const beat = script?.content.acts[shot.act_index - 1]?.beats[shot.beat_index - 1];
  return !shot.included_in_timeline || !shot.narration.trim() ||
    !!beat?.issues?.length ||
    (beat?.support && review.has(beat.support.verdict)) ||
    (shot.kind === 'fact' && !shot.citations.length) ||
    shot.citations.some(c => !c.found || c.status === 'false' || c.status === 'disputed');
};

const useBlobUrl = (blob?: Blob) => {
  const [url, setUrl] = useState('');
  useEffect(() => {
    if (!blob) { setUrl(''); return; }
    const created = URL.createObjectURL(blob);
    setUrl(created);
    return () => URL.revokeObjectURL(created);
  }, [blob]);
  return url;
};

function audioDuration(file: File) {
  return new Promise<number>((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const player = new Audio();
    const done = (seconds?: number) => {
      clearTimeout(timer);
      player.onloadedmetadata = player.onerror = null;
      player.removeAttribute('src'); player.load();
      URL.revokeObjectURL(url);
      if (seconds && Number.isFinite(seconds)) resolve(seconds);
      else reject(new Error('Couldn’t read this recording. Try a WAV, MP3, or M4A file.'));
    };
    const timer = setTimeout(() => done(), 8000);
    player.preload = 'metadata';
    player.onloadedmetadata = () => done(player.duration);
    player.onerror = () => done();
    player.src = url;
  });
}

export const VoiceoverTimeline: React.FC<Props> = ({ open, project, script, pkg, onScript, onPublish, onCutChange }) => {
  const [format, setFormat] = useState<VideoFormat>('short');
  const profile = videoFormats[format];
  const maxFrames = profile.minutes * 60 * FPS;
  const maxBytes = profile.totalMB * 1024 * 1024;
  const [order, setOrder] = useState<number[]>();
  const [excluded, setExcluded] = useState<number[]>([]);
  const [holds, setHolds] = useState<Record<number, number>>({});
  const [durationText, setDurationText] = useState('');
  const [cutNotice, setCutNotice] = useState('');
  const cutIdentity = useRef('');
  const latestPackage = useRef(pkg);
  const renderRevision = useRef(0);
  const [active, setActive] = useState(0);
  const [takes, setTakes] = useState<Record<number, Take>>({});
  const [startTrim, setStartTrim] = useState('0');
  const [endTrim, setEndTrim] = useState('0');
  const [working, setWorking] = useState('');
  const [error, setError] = useState('');
  const [result, setResult] = useState<{ zip: Blob; video?: File }>();
  const selectedButton = useRef<HTMLButtonElement | null>(null);
  const rail = useRef<HTMLDivElement | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const preview = useRef<HTMLVideoElement | null>(null);
  const mic = useMicrophone(open);
  const busy = !!working || mic.state !== 'idle';
  const allShots = pkg?.shots || [];
  const byNumber = new Map(allShots.map(shot => [shot.shot_number, shot]));
  const allOrder = allShots.map(shot => shot.shot_number);
  const sequence = (order ?? allOrder).filter(n => byNumber.has(n));
  const selected = sequence.filter(n => !excluded.includes(n)).map(n => byNumber.get(n)!);
  const validTake = (shot: ProductionShot) => takes[shot.shot_number]?.narration === shot.narration ? takes[shot.shot_number] : undefined;
  const scenes = layoutVoiceover(selected, Object.fromEntries(selected.map(s => [s.shot_number, validTake(s)?.seconds ?? 0])), holds);
  const current = scenes.find(s => s.shot.shot_number === active) || scenes[0];
  const sceneIndex = current ? scenes.indexOf(current) : -1;
  const shot = current?.shot;
  const number = shot?.shot_number;
  const take = shot && validTake(shot);
  const total = (scenes.length ? scenes[scenes.length - 1].start + scenes[scenes.length - 1].frames : 0) + 5 * FPS;
  const count = selected.filter(s => validTake(s)).length;
  const bytes = selected.reduce((size,s) => size + (validTake(s)?.file.size || 0), 0);
  const blocked = selected.filter(s => blockReason(s, script));
  const durationFrames = Math.round(Number(durationText) * FPS);
  const durationOk = Number.isFinite(durationFrames) && durationFrames >= FPS && durationFrames <= maxFrames;
  const cutsChanged = () => {
    renderRevision.current++;
    setResult(undefined);
    setError('');
    onCutChange();
  };
  const select = (n: number) => {
    setActive(n); setError('');
    const cue = scenes.find(s => s.shot.shot_number === n);
    if (cue && preview.current && preview.current.readyState >= 1) {
      preview.current.currentTime = cue.start / FPS;
    }
  };
  const move = (to: number) => {
    if (number === undefined || !scenes[to]) return;
    const fromIndex = sequence.indexOf(number), toIndex = sequence.indexOf(scenes[to].shot.shot_number);
    setOrder(moveScene(sequence, fromIndex, toIndex));
    setCutNotice(`Scene ${number} is now ${to + 1} of ${scenes.length}.`);
    cutsChanged();
  };
  const toggleScene = (n: number) => {
    const omitted = excluded.includes(n);
    setExcluded(all => omitted ? all.filter(x => x !== n) : [...all, n]);
    setCutNotice(omitted ? `Scene ${n} restored.` : `Scene ${n} left out of this cut.`);
    if (omitted) setActive(n);
    cutsChanged();
  };
  const takeUrl = useBlobUrl(open ? take?.file : undefined);
  const resultUrl = useBlobUrl(open ? result?.video : undefined);
  const renderer = pkg?.render_toolchain;
  const unavailable = renderer?.available === false || project.language === 'hi' && renderer?.hindi_text === false;

  useEffect(() => {
    if (!pkg?.shots.length) return;
    const fingerprint = JSON.stringify(pkg.shots.map(s => [s.shot_number, s.kind, s.narration]));
    if (cutIdentity.current && cutIdentity.current !== fingerprint) {
      setOrder(undefined); setExcluded([]); setHolds({}); setTakes({}); setActive(0);
      setCutNotice('The script scenes changed. The cut has returned to script order; add fresh takes.');
    }
    cutIdentity.current = fingerprint;
    if (latestPackage.current && latestPackage.current !== pkg) {
      cutsChanged();
    }
    latestPackage.current = pkg;
  // Invalidate only when the loaded production package changes, not on navigation.
  }, [pkg]);

  useEffect(() => {
    setDurationText(holds[number ?? 0] === undefined ? '' : String(Math.round(holds[number!] / FPS * 1000) / 1000));
  }, [number, holds]);

  useEffect(() => {
    setStartTrim('0'); setEndTrim('0');
    const target = selectedButton.current;
    const viewport = rail.current;
    if (open && target && viewport) {
      const button = target.getBoundingClientRect(), lane = viewport.getBoundingClientRect();
      if (button.left < lane.left) viewport.scrollLeft -= lane.left - button.left + 8;
      else if (button.right > lane.right) viewport.scrollLeft += button.right - lane.right + 8;
    }
  }, [number, sceneIndex, open]);
  const loadTake = async (file: File, scene: ProductionShot) => {
    setError('');
    if (!/\.(wav|mp3|m4a)$/i.test(file.name) || !file.size || file.size > MAX_TAKE) {
      setError('Use a non-empty WAV, MP3, or M4A file up to 8 MB.');
      return;
    }
    setWorking('Reading the take…');
    try {
      const seconds = await audioDuration(file);
      if (seconds > MAX_TAKE_SECONDS) throw new Error(`Keep each take to ${MAX_TAKE_SECONDS} seconds or less.`);
      setTakes(all => ({ ...all, [scene.shot_number]: { original: file, file, originalSeconds: seconds, seconds, narration: scene.narration } }));
      setStartTrim('0'); setEndTrim('0'); cutsChanged();
    } catch (e) { setError(e instanceof Error ? e.message : 'Couldn’t read the audio.'); }
    finally { setWorking(''); }
  };
  const record = (scene: ProductionShot) => {
    audio.current?.pause();
    setError('');
    mic.start(({ wav, seconds }) => {
      const file = new File([wav], `scene-${scene.shot_number}-voice.wav`, { type: 'audio/wav' });
      setTakes(all => ({ ...all, [scene.shot_number]: { original: file, file, originalSeconds: seconds, seconds, narration: scene.narration } }));
      setStartTrim('0'); setEndTrim('0'); cutsChanged();
    });
  };
  const trim = async (n: number, source: Take) => {
    setError(''); setWorking('Trimming the take…');
    try {
      const { wav, seconds } = await toVoiceWav(source.original, Number(startTrim), Number(endTrim));
      const file = new File([wav], `scene-${n}-trimmed.wav`, { type: 'audio/wav' });
      if (file.size > MAX_TAKE) throw new Error('Trim to a shorter take (up to 8 MB).');
      setTakes(all => ({ ...all, [n]: { ...source, file, seconds } }));
      cutsChanged();
    } catch (e) { setError(e instanceof Error ? e.message : 'Couldn’t trim this file.'); }
    finally { setWorking(''); }
  };
  const make = async () => {
    setError(''); setWorking('Rendering the cut…'); setResult(undefined);
    const revision = ++renderRevision.current;
    try {
      const files = Object.fromEntries(selected.flatMap(s => {
        const take = validTake(s);
        return take ? [[s.shot_number, take.file] as const] : [];
      }));
      const cut: CutScene[] = selected.map(s => [s.shot_number, holds[s.shot_number] ?? null]);
      const zip = await api.downloadRecordingKit(project.id, 1, selected.length, count ? files : undefined, format, cut);
      if (revision !== renderRevision.current) return;
      setResult({ zip });
      const mp4 = await kitVideo(zip, format, count > 0);
      if (revision !== renderRevision.current) return;
      setResult({ zip, video: new File([mp4], `${project.working_slug}-${format}-cut.mp4`, { type: 'video/mp4' }) });
    } catch (e) { if (revision === renderRevision.current) setError(e instanceof Error ? e.message : 'Couldn’t render the video.'); }
    finally { setWorking(''); }
  };

  if (!open) return null;
  if (!allShots.length) return <section className="space-y-3">
    <h2>Video timeline</h2>
    <p className="meta">{script ? 'The shot list isn’t ready yet.' : 'Write a script to create the scenes here.'}</p>
    <button className="btn" onClick={onScript}>Open script</button>
  </section>;

  return (
    <section className="min-w-0 max-w-5xl mx-auto space-y-5" aria-label="Video timeline">
      <header className="space-y-1">
        <h2>Video timeline</h2>
        <p className="meta">Arrange the whole cut, then record or add voiceover scene by scene. The script and source links stay unchanged.</p>
      </header>
      <fieldset className="flex flex-wrap gap-2" disabled={busy}>
        <legend className="label mb-2">Video format</legend>
        {(Object.keys(videoFormats) as VideoFormat[]).map(id => {
          const option = videoFormats[id];
          return <label key={id} className={`inline-flex min-h-[44px] items-center gap-2 rounded border px-3 text-sm ${id === format ? 'border-accent' : 'border-line'}`}>
            <input type="radio" name="timeline-format" checked={id === format}
              onChange={() => { setFormat(id); cutsChanged(); }} />
            <span><strong>{option.label}</strong> · {option.aspect}</span>
          </label>;
        })}
      </fieldset>
      <p className="meta">Up to {profile.minutes} minutes with credits. Switching formats keeps your takes.</p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <p className="text-sm font-semibold">{scenes.length} of {allShots.length} scenes · {frameLabel(total)} with credits</p>
        <p className="meta">{count}/{scenes.length} takes</p>
      </div>
      <details>
        <summary className="min-h-[44px] cursor-pointer text-sm font-semibold">Manage included scenes{excluded.length ? ` (${excluded.length} left out)` : ''}</summary>
        <fieldset disabled={busy} className="max-h-52 overflow-y-auto divide-y divide-line border-y border-line">
          <legend className="sr-only">Scenes included in this cut</legend>
          {sequence.map(n => {
            const entry = byNumber.get(n)!;
            return <label key={n} className="flex min-h-[44px] items-center gap-2 text-sm">
              <input type="checkbox" checked={!excluded.includes(n)} aria-label={`Include scene ${n}`}
                onChange={() => toggleScene(n)} />
              <span className="min-w-0 truncate"><strong>Scene {n}</strong> · {entry.narration}</span>
              {blockReason(entry, script) && <span className="shrink-0 text-warn text-xs">Needs review</span>}
            </label>;
          })}
        </fieldset>
        {(order || excluded.length > 0) && <button type="button" className="btn-text min-h-[44px]" disabled={busy}
          onClick={() => { setOrder(undefined); setExcluded([]); setCutNotice('All scenes restored to script order.'); cutsChanged(); }}>
          Restore script order and include all
        </button>}
      </details>
      <p role="status" className="meta">{cutNotice}</p>
      {!scenes.length && <Alert tone="warn">Include at least one scene to make a cut.</Alert>}
      {scenes.length > profile.scenes && <Alert tone="warn">This format supports up to {profile.scenes} scenes. Leave some out or choose Long-form.</Alert>}
      {!!scenes.length && <div className="flex min-w-0 rounded border border-line overflow-hidden">
        <div aria-hidden="true" className="shrink-0 text-xs text-muted bg-page border-r border-line px-2 sm:px-3">
          <div className="h-7 flex items-center">Time</div>
          <div className="h-12 flex items-center">Picture</div>
          <div className="h-10 flex items-center">Voice</div>
        </div>
        <div ref={rail} className="min-w-0 flex-1 overflow-x-auto p-1" aria-label="Scene tracks">
          <div className="flex gap-1 w-max">
            {scenes.map(s => {
              const n = s.shot.shot_number, selectedScene = n === number, have = validTake(s.shot);
              const width = Math.max(85, Math.min(300, s.frames / FPS * 20));
              return (
                <button type="button" key={n} ref={selectedScene ? selectedButton : undefined} style={{ width }}
                  disabled={busy} aria-pressed={selectedScene}
                  aria-label={`Scene ${n}, ${frameLabel(s.start)}, ${have ? 'take added' : 'no take'}`}
                  onClick={() => select(n)}
                  className={`shrink-0 group rounded text-left ${selectedScene ? 'ring-2 ring-inset ring-accent' : 'hover:bg-page'}`}>
                  <span className="block h-6 px-2 text-xs tabular-nums text-muted leading-6">{frameLabel(s.start)}</span>
                  <span className={`flex overflow-hidden h-12 items-center px-2 gap-2 border-y border-line text-sm ${selectedScene ? 'font-semibold text-accent' : ''}`}>
                    {s.shot.media_asset?.url && <img className="hidden sm:block w-7 h-7 object-cover rounded" src={s.shot.media_asset.url} alt="" />}
                    <span className="truncate">Scene {n}</span>
                  </span>
                  <span className="relative flex h-9 items-center px-2 text-xs overflow-hidden">
                    {have && <span aria-hidden className="absolute inset-y-1 left-1 bg-page rounded border-l-2 border-accent"
                      style={{ width: `calc(${Math.min(100, s.take / s.frames * 100)}% - 5px)` }} />}
                    <span className="relative truncate">{have ? `${have.seconds.toFixed(1)} s take` : blockReason(s.shot, script) ? 'Needs review' : 'No take'}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </div>}
      {shot && current && number !== undefined && (
        <div className="grid min-w-0 grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] border-y border-line py-4">
          <div className="min-w-0 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3>Scene {number}</h3>
              {scenes.length > 1 && <div className="flex gap-3">
                <button className="btn-text min-h-[44px]" disabled={busy || sceneIndex < 1}
                  onClick={() => select(scenes[sceneIndex - 1].shot.shot_number)}>Previous scene</button>
                <button className="btn-text min-h-[44px]" disabled={busy || sceneIndex >= scenes.length - 1}
                  onClick={() => select(scenes[sceneIndex + 1].shot.shot_number)}>Next scene</button>
              </div>}
            </div>
            <p className="meta">{frameLabel(current.start)} to {frameLabel(current.start + current.frames)}</p>
            <div className="flex flex-wrap gap-2">
              <button className="btn min-h-[44px]" disabled={busy || sceneIndex <= 0} onClick={() => move(sceneIndex - 1)}>Move earlier</button>
              <button className="btn min-h-[44px]" disabled={busy || sceneIndex >= scenes.length - 1} onClick={() => move(sceneIndex + 1)}>Move later</button>
              <button className="btn-text min-h-[44px]" disabled={busy} onClick={() => toggleScene(number)}>Leave out</button>
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <label className="text-sm">Scene length (seconds)
                <input type="number" className="field mt-1 block w-28" min="1" max={profile.minutes * 60}
                  step="any" value={durationText} placeholder={String(Math.max(1, shot.duration_seconds || 0).toFixed(1))}
                  disabled={busy} onChange={e => setDurationText(e.target.value)} />
              </label>
              <button className="btn min-h-[44px]" disabled={busy || !durationOk || durationFrames === holds[number]}
                onClick={() => { setHolds(all => ({ ...all, [number]: durationFrames })); cutsChanged(); }}>Apply length</button>
              {holds[number] !== undefined && <button className="btn-text min-h-[44px]" disabled={busy}
                onClick={() => { setHolds(all => { const next = { ...all }; delete next[number]; return next; }); cutsChanged(); }}>Use script timing</button>}
            </div>
            {shot.media_asset?.url && <img src={shot.media_asset.url} alt="Staged visual for this scene"
              className="max-h-36 max-w-full object-contain rounded" />}
            <p className="text-sm leading-relaxed whitespace-pre-wrap">{shot.narration}</p>
            {blockReason(shot, script) && <Alert tone="warn">This scene needs an evidence or script fix before it can export. <button className="btn-text" onClick={onScript}>Open script</button></Alert>}
          </div>
          <div className="min-w-0 space-y-3">
            <div className="flex flex-wrap gap-2">
              {mic.state === 'recording' ? <button className="btn btn-primary min-h-[44px]" onClick={mic.stop}>Stop recording</button>
                : mic.state === 'permission' ? <button className="btn min-h-[44px]" onClick={mic.cancel}>Cancel mic request</button>
                : <button className="btn btn-primary min-h-[44px]" disabled={busy} onClick={() => record(shot)}>{take ? 'Record again' : 'Record voiceover'}</button>}
              <label className="btn min-h-[44px] focus-within:outline focus-within:outline-2 focus-within:outline-accent">
                Add audio file
                <input type="file" aria-label="Add audio file" className="sr-only" disabled={busy} accept=".wav,.mp3,.m4a,audio/wav,audio/mpeg,audio/mp4"
                  onChange={e => { const file = e.currentTarget.files?.[0]; e.currentTarget.value = ''; if (file) loadTake(file, shot); }} />
              </label>
            </div>
            {mic.state === 'recording' && <p role="status" className="text-sm text-bad">Recording, {mic.elapsed} s elapsed (120 s max)</p>}
            {mic.state === 'permission' && <p role="status" className="meta">Waiting for microphone permission…</p>}
            {mic.state === 'saving' && <p role="status" className="meta">Preparing the recording…</p>}
            {mic.error && <Alert tone="warn">{mic.error}</Alert>}
            {!take && takes[number] && <p className="text-sm text-warn">Narration changed. Add a fresh take for this scene.</p>}
            {take && <>
              {takeUrl && mic.state === 'idle' && <audio ref={audio} key={takeUrl} src={takeUrl} controls preload="metadata" className="w-full max-w-xs" aria-label="Preview scene take" />}
              {current.take > current.planned && <p className="meta">This take extends the scene by {((current.take - current.planned) / FPS).toFixed(1)} s.</p>}
              <details>
                <summary className="min-h-[44px] cursor-pointer text-sm font-semibold">Trim silence</summary>
                <div className="flex flex-wrap items-end gap-3">
                  <label className="text-sm">Trim start (s)<input type="number" step="0.1" min="0" max={take.originalSeconds} disabled={busy}
                    className="field block mt-1 w-24" value={startTrim} onChange={e => setStartTrim(e.target.value)} /></label>
                  <label className="text-sm">Trim end (s)<input type="number" step="0.1" min="0" max={take.originalSeconds} disabled={busy}
                    className="field block mt-1 w-24" value={endTrim} onChange={e => setEndTrim(e.target.value)} /></label>
                  <button className="btn min-h-[44px]" disabled={busy || Number(startTrim) < 0 || Number(endTrim) < 0 || Number(startTrim) + Number(endTrim) > take.originalSeconds - 0.2}
                    onClick={() => trim(number, take)}>Apply trim</button>
                </div>
                <p className="meta mt-1">Trim amounts are measured from the original. Set both to zero to restore the full take.</p>
              </details>
              <div className="flex flex-wrap gap-3">
                <button className="btn-text min-h-[44px]" disabled={busy} onClick={() => saveBlob(take.file, take.file.name)}>Save take</button>
                <button className="btn-text min-h-[44px]" disabled={busy} onClick={() => {
                  setTakes(all => { const next = { ...all }; delete next[number]; return next; }); cutsChanged();
                }}>Remove take</button>
              </div>
            </>}
            <p className="meta">Cut edits and takes are temporary. Download the finished cut or save takes before refreshing.</p>
          </div>
        </div>
      )}
      {error && <Alert>{error}</Alert>}
      {working && <p role="status" className="meta">{working}</p>}
      {!!scenes.length && (
        <div className="space-y-3">
          {blocked.length > 0 && <p className="text-sm text-warn">Fix or leave out scenes needing review: {blocked.map(s => s.shot_number).join(', ')}.</p>}
          {total > maxFrames && <p className="text-sm text-warn">This cut is longer than {profile.minutes} minutes. Trim takes or choose fewer scenes.</p>}
          {bytes > maxBytes && <p className="text-sm text-warn">The takes exceed {profile.totalMB} MB. Trim or use smaller files.</p>}
          {unavailable && <p className="text-sm text-warn">This server is missing the tools needed to render the selected language.</p>}
          {count < scenes.length && <p className="meta">{count ? `${scenes.length - count} ${scenes.length - count === 1 ? 'scene' : 'scenes'} will be silent.` : 'No voiceover yet. You can still render a silent preview.'}</p>}
          <button className="btn btn-primary min-h-[44px]" disabled={busy || !!blocked.length || scenes.length > profile.scenes ||
            total > maxFrames || bytes > maxBytes || unavailable} onClick={make}>Render cut</button>
        </div>
      )}
      {result && <div className="space-y-3 border-t border-line pt-4">
        <h3>Rendered cut</h3>
        {resultUrl && mic.state === 'idle' && <video ref={preview} src={resultUrl} controls playsInline className="max-h-96 max-w-full rounded" aria-label="Preview rendered cut" />}
        {result.video && <p className="meta">Select a scene in the timeline to jump to it in this preview.</p>}
        <p className="meta">Captions are timed from the script, not transcribed. Review them against your read.</p>
        <div className="flex flex-wrap gap-2">
          <button className="btn min-h-[44px]" onClick={() => saveBlob(result.zip, `${project.working_slug}-${format}-cut.zip`)}>Download video and captions</button>
          {result.video && <button className="btn min-h-[44px]" onClick={() => onPublish(result.video!)}>Use this video in Prepare post</button>}
        </div>
      </div>}
    </section>
  );
};
