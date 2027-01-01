import React, { useEffect, useId, useRef, useState } from 'react';
import { api } from '../api/client';
import {EditionProduction} from './EditionProduction';
import { Alert, Empty, Skeleton, saveBlob } from './ui';
import { Clock, ChevronUp, ChevronDown, ArrowRight, BookOpen } from 'lucide-react';
import { clockLabel, estimatedSeconds, fitCheckedLines, formats, formatName, limits, stageName } from '../contentDesk';
import type { Desk, DeskProject, Edition, EditionInput, Editions, Format, Metrics, Playbook, Stage } from '../contentDesk';

function Field({label, children}: {label: string; children: (id: string) => React.ReactNode}) {
  const id = useId();
  return <div className="min-w-0"><label htmlFor={id} className="label">{label}</label>{children(id)}</div>;
}
const message = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong. Try again.';
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
};
const dateLabel = (value: string) => new Date(value + 'T12:00:00').toLocaleDateString(undefined, {month:'short', day:'numeric', year:'numeric'});

function PlaybookEditor({initial, onSaved}: {initial: Playbook; onSaved: (value: Playbook) => void}) {
  const [value, setValue] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const save = async () => {
    setBusy(true); setError(''); setStatus('');
    try { const saved = await api.savePlaybook(value); setValue(saved); onSaved(saved); setStatus('Playbook saved privately.'); }
    catch (e) { setError(message(e)); } finally { setBusy(false); }
  };
  return <section className="panel space-y-4" aria-label="Editorial playbook">
    <div className="flex items-center gap-2"><BookOpen size={18} aria-hidden /><h2 className="font-semibold">Editorial playbook</h2></div>
    <p className="meta">Your reusable writing brief. It stays private and is not sent to AI.</p>
    {(['audience','tone','hooks'] as const).map(key => <Field key={key} label={{audience:'Audience', tone:'Voice & tone', hooks:'Opening hooks & editorial rules'}[key]}>{id =>
      <textarea className="field resize-y" id={id} rows={2} maxLength={1500} disabled={busy} value={value[key]} onChange={e=>setValue(v=>({...v,[key]:e.target.value}))} />
    }</Field>)}
    <Field label="Preferred language">{id=><select id={id} className="field" disabled={busy} value={value.language} onChange={e=>setValue(v=>({...v,language:e.target.value as Playbook['language']}))}><option value="en">English</option><option value="hi">Hindi</option></select>}</Field>
    {error && <Alert>{error}</Alert>}
    <button className="btn btn-primary" disabled={busy} onClick={save}>{busy?'Saving…':'Save playbook'}</button>
    <p role="status" className="meta">{status}</p>
  </section>;
}

