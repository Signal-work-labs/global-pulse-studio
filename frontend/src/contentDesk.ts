export const formats = ['documentary', 'short', 'reel'] as const;
export type Format = typeof formats[number];
export const formatName: Record<Format, string> = { documentary: 'YouTube documentary', short: 'YouTube Short', reel: 'Instagram Reel' };
export const limits: Record<Format, number> = { documentary: 900, short: 60, reel: 60 };
export type Stage = 'idea' | 'draft' | 'ready' | 'published';
export const stageName: Record<Stage, string> = { idea: 'Idea', draft: 'Draft', ready: 'Review recorded', published: 'Published (manual)' };
export interface Playbook { revision: number; audience: string; tone: string; hooks: string; language: 'en' | 'hi' }
export interface Metrics { observed_on: string; views: number; likes: number | null; comments: number | null; retention: number | null; takeaway: string }
export interface Line { id: number; act: string; narration: string; eligible: boolean; sources: {id: string; title: string; url: string | null}[] }
export interface EditionInput {
  revision: number; title: string; notes: string; stage: Stage; planned_on: string | null; published_on: string | null;
  metrics: Metrics | null; line_ids: number[]; script_token: string | null; reviewed: boolean;
}
export interface Edition extends Omit<EditionInput, 'reviewed'> { stale: boolean; lines: Line[]; language: string; estimated_seconds: number }
export interface DeskProject { id: string; title: string; language: string }
export interface Entry { project_id: string; format: Format; title: string; stage: Stage; planned_on: string | null; published_on: string | null; metrics: Metrics | null }
export interface Desk { projects: DeskProject[]; entries: Entry[] }
export interface Editions { script_token: string | null; choices: Line[]; language: string; editions: Record<Format, Edition> }
export const estimatedSeconds = (lines: Line[]) => Math.ceil(lines.reduce((n, line) => n + line.narration.trim().split(/\s+/).filter(Boolean).length, 0) * 60 / 130);
export const clockLabel = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

/** Suggest the checked prefix within the target; never skip ahead or paraphrase evidence. */
export function fitCheckedLines(lines: Line[], limit: number): number[] {
  const chosen: Line[] = [];
  for (const line of lines) {
    if (!line.eligible) continue;
    if (chosen.length >= 120 || estimatedSeconds([...chosen, line]) > limit) break;
    chosen.push(line);
  }
  return chosen.map(line => line.id);
}
