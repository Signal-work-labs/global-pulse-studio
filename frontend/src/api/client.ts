import type { Desk, Editions, Edition, EditionInput, Format, Playbook } from '../contentDesk';
import type { ScriptBriefContext } from '../types';
import type { CutScene, VideoFormat } from '../voiceover';
import {
  DetailChecks,
  EventCluster,
  StoryMapData,
  ScanSummary,
  Source,
  SourceCreate,
  Project,
  ProjectOverview,
  Dossier,
  ScriptOutline,
  NarrativeAngleOption,
  FactCheck,
  NarrationScript,
  ScriptLine,
  PrimarySourceResults,
  Claim,
  ClaimEvidence,
  ClaimStatus,
  ProjectReadiness,
  ProjectSourceSheet,
  ProjectProductionPackage,
  ClusterCrossCheckResult,
  ClaimCacheMatch,
  MediaVerificationResult,
  MediaAsset,
  Report,
} from '../types';
import { ApiError, errorMessage } from '../errors';

const API_BASE = '/api';

// Every call below goes through this: a 401 means there is no valid session.
const fetch: typeof window.fetch = async (input, init) => {
  const res = await window.fetch(input, init).catch(() => {
    throw new ApiError(0, 'Could not reach the server. Check your connection and try again.');
  });
  if (res.status === 401) window.location.href = `${API_BASE}/auth/login`;
  return res;
};

const apiError = async (res: Response) => new ApiError(res.status, errorMessage(res.status, await res.text()));

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) throw await apiError(res);
  return res.json() as Promise<T>;
}

export interface StoryQuery { severity?: string; minScore?: number; focus?: string; q?: string; minOutlets?: number; }

const storyQuery = (params?: StoryQuery) => {
  const query = new URLSearchParams();
  if (params?.severity) query.set('severity', params.severity);
  if (params?.minScore) query.set('min_score', params.minScore.toString());
  if (params?.focus) query.set('focus', params.focus);
  if (params?.q) query.set('q', params.q);
  if (params?.minOutlets) query.set('min_outlets', params.minOutlets.toString());
  return query;
};

export interface CommonsStill {
  title: string;
  description: string;
  page_url: string;
  preview_url: string | null;
  license: string;
  license_url: string;
  credit: string;
}

export interface RenderJob {
  id: string;
  status: 'queued' | 'running' | 'ready' | 'failed';
  format: VideoFormat;
  created_at: string;
  expires_at?: string | null;
  error?: string | null;
  kind: 'rough';
}

const renderJobsPath = (projectId: string) => `${API_BASE}/projects/${encodeURIComponent(projectId)}/render-jobs`;
export const renderJobFile = (projectId: string, jobId: string) =>
  `${renderJobsPath(projectId)}/${encodeURIComponent(jobId)}/file`;

export type ResearchSource = 'all' | 'rbi' | 'sebi' | 'isro';
export type ResearchStatus = 'new' | 'reviewed' | 'drafts';
export interface ResearchPage { items: IndiaResearchLead[]; limit: number; offset: number; total: number; has_more: boolean; }

export interface IndiaResearchLead {
  id: string;
  title: string;
  url: string;
  source: 'press-release' | 'notification' | 'sebi-press-release' | 'sebi-circular' | 'isro-update';
  published_at: string | null;
  publisher_date: string | null;
  first_seen_at: string;
  reviewed_at: string | null;
  has_draft: boolean;
}

const deskPath = (project: string, format?: Format) => `${API_BASE}/content-desk/projects/${encodeURIComponent(project)}${format ? '/' + format : ''}`;
const jsonPut = (value: unknown): RequestInit => ({ method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) });