function EditionEditor({project, format, details, initial, playbook, onSaved, onRefresh, onOpenScript, onProduction}: {
  project: DeskProject; format: Format; details: Editions; initial: Edition; playbook: Playbook;
  onSaved: (value: Edition)=>void; onRefresh: ()=>void; onOpenScript: ()=>void; onProduction: ()=>void;
}) {
  const [saved, setSaved] = useState(initial);
  const fallbackTitle = project.title.slice(0,200);
  const [title,setTitle] = useState(initial.title || fallbackTitle);
  const [notes,setNotes] = useState(initial.notes);
  const [planned,setPlanned] = useState(initial.planned_on || '');
  const [published,setPublished] = useState(initial.published_on || today());
  const [ids,setIds] = useState(initial.stale ? [] : initial.line_ids);
  const [reviewed,setReviewed] = useState(false);
  const [metrics,setMetrics] = useState<Metrics>(initial.metrics || {observed_on:today(),views:0,likes:null,comments:null,retention:null,takeaway:''});
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [status,setStatus] = useState('');
  const isPublished = saved.stage === 'published';
  const selection = isPublished ? saved.lines : ids.flatMap(id=>details.choices[id] ? [details.choices[id]] : []);
  const duration = estimatedSeconds(selection);
  const dirty = !isPublished && (title !== (saved.title || fallbackTitle) || notes !== saved.notes || planned !== (saved.planned_on || '') || JSON.stringify(ids) !== JSON.stringify(saved.line_ids));
  const canReview = !!title.trim() && selection.length > 0 && duration <= limits[format] && reviewed;
  const clearReview = () => { setReviewed(false); setStatus('Unsaved changes.'); };
  const move = (index: number, step: number) => {
    const target = index+step;
    if (target<0 || target>=ids.length) return;
    setIds(prev=>{const next=[...prev]; [next[index],next[target]]=[next[target],next[index]]; return next;});
    clearReview();
  };
  const save = async (stage: Stage, performance = false) => {
    setBusy(true); setError(''); setStatus('');
    const value: EditionInput = {
      revision: saved.revision, title: isPublished?saved.title:title, notes,
      stage, planned_on: planned || null, published_on: stage==='published'?published:null,
      metrics: performance?metrics:null, line_ids: isPublished?saved.line_ids:ids,
      script_token: isPublished?saved.script_token:(ids.length?details.script_token:null),
      reviewed,
    };
    try { const result = await api.saveDeskEdition(project.id,format,value); setSaved(result); setReviewed(false);
      setTitle(result.title || fallbackTitle); setNotes(result.notes); setPlanned(result.planned_on || '');
      setIds(result.stale?[]:result.line_ids); onSaved(result);
      setStatus(stage==='published'?'Publication record saved privately.':'Edition saved privately.');
    } catch(e) { setError(message(e)); } finally { setBusy(false); }
  };
  const download = async () => {
    setBusy(true); setError('');
    try { saveBlob(await api.exportDeskEdition(project.id,format), `pulse-${format}.txt`); setStatus('Reviewed narration and sources downloaded.'); }
    catch(e) { setError(message(e)); } finally { setBusy(false); }
  };
  const eligible = details.choices.filter(line=>line.eligible);
  return <section className="space-y-5" aria-label={formatName[format]}>
    <div className="border-b border-line pb-4 flex flex-wrap items-end justify-between gap-3">
      <div><p className="meta uppercase tracking-widest">Edition</p><h2 className="text-xl font-semibold">{formatName[format]}</h2><p className="meta">{stageName[saved.stage]}{saved.stale?' · Source changed':''}</p></div>
      <span className="flex items-center gap-2 text-sm tabular-nums"><Clock size={16} aria-hidden /> {clockLabel(duration)} / {clockLabel(limits[format])} estimated</span>
    </div>
    {saved.stale && <Alert>Source evidence or the narration changed since this edition was saved. {isPublished?'The publication is preserved as a historical record.':'Select current checked lines and review the edition again.'}</Alert>}
    {error && <Alert>{error} <button className="btn-text" onClick={onRefresh}>Reload current data</button></Alert>}
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Edition title">{id=><input id={id} className="field" maxLength={200} value={title} disabled={busy||isPublished} onChange={e=>{setTitle(e.target.value);clearReview();}}/>}</Field>
      <Field label="Planned release date">{id=><input id={id} type="date" className="field" value={planned} disabled={busy||isPublished} onChange={e=>{setPlanned(e.target.value);clearReview();}}/>}</Field>
    </div>
    <Field label="Editorial angle / production notes (not narration)">{id=><textarea id={id} rows={3} className="field resize-y" maxLength={1500} value={notes} disabled={busy||isPublished} onChange={e=>{setNotes(e.target.value);clearReview();}}/>}</Field>
    <details className="border-y border-line py-3">
      <summary className="cursor-pointer font-medium text-sm">Your playbook · {playbook.language==='hi'?'Hindi':'English'} preferred</summary>
      <dl className="mt-3 grid gap-3 sm:grid-cols-3 text-sm break-words">
        <div><dt className="meta">Audience</dt><dd className="whitespace-pre-wrap">{playbook.audience||'Not set'}</dd></div>
        <div><dt className="meta">Tone</dt><dd className="whitespace-pre-wrap">{playbook.tone||'Not set'}</dd></div>
        <div><dt className="meta">Hooks & rules</dt><dd className="whitespace-pre-wrap">{playbook.hooks||'Not set'}</dd></div>
      </dl>
    </details>
    <div className={'grid gap-5 '+(!isPublished?'xl:grid-cols-2':'')}>
      {!isPublished && <div className="min-w-0 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">Checked source lines</h3><button className="btn-text" onClick={onOpenScript}>Open Script <ArrowRight size={15}/></button></div>
        <div className="flex flex-wrap gap-2"><button className="btn" disabled={busy||ids.length!==0||!eligible.length} onClick={()=>{setIds(fitCheckedLines(eligible,limits[format]));clearReview();}}>Start with checked lines</button>{ids.length>0&&<button className="btn" disabled={busy} onClick={()=>{setIds([]);clearReview();}}>Clear selection</button>}</div>
        <p className="meta">Select checked factual narration. Unchecked, disputed, changed and ledger-only claims are left out. Edit and recheck words in Script first.</p>
        {!eligible.length?<Empty title="No eligible lines yet"><p>Write and check factual lines backed by original reports in Script.</p></Empty>:
          <div className="max-h-[28rem] overflow-y-auto border border-line rounded-md divide-y divide-line">
            {eligible.map(line=><label key={line.id} className="flex items-start gap-3 p-3 cursor-pointer hover:bg-raised">
              <input type="checkbox" className="mt-1 shrink-0" disabled={busy||(!ids.includes(line.id)&&ids.length>=120)} checked={ids.includes(line.id)} onChange={e=>{setIds(prev=>e.target.checked?[...prev,line.id]:prev.filter(i=>i!==line.id));clearReview();}}/>
              <span className="min-w-0 text-sm break-words"><span className="meta block">{line.act} · {line.sources.map(s=>s.id).join(', ')}</span>{line.narration}</span>
            </label>)}
          </div>}
      </div>}
      <div className="min-w-0 space-y-3">
        <h3 className="font-semibold">Edition script · {selection.length} lines</h3>
        <p className="meta">Independent order, shared evidence. Timing is a spoken estimate at 130 words/minute.</p>
        {!selection.length?<Empty title="No narration selected"><p>Choose the lines that tell this story in this format.</p></Empty>:
          <ol className="border border-line rounded-md divide-y divide-line max-h-[28rem] overflow-y-auto">
            {selection.map((line,index)=><li key={line.id} className="p-3 flex gap-3 items-start">
              <span className="meta tabular-nums pt-1">{index+1}.</span><div className="flex-1 min-w-0 text-sm break-words"><p>{line.narration}</p><div className="mt-1 flex flex-wrap gap-2">{line.sources.map(s=><span key={s.id}>{s.url?<a href={s.url} target="_blank" rel="noreferrer" className="link" title={s.title}>{s.id}</a>:s.id}</span>)}</div></div>
              {!isPublished&&<div className="flex flex-col shrink-0"><button className="btn-icon" disabled={busy||index===0} aria-label={`Move line ${index+1} up`} onClick={()=>move(index,-1)}><ChevronUp size={16}/></button><button className="btn-icon" disabled={busy||index===selection.length-1} aria-label={`Move line ${index+1} down`} onClick={()=>move(index,1)}><ChevronDown size={16}/></button></div>}
            </li>)}
          </ol>}
        {duration>limits[format]&&<Alert>Over the target duration. Remove lines before recording review.</Alert>}
      </div>
    </div>
    {!isPublished&&<div className="border-t border-line pt-4 space-y-3">
      <label className="flex items-start gap-3 text-sm"><input className="mt-1" type="checkbox" disabled={busy} checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/>I reviewed the full edition in order, its claims against original sources, timing and editorial context.</label>
      <div className="flex flex-wrap gap-2">
        <button className="btn" disabled={busy} onClick={()=>save(ids.length?'draft':'idea')}>Save {ids.length?'draft':'idea'}</button>
        <button className="btn btn-primary" disabled={busy||!canReview} onClick={()=>save('ready')}>Record editorial review</button>
        <button className="btn" disabled={busy||dirty||saved.stale||saved.stage!=='ready'} onClick={download}>Download script & sources</button>
        <button className="btn btn-primary" disabled={busy||dirty||saved.stale||saved.stage!=='ready'} onClick={onProduction}>Open edition video editor</button>
      </div>
      {saved.stage==='ready'&&!saved.stale&&!dirty&&<div className="border-t border-line pt-3 space-y-3">
        <p className="meta">After you actually publish elsewhere, record the date here. This will not upload anything.</p>
        <Field label="Actual publication date">{id=><input id={id} type="date" className="field max-w-xs" value={published} disabled={busy} onChange={e=>setPublished(e.target.value)}/>}</Field>
        <button className="btn" disabled={busy||!reviewed||!published} onClick={()=>save('published')}>Record publication</button>
      </div>}
    </div>}
    {isPublished&&<section className="border-t border-line pt-4 space-y-3">
      <h3 className="font-semibold">Performance review</h3><p className="meta">Published {dateLabel(saved.published_on!)} · enter a snapshot from the platform dashboard. No analytics account is connected.</p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Observed on">{id=><input id={id} type="date" min={saved.published_on||undefined} className="field" value={metrics.observed_on} disabled={busy} onChange={e=>setMetrics(m=>({...m,observed_on:e.target.value}))}/>}</Field>
        {(['views','likes','comments','retention'] as const).map(key=><Field key={key} label={{views:'Views',likes:'Likes (optional)',comments:'Comments (optional)',retention:'Average retention % (optional)'}[key]}>{id=><input id={id} type="number" min="0" max={key==='retention'?100:1e12} step={key==='retention'?'any':1} className="field" disabled={busy} value={metrics[key]??''} onChange={e=>setMetrics(m=>({...m,[key]:e.target.value===''?(key==='views'?0:null):Number(e.target.value)}))}/>}</Field>)}
      </div>
      <Field label="What worked / what to change next time">{id=><textarea id={id} className="field" rows={3} maxLength={1500} disabled={busy} value={metrics.takeaway} onChange={e=>setMetrics(m=>({...m,takeaway:e.target.value}))}/>}</Field>
      <button className="btn btn-primary" disabled={busy||!metrics.observed_on||metrics.observed_on<(saved.published_on||'')} onClick={()=>save('published',true)}>Save performance snapshot</button>
      <button className="btn ml-2" disabled={busy||saved.stale} onClick={download}>Download script & sources</button>
    </section>}
    <p role="status" className="meta">{busy?'Working…':status}</p>
  </section>;
}

