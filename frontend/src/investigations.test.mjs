import test from 'node:test';
import assert from 'node:assert/strict';
import { investigationNotes, investigationProjectTitle } from './investigations.ts';

test('historical notes keep dates and primary records separate from disputed details', () => {
  const notes = investigationNotes('history', '  Apollo 11  ', ['July 1969']);
  assert.match(notes, /^# Historical investigation: Apollo 11/);
  assert.match(notes, /## Documented timeline\n\nJuly 1969/);
  assert.match(notes, /## Disputed details/);
  assert.doesNotMatch(notes, /Where the claim came from/);
});

test('a theory export labels the claim as unsettled and includes counterevidence', () => {
  const notes = investigationNotes('theories', 'Why is the flag rippled?', ['', 'Some observers alleged wind.', 'The crew described a support rod.']);
  assert.match(notes, /not an established fact/);
  assert.match(notes, /## Contrary evidence\n\nThe crew described a support rod/);
  assert.match(notes, /## Alternative explanations/);
  assert.doesNotMatch(notes, /## Documented timeline/);
});

test('project handoff transfers the title only and keeps theory titles visibly conditional', () => {
  assert.equal(investigationProjectTitle('history', '  Apollo   11 '), 'Apollo 11');
  assert.equal(investigationProjectTitle('theories', ' Why the flag looks rippled '), 'Theory check: Why the flag looks rippled');
  assert.equal(investigationProjectTitle('theories', '   '), '');
  assert.equal(investigationProjectTitle('theories', 'x'.repeat(210)).length, 200);
});
