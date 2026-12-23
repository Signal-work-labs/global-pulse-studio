import test from 'node:test';
import assert from 'node:assert/strict';
import { playbackProgress } from './playbackReview.ts';
test('watching or seeking to the end is not equivalent to reviewing the full video', () => {
  assert.equal(playbackProgress(20, [[19,20]]).state, 'partial');
  assert.equal(playbackProgress(20, [[19,20]]).nextUnplayed, 0);
  assert.equal(playbackProgress(20, [[0,8],[12,20]]).percent,80);
  assert.equal(playbackProgress(20, [[0,8],[12,20]]).nextUnplayed,8);
  assert.equal(playbackProgress(20, [[12,20],[0,8],[8,12]]).state,'complete');
});
test('overlaps count only once and small rounding gaps do not trap the viewer', () => {
  assert.equal(playbackProgress(20, [[0,5],[4,8]]).percent,40);
  assert.equal(playbackProgress(20, [[0,9.98],[10,19.98]]).state,'complete');
  assert.equal(playbackProgress(20, [[0,5],[5.2,10],[10.2,20]]).state,'partial');
  assert.equal(playbackProgress(300, [[0,299]]).state,'partial');
  assert.deepEqual(playbackProgress(NaN,[[0,10]]),{state:'waiting',percent:0,nextUnplayed:0});
  assert.equal(playbackProgress(20,[[-1,0],[NaN,20],[20,21]]).state,'waiting');
});
