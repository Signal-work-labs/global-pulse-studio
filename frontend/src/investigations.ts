export type InvestigationMode = 'history' | 'theories';

export const investigationModes = [
  { id: 'history', label: 'Historical events' },
  { id: 'theories', label: 'Conspiracy theories' },
] as const;

export const investigationGuides = {
  history: {
    title: 'Reconstruct an event',
    subject: 'Historical event',
    placeholder: 'Apollo 11 moon landing, July 1969',
    intro: 'Build a dated account from original records. Mark where sources disagree and where the record goes quiet.',
    fields: [
      ['Documented timeline', 'Date, event, source and page or timestamp.'],
      ['Primary sources', 'Archive reference, publication date, author and relevant passage.'],
      ['Disputed details', 'Where do the records disagree? Which account is closer to the event?'],
      ['Open questions', 'What can’t you establish from the available record?'],
    ],
  },
  theories: {
    title: 'Test a specific claim',
    subject: 'Claim or question',
    placeholder: 'Did wind make the Apollo 11 flag look like it was waving?',
    intro: 'Treat the theory as a question, not a conclusion. A document repeating a claim shows that it was reported, not that it happened.',
    fields: [
      ['Where the claim came from', 'Record the earliest version you can trace. Note the author, date and exact wording.'],
      ['Evidence cited in support', 'What is the strongest piece of evidence? What does it actually show?'],
      ['Contrary evidence', 'What primary records, physical evidence, or independent accounts challenge the claim?'],
      ['Alternative explanations', 'What else fits the evidence? Compare explanations without guessing at motives.'],
      ['What remains unresolved', 'What is missing, and what evidence would change your assessment?'],
    ],
  },
} as const;

export function investigationNotes(mode: InvestigationMode, topic: string, notes: string[]) {
  const guide = investigationGuides[mode];
  const subject = topic.trim().replace(/\s+/g, ' ');
  const name = mode === 'theories' ? 'Theory check' : 'Historical investigation';
  return [
    subject ? '# ' + name + ': ' + subject : '# ' + name,
    ...(mode === 'theories' ? ['Working notes: the claim is a question, not an established fact.'] : []),
    ...guide.fields.map(([label], index) => '## ' + label + '\n\n' + (notes[index]?.trim() || 'Not yet documented.')),
  ].join('\n\n') + '\n';
}

export function investigationProjectTitle(mode: InvestigationMode, topic: string) {
  const clean = topic.trim().replace(/\s+/g, ' ');
  return clean ? ((mode === 'theories' ? 'Theory check: ' : '') + clean).slice(0, 200) : '';
}
