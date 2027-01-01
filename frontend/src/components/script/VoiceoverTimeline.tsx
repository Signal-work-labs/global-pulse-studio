import React, { useEffect, useRef, useState } from 'react';
import { Copy, FileText, Film, Image, Minus, Plus, SkipBack, SkipForward } from 'lucide-react';
import { nextRecordingScene } from '../../recordingDesk';
import { RecordingDesk } from './RecordingDesk';
import './cutWorkspace.css';
import { api } from '../../api/client';
import { NarrationScript, ProductionShot, Project, ProjectProductionPackage } from '../../types';
import { CutScene, FPS, frameLabel, kitVideo, kitCaptionGuide, layoutVoiceover, narrationSeconds, sceneAtFrame, sceneReadiness, sceneScript, timelineTicks, MAX_TAKE, MAX_TAKE_SECONDS, moveScene, toVoiceWav, VideoFormat, videoFormats } from '../../voiceover';
import { Alert, saveBlob } from '../ui';
import { Verdict } from '../Verdict';
import { CommonsSearch } from './CommonsSearch';
import { useMicrophone } from './useMicrophone';
import { FinalCutReview } from './FinalCutReview';
import { parseCaptionGuide, type CaptionCue } from '../../captions';
import { RenderHistory } from './RenderHistory';
import { TakeLevelCheck } from './TakeLevelCheck';
import { reviewGaps } from '../../finalReview';
import { emptyPlayback, readPlayback } from '../../playbackReview';
import { formatName, limits, type Format } from '../../contentDesk';
import { changedSourceIds, hasChangedSource } from '../../trust';

interface Take {
  original: File; file: File; originalSeconds: number; seconds: number; narration: string;
}
interface SavedTake { shot_number: number; original_seconds: number; seconds: number; original: string; edited?: string | null; }
interface SavedCut {
  format: VideoFormat;
  order: number[] | null;
  excluded: number[];
  holds: Record<number, number>;
  takes: SavedTake[];
  fingerprint: string;
}
function toBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.onerror = () => reject(new Error('Could not read the recording.'));
    reader.readAsDataURL(blob);
  });
}
function fromBase64(encoded: string, filename: string): File {
  const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
  return new File([bytes], filename, { type: 'audio/wav' });
}
async function fingerprint(value: string): Promise<string> {
  if (!crypto.subtle) throw new Error('Saved timelines require HTTPS or localhost.');
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value))), b => b.toString(16).padStart(2, '0')).join('');
}
interface Props {
  open: boolean; project: Project; script: NarrationScript | null; pkg: ProjectProductionPackage | null;
  edition?: { format: Format; token: string };
  sceneBusy: boolean; onStageVisual: (shot: number, title: string) => void;
  onUploadVisual: (shot: number, file: File, credit?: string) => void;
  onScript: (shot?: ProductionShot) => void; onPublish: (video: File) => void; onCutChange: () => void;
}

const review = new Set(['contradicted','not_addressed','partly_supported','unverifiable']);
const findBeat = (shot: ProductionShot, script: NarrationScript | null) =>
  script?.content.acts[shot.act_index - 1]?.beats[shot.beat_index - 1];

