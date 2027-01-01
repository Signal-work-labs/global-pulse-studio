import React,{useEffect,useState} from 'react';
import {api} from '../api/client';
import {formatName,type Format} from '../contentDesk';
import {Alert,Skeleton,saveBlob} from './ui';
import {VoiceoverTimeline} from './script/VoiceoverTimeline';
import type {Project,NarrationScript,ProjectProductionPackage} from '../types';

export function EditionProduction({projectId,format,onBack,onOpenScript}:{projectId:string;format:Format;onBack:()=>void;onOpenScript:()=>void}){
  const [loaded,setLoaded]=useState<{project:Project;script:NarrationScript;pkg:ProjectProductionPackage;token:string}|null>(null);
  const [error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  const [downloaded,setDownloaded]=useState(false);
  useEffect(()=>{
    let active=true;
    setLoaded(null);setError('');setDownloaded(false);
    Promise.all([api.getProject(projectId),api.getEditionProduction(projectId,format)]).then(([project,production])=>{
      const script=production.script;
      if(!active)return;
      if(script.id!==production.script_id){setError('The story script changed. Reload the edition.');return;}
      setLoaded({project:{...project,title:production.package.title,language:production.language,working_slug:project.working_slug+'-'+format},script,pkg:production.package,token:production.token});
    }).catch(e=>{if(active)setError(e instanceof Error?e.message:'Could not load edition production.');});
    return()=>{active=false;};
  },[projectId,format,retry]);
  return <div className="space-y-4">
    <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-4">
      <div><button className="btn-text" onClick={onBack}>← Back to story editions</button><h1 className="text-2xl font-semibold mt-2">{formatName[format]} production</h1><p className="meta">Independent cut, recordings and review. Shared verified story evidence and visuals.</p></div>
      <button className="btn" onClick={()=>setRetry(n=>n+1)}>Reload current edition</button>
    </header>
    {error?<Alert>{error} <button className="btn-text" onClick={()=>setRetry(n=>n+1)}>Retry</button></Alert>:!loaded?<Skeleton label="Loading reviewed edition"/>:<VoiceoverTimeline
      key={projectId+format+loaded.token} open project={loaded.project} script={loaded.script} pkg={loaded.pkg}
      edition={{format,token:loaded.token}} sceneBusy={false} onStageVisual={onOpenScript} onUploadVisual={onOpenScript}
      onScript={onOpenScript} onCutChange={()=>setDownloaded(false)} onPublish={video=>{saveBlob(video,video.name);setDownloaded(true);}}/>}
    {downloaded&&<div role="status" className="panel"><p className="font-medium">Reviewed video downloaded.</p><p className="meta">Upload it manually to your platform with the downloaded credits and captions. Record actual publication back in Content Desk. Nothing was uploaded.</p></div>}
  </div>;
}