export function ContentDesk({onOpenScript,onNewProject}:{onOpenScript:(id:string)=>void;onNewProject:()=>void}) {
  const [desk,setDesk]=useState<Desk|null>(null);
  const [playbook,setPlaybook]=useState<Playbook|null>(null);
  const [projectId,setProjectId]=useState('');
  const [format,setFormat]=useState<Format>('documentary');
  const [details,setDetails]=useState<Editions|null>(null);
  const [loadedFor,setLoadedFor]=useState('');
  const currentProject=useRef(projectId);
  currentProject.current=projectId;
  const [error,setError]=useState('');
  const [detailError,setDetailError]=useState('');
  const [view,setView]=useState<'editions'|'calendar'|'playbook'>('editions');
  const [reload,setReload]=useState(0);
  const [production,setProduction]=useState(false);
  const [filter,setFilter]=useState<'all'|Stage>('all');
  const refreshDesk=()=>api.getContentDesk().then(setDesk).catch(e=>setError(message(e)));
  useEffect(()=>{
    let active=true;setError('');
    Promise.all([api.getContentDesk(),api.getPlaybook()]).then(([d,p])=>{if(active){setDesk(d);setPlaybook(p);setProjectId(old=>d.projects.some(x=>x.id===old)?old:d.projects[0]?.id||'');}}).catch(e=>{if(active)setError(message(e));});
    return()=>{active=false;};
  },[reload]);
  useEffect(()=>{
    let active=true;setDetails(null);setLoadedFor('');setDetailError('');
    if(projectId)api.getDeskEditions(projectId).then(d=>{if(active){setDetails(d);setLoadedFor(projectId);}}).catch(e=>{if(active)setDetailError(message(e));});
    return()=>{active=false;};
  },[projectId,reload]);
  const project=desk?.projects.find(p=>p.id===projectId);
  const entries=(desk?.entries||[]).filter(e=>filter==='all'||e.stage===filter).sort((a,b)=>(a.published_on||a.planned_on||'9999').localeCompare(b.published_on||b.planned_on||'9999'));
  if(production && projectId) return <EditionProduction key={projectId+format} projectId={projectId} format={format} onBack={()=>{setProduction(false);setReload(n=>n+1);}} onOpenScript={()=>onOpenScript(projectId)}/>;
  return <div className="space-y-6">
    <header className="border-b border-line pb-5">
      <p className="meta uppercase tracking-widest mb-2">Newsroom / editorial planning</p>
      <h1 className="text-3xl sm:text-4xl" style={{fontFamily:'Georgia, serif'}}>Content Desk</h1>
      <p className="mt-2 text-muted max-w-2xl">One researched story, distinct editions. Plan releases and learn what works, without sending anything to a platform.</p>
    </header>
    <nav aria-label="Content Desk views" className="flex flex-wrap gap-2 border-b border-line pb-3">
      {(['editions','calendar','playbook'] as const).map(v=><button key={v} className={'btn '+(view===v?'btn-primary':'')} aria-current={view===v?'page':undefined} onClick={()=>setView(v)}>{{editions:'Story editions',calendar:'Calendar & performance',playbook:'Editorial playbook'}[v]}</button>)}
    </nav>
    {error&&<Alert>{error} <button className="btn-text" onClick={()=>setReload(n=>n+1)}>Try again</button></Alert>}
    {!desk||!playbook?<Skeleton label="Loading private content desk"/>:view==='playbook'?<div className="max-w-2xl"><PlaybookEditor key={reload} initial={playbook} onSaved={setPlaybook}/></div>:view==='calendar'?
      <section className="space-y-4" aria-label="Editorial calendar">
        <div className="flex flex-wrap items-end justify-between gap-3"><div><h2 className="font-semibold text-xl">Release schedule</h2><p className="meta">Review recorded is not final-video approval. Recheck current source evidence before export.</p></div><Field label="Filter status">{id=><select id={id} className="field" value={filter} onChange={e=>setFilter(e.target.value as typeof filter)}><option value="all">All editions</option>{Object.entries(stageName).map(([k,v])=><option value={k} key={k}>{v}</option>)}</select>}</Field></div>
        {!entries.length?<Empty title="No editions here"><p>Save a story idea or a draft to add it to the schedule.</p><button className="btn" onClick={()=>setView('editions')}>Plan a story</button></Empty>:
        <div className="border-t border-line divide-y divide-line">{entries.map(e=><article key={e.project_id+e.format} className="grid gap-2 sm:grid-cols-[8rem_1fr_auto] py-4 items-start">
          <p className="text-sm font-medium tabular-nums">{e.published_on?dateLabel(e.published_on):e.planned_on?dateLabel(e.planned_on):'Unscheduled'}</p>
          <div className="min-w-0 break-words"><p className="font-medium">{e.title||desk.projects.find(p=>p.id===e.project_id)?.title}</p><p className="meta">{formatName[e.format]} · {stageName[e.stage]}</p>{e.metrics&&<p className="text-sm mt-2">{e.metrics.views.toLocaleString()} views{e.metrics.retention!==null?` · ${e.metrics.retention}% retention`:''} · as of {dateLabel(e.metrics.observed_on)}{e.metrics.takeaway&&<span className="block meta mt-1 whitespace-pre-wrap">{e.metrics.takeaway}</span>}</p>}</div>
          <button className="btn" aria-label={'Open '+formatName[e.format]+': '+(e.title||desk.projects.find(p=>p.id===e.project_id)?.title||'Untitled')} onClick={()=>{setProjectId(e.project_id);setFormat(e.format);setView('editions');}}>Open edition <ArrowRight size={15}/></button>
        </article>)}</div>}
      </section>:!desk.projects.length?<Empty title="No private projects yet"><p>Start a new research project. The Content Desk is only for projects you own, including in shared workspaces.</p><button className="btn btn-primary" onClick={onNewProject}>New project</button></Empty>:
      <div className="grid lg:grid-cols-[minmax(12rem,16rem)_minmax(0,1fr)] gap-6">
        <aside className="space-y-4 min-w-0">
          <Field label="Story">{id=><select id={id} value={projectId} className="field" onChange={e=>setProjectId(e.target.value)}>{desk.projects.map(p=><option key={p.id} value={p.id}>{p.title}</option>)}</select>}</Field>
          <div className="border-t border-line pt-3 space-y-1">{formats.map(f=><button key={f} aria-current={format===f?'page':undefined} className={'w-full text-left p-3 rounded-md border '+(format===f?'border-accent bg-raised':'border-transparent hover:bg-raised')} onClick={()=>setFormat(f)}><span className="block font-medium text-sm">{formatName[f]}</span><span className="meta">{details&&loadedFor===projectId?stageName[details.editions[f].stage]:'—'} · {clockLabel(limits[f])} target</span></button>)}</div>
          <p className="meta">Your edits are private. Save drafts before switching editions.</p>
        </aside>
        <div className="min-w-0">{detailError?<Alert>{detailError} <button className="btn-text" onClick={()=>setReload(n=>n+1)}>Try again</button></Alert>:details&&loadedFor===projectId&&project?<EditionEditor key={projectId+format+reload} project={project} format={format} details={details} initial={details.editions[format]} playbook={playbook} onSaved={value=>{if(currentProject.current===projectId)setDetails(old=>old?{...old,editions:{...old.editions,[format]:value}}:old);void refreshDesk();}} onRefresh={()=>setReload(n=>n+1)} onOpenScript={()=>onOpenScript(projectId)} onProduction={()=>setProduction(true)}/>:<Skeleton label="Loading story editions"/>}</div>
      </div>}
  </div>;
}
