import test from 'node:test';
import assert from 'node:assert/strict';
import { nextRecordingScene } from './recordingDesk.ts';
test('next missing recording follows reordered cut, ignores completed and blocked scenes, and wraps', () => {
  const scenes=[{number:5,recorded:false,blocked:false},{number:3,recorded:true,blocked:false},{number:8,recorded:false,blocked:true},{number:2,recorded:false,blocked:false}];
  assert.equal(nextRecordingScene(scenes,5),2);
  assert.equal(nextRecordingScene(scenes,2),5);
  assert.equal(nextRecordingScene(scenes,3),2);
  assert.equal(nextRecordingScene(scenes.slice(0,3),5),undefined);
  assert.equal(nextRecordingScene([],5),undefined);
});