const blockReason = (shot: ProductionShot, script: NarrationScript | null) => {
  const beat = findBeat(shot, script);
  return !shot.included_in_timeline || !shot.narration.trim() ||
    !!beat?.issues?.length ||
    !!(beat && script && hasChangedSource(beat, changedSourceIds(script.sources))) ||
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

export const VoiceoverTimeline: React.FC<Props> = ({ open, project, script, pkg, edition, sceneBusy, onStageVisual, onUploadVisual, onScript, onPublish, onCutChange }) => {
  const zoomSteps = [7, 12, 20, 32, 48];
  const [zoom, setZoom] = useState(2);
  const [recordingDesk, setRecordingDesk] = useState(false);
  useEffect(() => { if (!open) setRecordingDesk(false); }, [open]);
  const [cursor, setCursor] = useState(0);
  const [format, setFormat] = useState<VideoFormat>(edition?.format === 'documentary' ? 'long' : 'short');
  const profile = videoFormats[format];
  const limitSeconds = edition ? limits[edition.format] : profile.minutes * 60;
  const maxFrames = limitSeconds * FPS;
  const maxBytes = profile.totalMB * 1024 * 1024;
  const [order, setOrder] = useState<number[]>();
  const [excluded, setExcluded] = useState<number[]>([]);
  const [holds, setHolds] = useState<Record<number, number>>({});
  const [durationText, setDurationText] = useState('');
  const [uploadCredit, setUploadCredit] = useState('');
  const [cutNotice, setCutNotice] = useState('');
  const cutIdentity = useRef('');
  const latestPackage = useRef(pkg);
  const renderRevision = useRef(0);
  const [active, setActive] = useState(0);
  const [skipDraft, setSkipDraft] = useState('');
  const [draftKey, setDraftKey] = useState('');
  const [draftStatus, setDraftStatus] = useState('');
  const [draftError, setDraftError] = useState('');
  const [retryLoad, setRetryLoad] = useState(0);
  const [saving, setSaving] = useState(false);
  const [reuseSource,setReuseSource] = useState<'story'|Format>('story');
  const [takes, setTakes] = useState<Record<number, Take>>({});
  const [startTrim, setStartTrim] = useState('0');
  const [endTrim, setEndTrim] = useState('0');
  const [working, setWorking] = useState('');
  const [error, setError] = useState('');
  const [playback, setPlayback] = useState(emptyPlayback);
  const [videoDuration, setVideoDuration] = useState(NaN);
  const [result, setResult] = useState<{ zip: Blob; video?: File; captionCues?: CaptionCue[]; captionError?: string }>();
  const selectedButton = useRef<HTMLButtonElement | null>(null);
  const rail = useRef<HTMLDivElement | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const preview = useRef<HTMLVideoElement | null>(null);
  const mic = useMicrophone(open);
  const busy = saving || sceneBusy || !!working || mic.state !== 'idle';
  const allShots = pkg?.shots || [];
  const byNumber = new Map(allShots.map(shot => [shot.shot_number, shot]));
  const currentFingerprint = JSON.stringify(allShots.map(s => [s.shot_number, s.kind, s.narration]));
  const key = script?.id ? script.id + ':' + currentFingerprint : '';
  const draftReady = !!key && draftKey === key;
  const localOnly = !!key && skipDraft === key;
  const allOrder = allShots.map(shot => shot.shot_number);
  const sequence = (order ?? allOrder).filter(n => byNumber.has(n));
  const selected = sequence.filter(n => !excluded.includes(n)).map(n => byNumber.get(n)!);
  const validTake = (shot: ProductionShot) => takes[shot.shot_number]?.narration === shot.narration ? takes[shot.shot_number] : undefined;
  const scenes = layoutVoiceover(selected, Object.fromEntries(selected.map(s => [s.shot_number, validTake(s)?.seconds ?? 0])), holds);
  const current = scenes.find(s => s.shot.shot_number === active) || scenes[0];
  const sceneIndex = current ? scenes.indexOf(current) : -1;
  const shot = current?.shot;
  const selectedBeat = shot && findBeat(shot, script);
  const sourcesById = Object.fromEntries((script?.sources || []).map(source => [source.id, source]));
  const number = shot?.shot_number;
  const take = shot && validTake(shot);
  const total = (scenes.length ? scenes[scenes.length - 1].start + scenes[scenes.length - 1].frames : 0) + 5 * FPS;
  const count = selected.filter(s => validTake(s)).length;
  const bytes = selected.reduce((size,s) => size + (validTake(s)?.file.size || 0), 0);
  const blocked = selected.filter(s => blockReason(s, script));
  const finalGaps = reviewGaps(selected.map(s => ({ number: s.shot_number, sourceBlocked: blockReason(s, script),
    hasVisual: !!s.media_asset, credit: s.media_asset?.source_credit, hasTake: !!validTake(s) })));
  const missingVisuals = finalGaps.visuals.length;
  const nextMissing = number === undefined ? undefined : nextRecordingScene(selected.map(s => ({
    number: s.shot_number, recorded: !!validTake(s), blocked: !!blockReason(s, script),
  })), number);
  const durationFrames = Math.round(Number(durationText) * FPS);
  const durationOk = Number.isFinite(durationFrames) && durationFrames >= FPS && durationFrames <= maxFrames;
  const cutsChanged = () => {
    renderRevision.current++;
    setResult(undefined);
    setPlayback(emptyPlayback); setVideoDuration(NaN);
    setDraftStatus('Unsaved timeline changes.');
    setError('');
    onCutChange();
  };
  const select = (n: number) => {
    setActive(n); setError('');
    const cue = scenes.find(s => s.shot.shot_number === n);
    if (cue) setCursor(cue.start);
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
      setOrder(undefined); setExcluded([]); setHolds({}); setTakes({}); setActive(0); setCursor(0);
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
    setStartTrim('0'); setEndTrim('0'); setUploadCredit('');
  }, [number]);
  useEffect(() => {
    const target = selectedButton.current;
    const viewport = rail.current;
    if (open && target && viewport) {
      const button = target.getBoundingClientRect(), lane = viewport.getBoundingClientRect();
      if (button.left < lane.left) viewport.scrollLeft -= lane.left - button.left + 8;
      else if (button.right > lane.right) viewport.scrollLeft += button.right - lane.right + 8;
    }
  }, [number, sceneIndex, open, zoom]);
  useEffect(() => {
    if (!open || !script?.id || !pkg?.shots.length || draftReady || localOnly) return;
    let cancelled = false;
    setDraftError('');
    setDraftStatus('Loading saved timeline…');
    const scriptId = script.id;
    (async () => {
      try {
        const expected = await fingerprint(currentFingerprint);
        const stored = edition ? await api.getEditionDraft<SavedCut>(project.id, edition.format, edition.token) : await api.getEditSession<SavedCut>(project.id, 'timeline', scriptId);
        if (cancelled) return;
        if (stored && stored.data.fingerprint === expected) {
          const d = stored.data;
          const validNumbers = new Set(allShots.map(s => s.shot_number));
          if (d.order && (d.order.length !== validNumbers.size || d.order.some(n => !validNumbers.has(n))) ||
              d.excluded.some(n => !validNumbers.has(n)) || Object.keys(d.holds).some(n => !validNumbers.has(Number(n))) ||
              d.takes.some(t => !validNumbers.has(t.shot_number))) throw new Error('Saved scene numbers do not match this script.');
          const restored: Record<number, Take> = {};
          for (const t of d.takes) {
            const original = fromBase64(t.original, `scene-${t.shot_number}-voice.wav`);
            const edited = t.edited ? fromBase64(t.edited, `scene-${t.shot_number}-trimmed.wav`) : original;
            restored[t.shot_number] = { original, file: edited, originalSeconds: t.original_seconds, seconds: t.seconds,
              narration: byNumber.get(t.shot_number)!.narration };
          }
          if (!edition) setFormat(d.format); setOrder(d.order ?? undefined); setExcluded(d.excluded); setHolds(d.holds); setTakes(restored);
          setDraftStatus('Saved timeline restored. Render the current cut before publishing.');
        } else {
          setDraftStatus(stored ? 'The saved timeline belongs to an older scene revision. Review the new cut before saving over it.' : 'No saved timeline yet.');
        }
        setDraftKey(key);
      } catch (e) {
        if (!cancelled) { setDraftError(e instanceof Error ? e.message : 'Could not restore the saved timeline.'); setDraftStatus(''); }
      }
    })();
    return () => { cancelled = true; };
  }, [open, project.id, key, draftReady, localOnly, retryLoad]);

  const saveDraft = async () => {
    if (!script || !draftReady) return;
    const revision = renderRevision.current;
    setSaving(true); setDraftError(''); setDraftStatus('Saving timeline and recordings…');
    try {
      let totalBytes = 0;
      const saved: SavedTake[] = [];
      for (const scene of allShots) {
        const t = validTake(scene);
        if (!t) continue;
        const original = await toVoiceWav(t.original);
        const edited = t.file === t.original ? null : await toVoiceWav(t.file);
        totalBytes += original.wav.byteLength + (edited?.wav.byteLength || 0);
        if (original.wav.byteLength > MAX_TAKE || (edited && edited.wav.byteLength > MAX_TAKE) || totalBytes > 24 * 1024 * 1024)
          throw new Error('Saved recordings must fit within 8 MB per take and 24 MB total. Remove a take or record a shorter one before saving.');
        saved.push({ shot_number: scene.shot_number, original_seconds: original.seconds, seconds: edited?.seconds ?? original.seconds,
          original: await toBase64(new Blob([original.wav], { type: "audio/wav" })), edited: edited ? await toBase64(new Blob([edited.wav], { type: "audio/wav" })) : null });
      }
      const draft = { format, order: order ?? null, excluded, holds, takes: saved,
        fingerprint: await fingerprint(currentFingerprint) } satisfies SavedCut;
      if(edition) await api.saveEditionDraft(project.id,edition.format,edition.token,script.id,draft);
      else await api.saveEditSession(project.id,'timeline',script.id,draft);
      setDraftStatus(renderRevision.current === revision ? 'Timeline and recordings saved to your private project.' : 'Earlier cut saved; your newer changes still need to be saved.');
    } catch (e) {
      setDraftError(e instanceof Error ? e.message : 'Could not save the timeline.');
      setDraftStatus('Your unsaved edits are still here.');
    } finally { setSaving(false); }
  };
  const reuseTakes = async () => {
    if(!edition) return;
    setWorking('Checking saved recordings…');setError('');
    try {
      const matching=await api.reuseEditionTakes<SavedTake>(project.id,edition.format,edition.token,reuseSource);
      const additions:Record<number,Take>={};
      for(const t of matching){
        const scene=byNumber.get(t.shot_number);
        if(!scene||validTake(scene))continue;
        const original=fromBase64(t.original,`scene-${t.shot_number}-voice.wav`);
        const file=t.edited?fromBase64(t.edited,`scene-${t.shot_number}-trimmed.wav`):original;
        additions[t.shot_number]={original,file,originalSeconds:t.original_seconds,seconds:t.seconds,narration:scene.narration};
      }
      if(!Object.keys(additions).length){setCutNotice('No matching unused recordings found.');return;}
      setTakes(old=>({...old,...additions}));cutsChanged();
      setCutNotice(`Copied ${Object.keys(additions).length} matching recordings. Save this edition to keep them.`);
    }catch(e){setError(e instanceof Error?e.message:'Could not reuse recordings.');}finally{setWorking('');}
  };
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
      setStartTrim('0'); setEndTrim('0'); setUploadCredit(''); cutsChanged();
    } catch (e) { setError(e instanceof Error ? e.message : 'Couldn’t read the audio.'); }
    finally { setWorking(''); }
  };
  const record = (scene: ProductionShot) => {
    audio.current?.pause();
    setError('');
    mic.start(({ wav, seconds }) => {
      const file = new File([wav], `scene-${scene.shot_number}-voice.wav`, { type: 'audio/wav' });
      setTakes(all => ({ ...all, [scene.shot_number]: { original: file, file, originalSeconds: seconds, seconds, narration: scene.narration } }));
      setStartTrim('0'); setEndTrim('0'); setUploadCredit(''); cutsChanged();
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
    setError(''); setWorking('Rendering the cut…'); setResult(undefined); setPlayback(emptyPlayback); setVideoDuration(NaN);
    const revision = ++renderRevision.current;
    try {
      const files = Object.fromEntries(selected.flatMap(s => {
        const take = validTake(s);
        return take ? [[s.shot_number, take.file] as const] : [];
      }));
      const cut: CutScene[] = selected.map(s => [s.shot_number, holds[s.shot_number] ?? null]);
      const zip = edition ? await api.renderEdition(project.id,edition.format,edition.token,cut,count?files:undefined) : await api.downloadRecordingKit(project.id, 1, selected.length, count ? files : undefined, format, cut);
      if (revision !== renderRevision.current) return;
      setResult({ zip });
      const mp4 = await kitVideo(zip, format, count > 0);
      if (revision !== renderRevision.current) return;
      let captionCues: CaptionCue[] | undefined, captionError: string | undefined;
      try { captionCues = parseCaptionGuide(await kitCaptionGuide(zip)); }
      catch (e) { captionError = e instanceof Error ? e.message : 'Could not read the caption guide.'; }
      if (revision !== renderRevision.current) return;
      setResult({ zip, video: new File([mp4], `${project.working_slug}-${format}-cut.mp4`, { type: 'video/mp4' }), captionCues, captionError });
    } catch (e) { if (revision === renderRevision.current) setError(e instanceof Error ? e.message : 'Couldn’t render the video.'); }
    finally { setWorking(''); }
  };

  if (!open) return null;
  if (!allShots.length) return <section className="space-y-3">
    <h2>Video timeline</h2>
    <p className="meta">{script ? 'The shot list isn’t ready yet.' : 'Write a script to create the scenes here.'}</p>
    <button className="btn" onClick={() => onScript()}>Open script</button>
  </section>;

  if (!draftReady && !localOnly) return <section className="space-y-3" aria-label="Saved timeline">
    <h2>Video timeline</h2>
    {draftError ? <><Alert>{draftError}</Alert><button className="btn" onClick={() => setRetryLoad(n => n + 1)}>Retry loading timeline</button><button className="btn" onClick={() => setSkipDraft(key)}>Continue without saving</button></> : <p role="status" className="meta">Loading saved timeline…</p>}
  </section>;

  const wordsPerMinute = pkg?.narration?.words_per_minute;
  const readSeconds = shot ? narrationSeconds(shot.narration, wordsPerMinute) : 0;
  const endOfScenes = Math.max(0, total - 5 * FPS);
  const pixelsPerSecond = zoomSteps[zoom];
  const laneWidth = Math.max(1, total / FPS * pixelsPerSecond);
  const px = (frames: number) => frames / FPS * pixelsPerSecond;
  const ticks = timelineTicks(total, pixelsPerSecond);
  const frame = Math.max(0, Math.min(cursor, total));
  const renderDisabled = busy || !scenes.length || !!blocked.length || scenes.length > profile.scenes ||
    total > maxFrames || bytes > maxBytes || unavailable;
  const seek = (next: number) => {
    const at = Math.max(0, Math.min(next, total));
    setCursor(at);
    const scene = sceneAtFrame(scenes, at);
    if (scene) setActive(scene.shot.shot_number);
    if (preview.current && preview.current.readyState >= 1) preview.current.currentTime = at / FPS;
  };
  const copy = async () => {
    if (!shot) return;
    try {
      await navigator.clipboard.writeText(shot.narration);
      setCutNotice("Scene " + number + " narration copied.");
    } catch {
      setCutNotice("Clipboard unavailable. Select the script text to copy, or download the scene scripts.");
    }
  };

  return (
    <section className="cut-workspace" aria-label="Video timeline">
      <header className="cut-toolbar">
        <div>
          <h2 className="text-lg">Video timeline</h2>
          <p className="meta">{scenes.length} of {allShots.length} scenes · {frameLabel(total)} with credits</p>
          {scenes.length > 0 && <p className="meta">
            {blocked.length > 0 && <span className="text-warn">{blocked.length} {blocked.length === 1 ? 'scene needs' : 'scenes need'} source review · </span>}
            {missingVisuals} without a visual · {scenes.length - count} without a take
          </p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {edition ? <span className="meta">{formatName[edition.format]} · {profile.aspect} · {limitSeconds}s with credits</span> : <label className="text-sm"><span className="sr-only">Video format</span>
            <select className="field" value={format} onChange={e => { setFormat(e.target.value as VideoFormat); cutsChanged(); }} disabled={busy}>
              {(Object.keys(videoFormats) as VideoFormat[]).map(id => <option key={id} value={id}>{videoFormats[id].label} ({videoFormats[id].aspect})</option>)}
            </select>
          </label>}
          <button className="btn" disabled={!scenes.length} onClick={() => saveBlob(
            new Blob([sceneScript(pkg?.title || project.title, scenes)], { type: 'text/plain;charset=utf-8' }),
            project.working_slug + '-scene-scripts.txt',
          )}><FileText size={16} aria-hidden /> Scene scripts</button>
          <button className="btn" disabled={busy || !shot} onClick={() => {
            preview.current?.pause(); audio.current?.pause(); setRecordingDesk(true);
          }}>Recording desk</button>
          <button className="btn" disabled={busy || localOnly} onClick={saveDraft}>{saving ? 'Saving…' : 'Save timeline and voiceover'}</button>
          <button className="btn btn-primary" disabled={renderDisabled} onClick={make}><Film size={16} aria-hidden /> Render cut</button>
        </div>
      </header>
      {recordingDesk && shot && current && <RecordingDesk
        number={shot.shot_number} position={sceneIndex + 1} total={scenes.length} recorded={count}
        blocked={!!blockReason(shot, script)} chapter={shot.act_title} narration={shot.narration}
        seconds={readSeconds} plannedSeconds={current.planned / FPS} takeUrl={takeUrl} takeSeconds={take?.seconds}
        busy={busy} mic={mic} onRecord={() => record(shot)} onClose={() => setRecordingDesk(false)}
        onPrevious={sceneIndex > 0 ? () => select(scenes[sceneIndex - 1].shot.shot_number) : undefined}
        onNext={sceneIndex < scenes.length - 1 ? () => select(scenes[sceneIndex + 1].shot.shot_number) : undefined}
        onNextMissing={nextMissing !== undefined ? () => select(nextMissing) : undefined}
      />}
      <p className="meta">Saving stores the current cut settings and voice recordings on the server for this private project (up to 24 MB of audio). It does not publish anything.</p>
      <p role="status" className="meta">{localOnly ? "Editing without persistence. Timeline changes and takes will be lost on reload." : draftStatus}</p>
      {draftError && <Alert>{draftError}</Alert>}
      {error && <Alert>{error}</Alert>}
      {working && <p role="status" className="meta">{working}</p>}
      {!scenes.length && <Alert tone="warn">Include at least one scene to make a cut.</Alert>}

      {edition && <div className="flex flex-wrap items-center gap-2"><label className="text-sm">Reuse recordings from <select aria-label="Saved recording source" className="field" value={reuseSource} onChange={e=>setReuseSource(e.target.value as 'story'|Format)} disabled={busy}><option value="story">Original story timeline</option>{(['documentary','short','reel'] as Format[]).filter(f=>f!==edition.format).map(f=><option key={f} value={f}>{formatName[f]}</option>)}</select></label><button className="btn" disabled={busy} onClick={reuseTakes}>Copy matching recordings</button><p className="meta">Copies only matching scenes without replacing this edition's takes.</p></div>}
      {!edition && !localOnly && <RenderHistory key={project.id} projectId={project.id} disabled={busy} />}

      <div className="cut-main">
        <aside className="cut-bin" aria-label="Scene bin">
          <div className="cut-bin-heading"><h3>Scenes</h3><span className="meta">{sequence.length}</span></div>
          <ol className="cut-bin-list">
            {sequence.map(n => {
              const entry = byNumber.get(n)!;
              const omitted = excluded.includes(n);
              const selectedScene = number === n && !omitted;
              const gaps = sceneReadiness(!!entry.media_asset, !!validTake(entry),
                blockReason(entry, script) ? 'blocked' :
                  entry.kind === 'fact' && findBeat(entry, script)?.support?.verdict !== 'supported' ? 'unchecked' : 'ok');
              return <li key={n}>
                <button type="button" disabled={busy || omitted} aria-current={selectedScene ? 'true' : undefined}
                  className="cut-bin-row" onClick={() => select(n)}>
                  <span className="cut-bin-number">{String(n).padStart(2, "0")}</span>
                  <span className="min-w-0">
                    <strong>{entry.act_title || "Scene " + n}</strong>
                    <span className="cut-bin-line">{entry.narration || "No narration"}</span>
                    {!omitted && <span className="cut-bin-state">{gaps.length ? gaps.map((gap, i) =>
                      <React.Fragment key={gap.label}>{i > 0 && ' · '}<span className={gap.blocksExport ? 'text-warn' : undefined}>{gap.label}</span></React.Fragment>
                    ) : 'Ready'}</span>}
                  </span>
                </button>
                {omitted && <button className="btn-text cut-restore" disabled={busy} onClick={() => toggleScene(n)}>Restore scene {n}</button>}
              </li>;
            })}
          </ol>
          {(order || excluded.length > 0) && <button type="button" className="btn-text cut-reset" disabled={busy}
            onClick={() => { setOrder(undefined); setExcluded([]); setCutNotice('All scenes restored to script order.'); cutsChanged(); }}>
            Restore script order and include all
          </button>}
        </aside>

        <div className="cut-monitor">
          <div className="cut-monitor-heading"><h3>{resultUrl ? "Rendered cut" : "Scene preview"}</h3>
            <span className="cut-monitor-time">{frameLabel(frame)} / {frameLabel(total)}</span></div>
          <div className="cut-screen" data-format={format}>
            {resultUrl && mic.state === 'idle' ? <video ref={preview} src={resultUrl} controls playsInline
              onLoadedMetadata={e => { setPlayback(emptyPlayback); setVideoDuration(e.currentTarget.duration); e.currentTarget.currentTime = cursor / FPS; }}
              onDurationChange={e => setVideoDuration(e.currentTarget.duration)}
              onPause={e => setPlayback(readPlayback(e.currentTarget))}
              onEnded={e => setPlayback(readPlayback(e.currentTarget))}
              onError={() => { setPlayback({ ...emptyPlayback, state: 'error' }); setVideoDuration(NaN); }}
              onTimeUpdate={e => {
                setPlayback(readPlayback(e.currentTarget));
                const at = Math.round(e.currentTarget.currentTime * FPS);
                setCursor(at);
                const atScene = sceneAtFrame(scenes, at);
                if (atScene) setActive(atScene.shot.shot_number);
              }}
              aria-label="Preview rendered cut" />
              : shot?.media_asset?.url ? <img src={shot.media_asset.url} alt={"Staged visual for scene " + number} />
              : <div className="cut-screen-empty"><Image size={25} aria-hidden /><span>{shot ? "No visual added" : "No scene in this cut"}</span></div>}
          </div>
          <div className="cut-monitor-controls">
            <button className="btn-icon" aria-label="Previous scene" title="Previous scene"
              disabled={busy || sceneIndex <= 0} onClick={() => select(scenes[sceneIndex - 1].shot.shot_number)}><SkipBack size={19} aria-hidden /></button>
            <input aria-label="Timeline playhead" className="cut-seek" type="range" min="0" max={Math.max(1, total)} value={frame}
              disabled={busy || !scenes.length} onChange={e => seek(Number(e.target.value))} />
            <button className="btn-icon" aria-label="Next scene" title="Next scene"
              disabled={busy || sceneIndex < 0 || sceneIndex >= scenes.length - 1} onClick={() => select(scenes[sceneIndex + 1].shot.shot_number)}><SkipForward size={19} aria-hidden /></button>
          </div>
          {!resultUrl && <p className="cut-preview-hint">{shot?.broll?.trim() || "Render the cut to preview picture and voice together."}</p>}
          {result ? result.video ? <FinalCutReview key={renderRevision.current}
            gaps={finalGaps} playback={playback} busy={busy}
            captionCues={result.captionCues} captionError={result.captionError}
            videoDuration={videoDuration} readPlayhead={() => preview.current?.currentTime ?? NaN}
            captionFilename={project.working_slug + '-' + format + '-captions.srt'}
            onSeekCaption={seconds => {
              if (!preview.current) return;
              preview.current.currentTime = Math.min(seconds, preview.current.duration || seconds);
              preview.current.play().catch(() => setCutNotice('Use the video player’s Play button to listen to the cue.'));
            }}
            onResumeReview={() => {
              if (!preview.current) return;
              preview.current.currentTime = playback.nextUnplayed;
              preview.current.play().catch(() => setCutNotice('Use the video player’s Play button to continue review.'));
            }} handoffLabel={edition?'Download reviewed video':undefined} onHandoff={async () => {
              if(edition){
                setWorking('Checking current edition…');
                try {
                  const latest=await api.getEditionProduction(project.id,edition.format);
                  if(latest.token!==edition.token)throw new Error('Sources or visuals changed. Reopen the edition and review a new render.');
                  onPublish(result.video!);
                } catch(e){setError(e instanceof Error?e.message:'Could not verify the current edition.');setResult(undefined);}
                finally{setWorking('');}
              } else onPublish(result.video!);
            }}
            onDownload={() => saveBlob(result.zip, project.working_slug + '-' + format + '-cut.zip')} />
            : <button className="btn" onClick={() => saveBlob(result.zip, project.working_slug + '-' + format + '-rough.zip')}>
              Download rough cut
            </button> : <p id="final-cut-review" tabIndex={-1} className="meta">Render a cut to start final review. Download remains available after rendering.</p>}

        </div>

        {shot && current && number !== undefined && <aside className="cut-inspector" aria-label="Selected scene script and controls">
          <div className="cut-inspector-head"><div>
            <h3>Scene {number} script</h3>
            <p className="meta">{frameLabel(current.start)} → {frameLabel(current.start + current.frames)}{readSeconds > 0 ? " · about " + readSeconds + "s to read" : ""}</p>
          </div><button className="btn-icon" title="Copy narration" aria-label="Copy narration" disabled={!shot.narration?.trim()} onClick={copy}><Copy size={18} aria-hidden /></button></div>
          <p className="cut-narration">{shot.narration.trim() || "No narration written for this scene."}</p>
          <button className="btn-text" disabled={busy} onClick={() => onScript(shot)}>{edition?'Open shared story script & visuals':'Edit narration in Script'}</button>
          <div className="cut-tools" key={'scene-resources-' + number}>
            {edition ? <p className="meta">Visuals are reused from the story. Change them in Script, then reopen this edition to review the new picture.</p> : <>
            <CommonsSearch projectId={project.id} disabled={busy} replacing={!!shot.media_asset} inline
              onStage={title => onStageVisual(number, title)} />
            <label className="block">
              <span className="label">Credit for a new upload</span>
              <input className="field" maxLength={300} value={uploadCredit} onChange={e => setUploadCredit(e.target.value)}
                placeholder="Creator, source and licence (or your own work)" />
            </label>
            {shot.media_asset && !shot.media_asset.source_credit?.trim() &&
              <p className="meta">To add a missing credit to this visual, upload it again with its credit.</p>}
            <label className="btn-text cursor-pointer focus-within:outline focus-within:outline-2 focus-within:outline-accent">
              {shot.media_asset ? 'Replace with an upload' : 'Upload a visual'}
              <input type="file" aria-label="Upload scene visual" className="sr-only" disabled={busy}
                accept="image/png,image/jpeg,image/webp" onChange={e => {
                  const file = e.currentTarget.files?.[0];
                  e.currentTarget.value = '';
                  if (file) onUploadVisual(number, file, uploadCredit.trim() || undefined);
                }} />
            </label>
            </>}
            {shot.media_asset?.source_credit && <p className="meta break-words">{shot.media_asset.source_credit}</p>}
            <details className="cut-citations">
              <summary>Check sources <span className="meta">· {shot.citations.length}</span></summary>
              <div className="mt-2 space-y-2">
                {selectedBeat && script && hasChangedSource(selectedBeat, changedSourceIds(script.sources)) ? <Alert tone="warn">A cited report changed or disappeared. Review the source in Script before rendering.</Alert> : selectedBeat?.support ? <Verdict result={selectedBeat.support} sources={sourcesById} />
                  : <p className="meta">{shot.kind === 'fact' ? 'No evidence check recorded. Compare the narration with its sources before publishing.' : 'This scene does not require a factual evidence check.'}</p>}
                {!!shot.citations.length && <ul>{shot.citations.map((citation, i) => <li key={i}>
                  {citation.url && /^https?:\/\//i.test(citation.url) ? <a className="link break-words" href={citation.url} target="_blank" rel="noopener noreferrer">{citation.text || citation.url}</a> : citation.text || 'Source ' + (i + 1)}
                  {(!citation.found || citation.status === 'false' || citation.status === 'disputed') && <span className="text-warn"> · Needs review</span>}
                </li>)}</ul>}
                {selectedBeat?.issues?.map((issue, i) => <p className="text-warn" key={i}>{issue}</p>)}
              </div>
            </details>
          </div>
          {blockReason(shot, script) && <Alert tone="warn">Fix this scene’s evidence or narration before export.</Alert>}
          <div className="cut-tools">
            <h3>Voiceover</h3>
            <div className="flex flex-wrap gap-2">
              {mic.state === 'recording' ? <button className="btn btn-primary min-h-[44px]" onClick={mic.stop}>Stop recording</button>
                : mic.state === 'permission' ? <button className="btn min-h-[44px]" onClick={mic.cancel}>Cancel mic request</button>
                : <button className="btn btn-primary min-h-[44px]" disabled={busy} onClick={() => record(shot)}>{take ? 'Record again' : 'Record take'}</button>}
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
              <TakeLevelCheck file={take.file} busy={busy} />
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

          </div>
          <details className="cut-scene-tools">
            <summary>Scene timing and order</summary>
            <div className="flex flex-wrap items-end gap-2">
              <label className="text-sm">Length (seconds)<input type="number" className="field mt-1 block w-24" min="1" max={limitSeconds}
                  step="any" value={durationText} placeholder={String(Math.max(1, shot.duration_seconds || 0).toFixed(1))}
                  disabled={busy} onChange={e => setDurationText(e.target.value)} /></label>
              <button className="btn" disabled={busy || !durationOk || durationFrames === holds[number]}
                onClick={() => { setHolds(all => ({ ...all, [number]: durationFrames })); cutsChanged(); }}>Apply length</button>
              {holds[number] !== undefined && <button className="btn-text" disabled={busy}
                onClick={() => { setHolds(all => { const next = { ...all }; delete next[number]; return next; }); cutsChanged(); }}>Use script timing</button>}
            </div>
            <div className="flex flex-wrap gap-2 mt-2">
              <button className="btn" disabled={busy || sceneIndex <= 0} onClick={() => move(sceneIndex - 1)}>Move earlier</button>
              <button className="btn" disabled={busy || sceneIndex >= scenes.length - 1} onClick={() => move(sceneIndex + 1)}>Move later</button>
              <button className="btn-text" disabled={busy} onClick={() => toggleScene(number)}>Leave out</button>
            </div>
          </details>
        </aside>}
      </div>

      {!!scenes.length && <div className="cut-timeline" aria-label="Scene tracks">
        <div className="cut-timeline-head">
          <h3>Timeline</h3>
          <div className="flex items-center gap-2">
            <button className="btn-icon" title="Zoom out" aria-label="Zoom out" disabled={zoom === 0} onClick={() => setZoom(zoom - 1)}><Minus size={17} aria-hidden /></button>
            <span className="meta">{pixelsPerSecond}px/s</span>
            <button className="btn-icon" title="Zoom in" aria-label="Zoom in" disabled={zoom === zoomSteps.length - 1} onClick={() => setZoom(zoom + 1)}><Plus size={17} aria-hidden /></button>
          </div>
        </div>
        <div className="cut-track-grid">
          <div className="cut-lane-labels" aria-hidden><span>Time</span><span>V1 Picture</span><span>A1 Voice</span></div>
          <div ref={rail} className="cut-lane-scroll">
            <div className="cut-lanes" style={{ width: laneWidth }}>
              <div className="cut-ruler">
                {ticks.map(tick => <span key={tick} style={{ left: px(tick) }}>{frameLabel(tick)}</span>)}
              </div>
              {scenes.map(s => {
                const n = s.shot.shot_number, have = validTake(s.shot), selectedScene = number === n;
                return <React.Fragment key={n}>
                  <button ref={selectedScene ? selectedButton : undefined} type="button" disabled={busy}
                    className="cut-clip cut-picture-clip" style={{ left: px(s.start), width: px(s.frames) }}
                    aria-pressed={selectedScene} title={"Scene " + n + " — " + s.shot.act_title}
                    aria-label={"Scene " + n + ", " + frameLabel(s.start) + ", " + (have ? "take added" : "no take")} onClick={() => select(n)}>
                    {s.shot.media_asset?.url && <img src={s.shot.media_asset.url} alt="" />}
                    <span>{n} {s.shot.act_title}</span>
                  </button>
                  <button type="button" disabled={busy} aria-pressed={selectedScene}
                    className={"cut-clip cut-voice-clip" + (have ? " cut-has-take" : "")}
                    style={{ left: px(s.start), width: px(have ? Math.max(1, s.take) : s.frames) }}
                    title={have ? have.seconds.toFixed(1) + "s voice take" : "No voice take"}
                    aria-label={"Voice for scene " + n + (have ? ", take added" : ", empty")}
                    onClick={() => select(n)}>{have ? have.seconds.toFixed(1) + "s voice" : "No take"}</button>
                </React.Fragment>;
              })}
              <div className="cut-credits" style={{ left: px(endOfScenes), width: px(total - endOfScenes) }}>Credits</div>
              <div className="cut-playhead" aria-hidden style={{ left: px(frame) }} />
            </div>
          </div>
        </div>
      </div>}
      <div className="cut-status">
        <p role="status" className="meta">{cutNotice || "Save timeline and voiceover to keep your work. Rendered previews remain temporary."}</p>
        {!!blocked.length && <p className="text-sm text-warn">Fix or leave out scenes needing review: {blocked.map(s => s.shot_number).join(', ')}.</p>}
        {scenes.length > profile.scenes && <p className="text-sm text-warn">This format supports {profile.scenes} scenes. Leave some out or switch formats.</p>}
        {total > maxFrames && <p className="text-sm text-warn">Trim the cut to {limitSeconds} seconds including credits.</p>}
        {bytes > maxBytes && <p className="text-sm text-warn">Voice takes exceed the {profile.totalMB} MB limit.</p>}
        {unavailable && <p className="text-sm text-warn">The server is missing the tools to render this language.</p>}
        {!!scenes.length && count < scenes.length && <p className="meta">{count ? (scenes.length - count) + " scene(s) will be silent." : "No voiceover yet. You can still render a silent preview."}</p>}
        {result && <p className="meta">Captions follow the script timing. Check them against your read before publishing.</p>}
      </div>
    </section>
  );
};
