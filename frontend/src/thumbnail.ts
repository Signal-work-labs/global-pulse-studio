export const thumbnailSize = { width: 1280, height: 720 };
export const maxThumbnailBytes = 2_000_000;
export type ThumbnailLayout = 'split' | 'bottom';

const unit = (n: number) => Math.max(0, Math.min(1, n));
export function cropCover(sw: number, sh: number, dw: number, dh: number, zoom: number, x: number, y: number) {
  const scale = Math.max(dw / sw, dh / sh) * Math.max(1, zoom);
  const width = dw / scale, height = dh / scale;
  return { x: (sw - width) * unit(x), y: (sh - height) * unit(y), width, height };
}

export function wrapHeadline(input: string, maxWidth: number, measure: (text: string) => number) {
  const words = input.trim().split(/\s+/u).filter(Boolean);
  const lines: string[] = [];
  let line = '';
  for (const word of words) {
    const next = line ? line + ' ' + word : word;
    if (measure(next) <= maxWidth) { line = next; continue; }
    if (line) { lines.push(line); line = ''; }
    for (const char of word) {
      if (line && measure(line + char) > maxWidth) { lines.push(line); line = ''; }
      line += char;
    }
  }
  if (line) lines.push(line);
  return lines;
}

export function drawThumbnail(canvas: HTMLCanvasElement, image: CanvasImageSource, sw: number, sh: number, options: {
  layout: ThumbnailLayout; headline: string; credit: string; zoom: number; x: number; y: number;
}) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return false;
  const { width, height } = thumbnailSize;
  const split = options.layout === 'split', pictureX = split ? 500 : 0;
  ctx.fillStyle = '#101b25'; ctx.fillRect(0, 0, width, height);
  const crop = cropCover(sw, sh, width - pictureX, height, options.zoom, options.x, options.y);
  ctx.drawImage(image, crop.x, crop.y, crop.width, crop.height, pictureX, 0, width - pictureX, height);
  if (!split && options.headline.trim()) {
    const fade = ctx.createLinearGradient(0, 270, 0, height);
    fade.addColorStop(0, 'rgba(10, 18, 27, 0)');
    fade.addColorStop(.65, 'rgba(10, 18, 27, .91)'); fade.addColorStop(1, '#0a121b');
    ctx.fillStyle = fade; ctx.fillRect(0, 270, width, height - 270);
  }
  const left = 52, max = split ? 396 : 1176;
  const headline = options.headline.toLocaleUpperCase().trim();
  const words = headline ? headline.split(/\s+/u) : [];
  let lines: string[] = [], font = split ? 79 : 103;
  for (; font >= 36; font -= 2) {
    ctx.font = `800 ${font}px Arial, sans-serif`;
    if (words.some(word => ctx.measureText(word).width > max)) continue;
    lines = wrapHeadline(headline, max, t => ctx.measureText(t).width);
    if (lines.length <= (split ? 5 : 2)) break;
  }
  if (font < 36) return false;
  const leading = font * 1.03, top = split ? (height - lines.length * leading) / 2 : 638 - lines.length * leading;
  if (lines.length && split) { ctx.fillStyle = '#ffbd6a'; ctx.fillRect(left, Math.max(38, top - 34), 66, 7); }
  ctx.fillStyle = '#fff9ed'; ctx.textBaseline = 'top';
  lines.forEach((line, i) => ctx.fillText(line, left, top + leading * i));
  const credit = options.credit.trim();
  if (credit) {
    ctx.font = '500 20px Arial, sans-serif';
    const w = Math.min(ctx.measureText(credit).width + 24, width - 48);
    ctx.fillStyle = 'rgba(10, 18, 27, .90)'; ctx.fillRect(24, height - 53, w, 33);
    ctx.fillStyle = '#ffffff'; ctx.fillText(credit, 36, height - 47, w - 24);
  }
  return true;
}

export async function thumbnailJpeg(canvas: HTMLCanvasElement, limit = maxThumbnailBytes) {
  for (const quality of [.92, .82, .7, .55, .4]) {
    const file = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/jpeg', quality));
    if (file?.type === 'image/jpeg' && file.size && file.size <= limit) return file;
  }
  throw new Error('The thumbnail could not fit the export limit. Try a simpler or smaller image.');
}
