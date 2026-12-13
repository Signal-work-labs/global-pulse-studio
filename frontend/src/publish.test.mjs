import test from 'node:test';
import assert from 'node:assert/strict';
import { cleanHashtags, postCopy, suggestedTags, videoIssue } from './publish.ts';

test('short-form preflight checks the real preview dimensions and duration', () => {
  assert.equal(videoIssue({width:1080,height:1920,duration:45.5}), '');
  assert.match(videoIssue({width:1920,height:1080,duration:45.5}), /vertical/);
  assert.match(videoIssue({width:0,height:0,duration:45.5}), /vertical/);
  assert.match(videoIssue({width:1080,height:1920,duration:181}), /3 minutes/);
  assert.match(videoIssue({width:1080,height:1920,duration:Infinity}), /duration/);
});

test('platform tags are relevant, deduplicated, and accommodate Hindi', () => {
  assert.match(suggestedTags('Why Apollo 11’s flag looked like it waved', 'youtube'), /#Apollo11.*#Shorts/);
  assert.doesNotMatch(suggestedTags('Apollo 11', 'instagram'), /#Shorts/);
  assert.deepEqual(cleanHashtags('#India india #भारत, #space! #SpaceHistory'), ['#India','#भारत','#SpaceHistory']);
});

test('post copy includes credits and only the selected narration notice', () => {
  assert.equal(postCopy('A video.', 'NASA: example', ['#Space'], true),
    'A video.\n\nNASA: example\n\nNarration: AI-generated voice.\n\n#Space');
  assert.equal(postCopy('A video.', '', [], false), 'A video.');
});

test('widescreen uses the long-form YouTube path without short-form tags', () => {
  const wide = {width:1920, height:1080, duration:601};
  assert.equal(videoIssue(wide, 'youtube-long'), '');
  assert.match(videoIssue(wide, 'instagram'), /vertical/);
  assert.match(videoIssue({width:1080,height:1920,duration:60}, 'youtube-long'), /widescreen/);
  assert.doesNotMatch(suggestedTags('Apollo 11', 'youtube-long'), /#Shorts/);
});
