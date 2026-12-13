import React, { useState } from 'react';
import { Ext, saveBlob } from '../ui';

const guides = [
  ['PIB releases', 'https://www.pib.gov.in/AllRelease.aspx?lang=1&reg=3', 'Original Central Government announcements'],
  ['Lok Sabha answers', 'https://sansad.in/ls/questions/questions', 'Dated official follow-ups and implementation figures'],
  ['MoSPI', 'https://www.mospi.gov.in/press-release', 'Official GDP, inflation and survey releases'],
  ['RBI data', 'https://data.rbi.org.in/', 'Banking and monetary data'],
  ['PRS policy review', 'https://prsindia.org/policy/monthly-policy-review', 'Independent policy context; follow links to original records'],
  ['ISRO updates', 'https://www.isro.gov.in/ISRO_EN/recent_updates.html', 'Mission milestones'],
  ['IMD', 'https://mausam.imd.gov.in/', 'Forecasts and warnings'],
  ['National Archives of India', 'https://www.nationalarchives.nic.in/en/online-records-national-archives-india/abhilekh-patal', 'Historical public records and archival references'],
];

const prompts = [
  ['Question or theory', 'State a specific claim that evidence could support or contradict.'],
  ['Documented timeline', 'Event date, what happened, and the source or archive reference.'],
  ['Evidence for the claim', 'Record, author, date and page; distinguish firsthand evidence from retelling.'],
  ['Contrary evidence or other explanations', 'What evidence challenges the claim? What else could explain it?'],
  ['What remains unresolved', 'What is missing? What would change your conclusion?'],
];

export const IndiaResearch: React.FC<{ topic: string }> = ({ topic }) => {
  const [answers, setAnswers] = useState<string[]>(() => prompts.map(() => ''));
  const download = () => {
    const sections = prompts.map(([title], i) => `## ${title}\n\n${answers[i].trim() || 'Not yet documented.'}`);
    const text = [`# Historical research: ${topic.replace(/\s+/g, ' ').trim()}`, ...sections].join('\n\n');
    saveBlob(new Blob([text + '\n'], { type: 'text/markdown;charset=utf-8' }), 'historical-research.md');
  };
  return (
    <div className="space-y-2 border-t border-line pt-3">
      <details>
        <summary className="font-semibold text-sm min-h-[32px]">India source desk</summary>
        <p className="meta">Find the original record, then add the specific document URL above. Two outlets repeating one announcement aren’t two independent sources.</p>
        <ul className="my-2 divide-y divide-line text-sm">
          {guides.map(([name, link, use]) => <li className="py-2" key={link}><Ext href={link}>{name}</Ext><p className="meta">{use}</p></li>)}
        </ul>
      </details>
      <details>
        <summary className="font-semibold text-sm min-h-[32px]">Historical event worksheet</summary>
        <p className="meta">Start with records and dates. A record that repeats a theory proves it was reported, not that it happened. Download to keep your notes; the app doesn’t save this draft.</p>
        <div className="my-2 space-y-2">
          {prompts.map(([title, hint], i) => (
            <label key={title} className="block"><span className="label">{title}</span>
              <textarea className="field" rows={2} maxLength={4000} placeholder={hint} value={answers[i]}
                onChange={e => { const value = e.target.value; setAnswers(old => old.map((a, j) => i === j ? value : a)); }} />
            </label>
          ))}
          <button type="button" className="btn" disabled={!answers.some(a => a.trim())} onClick={download}>Download research notes</button>
        </div>
      </details>
    </div>
  );
};
