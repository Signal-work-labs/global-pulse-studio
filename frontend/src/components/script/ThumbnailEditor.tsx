import React, { useEffect, useRef, useState } from 'react';
import { cropCover, drawThumbnail, thumbnailJpeg, thumbnailSize, ThumbnailLayout } from '../../thumbnail';
import { saveBlob } from '../ui';
import type { ApprovedThumbnail } from '../../publishPackage';

type Picture = { image: CanvasImageSource; width: number; height: number; label: string };
const accepted = new Set(['image/jpeg', 'image/png', 'image/webp']);
const limit = 15 * 1024 * 1024;

interface Props {
  title: string;
  video: React.RefObject<HTMLVideoElement>;
  finalFile?: File;
  canApprove: boolean;
  onApproval: (approval?: ApprovedThumbnail) => void;
}

export function ThumbnailEditor({ title, video, finalFile, canApprove, onApproval }: Props) {
  const [picture, setPicture] = useState<Picture>();
  const [headline, setHeadline] = useState('');
  const [credit, setCredit] = useState('');
  const [source, setSource] = useState('');
  const [rights, setRights] = useState(false);
  const [approved, setApproved] = useState(false);
  const [layout, setLayout] = useState<ThumbnailLayout>('split');
  const [x, setX] = useState(.5), [y, setY] = useState(.5), [zoom, setZoom] = useState(1);
  const [small, setSmall] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [fits, setFits] = useState(false);
  const target = useRef<HTMLCanvasElement>(null);
  const request = useRef(0);
  const revision = useRef(0);
  const invalidate = () => { revision.current++; setApproved(false); onApproval(); };
  useEffect(() => () => { request.current++; revision.current++; }, []);
  useEffect(() => {
    if (!picture || !target.current) return;
    setFits(drawThumbnail(target.current, picture.image, picture.width, picture.height, { layout, headline, credit, zoom, x, y }));
  }, [picture, layout, headline, credit, zoom, x, y]);
  function usePicture(next: Picture) {
    invalidate(); setRights(false); setSource(''); setCredit('');
    setPicture(next); setX(.5); setY(.5); setZoom(1); setNotice('');
  }
  async function upload(file: File) {
    invalidate();
    const id = ++request.current;
    if (!accepted.has(file.type) || !file.size || file.size > limit) {
      setNotice('Choose a JPEG, PNG or WebP image under 15 MB.'); return;
    }
    const url = URL.createObjectURL(file);
    try {
      const image = new Image(); image.src = url;
      await image.decode();
      if (image.naturalWidth * image.naturalHeight > 36_000_000) throw new Error();
      if (id === request.current) usePicture({ image, width: image.naturalWidth, height: image.naturalHeight, label: file.name });
    } catch { if (id === request.current) setNotice('Could not open that image. Try another JPEG, PNG or WebP under 36 megapixels.'); }
    finally { URL.revokeObjectURL(url); }
  }
  function frame() {
    const v = video.current;
    if (!v || v.readyState < 2 || v.seeking || !v.videoWidth || !v.videoHeight) {
      setNotice('Load your final MP4, then pause at the frame you want.'); return;
    }
    try {
      const scale = Math.min(1, 1920 / Math.max(v.videoWidth, v.videoHeight));
      const c = document.createElement('canvas');
      c.width = Math.round(v.videoWidth * scale); c.height = Math.round(v.videoHeight * scale);
      const ctx = c.getContext('2d'); if (!ctx) throw new Error();
      ctx.drawImage(v, 0, 0, c.width, c.height);
      request.current++;
      usePicture({ image: c, width: c.width, height: c.height, label: 'Video frame at ' + v.currentTime.toFixed(1) + 's' });
    } catch { setNotice('Could not capture that frame. Try uploading an image instead.'); }
  }
  async function download() {
    if (!target.current || busy || !fits) return;
    setBusy(true); setNotice('');
    try { saveBlob(await thumbnailJpeg(target.current), 'global-pulse-thumbnail.jpg'); setNotice('Thumbnail exported.'); }
    catch (error) { setNotice(error instanceof Error ? error.message : 'Could not export the thumbnail.'); }
    finally { setBusy(false); }
  }
  async function approve() {
    if (!target.current || busy || !fits || !canApprove || !finalFile || !rights || !source.trim()) return;
    setBusy(true); setNotice('');
    const version = revision.current;
    try {
      const jpeg = await thumbnailJpeg(target.current);
      if (version !== revision.current) return;
      onApproval({video:finalFile, jpeg, source:source.trim(), credit:credit.trim()});
      setApproved(true);
      setNotice('Thumbnail approved for this MP4 and ready for the publishing download.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not approve the thumbnail.'); }
    finally { setBusy(false); }
  }
  const shape = picture && cropCover(picture.width, picture.height, layout === 'split' ? 780 : 1280, 720, zoom, x, y);
  return <details className="rounded border border-line p-3 sm:p-4">
    <summary className="min-h-[44px] cursor-pointer py-2 text-sm font-semibold">Create thumbnail</summary>
    <div className="space-y-4 pt-2">
      <p className="text-sm">Create a 16:9 YouTube thumbnail from an image you have rights to use, or from the paused video above. Nothing is uploaded.</p>
      <div className="flex flex-wrap items-end gap-2">
        <label className="block min-w-0 max-w-full"><span className="label">Story image</span>
          <input className="field w-full" type="file" accept="image/jpeg,image/png,image/webp" onChange={e => {
            if (e.currentTarget.files?.[0]) void upload(e.currentTarget.files[0]);
            e.currentTarget.value = '';
          }} />
        </label>
        <button type="button" className="btn min-h-[44px]" onClick={frame}>Use current video frame</button>
      </div>
      {picture && <div className="space-y-3">
        <p className="meta break-all">{picture.label}</p>
        <div className="flex flex-wrap gap-2">
          {(['split', 'bottom'] as const).map(mode => <button key={mode} type="button"
            className={'btn min-h-[44px] ' + (layout === mode ? 'btn-primary' : '')} aria-pressed={layout === mode}
            onClick={() => { invalidate(); setLayout(mode); }}>{mode === 'split' ? 'Split headline' : 'Full image'}</button>)}
          <button type="button" className="btn min-h-[44px]" aria-pressed={small} onClick={() => setSmall(v => !v)}>Small preview</button>
        </div>
        <canvas ref={target} {...thumbnailSize} role="img" aria-label={headline ? 'Thumbnail preview: ' + headline : 'Thumbnail preview'}
          className={'block h-auto w-full rounded bg-nav ' + (small ? 'max-w-[224px]' : '')}/>
        <label className="block"><span className="label">Headline</span>
          <input className="field w-full" maxLength={72} value={headline} placeholder="Try a short, specific headline"
            onChange={e => { invalidate(); setHeadline(e.target.value); }} />
        </label>
        {!headline && <button type="button" className="btn-text" onClick={() => { invalidate(); setHeadline(Array.from(title).slice(0, 72).join('')); }}>Start with the story title</button>}
        <label className="block"><span className="label">Image credit (optional)</span>
          <input className="field w-full" maxLength={110} value={credit} placeholder="Photographer or source"
            onChange={e => { invalidate(); setCredit(e.target.value); }} />
        </label>
        <fieldset className="grid gap-2 sm:grid-cols-3">
          <legend className="label">Crop image</legend>
          <label className="block text-sm">Zoom <input className="block w-full" type="range" min={1} max={3} step={.05} value={zoom} onChange={e => { invalidate(); setZoom(+e.target.value); }} /></label>
          <label className="block text-sm">Left / right <input className="block w-full" type="range" min={0} max={1} step={.01} value={x}
            disabled={!shape || picture.width - shape.width < .01} onChange={e => { invalidate(); setX(+e.target.value); }} /></label>
          <label className="block text-sm">Up / down <input className="block w-full" type="range" min={0} max={1} step={.01} value={y}
            disabled={!shape || picture.height - shape.height < .01} onChange={e => { invalidate(); setY(+e.target.value); }} /></label>
        </fieldset>
        {canApprove && <fieldset className="space-y-2 border-t border-line pt-3">
          <legend className="label">Approve for the selected YouTube video</legend>
          <label className="block"><span className="label">Thumbnail source</span>
            <input className="field w-full" maxLength={240} value={source} placeholder="Source link, own image, or video frame"
              onChange={e => { invalidate(); setRights(false); setSource(e.target.value); }} />
          </label>
          <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={rights}
            onChange={e => { invalidate(); setRights(e.target.checked); }} />
            I’ve confirmed the rights to use this image on YouTube and added any required credit.</label>
          <button type="button" className="btn btn-primary min-h-[44px]" disabled={busy || !fits || !rights || !source.trim() || approved}
            onClick={() => void approve()}>{approved ? 'Approved for this MP4' : 'Approve thumbnail for this MP4'}</button>
        </fieldset>}
        {!fits && <p className="text-sm text-warn">Shorten the headline to fit this layout.</p>}
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary min-h-[44px]" type="button" disabled={busy || !fits} onClick={() => void download()}>Download JPG</button>
          <span className="meta">1280 × 720 · under 2 MB</span>
        </div>
      </div>}
      <p role="status" className="text-sm">{notice}</p>
    </div>
  </details>;
}
