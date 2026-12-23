import { test } from 'node:test';
import assert from 'node:assert/strict';
import { reviewGaps, finalCutReady } from './finalReview.ts';

const complete = { number: 1, sourceBlocked: false, hasVisual: true, credit: 'Source name', hasTake: true };
const checks = { listen: true, captions: true, rights: true };

test('final cut requires actual playback and all current human confirmations', () => {
  const gaps = reviewGaps([complete]);
  assert.equal(finalCutReady(gaps, 'waiting', checks), false);
  assert.equal(finalCutReady(gaps, 'error', checks), false);
  assert.equal(finalCutReady(gaps, 'partial', checks), false);
  assert.equal(finalCutReady(gaps, 'complete', { ...checks, captions: false }), false);
  assert.equal(finalCutReady(gaps, 'complete', {}), false);
  assert.equal(finalCutReady(gaps, 'complete', checks), true);
});

test('missing facts, picture or credit block only final handoff; intentional silence can be reviewed', () => {
  for (const bad of [{sourceBlocked:true}, {hasVisual:false}, {credit:'   '}])
    assert.equal(finalCutReady(reviewGaps([{ ...complete, ...bad }]), 'complete', checks), false);
  const gaps = reviewGaps([{ ...complete, hasTake:false }]);
  assert.deepEqual(gaps.takes, [1]);
  assert.equal(finalCutReady(gaps, 'complete', checks), true);
});
