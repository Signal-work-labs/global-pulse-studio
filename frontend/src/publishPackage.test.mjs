import test from 'node:test';
import assert from 'node:assert/strict';
import { currentThumbnail, youtubeAssets, thumbnailByteCap } from './publishPackage.ts';

test('approval is linked to the exact final file, not its name or size', () => {
  const first = new File(['video'], 'story.mp4');
  const replacement = new File(['video'], 'story.mp4');
  const approval = {video:first, jpeg:new Blob(), source:'Own asset', credit:''};
  assert.equal(currentThumbnail(approval, first), approval);
  assert.equal(currentThumbnail(approval, replacement), undefined);
  assert.equal(currentThumbnail(approval, undefined), undefined);
});

test('publishing ZIP contains only exact JPG and UTF-8 notes under fixed filenames', async () => {
  const jpeg = Uint8Array.from([255,216,5,255,217]);
  const notes = 'Video is separate. Source: India café.';
  const zip = await youtubeAssets(notes, new Blob([jpeg],{type:'image/jpeg'}));
  assert.equal(zip.type,'application/zip');
  const raw = new Uint8Array(await zip.arrayBuffer());
  const view = new DataView(raw.buffer), decoder = new TextDecoder();
  const fields = {};
  let pos = 0;
  while (view.getUint32(pos,true) === 0x04034b50) {
    const size = view.getUint32(pos+18,true), length = view.getUint16(pos+26,true);
    const name = decoder.decode(raw.slice(pos+30,pos+30+length));
    const start = pos+30+length;
    fields[name] = raw.slice(start,start+size);
    pos = start+size;
  }
  assert.deepEqual(Object.keys(fields),['post-notes.txt','thumbnail.jpg']);
  assert.equal(decoder.decode(fields['post-notes.txt']),notes);
  assert.deepEqual(fields['thumbnail.jpg'],jpeg);
  assert.equal(view.getUint32(pos,true),0x02014b50);
  assert.equal(view.getUint32(raw.length-22,true),0x06054b50);
  assert.equal(view.getUint16(raw.length-12,true),2);
});

test('oversized assets and invalid JPEG are refused', async () => {
  await assert.rejects(youtubeAssets('x',new Blob([new Uint8Array(thumbnailByteCap)],{type:'image/jpeg'})), /limits/);
  await assert.rejects(youtubeAssets('x',new Blob(['false JPEG'],{type:'image/jpeg'})), /could not be read/);
  await assert.rejects(youtubeAssets('x'.repeat(70_000),new Blob(['false JPEG'],{type:'image/jpeg'})), /limits/);
});
