import { Download, ExternalLink, FileCheck2, Image as ImageIcon, Layers, ListChecks } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { StatusBadge, VerdictBadge } from '../components/StatusBadge';
import type {
  ClaimWithVerdictResponse,
  EvidenceRecord,
  ImageAssessment,
  InvestigationDetail,
  JobEventResponse,
  ReportSchema,
  TimelineResponse,
} from '../types/api';

const TERMINAL = new Set(['completed', 'partial', 'failed', 'canceled']);
type DetailTab = 'claims' | 'evidence' | 'timeline' | 'image' | 'report';

export function InvestigationDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { token } = useAuth();
  const [activeTab, setActiveTab] = useState<DetailTab>('claims');
  const [detail, setDetail] = useState<InvestigationDetail | null>(null);
  const [events, setEvents] = useState<JobEventResponse[]>([]);
  const [claims, setClaims] = useState<ClaimWithVerdictResponse[]>([]);
  const [evidence, setEvidence] = useState<EvidenceRecord[]>([]);
  const [timeline, setTimeline] = useState<TimelineResponse | null>(null);
  const [imageAnalysis, setImageAnalysis] = useState<ImageAssessment | null>(null);
  const [imageBlobUrl, setImageBlobUrl] = useState<string | null>(null);
  const [report, setReport] = useState<ReportSchema | null>(null);
  const [evidenceStanceFilter, setEvidenceStanceFilter] = useState<'all' | 'supports' | 'contradicts'>('all');
  const [clarification, setClarification] = useState('');
  const [submittingReview, setSubmittingReview] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchAll = useCallback(async () => {
    if (!token || !id) return;
    try {
      const [inv, evList, claimRows, allEvidence, tl, imgRes] = await Promise.all([
        apiClient.getInvestigation(token, id),
        apiClient.getEvents(token, id),
        apiClient.getClaims(token, id),
        apiClient.getEvidence(token, id),
        apiClient.getTimeline(token, id),
        apiClient.getImageAnalysis(token, id),
      ]);
      setDetail(inv);
      setEvents(evList.events);
      setClaims(claimRows);
      setEvidence(allEvidence);
      setTimeline(tl);
      setImageAnalysis(imgRes);

      if (TERMINAL.has(inv.status)) {
        try {
          const rep = await apiClient.getReport(token, id);
          setReport(rep);
        } catch {
          setReport(null);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load investigation.');
    } finally {
      setLoading(false);
    }
  }, [token, id]);

  useEffect(() => {
    void fetchAll();
  }, [fetchAll]);

  useEffect(() => {
    if (!token || !detail?.upload_id) return;
    let revoked = false;
    let objectUrl: string | null = null;
    apiClient
      .fetchProtectedBlob(token, apiClient.getUploadPreviewUrl(detail.upload_id))
      .then((blob) => {
        if (revoked) return;
        objectUrl = URL.createObjectURL(blob);
        setImageBlobUrl(objectUrl);
      })
      .catch(() => {
        if (!revoked) setImageBlobUrl(null);
      });
    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [token, detail?.upload_id]);

  useEffect(() => {
    if (!detail || TERMINAL.has(detail.status) || detail.status === 'needs_review') {
      return;
    }
    const timer = window.setInterval(() => {
      void fetchAll();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [detail, fetchAll]);

  async function handleCancel() {
    if (!token || !id) return;
    try {
      await apiClient.cancelInvestigation(token, id);
      await fetchAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Cancel failed.');
    }
  }

  async function handleReviewSubmit(e: FormEvent) {
    e.preventDefault();
    if (!token || !id || !clarification.trim()) return;
    setSubmittingReview(true);
    setError(null);
    try {
      await apiClient.submitReview(token, id, clarification.trim(), 'provide_context');
      setClarification('');
      await fetchAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Review submission failed.');
    } finally {
      setSubmittingReview(false);
    }
  }

  async function handleDownloadReport(format: 'html' | 'pdf') {
    if (!token || !id) return;
    try {
      const blob = await apiClient.fetchProtectedBlob(
        token,
        apiClient.getReportDownloadUrl(id, format),
      );
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `verilens-report-${id.slice(0, 8)}.${format}`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Report download failed.');
    }
  }

  const evidenceById = useMemo(() => {
    const map = new Map<string, EvidenceRecord>();
    for (const ev of evidence) map.set(ev.evidence_id, ev);
    return map;
  }, [evidence]);

  const filteredEvidence = useMemo(() => {
    if (evidenceStanceFilter === 'all') return evidence;
    const targetIds = new Set<string>();
    for (const c of claims) {
      if (!c.verdict) continue;
      const list =
        evidenceStanceFilter === 'supports'
          ? c.verdict.supporting_evidence_ids
          : c.verdict.contradictory_evidence_ids;
      for (const eid of list) targetIds.add(eid);
    }
    return evidence.filter((ev) => targetIds.has(ev.evidence_id));
  }, [evidence, claims, evidenceStanceFilter]);

  if (loading) {
    return <p className="text-sm text-slate-600">Loading investigation...</p>;
  }
  if (error || !detail) {
    return (
      <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
        {error || 'Investigation not found.'}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={detail.status} />
            <span className="text-xs font-medium uppercase bg-slate-100 px-2 py-0.5 rounded text-slate-700">
              {detail.input_type}
            </span>
            <span className="text-xs text-slate-500">Stage: {detail.stage}</span>
          </div>
          {!TERMINAL.has(detail.status) && (
            <button
              type="button"
              onClick={() => void handleCancel()}
              className="rounded border border-rose-300 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
            >
              Cancel Investigation
            </button>
          )}
        </div>

        <h1 className="text-lg font-semibold text-navy-900 break-words">
          {detail.input_text || detail.input_url || `Image Investigation (${detail.upload_id})`}
        </h1>

        {detail.limitations.length > 0 && (
          <ul className="list-disc pl-5 text-xs text-amber-900 bg-amber-50 border border-amber-200 rounded-md p-3 space-y-1">
            {detail.limitations.map((lim, idx) => (
              <li key={idx}>{lim}</li>
            ))}
          </ul>
        )}
      </div>

      {detail.status === 'needs_review' && (
        <section className="rounded-xl border border-indigo-300 bg-indigo-50 p-5 space-y-3">
          <h2 className="text-sm font-semibold text-indigo-950">Human Clarification Required</h2>
          <p className="text-xs text-indigo-900">
            {detail.pending_review?.reason ||
              'Provide missing subject, date, or geographic context to resume verification.'}
          </p>
          <form onSubmit={(e) => void handleReviewSubmit(e)} className="space-y-3">
            <label htmlFor="review-clarification" className="sr-only">
              Clarification details
            </label>
            <textarea
              id="review-clarification"
              rows={3}
              required
              value={clarification}
              onChange={(e) => setClarification(e.target.value)}
              placeholder="Specify the organization, date, location, or context..."
              className="w-full rounded-lg border border-indigo-300 bg-white px-3 py-2 text-sm"
            />
            <button
              type="submit"
              disabled={submittingReview}
              className="rounded-lg bg-indigo-700 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-800 disabled:opacity-50"
            >
              {submittingReview ? 'Resuming...' : 'Submit Clarification & Resume'}
            </button>
          </form>
        </section>
      )}

      <div role="tablist" aria-label="Investigation sections" className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {(
          [
            { id: 'claims', label: `Claims & Verdicts (${claims.length})`, icon: ListChecks },
            { id: 'evidence', label: `Evidence (${evidence.length})`, icon: Layers },
            { id: 'timeline', label: 'Timeline', icon: FileCheck2 },
            { id: 'image', label: 'Image Forensics', icon: ImageIcon },
            { id: 'report', label: 'Report & Export', icon: Download },
          ] as const
        ).map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              role="tab"
              type="button"
              aria-selected={active}
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
                active
                  ? 'bg-navy-800 text-white'
                  : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
              }`}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {activeTab === 'claims' && (
        <section className="space-y-4">
          {claims.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs text-slate-600">
              No textual claims extracted or verified yet.
            </div>
          ) : (
            claims.map((entry) => (
              <div key={entry.claim.id} className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-500">
                    Claim #{entry.claim.ordinal}
                  </span>
                  {entry.verdict && <VerdictBadge label={entry.verdict.label} />}
                </div>
                <p className="text-sm font-semibold text-navy-900">{entry.claim.normalized_claim}</p>
                {entry.claim.uncertainty && (
                  <p className="text-xs text-amber-800">Uncertainty: {entry.claim.uncertainty}</p>
                )}
                {entry.verdict && (
                  <div className="space-y-2 border-t border-slate-100 pt-2">
                    <p className="text-xs text-slate-700">{entry.verdict.rationale}</p>
                    {entry.verdict.limitations.length > 0 && (
                      <ul className="list-disc pl-5 text-xs text-slate-600">
                        {entry.verdict.limitations.map((l, i) => (
                          <li key={i}>{l}</li>
                        ))}
                      </ul>
                    )}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
                      <div>
                        <p className="text-xs font-semibold text-emerald-800">
                          Supporting Evidence ({entry.verdict.supporting_evidence_ids.length})
                        </p>
                        <ul className="mt-1 space-y-1 text-xs text-slate-700">
                          {entry.verdict.supporting_evidence_ids.map((eid) => {
                            const ev = evidenceById.get(eid);
                            return ev ? (
                              <li key={eid} className="rounded bg-emerald-50 p-2">
                                <span className="font-medium">{ev.title}</span>: {ev.passage.slice(0, 180)}
                              </li>
                            ) : null;
                          })}
                        </ul>
                      </div>
                      <div>
                        <p className="text-xs font-semibold text-rose-800">
                          Contradictory Evidence ({entry.verdict.contradictory_evidence_ids.length})
                        </p>
                        <ul className="mt-1 space-y-1 text-xs text-slate-700">
                          {entry.verdict.contradictory_evidence_ids.map((eid) => {
                            const ev = evidenceById.get(eid);
                            return ev ? (
                              <li key={eid} className="rounded bg-rose-50 p-2">
                                <span className="font-medium">{ev.title}</span>: {ev.passage.slice(0, 180)}
                              </li>
                            ) : null;
                          })}
                        </ul>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            ))
          )}
        </section>
      )}

      {activeTab === 'evidence' && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-navy-900">Retrieved Evidence Passages</h2>
            <div className="flex gap-2 text-xs">
              {(['all', 'supports', 'contradicts'] as const).map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setEvidenceStanceFilter(st)}
                  className={`rounded px-2.5 py-1 border ${
                    evidenceStanceFilter === st
                      ? 'bg-teal-600 text-white border-teal-600'
                      : 'bg-white text-slate-700 border-slate-300'
                  }`}
                >
                  {st === 'all' ? 'All' : st === 'supports' ? 'Supporting' : 'Contradicting'}
                </button>
              ))}
            </div>
          </div>

          {filteredEvidence.length === 0 ? (
            <p className="text-xs text-slate-500">No matching evidence records retrieved.</p>
          ) : (
            <ul className="space-y-3">
              {filteredEvidence.map((ev) => (
                <li key={ev.evidence_id} className="rounded-lg border border-slate-200 p-4 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-navy-900">{ev.title}</span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-700">
                      Origin: {ev.origin_group}
                    </span>
                  </div>
                  <blockquote className="border-l-2 border-teal-600 pl-3 text-slate-700">
                    {ev.passage}
                  </blockquote>
                  <div className="flex flex-wrap items-center gap-3 text-slate-500">
                    <span>Locator: {ev.locator}</span>
                    <span>
                      Published: {ev.published_at ? new Date(ev.published_at).toLocaleDateString() : 'Unknown'}
                    </span>
                    {ev.canonical_url && (
                      <a
                        href={ev.canonical_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-teal-700 hover:underline"
                      >
                        <span>Source</span>
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {activeTab === 'timeline' && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4 text-xs">
          <h2 className="text-sm font-semibold text-navy-900">Source Timeline</h2>
          {timeline && (
            <>
              <p className="rounded bg-slate-100 p-2.5 text-slate-700">{timeline.qualification}</p>
              <div>
                <h3 className="font-semibold text-slate-800 mb-2">
                  Dated Sources ({timeline.dated_sources.length})
                </h3>
                {timeline.dated_sources.length === 0 ? (
                  <p className="text-slate-500">No dated sources retrieved.</p>
                ) : (
                  <ol className="space-y-2 border-l-2 border-navy-700 pl-3">
                    {timeline.dated_sources.map((src) => (
                      <li key={src.source_id}>
                        <span className="font-semibold text-navy-900">
                          {src.published_at ? new Date(src.published_at).toLocaleString() : ''}
                        </span>{' '}
                        — {src.title} ({src.origin_group})
                      </li>
                    ))}
                  </ol>
                )}
              </div>
              <div>
                <h3 className="font-semibold text-slate-800 mb-2">
                  Unknown Publication Date ({timeline.unknown_date_sources.length})
                </h3>
                {timeline.unknown_date_sources.length === 0 ? (
                  <p className="text-slate-500">None.</p>
                ) : (
                  <ul className="space-y-1 text-slate-600">
                    {timeline.unknown_date_sources.map((src) => (
                      <li key={src.source_id}>
                        {src.title} (Retrieved {new Date(src.retrieved_at).toLocaleString()})
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </>
          )}
        </section>
      )}

      {activeTab === 'image' && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4 text-xs">
          <h2 className="text-sm font-semibold text-navy-900">Image Forensics Panel</h2>
          {imageBlobUrl && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <img
                src={imageBlobUrl}
                alt="Uploaded investigation asset"
                className="max-h-64 mx-auto rounded object-contain"
              />
            </div>
          )}
          {!imageAnalysis ? (
            <p className="text-slate-500">No image forensics record for this investigation.</p>
          ) : (
            <div className="space-y-3">
              <p>
                <strong>Classifier Status:</strong> {imageAnalysis.classifier_status}
              </p>
              <p>
                <strong>OCR Extracted Text:</strong> {imageAnalysis.ocr_text || 'None extracted'}
              </p>
              <p>
                <strong>Perceptual Hash Matches (authorized index):</strong>{' '}
                {imageAnalysis.hash_matches.length}
              </p>
              <div>
                <strong>Safe Metadata Summary:</strong>
                <pre className="mt-1 rounded bg-slate-100 p-2 overflow-x-auto">
                  {JSON.stringify(imageAnalysis.metadata_summary, null, 2)}
                </pre>
              </div>
              {imageAnalysis.limitations.length > 0 && (
                <ul className="list-disc pl-5 text-amber-900 bg-amber-50 p-2.5 rounded">
                  {imageAnalysis.limitations.map((l, idx) => (
                    <li key={idx}>{l}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      )}

      {activeTab === 'report' && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-navy-900">Persisted Report &amp; Export</h2>
            {report && (
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => void handleDownloadReport('html')}
                  className="rounded border border-slate-300 px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50"
                >
                  Download HTML
                </button>
                <button
                  type="button"
                  onClick={() => void handleDownloadReport('pdf')}
                  className="rounded bg-navy-800 px-3 py-1.5 font-medium text-white hover:bg-navy-900"
                >
                  Download PDF
                </button>
              </div>
            )}
          </div>
          {!report ? (
            <p className="text-slate-500">
              Report is not ready yet. Complete or resolve pending review to generate the report.
            </p>
          ) : (
            <div className="space-y-2">
              {report.demo_watermark && (
                <div className="rounded bg-amber-100 border border-amber-300 p-2 font-semibold text-amber-950">
                  {report.demo_watermark}
                </div>
              )}
              <p>
                <strong>Version:</strong> {report.version} | <strong>SHA-256:</strong>{' '}
                <code>{report.sha256}</code>
              </p>
              <div>
                <strong>Methodology:</strong>
                <ul className="list-disc pl-5 mt-1">
                  {report.methodology.map((m, i) => (
                    <li key={i}>{m}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </section>
      )}

      <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
        <h2 className="text-sm font-semibold text-navy-900">Execution Events</h2>
        {events.length === 0 ? (
          <p className="text-xs text-slate-500">No events recorded yet.</p>
        ) : (
          <ol className="space-y-2 text-xs">
            {events.map((ev) => (
              <li key={ev.id} className="flex flex-wrap items-baseline gap-2 border-l-2 border-teal-600 pl-3">
                <span className="font-mono text-slate-400">#{ev.sequence}</span>
                <span className="font-semibold text-slate-800">{ev.stage}</span>
                <span className="text-slate-700">{ev.safe_message}</span>
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
