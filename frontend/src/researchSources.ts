export const researchSourceLabel = (source: string): string => {
  switch (source) {
    case 'press-release': return 'RBI press release';
    case 'notification': return 'RBI notification';
    case 'sebi-press-release': return 'SEBI press release';
    case 'sebi-circular': return 'SEBI circular';
    case 'isro-update': return 'ISRO update';
    default: return 'Publisher not identified';
  }
};

/** Fail closed for unexpected URLs, with an exact host check bound to the lead's publisher. */
export function officialResearchLink(source: string, value: string): string | undefined {
  const domain = source === 'press-release' || source === 'notification' ? 'rbi.org.in'
    : source === 'sebi-press-release' || source === 'sebi-circular' ? 'sebi.gov.in'
    : source === 'isro-update' ? 'isro.gov.in' : undefined;
  if (!domain) return undefined;
  try {
    const url = new URL(value);
    if (url.protocol === 'https:' && [domain, 'www.' + domain].includes(url.hostname) && !url.username && !url.password && !url.port) return url.href;
  } catch { /* malformed URL */ }
  return undefined;
}
