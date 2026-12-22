"""Generate the inactive, secret-free template. Python standard library only."""
from pathlib import Path
import json
p=Path(__file__).resolve().parent
def node(name, kind, x, parameters, version=1):
    return dict(id=name.lower().replace(' ','-'),name=name,type=f'n8n-nodes-base.{kind}',typeVersion=version,position=[x,160],parameters=parameters)
def http(url):
    return {"url":url,"options":{"timeout":10000,"redirect":{"redirect":{"followRedirects":False}},"response":{"response":{"fullResponse":True,"neverError":True,"responseFormat":"text"}}}}
raw=(p/'india-leads.cjs').read_text().replace('module.exports = function leads','const leads = function leads')
code=raw+"""
const data = name => {const r=$(name).first().json;return r.statusCode===200 ? (r.body??r.data) : null;};
const list=leads(data('Read SEBI RSS'), data('Read ISRO archive'), new Date(Date.now()+330*60000).toISOString().slice(0,10));
return [{json:{leads:list}}];
"""
nodes=[node('Manual preview','manualTrigger',0,{}),node('08 30 IST daily','scheduleTrigger',0,{"rule":{"interval":[{"field":"cronExpression","expression":"30 8 * * *"}]}},1.2),
       node('Read SEBI RSS','httpRequest',240,http('https://www.sebi.gov.in/sebirss.xml'),4.2),
       node('Read ISRO archive','httpRequest',480,http('https://www.isro.gov.in/ISRO_EN/Archives.html'),4.2),
       node('Preview editorial leads','code',720,{"jsCode":code},2),
       node('Scheduled leads only','code',960,{"jsCode":"return $('08 30 IST daily').isExecuted && $execution.mode !== 'test' && $input.first().json.leads.length ? $input.all() : [];"},2),
       node('Send to private Studio inbox','httpRequest',1200,{"method":"POST","url":"https://pulse.signalworklabs.dev/api/research-inbox/rbi/india/ingest",
         "authentication":"genericCredentialType","genericAuthType":"httpHeaderAuth","sendBody":True,"specifyBody":"json",
         "jsonBody":"={{ JSON.stringify($json) }}","options":{"timeout":10000,"redirect":{"redirect":{"followRedirects":False}}}},4.2)]
nodes[-1]['disabled']=True
for n in nodes[2:4]:
    n['onError']='continueRegularOutput'
def edge(target):
    return {"main":[[{"node":target,"type":"main","index":0}]]}
conn={nodes[i]['name']:edge(nodes[j]['name']) for i,j in [(0,2),(1,2),(2,3),(3,4),(4,5),(5,6)]}
(p/'india-editorial-digest.json').write_text(json.dumps({"name":"Studio India editorial intake (review template)","active":False,"nodes":nodes,"connections":conn,"settings":{"timezone":"Asia/Kolkata","executionOrder":"v1","executionTimeout":45,"saveManualExecutions":False,"saveDataSuccessExecution":"none"}},indent=2)+"\n")
