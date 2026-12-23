import test from 'node:test';
import assert from 'node:assert/strict';
import {parseCaptionGuide, exportCaptionGuide, captionSeconds, validCaptionText} from './captions.ts';
import {kitCaptionGuide, kitVideo} from './voiceover.ts';
const guide = '1\n00:00:00,000 --> 00:00:01,250\nयह एक परीक्षण है।\n\n2\n00:00:01,250 --> 00:00:03,000\nA second caption.\n';
test('review preserves the exact cue timings, order and Hindi text', () => {
  const cues = parseCaptionGuide('\uFEFF' + guide.replace(/\n/g, '\r\n'));
  assert.equal(captionSeconds(cues[1].start), 1.25);
  assert.equal(exportCaptionGuide(cues, {}), guide);
  const corrected = exportCaptionGuide(cues, {2: 'The actual words.\nSecond line.'});
  assert.equal(parseCaptionGuide(corrected)[0].text, 'यह एक परीक्षण है।');
  assert.deepEqual(parseCaptionGuide(corrected).map(({start,end}) => ({start,end})), cues.map(({start,end})=>({start,end})));
  assert.equal(parseCaptionGuide(corrected)[1].text, 'The actual words.\nSecond line.');
});
test('reject malformed, blank, overlapping and duplicate caption cues', () => {
  for (const x of ['', '1\n00:00:60,000 --> 00:00:61,000\nBad', guide.replace('00:00:01,250 --> 00:00:03,000','00:00:01,000 --> 00:00:03,000'), guide.replace('\n\n2\n','\n\n1\n')]) assert.throws(()=>parseCaptionGuide(x));
  for (const x of ['', 'a\n\nb', 'a\u0000b', 'a'.repeat(2001)]) {
    assert.equal(validCaptionText(x), false);
    assert.throws(()=>exportCaptionGuide(parseCaptionGuide(guide), {1:x}));
  }
});
function zipEntry(name, data, method=0, flags=0) {
  const file=new TextEncoder().encode(name), bytes=typeof data==='string'?new TextEncoder().encode(data):data;
  const head=new DataView(new ArrayBuffer(30));
  head.setUint32(0,0x04034b50,true); head.setUint16(6,flags,true); head.setUint16(8,method,true);
  head.setUint32(18,bytes.length,true); head.setUint32(22,bytes.length,true); head.setUint16(26,file.length,true);
  return [head.buffer,file,bytes];
}
test('reads only the bounded stored caption entry after the MP4 and other entries', async()=>{
  const zip=new Blob([...zipEntry('narrated-short.mp4',new Uint8Array([1,2,3])),...zipEntry('recording-script.txt','dummy',8),...zipEntry('caption-guide.srt',guide)]);
  assert.equal(await kitCaptionGuide(zip), guide);
  assert.equal((await kitVideo(zip,'short')).size,3);
  for (const parts of [zipEntry('different.srt',guide),zipEntry('../caption-guide.srt',guide),zipEntry('caption-guide.srt',guide,8),zipEntry('caption-guide.srt',guide,0,1),zipEntry('caption-guide.srt','a'.repeat(512*1024+1)),zipEntry('caption-guide.srt',new Uint8Array([255]))]) {
    await assert.rejects(kitCaptionGuide(new Blob(parts)));
  }
});
