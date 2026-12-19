export type InputType = 'text' | 'url' | 'image';

export type InvestigationStatus =
  | 'queued'
  | 'running'
  | 'completed'
  | 'partial'
  | 'needs_review'
  | 'failed'
  | 'canceled';

export type VerdictLabel =
  | 'supported'
  | 'contradicted'
  | 'partially_supported'
  | 'misleading_context'
  | 'insufficient_evidence';

export interface MeResponse {
  user_id: string;
  display_name: string;
  role: 'user' | 'admin';
  mode: 'demo' | 'live';
  capabilities: {
    ocr_enabled: boolean;
    image_classifier_enabled: boolean;
    live_search_configured: boolean;
    fact_check_configured: boolean;
    llm_configured: boolean;
  };
}

export interface DemoLoginResponse {
  access_token: string;
  token_type: string;
  user: MeResponse;
}

export interface UploadResponse {
  id: string;
  mime_type: string;
  sha256: string;
  byte_size: number;
  width: number;
  height: number;
  status: string;
  created_at: string;
  view_url?: string | null;
}

export interface InvestigationSummary {
  id: string;
  input_type: InputType;
  status: InvestigationStatus;
  stage: string;
  mode: string;
  error_code?: string | null;
  created_at: string;
  updated_at: string;
  input_preview: string;
}

export interface InvestigationListResponse {
  items: InvestigationSummary[];
  next_cursor: string | null;
}

export interface ClaimSchema {
  id: string;
  investigation_id: string;
  ordinal: number;
  original_span: string;
  normalized_claim: string;
  temporal_context?: string | null;
  geographic_context?: string | null;
  checkable: boolean;
  uncertainty?: string | null;
}

export interface ClaimVerdict {
  claim_id: string;
  label: VerdictLabel;
  rationale: string;
  supporting_evidence_ids: string[];
  contradictory_evidence_ids: string[];
  context_evidence_ids: string[];
  limitations: string[];
  verification_status: string;
}

export interface EvidenceRecord {
  evidence_id: string;
  investigation_id: string;
  source_id: string;
  title: string;
  canonical_url: string | null;
  source_kind: string;
  published_at: string | null;
  retrieved_at: string;
  content_hash: string;
  passage: string;
  locator: string;
  retrieval_score: number;
  quality_flags: Record<string, unknown>;
  origin_group: string;
  fetch_status: string;
}

export interface ClaimWithVerdictResponse {
  claim: ClaimSchema;
  verdict: ClaimVerdict | null;
  evidence: EvidenceRecord[];
}

export interface JobEventResponse {
  id: string;
  sequence: number;
  stage: string;
  event_type: string;
  safe_message: string;
  created_at: string;
}

export interface JobEventsListResponse {
  investigation_id: string;
  status: InvestigationStatus;
  stage: string;
  events: JobEventResponse[];
}

export interface ReviewSummary {
  id: string;
  reason: string;
  status: string;
  response: Record<string, unknown> | null;
  created_at: string;
  resolved_at: string | null;
}

export interface InvestigationDetail {
  id: string;
  input_type: InputType;
  input_text: string | null;
  input_url: string | null;
  upload_id: string | null;
  status: InvestigationStatus;
  stage: string;
  mode: string;
  error_code: string | null;
  version: number;
  created_at: string;
  updated_at: string;
  claims: ClaimSchema[];
  limitations: string[];
  pending_review: ReviewSummary | null;
}

export interface TimelineEntry {
  source_id: string;
  title: string;
  canonical_url: string | null;
  publisher: string | null;
  origin_group: string;
  published_at: string | null;
  retrieved_at: string;
  fetch_status: string;
}

export interface TimelineResponse {
  investigation_id: string;
  dated_sources: TimelineEntry[];
  unknown_date_sources: TimelineEntry[];
  qualification: string;
}

export interface ImageAssessment {
  id: string;
  investigation_id: string;
  upload_id: string;
  metadata_summary: Record<string, unknown>;
  ocr_text: string | null;
  hash_matches: Array<Record<string, unknown>>;
  classifier_status: string;
  signals: Record<string, unknown>;
  limitations: string[];
  created_at: string;
}

export interface ReportSchema {
  investigation_id: string;
  version: number;
  mode: string;
  generated_at: string;
  sha256: string;
  input_type: InputType;
  input_summary: string;
  claims: ClaimWithVerdictResponse[];
  image_analysis: ImageAssessment | null;
  methodology: string[];
  limitations: string[];
  demo_watermark: string | null;
}

export interface CreateInvestigationPayload {
  input_type: InputType;
  text?: string;
  url?: string;
  upload_id?: string;
  options?: { include_image_analysis: boolean };
  idempotency_key?: string;
}

export interface CreateInvestigationResponse {
  investigation_id: string;
  job_id: string;
  status: InvestigationStatus;
  stage: string;
  mode: string;
  status_url: string;
}
