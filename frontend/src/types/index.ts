export type GovernanceType = 'commercial_wire' | 'state_controlled' | 'public_broadcaster' | 'independent_investigative';

export interface Source {
  id: string;
  name: string;
  feed_url: string;
  homepage_url?: string | null;
  source_type: string;
  governance_type?: GovernanceType | string;
  region: string;
  bias_category?: string | null;
  reliability_score: number;
  is_active: boolean;
  last_fetched_at?: string | null;
  last_error?: string | null;
  created_at: string;
}

export interface SourceCreate {
  id: string;
  name: string;
  feed_url: string;
  homepage_url?: string;
  source_type?: string;
  governance_type?: string;
  region?: string;
  bias_category?: string | null;
  reliability_score?: number;
  is_active?: boolean;
}

export interface Article {
  id: string;
  source_id: string;
  cluster_id?: string | null;
  title: string;
  url: string;
  author?: string | null;
  summary?: string | null;
  published_at: string;
  ingested_at: string;
  topics?: string[];
}

export interface VerificationChecklistItem {
  id: string;
  label: string;
  passed: boolean;
  detail: string;
}

export interface MapPlace { label: string; lat: number; lon: number; kind: 'actor' | 'chokepoint'; count: number; }
export interface StoryMapData { total: number; mapped: number; places: MapPlace[]; }

export interface EventCluster {
  id: string;
  headline: string;
  summary?: string | null;
  region: string;
  severity: 'routine' | 'escalating' | 'crisis' | string;
  status: string;
  first_seen: string;
  last_updated: string;
  article_count: number;
  explainer_score: number;
  key_actors: string[];
  chokepoints: string[];
  strategic_keywords: string[];
  articles?: Article[];

  // Multi-source triangulation metrics
  source_count?: number;
  source_names?: string[];
  triangulation_level?: 'triangulated' | 'corroborated' | 'unverified' | string;
  confidence_score?: number;
  independent_origin_count?: number;
  verification_label?: string;
  is_india_relevant?: boolean;
  has_domestic_source?: boolean;
  has_international_source?: boolean;
  verification_checklist?: VerificationChecklistItem[];
}

export interface FactCheck {
  claim: string;
  claimant?: string | null;
  claim_date?: string | null;
  publisher: string;
  rating: string;
  title?: string | null;
  url: string;
  review_date?: string | null;
  relevance?: 'same_claim' | 'related_topic' | 'unclassified' | null; // AI triage against the searched statement
  relevance_reason?: string | null;
}

export type ClaimStatus = 'unverified' | 'confirmed' | 'disputed' | 'false';
export type EpistemicLevel = 'empirical_event' | 'official_attribution' | 'unattributed_rumor' | 'analysis_or_opinion';

export interface ClaimEvidence {
  url: string;
  label: string;
  archive_url?: string | null;
}

export interface Claim {
  id: string;
  project_id: string;
  text: string;
  status: ClaimStatus;
  epistemic_level?: EpistemicLevel | string | null;
  attributed_to?: string | null;
  note?: string | null;
  evidence: ClaimEvidence[];
  created_at: string;
  status_changed_at?: string | null;
  status_changed_by?: string | null;
  ai_check?: ClaimCheck | null;
}

export interface PrimarySourceSuggestion {
  title: string;
  url: string;
  domain: string;
  snippet: string;
  official: boolean; // .gov / .mil / .int / UN / EU domain
  resolved: boolean; // false if the Google redirect couldn't be resolved (link may expire)
}

export interface PrimarySourceResults {
  summary: string; // AI-written summary of the search results
  sources: PrimarySourceSuggestion[]; // taken from Google Search grounding, not written by the model
  model: string;
}

export type SupportVerdictType = 'supported' | 'partly_supported' | 'contradicted' | 'not_addressed' | 'unverifiable' | 'not_checked';

export interface SupportResult {
  verdict: SupportVerdictType;
  explanation: string;
  numerical_warning?: string;
  detail_warnings?: string[]; // quotes, titles, official figures (no AI)
  quotes: { source_id: string; quote: string }[]; // verified verbatim against the source by the backend
}

export interface ClaimCheck extends SupportResult {
  sources: { id: string; title?: string; outlet?: string; url?: string }[];
  claim_text: string; // wording that was checked; differs from the claim if it was edited since
  model: string;
  created_at: string;
}


export interface ScanSummary {
  sources_scanned: number;
  new_articles_ingested: number;
  duplicate_articles_skipped: number;
  clusters_created_or_updated: number;
  errors: Array<{ source_id: string; error: string }>;
}

export interface DossierTimelineEvent {
  date: string;
  event: string;
  source: string;
  url: string;
}

export interface DossierStakeholder {
  actor: string;
  role: string;
  example_headline?: string | null;
}

export interface DossierGeography {
  chokepoints: string[];
  region: string;
  key_corridors: string[];
}

export interface ContradictionSide {
  source_id: string;
  quote: string;
  outlet?: string;
  title?: string;
  url?: string;
}

