import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fitCheckedLines, estimatedSeconds, clockLabel } from './contentDesk.ts';

const line = (id, count, eligible = true) => ({id, eligible, narration:Array(count).fill('word').join(' '), act:'Fixture',sources:[]});
test('content editions use only checked lines in source order and stop at timing limit', () => {
  const lines = [line(0,60),line(1,10,false),line(2,70),line(3,4),line(4,2)];
  assert.deepEqual(fitCheckedLines(lines,60),[0,2]);
  assert.deepEqual(fitCheckedLines(lines,900),[0,2,3,4]);
  assert.deepEqual(fitCheckedLines([line(0,131),line(1,10)],60),[]);
  assert.deepEqual(fitCheckedLines([line(0,10,false)],60),[]);
});
test('spoken duration estimate handles whitespace and matches backend rounding', () => {
  assert.equal(estimatedSeconds([line(0,130)]),60);
  assert.equal(estimatedSeconds([{...line(0,1),narration:'  first    second\nthird  '}]),2);
  assert.equal(clockLabel(60),'1:00');
});
