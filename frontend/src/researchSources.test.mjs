import { test } from 'node:test';
import assert from 'node:assert/strict';
import { officialResearchLink, researchSourceLabel } from './researchSources.ts';

test('identifies each source and only links to its official publisher', () => {
  assert.equal(researchSourceLabel('sebi-circular'), 'SEBI circular');
  assert.equal(researchSourceLabel('isro-update'), 'ISRO update');
  assert.equal(researchSourceLabel('notification'), 'RBI notification');
  assert.equal(researchSourceLabel('unknown'), 'Publisher not identified');
  assert.equal(officialResearchLink('isro-update', 'https://www.isro.gov.in/launch.html'), 'https://www.isro.gov.in/launch.html');
  assert.equal(officialResearchLink('sebi-press-release', 'https://sebi.gov.in/news.html'), 'https://sebi.gov.in/news.html');
  assert.equal(officialResearchLink('notification', 'https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=1'), 'https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=1');
  for (const unsafe of ['http://sebi.gov.in/', 'https://sebi.gov.in.example.com/', 'https://sebi.gov.in@elsewhere.test/', 'https://bob@sebi.gov.in/', 'https://isro.gov.in/other', 'https://sebi.gov.in:444/', 'javascript:alert(1)']) {
    assert.equal(officialResearchLink('sebi-circular', unsafe), undefined);
  }
  assert.equal(officialResearchLink('unknown', 'https://www.rbi.org.in/'), undefined);
});
