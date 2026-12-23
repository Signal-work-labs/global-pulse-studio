import test from 'node:test';
import assert from 'node:assert/strict';
import { changedSourceIds, countTrust, lineTrust, nextLine } from './trust.ts';

test('known corrections reopen supported lines without changing unrelated lines', () => {
  const beat = { kind: 'fact', narration: 'A fact.', citations: ['S1'], support: { verdict: 'supported' } };
  const script = { sources: [{ id: 'S1', watch: { status: 'changed' } }, { id: 'S2', watch: { status: 'unreachable' } }],
    content: { acts: [{ beats: [beat, { ...beat, citations: ['S2'] }] }] } };
  assert.equal(lineTrust(beat, changedSourceIds(script.sources)).label, 'Source changed');
  assert.deepEqual(countTrust(script), { 'Source changed': 1, Supported: 1 });
  assert.equal(nextLine(script, null), '0-0');
  assert.equal(nextLine(script, null, 'Source changed'), '0-0');
  assert.equal(lineTrust({ ...beat, support: { verdict: 'contradicted' } }, changedSourceIds(script.sources)).label, 'Contradicted');
});
