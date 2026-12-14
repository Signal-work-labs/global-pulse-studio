import React from 'react';
import { Ext } from '../ui';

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

export const IndiaResearch: React.FC = () => (
  <details className="border-t border-line pt-3">
    <summary className="font-semibold text-sm min-h-[32px]">India source desk</summary>
    <p className="meta">Find the original record, then add the specific document URL above. Two outlets repeating one announcement aren’t two independent sources.</p>
    <ul className="my-2 divide-y divide-line text-sm">
      {guides.map(([name, link, use]) => <li className="py-2" key={link}><Ext href={link}>{name}</Ext><p className="meta">{use}</p></li>)}
    </ul>
  </details>
);