export interface DossierContradiction {
  issue: string;
  side_a: string;
  side_b: string;
  method?: 'ai_verified'; // absent for auto-paired headlines
  explanation?: string;
  a?: ContradictionSide;
  b?: ContradictionSide;
}

export interface DossierCitation {
  title: string;
  url: string;
  published_at: string;
  source_id: string;
}

export interface Dossier {
  id: string;
  project_id: string;
  timeline_events: DossierTimelineEvent[];
  stakeholders: DossierStakeholder[];
  geography: DossierGeography;
  contradictions: DossierContradiction[];
  citations: DossierCitation[];
  updated_at: string;
}

export interface ScriptAct {
  act_number: number;
  title: string;
  target_timestamp: string;
  narration_lead: string;
  key_questions: string[];
  visual_cues: string[];
}

export interface HookVariant {
  label: string;
  narration: string;
  visual_cue: string;
}

export interface ScriptOutline {
  id: string;
  project_id: string;
  acts: ScriptAct[];
  hook_variants: HookVariant[];
  visual_prompts: string[];
  updated_at: string;
}

export interface EditorialBriefNotes { angle: string; source_notes: string; unknowns: string; next_check: string }
export type ScriptBriefContext = Pick<EditorialBriefNotes, 'angle' | 'unknowns' | 'next_check'>;

export interface Project {
  editorial_brief?: EditorialBriefNotes | null;
  id: string;
  title: string;
  working_slug: string;
  target_duration_mins: number;
  status: 'concept' | 'researching' | 'scripting' | 'storyboarding' | 'ready' | string;
  selected_angle?: string | null;
  cluster_id?: string | null;
  owner_email?: string | null;
  language?: 'en' | 'hi' | string; // script, narration and video language
  created_at: string;
  updated_at: string;
  lead_provenance?: {title: string; url: string; source: string; publisher_date: string | null; published_at: string | null} | null;
  dossier?: Dossier | null;
  script_outline?: ScriptOutline | null;
}

export interface ProjectOverview extends Project {
  total_claims: number;
  unverified_claims: number;
  disputed_claims: number;
  has_script: boolean;
  script_lines_open: number;
}

export interface NarrativeAngleOption {
  id: string;
  title: string;
  premise: string;
  hook: string;
  tone: string;
  key_tension: string;
}

export interface ScriptSource {
  id: string; // S# for the story's articles, W# for reports added by hand, C# for Claim Ledger entries
  kind: 'article' | 'claim';
  title?: string;
  outlet?: string;
  url?: string;
  published_at?: string;
  text?: string;
  status?: ClaimStatus;
  archive_url?: string;
  full_text?: boolean;
  publisher_kind?: 'official';
  // Correction watch: whether the report changed since the script was written.
  watch?: { checked_at: string; status: 'unchanged' | 'changed' | 'gone' | 'unreachable'; removed: string[]; correction: string | null };
}

/** A source the script writer is given, without its text. */
export interface Report extends ScriptSource {
  words: number;
}

export type InfrastructureStage = 'announced' | 'approved' | 'awarded' | 'completed';
export interface ClaimStageEvidence {
  stage: InfrastructureStage;
  source_id: string;
  quote: string;
}

export interface ScriptLine {
  kind: 'fact' | 'analysis' | 'transition';
  narration: string;
  citations: string[];
  claim_stage?: ClaimStageEvidence | null;
}

export interface ScriptBeat extends ScriptLine {
  history?: (ScriptLine & { by: string | null; at: string })[]; // what each edit replaced, oldest first
  broll?: string;
  issues?: string[]; // set by the backend's citation check
  support?: SupportResult; // set by the AI citation check
}

export interface NarrationScript {
  id: string;
  project_id: string;
  content: {
    title: string;
    logline: string;
    acts: { title: string; timecode: string; beats: ScriptBeat[] }[];
    open_questions: string[];
    language?: string; // the project's language when the script was written; missing on older scripts (English)
    editorial_context_used?: boolean;
  };
  sources: ScriptSource[];
  stats: {
    beats: number;
    fact_beats: number;
    fact_beats_verified: number;
    beats_flagged: number;
    needs_source: number;
    word_count: number;
    target_words: number;
    support?: Record<SupportVerdictType, number>;
  };
  model: string;
  created_at: string;
}

export interface ReadinessChecklistItem {
  id: string;
  label: string;
  passed: boolean;
  detail: string;
}

export interface ProjectReadiness {
  project_id: string;
  score: number;
  status: 'ready' | 'needs_review' | 'unverified' | string;
  total_claims: number;
  confirmed_claims: number;
  unverified_claims: number;
  disputed_claims: number;
  false_claims: number;
  total_sources: number;
  independent_origins: number;
  script_support_checked: boolean;
  script_verdict_summary: Record<string, number>;
  governance_risk: 'none' | 'low' | 'mixed' | 'high' | string;
  governance_warning?: string | null;
  state_controlled_sources: number;
  governance_penalty: number;
  has_script: boolean;
  script_lines_open: number;
  checklist: ReadinessChecklistItem[];
  warnings: string[];
}

