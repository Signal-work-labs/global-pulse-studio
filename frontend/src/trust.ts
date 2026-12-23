import type { NarrationScript, ScriptBeat, ScriptSource, SupportVerdictType } from './types';

export type Tone = 'ok' | 'warn' | 'bad' | 'none';

/** The writer's marker for a sentence it had no source for (scriptwriter.NEEDS_SOURCE). */
export const NEEDS_SOURCE = '[NEEDS SOURCE]';
export interface Trust { label: string; tone: Tone; }

/** One vocabulary for "does a source back this?", used on claims and script lines alike. */
export const VERDICTS: Record<SupportVerdictType, Trust> = {
  supported: { label: 'Supported', tone: 'ok' },
  partly_supported: { label: 'Weak', tone: 'warn' },
  contradicted: { label: 'Contradicted', tone: 'bad' },
  not_addressed: { label: 'Needs source', tone: 'bad' },
  unverifiable: { label: 'Needs source', tone: 'bad' },
  not_checked: { label: 'Not checked', tone: 'none' },
};

/** A line with a valid citation is still "Not checked" until its source has been compared with it. */
export const changedSourceIds = (sources: readonly ScriptSource[] = []) =>
  new Set(sources.filter(s => s.watch?.status === 'changed' || s.watch?.status === 'gone').map(s => s.id));
export const hasChangedSource = (beat: ScriptBeat, changed: ReadonlySet<string>) =>
  beat.citations?.some(id => changed.has(id)) ?? false;

export const lineTrust = (beat: ScriptBeat, changed: ReadonlySet<string> = new Set()): Trust | null => {
  if (beat.support?.verdict === 'contradicted') return VERDICTS.contradicted;
  if (hasChangedSource(beat, changed)) return { label: 'Source changed', tone: 'warn' };
  if (beat.issues?.length) return VERDICTS.not_addressed;
  if (beat.kind !== 'fact') return null;
  if (!beat.citations?.length) return VERDICTS.not_addressed;
  return VERDICTS[beat.support?.verdict ?? 'not_checked'] ?? VERDICTS.not_checked;
};

/** Plain-language meaning of every label above. */
export const MEANINGS: [string, string][] = [
  ['Supported', 'A report we cite says this. It does not prove the fact is true.'],
  ['Weak', 'A cited report backs only part of it. Reword it or find a better source.'],
  ['Needs source', 'No cited report backs it. Add a source, or say it as opinion.'],
  ['Contradicted', 'A cited report says something different. Fix it before recording.'],
  ['Source changed', 'A cited page changed or disappeared. Revisit its original evidence before recording.'],
  ['Not checked', 'Nobody has compared it with its source yet.'],
];

/** Key ("act-line") of the next line after `from` that needs attention, wrapping round; or the next with one label. */
export const nextLine = (script: NarrationScript, from: string | null, label?: string): string | null => {
  const changed = changedSourceIds(script.sources);
  const lines = script.content.acts.flatMap((act, a) => act.beats.map((beat, b) => ({ key: `${a}-${b}`, trust: lineTrust(beat, changed) })));
  const start = lines.findIndex((l) => l.key === from) + 1;
  return [...lines.slice(start), ...lines.slice(0, start)]
    .find((l) => l.key !== from && l.trust && (label ? l.trust.label === label : l.trust.tone !== 'ok'))?.key ?? null;
};

export const countTrust = (script: NarrationScript): Record<string, number> => {
  const counts: Record<string, number> = {};
  const changed = changedSourceIds(script.sources);
  for (const act of script.content.acts)
    for (const beat of act.beats) {
      const t = lineTrust(beat, changed);
      if (t) counts[t.label] = (counts[t.label] || 0) + 1;
    }
  return counts;
};
