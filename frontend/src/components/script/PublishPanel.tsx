import React, { useEffect, useRef, useState } from 'react';
import { NarrationScript, Project } from '../../types';
import { cleanHashtags, destinations, Platform, postCopy, suggestedTags, videoFormat, videoIssue } from '../../publish';
import { Alert, saveBlob } from '../ui';
import { ThumbnailEditor } from './ThumbnailEditor';

const steps = ['Final video', 'Post details', 'Review'];
const headings = ['Preview your final cut', 'Write your post', 'Check before publishing'];
const edition = (title: string, platform: Platform) => ({
  title: Array.from(title).slice(0, 100).join(''), description: '', tags: suggestedTags(title, platform),
});
const reviewItems = [
  'I watched the whole video and checked the audio, captions, and cover frame.',
  'I checked the claims against the original sources and confirmed the visual and audio rights.',
  'I reviewed the post text and will confirm the account, audience, and any required disclosures on the platform.',
] as const;

interface Props {
  open: boolean;
  imported?: File;
  project: Project;
  script: NarrationScript | null;
  onExport: () => void;
}

export const PublishPanel: React.FC<Props> = ({ open, imported, project, script, onExport }) => {
  const name = script?.content.title || project.title;
  const [step, setStep] = useState(0);
  const [file, setFile] = useState<File>();
  const [url, setUrl] = useState('');
  const [meta, setMeta] = useState<{ width: number; height: number; duration: number } | null>(null);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [platform, setPlatform] = useState<Platform>('youtube');
  const [editions, setEditions] = useState(() => ({ youtube: edition(name, 'youtube'), 'youtube-long': edition(name, 'youtube-long'), instagram: edition(name, 'instagram') }));
  const [credits, setCredits] = useState('');
  const [aiNarration, setAiNarration] = useState(false);
  const [checks, setChecks] = useState<boolean[]>([false, false, false]);
  const heading = useRef<HTMLHeadingElement>(null);
  const previousImport = useRef<File>();
  const video = useRef<HTMLVideoElement>(null);
  const current = editions[platform];
  const tags = cleanHashtags(current.tags);
  const text = postCopy(current.description, credits, tags, aiNarration);
  const widescreen = meta && videoFormat(meta) === 'long';
  const problem = videoIssue(meta, platform);
  const isYoutube = platform !== 'instagram';
  const availablePlatforms: Platform[] = widescreen ? ['youtube-long'] : ['youtube', 'instagram'];
  const copyLimit = isYoutube ? 5000 : 2200;
  const titleOk = !isYoutube || Boolean(current.title.trim()) && !/[<>]/.test(current.title);
  const tooMany = tags.length > 5;
  const copyOk = titleOk && !!current.description.trim() && text.length <= copyLimit && !tooMany;
  const ready = !!file && !problem && !error && copyOk && checks.every(Boolean);
  const next = (to: number) => { setStatus(''); setStep(to); };
  useEffect(() => {
    if (!file) { setUrl(''); return; }
    const link = URL.createObjectURL(file);
    setUrl(link);
    return () => URL.revokeObjectURL(link);
  }, [file]);
  useEffect(() => { if (open) heading.current?.focus({ preventScroll: true }); }, [step, open]);
  useEffect(() => {
    if (imported) {
      setFile(imported);
      setMeta(null);
      setChecks([false, false, false]);
      setError('');
      setStep(0);
    } else if (previousImport.current && file === previousImport.current) {
      setFile(undefined); setMeta(null); setChecks([false, false, false]); setError(''); setStep(0);
    }
    previousImport.current = imported;
  // Only changes in the timeline handoff should reset the import.
  }, [imported]);
  const reset = () => setChecks([false, false, false]);
  const update = (field: keyof typeof current, value: string) => {
    setEditions(all => ({ ...all, [platform]: { ...all[platform], [field]: value } }));
    reset();
  };
  const copy = async (value: string, label: string) => {
    try { await navigator.clipboard.writeText(value); setStatus(label + ' copied.'); }
    catch { setStatus('Clipboard unavailable. Select the text or download the post notes.'); }
  };
  const pick = (f?: File) => {
    setMeta(null);
    reset();
    if (f && (!/\.mp4$/i.test(f.name) || !f.size)) {
      setFile(undefined);
      setError('Choose a non-empty MP4 file.');
    } else {
      setFile(f);
      setError('');
    }
  };
  const download = () => saveBlob(new Blob(
    [`${destinations[platform].label}\nVideo: ${file?.name}\n` +
      (isYoutube ? `Title: ${current.title.trim()}\nYouTube tags: ${tags.map(t => t.slice(1)).join(', ')}\n` : '') +
      '\n' + text + '\n'], { type: 'text/plain;charset=utf-8' }),
    `post-${platform}.txt`,
  );

  return (
    <section hidden={!open} className="mx-auto max-w-2xl space-y-5" aria-label="Prepare post">
        <ol aria-label="Publishing steps" className="grid grid-cols-3 gap-2 text-sm border-b border-line">
          {steps.map((label, i) => <li key={label} aria-current={step === i ? 'step' : undefined}
            className={step === i ? 'border-b-2 border-accent pb-3 font-semibold text-accent' : 'pb-3 text-muted'}>{i + 1}. {label}</li>)}
        </ol>
        <h2 ref={heading} tabIndex={-1}>{headings[step]}</h2>
        <section hidden={step !== 0} className="space-y-3">
          <p className="meta">Choose the finished MP4, not the recording-kit ZIP. The video stays in this browser until you upload it on the platform.</p>
          <label className="block"><span className="label">Final MP4</span>
            <input className="field w-full" type="file" accept=".mp4,video/mp4" onChange={e => {
              if (e.currentTarget.files?.[0]) pick(e.currentTarget.files[0]);
              e.currentTarget.value = '';
            }} />
          </label>
          {error && <Alert>{error}</Alert>}
          {file && <div className="space-y-2">
            <p className="text-sm font-semibold break-all">{file.name}</p>
            {url && <video ref={video} key={url} src={url} controls playsInline preload="metadata"
              aria-label="Preview final video" className="mx-auto max-h-[48vh] w-auto max-w-full rounded bg-nav object-contain"
              onLoadedMetadata={e => {
                const v = e.currentTarget;
                const metadata = { width: v.videoWidth, height: v.videoHeight, duration: v.duration };
                setMeta(metadata);
                setPlatform(current => videoFormat(metadata) === 'long' ? 'youtube-long'
                  : current === 'youtube-long' ? 'youtube' : current);
              }} onError={() => setError('This browser could not play the MP4. Export it again as H.264 with AAC audio.')} />}
            {meta && <p className="meta">{meta.width} × {meta.height}, {meta.duration.toFixed(1)} seconds</p>}
            {meta && !problem && <p className="meta">{widescreen ? "Widescreen · YouTube long-form" : "Vertical · YouTube Shorts or Instagram Reels"}</p>}
            {problem && <p className="text-sm text-warn">{problem}</p>}
          </div>}
          {!file && <button type="button" className="btn-text min-h-[44px]" onClick={onExport}>Need a video? Open export tools</button>}
          <ThumbnailEditor title={name} video={video} />
        </section>
        {step === 1 && <section className="space-y-3">
          <fieldset className="flex flex-wrap gap-3">
            <legend className="label">Where are you posting?</legend>
            {availablePlatforms.map(id => (
              <label key={id} className="inline-flex min-h-[44px] items-center gap-2 rounded border border-line px-3 text-sm focus-within:border-accent">
                <input type="radio" name="post-platform" checked={platform === id} onChange={() => { setPlatform(id); reset(); }} />
                {destinations[id].label}
              </label>
            ))}
          </fieldset>
          {isYoutube && <label className="block"><span className="label">YouTube title</span>
            <input className="field" maxLength={100} value={current.title} onChange={e => update('title', e.target.value)} />
            {!titleOk && <span className="meta">Enter a title without angle brackets.</span>}
          </label>}
          <label className="block"><span className="label">{isYoutube ? 'Description' : 'Reel caption'}</span>
            <textarea className="field" rows={3} maxLength={copyLimit} value={current.description}
              placeholder="Tell viewers what they’ll learn in the first sentence."
              onChange={e => update('description', e.target.value)} />
          </label>
          {!current.description && script?.content.logline && <button type="button" className="btn-text"
            onClick={() => update('description', script.content.logline)}>Use script summary as a draft</button>}
          <label className="block"><span className="label">Source links and media credits</span>
            <textarea className="field" rows={3} maxLength={4000} value={credits} onChange={e => { setCredits(e.target.value); reset(); }} />
          </label>
          {script?.sources.some(s => s.kind === 'article' && s.url) && !credits.trim() &&
            <button type="button" className="btn-text" onClick={() => {
              const cited = new Set(script.content.acts.flatMap(a => a.beats.flatMap(b => b.citations)));
              const suggested = script.sources.filter(s => s.kind === 'article' && s.url && cited.has(s.id)).slice(0, 8);
              if (suggested.length) setCredits(suggested.map(s => `${s.title || s.outlet || 'Source'}: ${s.url}`).join('\n').slice(0, 3900));
              else setStatus('No cited report links in this script. Add the relevant credits yourself.');
              reset();
            }}>Start with cited reports</button>}
          <label className="block"><span className="label">Hashtags</span>
            <input className="field" maxLength={300} value={current.tags} onChange={e => update('tags', e.target.value)} />
            <span className="meta">Up to five relevant tags in this workflow. Separate them with spaces; duplicates are removed.</span>
          </label>
          <label className="flex gap-2 items-center text-sm">
            <input type="checkbox" checked={aiNarration} onChange={e => { setAiNarration(e.target.checked); reset(); }} />
            Add “Narration: AI-generated voice” to the post
          </label>
          <p className={text.length > copyLimit || tooMany ? 'text-warn text-sm' : 'meta'}>
            {text.length}/{copyLimit} characters, {tags.length} hashtags
            {tooMany && ' · Keep five or fewer.'}
          </p>
        </section>}
        {step === 2 && <section className="space-y-3">
          <p className="text-sm font-semibold">{destinations[platform].label}</p>
          <p className="meta break-all">{file?.name}</p>
          {isYoutube && <div>
            <p className="label">Title</p><p>{current.title.trim()}</p>
            <button className="btn-text" onClick={() => copy(current.title.trim(), 'Title')}>Copy title</button>
          </div>}
          <label className="block"><span className="label">{isYoutube ? 'Final description' : 'Final caption'}</span>
            <textarea readOnly className="field" rows={5} value={text} />
          </label>
          <div className="flex flex-wrap gap-4">
            <button className="btn-text" onClick={() => copy(text, 'Post text')}>Copy post text</button>
            <button className="btn-text" onClick={download}>Download post notes</button>
          </div>
          <fieldset className="space-y-2 border-t border-line pt-3">
            <legend className="label">Before you post</legend>
            {reviewItems.map((label, i) => <label className="flex items-start gap-2 text-sm" key={label}>
              <input className="mt-1" type="checkbox" checked={checks[i]} onChange={e => {
                const checked = e.target.checked;
                setChecks(all => all.map((old, n) => n === i ? checked : old));
              }} />{label}
            </label>)}
          </fieldset>
          <p className="meta">{destinations[platform].tip} You’ll upload the MP4 yourself; nothing is posted from this screen.</p>
        </section>}
        <p role="status" className="meta">{status}</p>
        <div className="flex flex-wrap gap-2 justify-between border-t border-line pt-3">
          {step > 0 ? <button type="button" className="btn min-h-[44px]" onClick={() => next(step - 1)}>Back</button> : <span />}
          {step < 2 ? <button type="button" className="btn btn-primary min-h-[44px]"
            disabled={!file || !!problem || !!error || (step === 1 && !copyOk)} onClick={() => next(step + 1)}>Continue</button>
            : ready ? <a className="btn btn-primary min-h-[44px]" href={destinations[platform].url} target="_blank" rel="noopener noreferrer">
              {destinations[platform].action}</a>
              : <button className="btn btn-primary min-h-[44px]" disabled>{destinations[platform].action}</button>}
        </div>
    </section>
  );
};
