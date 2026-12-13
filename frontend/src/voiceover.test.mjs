import test from 'node:test';
import assert from 'node:assert/strict';
import { kitVideo, layoutVoiceover, monoWav } from './voiceover.ts';

test('narration extends only its scene and shifts subsequent cues in whole frames', () => {
  const shots = [{shot_number:4,duration_seconds:1.01},{shot_number:5,duration_seconds:2.1}];
  const layout = layoutVoiceover(shots, {4:2.25,5:0.6});
  assert.deepEqual(layout.map(s => [s.start,s.frames,s.take]), [[0,68,68],[68,63,18]]);
});

test('trimmed WAV writes valid mono PCM and exact sample count', () => {
  const x = monoWav([new Float32Array([.1,-1,1,.2]),new Float32Array([.2,-1,1,.2])],24000,1,3);
  const w = new DataView(x), decoder = new TextDecoder();
  assert.equal(decoder.decode(x.slice(0,4)), 'RIFF');
  assert.equal(w.getUint32(24,true), 24000);
  assert.equal(w.getUint32(40,true),4);
  assert.equal(w.getInt16(44,true),-32768);
  assert.equal(w.getInt16(46,true),32767);
});

for (const format of ['short', 'long']) test(`reads only a valid stored ${format} MP4 entry`, async () => {
  const file = `narrated-${format}.mp4`, payload = new Uint8Array([1,2,3]);
  const header = new DataView(new ArrayBuffer(30));
  header.setUint32(0,0x04034b50,true);
  header.setUint32(18,payload.length,true);
  header.setUint16(26,file.length,true);
  const mp4 = await kitVideo(new Blob([header.buffer,file,payload]), format);
  assert.equal(mp4.type, 'video/mp4');
  assert.deepEqual(new Uint8Array(await mp4.arrayBuffer()), payload);
  await assert.rejects(kitVideo(new Blob([header.buffer,file,payload.slice(0,1)]), format),/Couldn’t open/);
});
