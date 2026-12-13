export type Platform = 'youtube' | 'youtube-long' | 'instagram';

export const destinations = {
  youtube: { label: 'YouTube Shorts', action: 'Open YouTube Studio', url: 'https://studio.youtube.com/',
    tip: 'Choose Create → Upload videos. Paste the title and description, then confirm visibility in Studio.' },
  'youtube-long': { label: 'YouTube long-form', action: 'Open YouTube Studio', url: 'https://studio.youtube.com/',
    tip: 'Choose Create → Upload videos. Paste the title and description, then confirm visibility in Studio.' },
  instagram: { label: 'Instagram Reels', action: 'Open Instagram', url: 'https://www.instagram.com/',
    tip: 'Choose Create and select the MP4. Paste the caption and check the cover before sharing.' },
} as const;

const tagsFor = (title: string): string[] => {
  const subjects = [
    [/\bapollo\s*11\b/i, ['Apollo11', 'SpaceHistory']],
    [/\b(isro|chandrayaan|gaganyaan)\b/i, ['ISRO', 'Space']],
    [/\b(sagarmala|indian ports)\b/i, ['Sagarmala', 'IndianInfrastructure']],
    [/\bimap\b/i, ['IMAP', 'SpaceScience']],
  ] as const;
  return [...(subjects.find(([pattern]) => pattern.test(title))?.[1] ?? []), 'Explainer'];
};

export const suggestedTags = (title: string, platform: Platform) =>
  [...tagsFor(title), ...(platform === 'youtube' ? ['Shorts'] : [])].map(t => '#' + t).join(' ');

export function cleanHashtags(input: string): string[] {
  const seen = new Set<string>();
  return input.normalize('NFC').split(/[\s,]+/u).flatMap(part => {
    const tag = part.replace(/^#+/, '');
    if (!/^(?=.*[\p{L}\p{N}])[\p{L}\p{M}\p{N}_]{1,50}$/u.test(tag) || seen.has(tag.toLowerCase())) return [];
    seen.add(tag.toLowerCase());
    return ['#' + tag];
  });
}

export function postCopy(description: string, credits: string, tags: string[], aiNarration: boolean) {
  return [description.trim(), credits.trim(), aiNarration ? 'Narration: AI-generated voice.' : '', tags.join(' ')]
    .filter(Boolean).join('\n\n');
}

type VideoMeta = { width: number; height: number; duration: number };

export function videoFormat(meta: VideoMeta) {
  const ratio = meta.width / meta.height;
  if (!Number.isFinite(ratio)) return;
  if (Math.abs(ratio / (16 / 9) - 1) <= 0.02) return 'long';
  if (Math.abs(ratio / (9 / 16) - 1) <= 0.02) return 'short';
}

export function videoIssue(meta: VideoMeta | null, platform: Platform = 'youtube') {
  if (!meta) return 'Preview the MP4 before continuing.';
  if (!Number.isFinite(meta.duration) || meta.duration <= 0) return 'This MP4 has no readable duration.';
  const widescreen = platform === 'youtube-long';
  if (videoFormat(meta) !== (widescreen ? 'long' : 'short'))
    return widescreen ? 'Use a 16:9 widescreen video, such as 1920 × 1080.'
      : 'Use a 9:16 vertical video, such as 1080 × 1920.';
  // This is the app's short-form workflow limit. Do not impose it on widescreen uploads.
  if (!widescreen && meta.duration > 180.1)
    return 'Choose a video no longer than 3 minutes for this short-form workflow.';
  return '';
}
