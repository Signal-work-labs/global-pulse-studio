import test from 'node:test';
import assert from 'node:assert/strict';
import { cropCover, wrapHeadline, drawThumbnail, thumbnailJpeg } from './thumbnail.ts';

test('cover crop never stretches and honors focal point / zoom', () => {
  assert.deepEqual(cropCover(1600, 900, 780, 720, 1, 1, 0), { x: 625, y: 0, width: 975, height: 900 });
  const c = cropCover(800, 1600, 1280, 720, 2, -1, 2);
  assert.equal(c.x, 0); assert.equal(c.y + c.height, 1600); assert.equal(c.width / c.height, 16 / 9);
});
test('headline wraps normal words and a long unbroken word without dropping text', () => {
  assert.deepEqual(wrapHeadline('The ship   was free', 8, s => s.length), ['The ship', 'was free']);
  assert.deepEqual(wrapHeadline('abcdefghijkl', 5, s => s.length), ['abcde', 'fghij', 'kl']);
  assert.deepEqual(wrapHeadline('', 5, s => s.length), []);
});
test('renderer draws a cropped photo and paints title and credit on the same canvas', () => {
  const calls = [];
  const ctx = { fillRect() {}, measureText: s => ({ width: s.length * 26 }), drawImage: (...a) => calls.push(a), fillText: s => calls.push(s) };
  const canvas = { getContext: () => ctx };
  assert(drawThumbnail(canvas, {}, 1600, 900, { layout: 'split', headline: 'The ship was free', credit: 'NASA', zoom: 1, x: .5, y: .5 }));
  assert.deepEqual(calls.slice(1), ['THE SHIP WAS', 'FREE', 'NASA']);
});
test('export falls back to lower quality and refuses an oversize file', async () => {
  const jpg = size => new Blob([new Uint8Array(size)], { type: 'image/jpeg' });
  const qualities = [];
  const canvas = { toBlob(fn, mime, q) { assert.equal(mime, 'image/jpeg'); qualities.push(q); fn(jpg(q > .82 ? 33 : 20)); } };
  assert.equal((await thumbnailJpeg(canvas, 25)).size, 20);
  assert.deepEqual(qualities, [.92, .82]);
  await assert.rejects(thumbnailJpeg(canvas, 10), /export limit/);
});

test('thumbnail shrinks the type instead of splitting a word in an approved image', () => {
  const drawn = [];
  const ctx = {
    font: '',
    fillRect() {},
    drawImage() {},
    fillText(value) { drawn.push(value); },
    measureText(value) { return {width: value.length * Number(this.font.match(/(\d+)px/)?.[1] || 0) * .65}; },
  };
  const canvas = {getContext:()=>ctx};
  assert.equal(drawThumbnail(canvas, {}, 640, 360, {
    layout:'split', headline:'Synthetic satellite story', credit:'', zoom:1, x:.5, y:.5,
  }), true);
  assert.deepEqual(drawn,['SYNTHETIC','SATELLITE','STORY']);
});
