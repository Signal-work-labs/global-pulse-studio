import test from 'node:test';
import assert from 'node:assert/strict';
import { monoWav } from './voiceover.ts';
import { measureTake, levelAdvice } from './takeLevels.ts';
const rate = 24000;
const make = (seconds, fn) => {
  const a = Float32Array.from({ length: Math.round(seconds * rate) }, (_, i) => fn(i / rate));
  return measureTake(monoWav([a], rate));
};
const tone = (t, amplitude = .25) => Math.sin(2 * Math.PI * 200 * t) * amplitude;
test('normal spoken-range level has no warning on sustained sample tone', () => {
  const x = make(2, t => tone(t));
  assert.ok(Math.abs(x.peakDb + 12.04) < .02);
  assert.equal(x.quietFraction, 0);
  assert.deepEqual(levelAdvice(x), []);
});
test('zero samples report no signal instead of plausible quality', () => {
  const x = make(1, () => 0);
  assert.equal(x.peakDb, null);
  assert.equal(x.quietFraction, 1);
  assert.match(levelAdvice(x)[0], /No audible signal/);
});
test('low signal and near-limit peaks are detected separately', () => {
  assert.match(levelAdvice(make(1, t => tone(t, .01)))[0], /very low/);
  assert.match(levelAdvice(make(1, t => tone(t, 1)))[0], /digital limit/);
});
test('quiet ends suggest optional trimming, never automatically trim', () => {
  const x = make(4, t => t >= 1.2 && t < 2.8 ? tone(t) : 0);
  assert.equal(x.leadingQuiet, 1.2);
  assert.equal(x.trailingQuiet, 1.2);
  assert.match(levelAdvice(x)[0], /1.2 s at the start and 1.2 s at the end/);
});
test('mostly quiet take is flagged even with a brief loud region', () => {
  const x = make(5, t => t >= 2 && t < 2.2 ? tone(t) : 0);
  assert.ok(x.quietFraction > .9);
  assert.match(levelAdvice(x)[0], /Most of this take/);
});
test('partial final windows are weighted by actual sample count', () => {
  const x = make(.25, t => t < .2 ? tone(t) : 0);
  assert.equal(x.quietFraction, .2);
  assert.equal(x.trailingQuiet, .05);
});
test('reject empty, malformed and wrong-rate preview rather than report success', () => {
  assert.throws(() => measureTake(new ArrayBuffer(40)));
  assert.throws(() => measureTake(monoWav([new Float32Array(0)], rate)));
  assert.throws(() => measureTake(monoWav([new Float32Array(2)], 48000)));
});
