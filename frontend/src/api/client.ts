import type {
  ClaimWithVerdictResponse,
  CreateInvestigationPayload,
  CreateInvestigationResponse,
  DemoLoginResponse,
  EvidenceRecord,
  ImageAssessment,
  InputType,
  InvestigationDetail,
  InvestigationListResponse,
  InvestigationStatus,
  JobEventsListResponse,
  MeResponse,
  ReportSchema,
  TimelineResponse,
  UploadResponse,
} from '../types/api';

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || '';

export class ApiError extends Error {
  status: number;
  code: string;
  traceId?: string;

  constructor(status: number, code: string, message: string, traceId?: string) {
    super(message);
    this.status = status;
    this.code = code;
    this.traceId = traceId;
  }
}

async function request<T>(
  path: string,
  token: string | null,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });

  if (resp.status === 204) {
    return undefined as T;
  }

  const contentType = resp.headers.get('Content-Type') || '';
  const body = contentType.includes('application/json') ? await resp.json() : null;

  if (!resp.ok) {
    const code = body?.code || `http_${resp.status}`;
    const message = body?.message || body?.detail || `Request failed with status ${resp.status}`;
    throw new ApiError(resp.status, code, message, body?.trace_id);
  }
  return body as T;
}

export const apiClient = {
  demoLogin(userId: string, displayName: string): Promise<DemoLoginResponse> {
    return request<DemoLoginResponse>('/api/v1/auth/demo-login', null, {
      method: 'POST',
      body: JSON.stringify({ user_id: userId, display_name: displayName }),
    });
  },

  getMe(token: string): Promise<MeResponse> {
    return request<MeResponse>('/api/v1/me', token);
  },

  uploadImage(token: string, file: File): Promise<UploadResponse> {
    const formData = new FormData();
    formData.append('file', file);
    return request<UploadResponse>('/api/v1/uploads', token, {
      method: 'POST',
      body: formData,
    });
  },

  createInvestigation(
    token: string,
    payload: CreateInvestigationPayload,
  ): Promise<CreateInvestigationResponse> {
    return request<CreateInvestigationResponse>('/api/v1/investigations', token, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  listInvestigations(
    token: string,
    params: { status?: InvestigationStatus | ''; input_type?: InputType | ''; cursor?: string } = {},
  ): Promise<InvestigationListResponse> {
    const qs = new URLSearchParams();
    if (params.status) qs.set('status', params.status);
    if (params.input_type) qs.set('input_type', params.input_type);
    if (params.cursor) qs.set('cursor', params.cursor);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<InvestigationListResponse>(`/api/v1/investigations${suffix}`, token);
  },

  getInvestigation(token: string, id: string, signal?: AbortSignal): Promise<InvestigationDetail> {
    return request<InvestigationDetail>(`/api/v1/investigations/${encodeURIComponent(id)}`, token, { signal });
  },

  getEvents(token: string, id: string, afterSequence = 0, signal?: AbortSignal): Promise<JobEventsListResponse> {
    return request<JobEventsListResponse>(
      `/api/v1/investigations/${encodeURIComponent(id)}/events?after_sequence=${afterSequence}`,
      token,
      { signal },
    );
  },

  getClaims(token: string, id: string, signal?: AbortSignal): Promise<ClaimWithVerdictResponse[]> {
    return request<ClaimWithVerdictResponse[]>(`/api/v1/investigations/${encodeURIComponent(id)}/claims`, token, { signal });
  },

  getEvidence(token: string, id: string, signal?: AbortSignal): Promise<EvidenceRecord[]> {
    return request<EvidenceRecord[]>(`/api/v1/investigations/${encodeURIComponent(id)}/evidence`, token, { signal });
  },

  getTimeline(token: string, id: string, signal?: AbortSignal): Promise<TimelineResponse> {
    return request<TimelineResponse>(`/api/v1/investigations/${encodeURIComponent(id)}/timeline`, token, { signal });
  },

  getImageAnalysis(token: string, id: string, signal?: AbortSignal): Promise<ImageAssessment | null> {
    return request<ImageAssessment | null>(`/api/v1/investigations/${encodeURIComponent(id)}/image`, token, { signal });
  },

  getReport(token: string, id: string, signal?: AbortSignal): Promise<ReportSchema> {
    return request<ReportSchema>(`/api/v1/investigations/${encodeURIComponent(id)}/report`, token, { signal });
  },

  submitReview(
    token: string,
    id: string,
    clarification: string,
    action: 'provide_context' | 'approve_review' = 'provide_context',
    signal?: AbortSignal,
  ): Promise<{ investigation_id: string; review_id: string; status: string; message: string }> {
    return request(`/api/v1/investigations/${encodeURIComponent(id)}/review`, token, {
      method: 'POST', signal,
      body: JSON.stringify({ clarification, action }),
    });
  },

  cancelInvestigation(token: string, id: string, signal?: AbortSignal): Promise<{ status: string }> {
    return request(`/api/v1/investigations/${encodeURIComponent(id)}/cancel`, token, { method: 'POST', signal });
  },

  deleteInvestigation(token: string, id: string): Promise<void> {
    return request(`/api/v1/investigations/${encodeURIComponent(id)}`, token, { method: 'DELETE' });
  },

  getUploadPreviewUrl(uploadId: string): string {
    return `${API_BASE}/api/v1/uploads/${encodeURIComponent(uploadId)}/content`;
  },

  getReportDownloadUrl(id: string, format: 'html' | 'pdf'): string {
    return `${API_BASE}/api/v1/investigations/${encodeURIComponent(id)}/report/download?format=${format}`;
  },

  async fetchProtectedBlob(token: string, urlPath: string, signal?: AbortSignal): Promise<Blob> {
    const resp = await fetch(urlPath, {
      signal, redirect: 'error',
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!resp.ok) {
      throw new ApiError(resp.status, `http_${resp.status}`, `Download failed (${resp.status}).`);
    }
    return resp.blob();
  },
};
