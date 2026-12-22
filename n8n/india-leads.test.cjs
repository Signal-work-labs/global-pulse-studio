const test=require('node:test'),a=require('node:assert/strict'),f=require('./india-leads.cjs'),w=require('./india-editorial-digest.json');
test('two publisher formats and safe URLs',()=>{
 const link='https://www.sebi.gov.in/legal/circulars/dec-2026/advertisement-code_106360.html';
 const item='<item><title>Common Advertisement Code</title><pubDate>18 Dec, 2026 +0530</pubDate><link>'+link+'</link></item>';
 const row='<tr><td>December 04, 2026</td><td><a href="Test_NVS_03.html">Update on NVS-03</a></td></tr>';
 const rss='<rss><channel>'+item+item+item.replace('www.sebi.gov.in','evil.test')+'</channel></rss>';
 a.deepEqual(f(rss,'<table>'+row+'</table>','2026-12-22').map(x=>x.source),['sebi-circular','isro-update']);
 a.equal(f(rss,'<table>'+row+'</table>','2027-03-22').length,0);
 a.equal(f('<!--<!ENTITY--> '+rss,'<table>'+row.replace('December 04','February 30')+'</table>','2026-12-22').length,0);
});
test('template disabled and manual or test cannot send',()=>{
 const out=w.nodes.find(n=>n.name==='Send to private Studio inbox');
 a.equal(w.active,false); a.equal(out.disabled,true); a.equal(out.credentials,undefined);
 const code=w.nodes.find(n=>n.name==='Scheduled leads only').parameters.jsCode;
 const run=(isExecuted,mode)=>new Function('$','$execution','$input',code)(()=>({isExecuted}),{mode},{first:()=>({json:{leads:[{}]}}),all:()=>[1]});
 a.deepEqual(run(false,'production'),[]); a.deepEqual(run(true,'test'),[]); a.deepEqual(run(true,'production'),[1]);
});