export const api = {
  async getContentDesk(): Promise<Desk> { return handleResponse(await fetch(`${API_BASE}/content-desk`)); },
  async getDeskEditions(project: string): Promise<Editions> { return handleResponse(await fetch(deskPath(project))); },
  async saveDeskEdition(project: string, format: Format, value: EditionInput): Promise<Edition> {
    return handleResponse(await fetch(deskPath(project, format), jsonPut(value)));
  },
  async getEditionProduction(project: string, format: Format): Promise<{script_id:string;token:string;language:string;script:NarrationScript;package:ProjectProductionPackage}> {
    return handleResponse(await fetch(deskPath(project,format)+'/production', {cache:'no-store'}));
  },
  async getEditionDraft<T>(project:string, format:Format, token:string): Promise<{script_id:string;data:T}|null> {
    return handleResponse(await fetch(deskPath(project,format)+'/production/draft?'+new URLSearchParams({token}), {cache:'no-store'}));
  },
  async saveEditionDraft<T>(project:string, format:Format, token:string, scriptId:string, data:T):Promise<void> {
    const res=await fetch(deskPath(project,format)+'/production/draft?'+new URLSearchParams({token}),jsonPut({script_id:scriptId,data}));
    if(!res.ok)throw await apiError(res);
  },
  async reuseEditionTakes<T>(project:string, format:Format, token:string, source:'story'|Format):Promise<T[]> {
    return handleResponse(await fetch(deskPath(project,format)+'/production/reuse?'+new URLSearchParams({token,source}),{cache:'no-store'}));
  },
  async renderEdition(project:string, format:Format, token:string, cut:CutScene[], takes?:Record<number,File>):Promise<Blob> {
    const body=takes?new FormData():undefined;
    if(body&&takes)for(const [shot,file] of Object.entries(takes))body.append(shot,file);
    const res=await fetch(deskPath(project,format)+'/production/render?'+new URLSearchParams({token,cut:JSON.stringify(cut)}),{method:'POST',body});
    if(!res.ok)throw await apiError(res);
    return res.blob();
  },
  async getPlaybook(): Promise<Playbook> { return handleResponse(await fetch(`${API_BASE}/content-desk/playbook`)); },
  async savePlaybook(value: Playbook): Promise<Playbook> { return handleResponse(await fetch(`${API_BASE}/content-desk/playbook`, jsonPut(value))); },
  async exportDeskEdition(project: string, format: Format): Promise<Blob> {
    const res = await fetch(deskPath(project, format) + '/export');
    if (!res.ok) throw await apiError(res);
    return res.blob();
  },
  async listIndiaResearchLeads(status: ResearchStatus, source: ResearchSource = 'all', signal?: AbortSignal, filter?: {q: string; offset: number; pageSize: number}): Promise<ResearchPage> {
    const query = new URLSearchParams({status, source});
    if (filter) {
      query.set('q', filter.q);
      query.set('offset', String(filter.offset));
      query.set('page_size', String(filter.pageSize));
    }
    return handleResponse(await fetch(`${API_BASE}/research-inbox/rbi?${query}`, { cache: 'no-store', signal }));
  },
  async openIndiaResearchDraft(id: string): Promise<{project_id: string}> {
    return handleResponse(await fetch(`${API_BASE}/research-inbox/rbi/${encodeURIComponent(id)}/draft`, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: "{}",
    }));
  },
  async reviewIndiaResearchLead(id: string, reviewed: boolean): Promise<void> {
    const res = await fetch(`${API_BASE}/research-inbox/rbi/${encodeURIComponent(id)}`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reviewed }),
    });
    if (!res.ok) throw await apiError(res);
  },

  async listRenderJobs(projectId: string): Promise<RenderJob[]> {
    return handleResponse(await fetch(renderJobsPath(projectId), { cache: 'no-store' }));
  },
  async queueRenderJob(projectId: string): Promise<void> {
    const res = await fetch(renderJobsPath(projectId), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
    });
    if (!res.ok) throw await apiError(res);
  },
  async retryRenderJob(projectId: string, jobId: string): Promise<void> {
    const res = await fetch(`${renderJobsPath(projectId)}/${encodeURIComponent(jobId)}/retry`, { method: 'POST' });
    if (!res.ok) throw await apiError(res);
  },

  async getEditSession<T>(projectId: string, panel: 'timeline' | 'post', scriptId: string): Promise<{script_id: string; data: T} | null> {
    const query = new URLSearchParams({ script_id: scriptId });
    return handleResponse(await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/edit-session/${panel}?${query}`, { cache: 'no-store' }));
  },
  async saveEditSession<T>(projectId: string, panel: 'timeline' | 'post', scriptId: string, data: T): Promise<void> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/edit-session/${panel}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ script_id: scriptId, data }),
    });
    if (!res.ok) throw await apiError(res);
  },

  async me(): Promise<{ email: string | null; is_admin: boolean }> {
    return handleResponse(await fetch(`${API_BASE}/auth/me`));
  },

  // Radar & Intelligence
  async scanFeeds(): Promise<ScanSummary> {
    const res = await fetch(`${API_BASE}/radar/scan`, { method: 'POST' });
    return handleResponse<ScanSummary>(res);
  },

  async getStoryMap(params: StoryQuery): Promise<StoryMapData> {
    return handleResponse(await fetch(`${API_BASE}/radar/map?${storyQuery(params)}`));
  },

  async getLand(): Promise<{ features: { geometry: { type: string; coordinates: any[] } }[] }> {
    return handleResponse(await fetch(`${API_BASE}/radar/map/land`));
  },

  async getClusters(params?: StoryQuery & { place?: string; outletsFirst?: boolean; limit?: number; offset?: number }): Promise<EventCluster[]> {
    const query = storyQuery(params);
    if (params?.place) query.set('place', params.place);
    if (params?.outletsFirst) query.set('outlets_first', 'true');
    query.set('limit', (params?.limit || 50).toString());
    if (params?.offset) query.set('offset', params.offset.toString());

    const res = await fetch(`${API_BASE}/radar/clusters?${query.toString()}`);
    return handleResponse<EventCluster[]>(res);
  },

  async getClusterDetail(clusterId: string): Promise<EventCluster> {
    const res = await fetch(`${API_BASE}/radar/clusters/${encodeURIComponent(clusterId)}`);
    return handleResponse<EventCluster>(res);
  },

  async getClaimFactChecks(projectId: string, claimId: string): Promise<FactCheck[]> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}/factchecks`
    );
    return handleResponse<FactCheck[]>(res);
  },

  async getFactChecks(clusterId: string): Promise<FactCheck[]> {
    const res = await fetch(`${API_BASE}/radar/clusters/${encodeURIComponent(clusterId)}/factchecks`);
    return handleResponse<FactCheck[]>(res);
  },

  // Sources
  async getSources(): Promise<Source[]> {
    const res = await fetch(`${API_BASE}/radar/sources`);
    return handleResponse<Source[]>(res);
  },

  async seedSources(): Promise<Source[]> {
    const res = await fetch(`${API_BASE}/radar/sources/seed`, { method: 'POST' });
    return handleResponse<Source[]>(res);
  },

  async createSource(source: SourceCreate): Promise<Source> {
    const res = await fetch(`${API_BASE}/radar/sources`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(source),
    });
    return handleResponse<Source>(res);
  },

  async updateSource(sourceId: string, data: Partial<SourceCreate>): Promise<Source> {
    const res = await fetch(`${API_BASE}/radar/sources/${encodeURIComponent(sourceId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<Source>(res);
  },

  async deleteSource(sourceId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/radar/sources/${encodeURIComponent(sourceId)}`, {
      method: 'DELETE',
    });
    if (!res.ok) throw await apiError(res);
  },

  // Projects
  async getProjects(): Promise<Project[]> {
    const res = await fetch(`${API_BASE}/projects`);
    return handleResponse<Project[]>(res);
  },

  async getProject(projectId: string): Promise<Project> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}`);
    return handleResponse<Project>(res);
  },

  async getProjectsOverview(): Promise<ProjectOverview[]> {
    return handleResponse(await fetch(`${API_BASE}/projects/overview`));
  },

  async createProject(data: {
    title: string;
    cluster_id?: string;
    target_duration_mins?: number;
    selected_angle?: string;
    language?: string;
  }): Promise<Project> {
    const res = await fetch(`${API_BASE}/projects`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<Project>(res);
  },

  async updateProject(
    projectId: string,
    data: {
      title?: string;
      target_duration_mins?: number;
      status?: string;
      editorial_brief?: NonNullable<Project["editorial_brief"]>;
      selected_angle?: string;
      language?: string;
    }
  ): Promise<Project> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<Project>(res);
  },

  async deleteProject(projectId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}`, {
      method: 'DELETE',
    });
    if (!res.ok) throw await apiError(res);
  },

  // Claim Ledger
  async getClaims(projectId: string): Promise<Claim[]> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/claims`);
    return handleResponse<Claim[]>(res);
  },

  async createClaim(projectId: string, data: { text: string; evidence?: ClaimEvidence[] }): Promise<Claim> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/claims`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    return handleResponse<Claim>(res);
  },

  async updateClaim(
    projectId: string,
    claimId: string,
    data: { text?: string; status?: ClaimStatus; note?: string; evidence?: ClaimEvidence[] }
  ): Promise<Claim> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      }
    );
    return handleResponse<Claim>(res);
  },

  async deleteClaim(projectId: string, claimId: string): Promise<void> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}`,
      { method: 'DELETE' }
    );
    if (!res.ok) throw await apiError(res);
  },

  // Dossier & Angles & Outline
  async generateDossier(projectId: string): Promise<Dossier> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/dossier/generate`, {
      method: 'POST',
    });
    return handleResponse<Dossier>(res);
  },

  async findContradictions(projectId: string): Promise<Dossier> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/dossier/contradictions`, { method: 'POST' });
    return handleResponse<Dossier>(res);
  },

  async getProjectAngles(projectId: string): Promise<NarrativeAngleOption[]> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/angles`, {
      method: 'POST',
    });
    return handleResponse<NarrativeAngleOption[]>(res);
  },

  async generateOutline(projectId: string): Promise<ScriptOutline> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/outline/generate`, {
      method: 'POST',
    });
    return handleResponse<ScriptOutline>(res);
  },

  async getScript(projectId: string): Promise<NarrationScript> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/script`);
    return handleResponse<NarrationScript>(res);
  },

  async generateScript(projectId: string, brief?: ScriptBriefContext): Promise<NarrationScript> {
    const options: RequestInit = brief
      ? {method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({brief_context: brief})}
      : {method: 'POST'};
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/script/generate`, options);
    return handleResponse<NarrationScript>(res);
  },

  async editScriptLine(projectId: string, act: number, line: number, next: ScriptLine, expected: ScriptLine): Promise<NarrationScript> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/script/lines/${act}/${line}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...next, expected }),
    });
    return handleResponse<NarrationScript>(res);
  },

  async extractClaims(projectId: string): Promise<Claim[]> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/extract`, { method: 'POST' });
    return handleResponse<Claim[]>(res);
  },

  async checkScript(projectId: string, onlyUnchecked = false): Promise<NarrationScript> {
    const q = onlyUnchecked ? '?only_unchecked=true' : '';
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/script/check${q}`, { method: 'POST' });
    return handleResponse<NarrationScript>(res);
  },

  async extendScript(projectId: string): Promise<NarrationScript> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/script/extend`, { method: 'POST' });
    return handleResponse<NarrationScript>(res);
  },

  async suggestLineFix(projectId: string, act: number, line: number): Promise<{ narration: string | null; reason: string }> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/script/lines/${act}/${line}/suggest`, { method: 'POST' });
    return handleResponse(res);
  },

  async watchScript(projectId: string): Promise<NarrationScript> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/script/watch`, { method: 'POST' });
    return handleResponse<NarrationScript>(res);
  },

  async checkLineDetails(projectId: string, act: number, line: number): Promise<DetailChecks> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/script/lines/${act}/${line}/details`, { method: 'POST' });
    return handleResponse<DetailChecks>(res);
  },

  async checkClaimDetails(projectId: string, claimId: string): Promise<DetailChecks> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}/details`, { method: 'POST' });
    return handleResponse<DetailChecks>(res);
  },

  async archiveSource(projectId: string, url: string): Promise<{ url: string; archive_url: string; saved: boolean }> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/archive`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    });
    return handleResponse(res);
  },

  async getReports(projectId: string): Promise<Report[]> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/sources`);
    return handleResponse<Report[]>(res);
  },

  async importPublisherLead(projectId: string): Promise<Report> {
    return handleResponse(await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/sources/publisher-lead`, {
      method: 'POST',
    }));
  },

  async findReports(projectId: string, text = ''): Promise<PrimarySourceResults> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/sources/find`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
    return handleResponse<PrimarySourceResults>(res);
  },

  async addReport(projectId: string, url: string, title = ''): Promise<Report> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/sources`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, title }),
    });
    return handleResponse<Report>(res);
  },

  async suggestPrimarySources(projectId: string, claimId: string): Promise<PrimarySourceResults> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}/sources/suggest`,
      { method: 'POST' }
    );
    return handleResponse<PrimarySourceResults>(res);
  },

  async checkClaim(projectId: string, claimId: string): Promise<Claim> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}/check`,
      { method: 'POST' }
    );
    return handleResponse<Claim>(res);
  },

  async exportMarkdown(projectId: string): Promise<string> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/export`);
    if (!res.ok) throw await apiError(res);
    return res.text();
  },

  async getProjectReadiness(projectId: string): Promise<ProjectReadiness> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/readiness`);
    return handleResponse<ProjectReadiness>(res);
  },

  async getSourceSheet(projectId: string): Promise<ProjectSourceSheet> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/source-sheet`);
    return handleResponse<ProjectSourceSheet>(res);
  },

  async downloadSourceSheetPdf(projectId: string): Promise<Blob> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/source-sheet/pdf`);
    if (!res.ok) throw await apiError(res);
    return res.blob();
  },

  async getProductionPackage(projectId: string): Promise<ProjectProductionPackage> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/production-package`);
    return handleResponse<ProjectProductionPackage>(res);
  },

  async downloadShotlist(projectId: string, format: 'md' | 'csv' = 'md'): Promise<Blob> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/production-package/shotlist?format=${format}`
    );
    if (!res.ok) throw await apiError(res);
    return res.blob();
  },

  async downloadCaptions(projectId: string, format: 'srt' | 'vtt' = 'srt'): Promise<Blob> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/production-package/captions?format=${format}`
    );
    if (!res.ok) throw await apiError(res);
    return res.blob();
  },

  async synthesizeNarration(projectId: string): Promise<Blob> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/production-package/narration`,
      { method: 'POST' }
    );
    if (!res.ok) throw await apiError(res);
    return res.blob();
  },

  getAnimaticUrl(projectId: string, options?: { withAudio?: boolean; voice?: string; download?: boolean }): string {
    const params = new URLSearchParams();
    if (options?.withAudio) params.set('with_audio', 'true');
    if (options?.voice) params.set('voice', options.voice);
    if (options?.download) params.set('download', 'true');
    const q = params.toString() ? `?${params.toString()}` : '';
    return `${API_BASE}/projects/${encodeURIComponent(projectId)}/production-package/animatic${q}`;
  },

  async downloadAnimatic(projectId: string, options?: { withAudio?: boolean; voice?: string }): Promise<Blob> {
    const url = this.getAnimaticUrl(projectId, { ...options, download: true });
    const res = await fetch(url, { method: 'POST' });
    if (!res.ok) throw await apiError(res);
    return res.blob();
  },

  async downloadRecordingKit(projectId: string, first: number, last: number, takes?: Record<number, File>, format: VideoFormat = 'short', cut?: CutScene[]): Promise<Blob> {
    const query = new URLSearchParams({ first_shot: String(first), last_shot: String(last), format });
    if (cut) query.set('cut', JSON.stringify(cut));
    const body = takes ? new FormData() : undefined;
    if (body && takes) {
      for (const [shot, file] of Object.entries(takes)) body.append(shot, file);
    }
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/production-package/recording-kit?${query}`, { method: 'POST', body });
    if (!res.ok) throw await apiError(res);
    return res.blob();
  },

  async downloadTimelineExport(
    projectId: string,
    format: 'fcpxml' | 'premiere' | 'edl' = 'fcpxml',
    fps: number = 30
  ): Promise<Blob> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/production-package/timeline-export?format=${format}&fps=${fps}`
    );
    if (!res.ok) throw await apiError(res);
    return res.blob();
  },

  async crosscheckClaim(projectId: string, claimId: string): Promise<ClusterCrossCheckResult> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}/crosscheck`,
      { method: 'POST' }
    );
    return handleResponse<ClusterCrossCheckResult>(res);
  },

  async getClaimCacheMatch(projectId: string, claimId: string): Promise<ClaimCacheMatch> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}/cache-match`
    );
    return handleResponse<ClaimCacheMatch>(res);
  },

  async applyClaimCache(projectId: string, claimId: string): Promise<Claim> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}/apply-cache`,
      { method: 'POST' }
    );
    return handleResponse<Claim>(res);
  },

  async verifyMedia(projectId: string, claimId: string, mediaUrl: string): Promise<MediaVerificationResult> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/claims/${encodeURIComponent(claimId)}/verify-media`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ media_url: mediaUrl }),
      }
    );
    return handleResponse<MediaVerificationResult>(res);
  },

  async searchCommons(projectId: string, query: string, signal: AbortSignal): Promise<CommonsStill[]> {
    const res = await fetch(
      API_BASE + '/projects/' + encodeURIComponent(projectId) + '/assets/commons?' + new URLSearchParams({ q: query }),
      { signal },
    );
    return handleResponse<CommonsStill[]>(res);
  },

  async stageCommons(projectId: string, shotNumber: number, title: string): Promise<MediaAsset> {
    const res = await fetch(API_BASE + '/projects/' + encodeURIComponent(projectId) + '/assets/commons', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ shot_number: shotNumber, title }),
    });
    return handleResponse<MediaAsset>(res);
  },

  async getProjectAssets(projectId: string): Promise<MediaAsset[]> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/assets`);
    return handleResponse<MediaAsset[]>(res);
  },

  async uploadAsset(
    projectId: string,
    shotNumber: number,
    file: File,
    caption?: string,
    sourceCredit?: string
  ): Promise<MediaAsset> {
    const formData = new FormData();
    formData.append('shot_number', shotNumber.toString());
    formData.append('file', file);
    if (caption) formData.append('caption', caption);
    if (sourceCredit) formData.append('source_credit', sourceCredit);

    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/assets`, {
      method: 'POST',
      body: formData,
    });
    return handleResponse<MediaAsset>(res);
  },

  async generateMap(projectId: string, shotNumber: number): Promise<MediaAsset> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/maps`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ shot_number: shotNumber }),
    });
    return handleResponse<MediaAsset>(res);
  },

  async generateSceneImage(projectId: string, shotNumber: number): Promise<MediaAsset> {
    const res = await fetch(`${API_BASE}/projects/${encodeURIComponent(projectId)}/images`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ shot_number: shotNumber }),
    });
    return handleResponse<MediaAsset>(res);
  },

  async deleteAsset(projectId: string, assetId: string): Promise<void> {
    const res = await fetch(
      `${API_BASE}/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}`,
      { method: 'DELETE' }
    );
    if (!res.ok) throw await apiError(res);
  },
};