export interface SourceSheetCitation {
  type: string;
  id: string;
  text: string;
  status: string;
  evidence_urls: string[];
  archive_urls: string[];
  verbatim_quotes: string[];
  outlet?: string | null;
}

export interface ProjectSourceSheet {
  project_id: string;
  title: string;
  generated_at: string;
  readiness_score: number;
  governance_risk: 'none' | 'low' | 'mixed' | 'high' | string;
  governance_warning?: string | null;
  state_controlled_sources: number;
  citations: SourceSheetCitation[];
  sources: any[];
  markdown: string;
}

export interface ProductionCitation {
  id: string;
  found: boolean;
  kind?: 'article' | 'claim' | 'unknown' | string | null;
  title?: string | null;
  outlet?: string | null;
  url?: string | null;
  published_at?: string | null;
  status?: string | null;
  governance_type?: string | null;
  text?: string | null;
}

export interface MediaAsset {
  id: string;
  project_id: string;
  shot_number: number;
  filename: string;
  content_type: string;
  file_size: number;
  caption?: string | null;
  source_credit?: string | null;
  width?: number | null;
  height?: number | null;
  url: string;
  created_at: string;
}

export interface ProductionShot {
  shot_number: number;
  act_index: number;
  act_title: string;
  act_timecode: string;
  beat_index: number;
  kind: string;
  narration: string;
  broll?: string | null;
  citations: ProductionCitation[];
  needs_source: boolean;
  included_in_timeline: boolean;
  start_seconds?: number | null;
  end_seconds?: number | null;
  duration_seconds?: number | null;
  start_timecode?: string | null;
  end_timecode?: string | null;
  media_asset?: MediaAsset | null;
}

export interface ProductionNarrationPlan {
  voice?: string | null;
  words_per_minute: number;
  word_count: number;
  estimated_runtime_seconds: number;
  estimated_runtime_timecode: string;
}

export interface ProductionToolchainStatus {
  available: boolean;
  ffmpeg?: string | null;
  pillow: boolean;
  hindi_text?: boolean; // FriBiDi present, so Hindi can be drawn
  missing: string[];
}

export interface ProjectProductionPackage {
  project_id?: string | null;
  title: string;
  logline: string;
  generated_at: string;
  narration: ProductionNarrationPlan;
  shots: ProductionShot[];
  total_shots: number;
  included_shots: number;
  skipped_shots: number;
  needs_source_shots: number;
  warnings: string[];
  captions_srt: string;
  captions_vtt: string;
  shotlist_markdown: string;
  shotlist_csv: string;
  render_toolchain?: ProductionToolchainStatus | null;
}

export interface ClusterCrossCheckArticle {
  id: string;
  title: string;
  outlet: string;
  origin?: string | null;
  governance_type?: string | null;
  url?: string | null;
  overlap_ratio: number;
  matched_terms: string[];
  reason?: string | null;
}

export interface ClusterCrossCheckResult {
  claim_id?: string | null;
  claim_text: string;
  cluster_id?: string | null;
  status: 'broad_consensus' | 'corroborated' | 'disputed' | 'isolated_claim' | 'unaddressed' | string;
  summary: string;
  supporting: ClusterCrossCheckArticle[];
  disputing: ClusterCrossCheckArticle[];
  independent_origins: number;
  supporting_outlets: number;
  disputing_origins: number;
  silent_count: number;
  total_checked: number;
  governance_risk: 'none' | 'low' | 'mixed' | 'high' | string;
  governance_warning?: string | null;
  auto_confirmed: boolean;
  recommendation?: string | null;
  superseded_warning?: string | null;
}

export interface ClaimCacheMatch {
  has_match: boolean;
  canonical_hash?: string | null;
  claim_text?: string | null;
  status?: ClaimStatus | string | null;
  epistemic_level?: string | null;
  attributed_to?: string | null;
  evidence?: ClaimEvidence[];
  verified_in_project_id?: string | null;
  message?: string | null;
}

export interface MediaVerificationResult {
  media_url: string;
  verdict: string;
  risk_level: 'low' | 'medium' | 'high' | string;
  is_recycled_footage: boolean;
  is_synthetic_or_game: boolean;
  earliest_seen_year?: number | null;
  best_guess_label?: string | null;
  web_entities: string[];
  matching_domains: string[];
  explanation: string;
}



/** Detail checks without AI: quotes, people's roles (Wikidata) and figures (IMF, World Bank). */
export interface DetailChecks {
  quotes: { quote: string; found_in: { id: string; title?: string; outlet?: string; url?: string } | null }[];
  people: { name: string; title: string; label: string | null; wikidata_url: string | null; matches: boolean | null;
    roles: { label: string; start: string | null; end: string | null; current: boolean }[] }[];
  stats: { indicator: string; country: string; unit: string; text_figure: number | null; close: boolean | null;
    values: { source: string; year: number; value: number; estimate: boolean }[] }[];
  errors: string[];
}
