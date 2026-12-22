// Pure formatter used by the inactive n8n template; no fetch and no bearer.
module.exports = function leads(xml, html, today) {
  const text = v => v.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g,'$1').replace(/<[^>]*>/g,' ')
    .replace(/&amp;/g,'&').replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/\s+/g,' ').trim().slice(0,300);
  const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const date = (y,m,d) => {
    const v=new Date(Date.UTC(+y,m,+d));
    return v.getUTCFullYear()===+y && v.getUTCMonth()===m && v.getUTCDate()===+d?v.toISOString().slice(0,10):null;
  };
  const out = [], seen = new Set();
  const cutoff=new Date(new Date(today+'T00:00:00Z').getTime()-35*86400000).toISOString().slice(0,10);
  const add = (title,url,source,publisher_date) => {
    if (!title || /[<>]/.test(title) || !publisher_date || publisher_date>today || publisher_date<cutoff || seen.has(url)) return;
    seen.add(url); out.push({title,url,source,publisher_date});
  };
  if (typeof xml==='string' && xml.length<=65536 && /^\s*(?:<\?xml[^>]*>\s*)?<rss\b/i.test(xml) && !/<!DOCTYPE|<!ENTITY/i.test(xml)) {
    for(const item of (xml.match(/<item\b[^>]*>[\s\S]*?<\/item>/gi)||[]).slice(0,40)){
      const get=k=>text(item.match(new RegExp('<'+k+'(?:\\s[^>]*)?>([\\s\\S]*?)</'+k+'>','i'))?.[1]||'');
      const url=get('link'), title=get('title'), m=get('pubDate').match(/^(\d{1,2}) ([A-Z][a-z]{2}), (20\d{2}) [+-]\d{4}$/);
      const kind=url.match(/^https:\/\/www\.sebi\.gov\.in\/(media-and-notifications\/press-releases|legal\/circulars)\/[a-z]{3}-20\d{2}\/[a-z0-9-]+_\d+\.html$/);
      if(kind&&m&&/cautionary notice|investor protection|unregulated platforms|advertisement code|investor disclosure|mutual fund|investor grievance/i.test(title))
        add(title,url,kind[1].startsWith('legal')?'sebi-circular':'sebi-press-release',date(m[3],months.indexOf(m[2]),m[1]));
    }
  }
  if(typeof html==='string' && html.length<=2097152 && /<table\b/i.test(html)) {
    for(const row of (html.match(/<tr\b[^>]*>[\s\S]*?<\/tr>/gi)||[]).slice(0,75)){
      const cells=[...row.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)];
      if(cells.length!==2)continue;
      const m=text(cells[0][1]).match(/^([A-Z][a-z]+) (\d{1,2}),\s*(20\d{2})$/);
      const a=cells[1][1].match(/<a\b[^>]*\bhref\s*=\s*["']([A-Za-z0-9_-]+\.html)["'][^>]*>([\s\S]*?)<\/a>/i);
      const title=a?text(a[2]):'';
      if(m&&a&&!/^(archives|index|press)\.html$/i.test(a[1])&&/NVS-03|NavIC|SAR data|Aditya-L1|Gaganyaan/i.test(title)&&/update|test|data|restor|reveal|operat|deploy|placed/i.test(title))
        add(title,'https://www.isro.gov.in/ISRO_EN/'+a[1],'isro-update',date(m[3],months.indexOf(m[1].slice(0,3)),m[2]));
    }
  }
  const counts={};
  return out.sort((a,b)=>b.publisher_date.localeCompare(a.publisher_date)).filter(r=>{
    const family=r.source.split('-')[0];
    return (counts[family]=(counts[family]||0)+1)<=2;
  }).slice(0,4);
};
