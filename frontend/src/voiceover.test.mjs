import test from 'node:test';
import assert from 'node:assert/strict';
import { kitVideo, layoutVoiceover, monoWav, moveScene, sceneReadiness } from './voiceover.ts';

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

test('reordering and exact duration edits preserve the narration assigned to each scene', () => {
  const order = moveScene([1, 2, 3], 2, 0);
  assert.deepEqual(order, [3, 1, 2]);
  assert.equal(moveScene(order, 0, -1), order);
  const layout = layoutVoiceover(order.filter(n => n !== 2).map(shot_number => ({ shot_number, duration_seconds: 9 })),
    { 1: 2.25 }, { 3: 90, 1: 30 });
  assert.deepEqual(layout.map(s => [s.shot.shot_number, s.start, s.frames]), [[3, 0, 90], [1, 90, 68]]);
});

test('the cut preview can read a silent video from the kit', async () => {
  const header = new DataView(new ArrayBuffer(30));
  const name = 'silent-long.mp4';
  header.setUint32(0, 0x04034b50, true);
  header.setUint32(18, 1, true);
  header.setUint16(26, name.length, true);
  const zip = new Blob([header.buffer, name, new Uint8Array([42])]);
  assert.equal((await kitVideo(zip, 'long', false)).size, 1);
  await assert.rejects(kitVideo(zip, 'long'), /Couldn’t open/);
});

test('readable scene scripts follow current cut order and keep picture cues separate', async () => {
  const { sceneScript, sceneAtFrame, timelineTicks, narrationSeconds } = await import('./voiceover.ts');
  const scenes = [
    {start: 0, frames: 60, shot:{shot_number: 3, narration:'First in the cut.', broll:'Archive photo'}},
    {start: 60, frames: 90, shot:{shot_number: 1, narration:'Second in the cut.'}},
  ];
  const doc = sceneScript('Sample',scenes);
  assert.ok(doc.indexOf('Scene 3') < doc.indexOf('Scene 1'));
  assert.match(doc,/0:00.0 → 0:02.0\n\nFirst in the cut.\n\nPicture cue: Archive photo/);
  assert.equal(sceneAtFrame(scenes,59)?.shot.shot_number,3);
  assert.equal(sceneAtFrame(scenes,60)?.shot.shot_number,1);
  assert.equal(sceneAtFrame(scenes,150),undefined);
  assert.ok(timelineTicks(1800,48).length > timelineTicks(1800,12).length);
  assert.equal(narrationSeconds('one two three four five',150),2);
});


test('scene gaps distinguish export blockers from optional picture and voice', () => {
  assert.deepEqual(sceneReadiness(false, false, 'blocked'), [
    { label: 'Sources need review', blocksExport: true }, { label: 'No visual' }, { label: 'No take' },
  ]);
  assert.deepEqual(sceneReadiness(true, false, 'unchecked'), [
    { label: 'Sources not checked' }, { label: 'No take' },
  ]);
  assert.deepEqual(sceneReadiness(true, true, 'ok'), []);
});
