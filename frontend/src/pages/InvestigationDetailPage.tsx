import { ArrowLeft } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { StatusBadge } from '../components/StatusBadge';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { LoadingState } from '../components/ui/LoadingState';
import { Panel } from '../components/ui/Surface';
import { Tabs } from '../components/ui/Tabs';
import type { InvestigationStatus } from '../types/api';
import {
  ClaimsPanel, DateTime, EvidencePanel, ImagePanel, Limitations, ReportPanel, TimelinePanel,
  type ExportFormat, type StanceFilter,
} from './InvestigationPanels';
import { errorMessage, isTerminal, useInvestigationDetail, type DetailTab } from './useInvestigationDetail';
import '../styles/investigation-detail.css';

const statusDescriptions: Record<InvestigationStatus, string> = {
  queued: 'Waiting for a worker.',
  running: 'Investigation in progress.',
  needs_review: 'Waiting for your clarification.',
  completed: 'Investigation complete.',
  partial: 'Some results are available. Review the recorded limitations.',
  failed: 'Investigation stopped before completion.',
  canceled: 'Investigation canceled.',
};

interface DownloadScope {
  controller: AbortController;
  urls: Map<string, number>;
  busy: boolean;
}

function useReportDownload(id: string, token: string) {
  const scope = useRef<DownloadScope | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const current: DownloadScope = { controller: new AbortController(), urls: new Map(), busy: false };
    scope.current = current;
    setDownloading(false);
    setError(null);
    return () => {
      current.controller.abort();
      for (const [url, timer] of current.urls) {
        window.clearTimeout(timer);
        URL.revokeObjectURL(url);
      }
      scope.current = null;
    };
  }, [id, token]);

  async function download(format: ExportFormat) {
    const current = scope.current;
    if (!current || current.busy) return;
    const { signal } = current.controller;
    current.busy = true;
    setDownloading(true);
    setError(null);
    try {
      const body = await apiClient.fetchProtectedBlob(token, apiClient.getReportDownloadUrl(id, format), signal);
      if (signal.aborted) return;
      const url = URL.createObjectURL(new Blob([body], { type: 'application/octet-stream' }));
      const timer = window.setTimeout(() => {
        URL.revokeObjectURL(url);
        current.urls.delete(url);
      }, 1000);
      current.urls.set(url, timer);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'verilens-report-' + id.slice(0, 8) + '.' + format;
      document.body.appendChild(anchor);
      try { anchor.click(); } finally { anchor.remove(); }
    } catch (failure) {
      if (!signal.aborted) setError(errorMessage(failure, 'Report download failed.'));
    } finally {
      current.busy = false;
      if (!signal.aborted) setDownloading(false);
    }
  }

  return { download, downloading, error };
}

export function InvestigationDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { token, user } = useAuth();
  return id && token ? <InvestigationCase key={id + ':' + (user?.user_id ?? '')} id={id} token={token} /> : null;
}

function InvestigationCase({ id, token }: { id: string; token: string }) {
  const { snapshot, loading, error, retry, action, actionError, mutate } = useInvestigationDetail(id, token);
  const exports = useReportDownload(id, token);
  const [tab, setTab] = useState<DetailTab>('claims');
  const [stance, setStance] = useState<StanceFilter>('all');
  const [clarification, setClarification] = useState('');
  const [reviewError, setReviewError] = useState<string | null>(null);

  async function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const message = clarification.trim();
    if (!message || Array.from(message).length > 2000) {
      setReviewError('Enter between 1 and 2,000 characters of clarification.');
      return;
    }
    setReviewError(null);
    if (await mutate('review', (signal) => apiClient.submitReview(token, id, message, 'provide_context', signal))) {
      setClarification('');
    }
  }

  const back = <Link className="case-source" to="/dashboard"><ArrowLeft size={16} aria-hidden="true" />Back to history</Link>;
  if (!snapshot) return (
    <div className="space-y-4">
      {back}
      {loading ? <div><LoadingState label="Loading investigation…" /></div> : (
        <Panel className="space-y-3">
          <p role="alert" className="ws-alert">{error ?? 'Investigation unavailable.'}</p>
          <Button variant="secondary" onClick={() => void retry()}>Try again</Button>
        </Panel>
      )}
    </div>
  );

  const { detail, events, claims, evidence, timeline, image, report, errors } = snapshot;
  const title = detail.input_text || detail.input_url || (detail.upload_id ? 'Image Investigation' : 'Investigation');

  function panel(name: DetailTab, content: ReactNode) {
    return (
      <div className="space-y-3">
        {errors[name] && (
          <div className="ws-alert flex flex-wrap items-center justify-between gap-3" role="alert">
            <p>{errors[name]}</p>
            <Button variant="secondary" disabled={loading || Boolean(action)} onClick={() => void retry()}>Retry section</Button>
          </div>
        )}
        {content}
      </div>
    );
  }

  return (
    <div className="case-page space-y-5">
      {back}
      <Panel aria-labelledby="case-title" className="case-header space-y-4">
        <div className="case-row">
          <div className="flex flex-wrap items-center gap-2" role="status">
            <StatusBadge status={detail.status} />
            <Badge>{detail.input_type === 'url' ? 'URL' : detail.input_type}</Badge>
            <span className="ws-muted">Stage: {detail.stage}</span>
          </div>
          {!isTerminal(detail.status) && (
            <Button variant="danger" disabled={Boolean(action)}
              onClick={() => void mutate('cancel', (signal) => apiClient.cancelInvestigation(token, id, signal))}>
              {action === 'cancel' ? 'Canceling…' : 'Cancel Investigation'}
            </Button>
          )}
        </div>
        <h1 id="case-title">{title}</h1>
        <div className="case-meta">
          <span>Created <DateTime value={detail.created_at} /></span>
          <span>Updated <DateTime value={detail.updated_at} /></span>
          {detail.mode === 'demo' && <Badge tone="warning">DEMO — fixture data</Badge>}
        </div>
        <p className="ws-muted">{statusDescriptions[detail.status]}{detail.error_code && ' (' + detail.error_code + ')'}</p>
        <Limitations items={detail.limitations} />
      </Panel>
      {error && (
        <div role="alert" className="ws-alert flex flex-wrap items-center justify-between gap-3">
          <p>{error} <span>Showing the last loaded results.</span></p>
          <Button variant="secondary" disabled={loading || Boolean(action)} onClick={() => void retry()}>Retry update</Button>
        </div>
      )}
      {actionError && <p role="alert" className="ws-alert">{actionError}</p>}
      {detail.status === 'needs_review' && (
        <Panel aria-labelledby="review-heading" className="case-review space-y-3">
          <h2 id="review-heading" className="ws-section-title">Human Clarification Required</h2>
          <p>{detail.pending_review?.reason || 'Provide missing subject, date, or geographic context to resume verification.'}</p>
          <form className="space-y-3" onSubmit={(event) => void review(event)} noValidate>
            <div className="ws-field">
              <label htmlFor="review-clarification">Clarification details</label>
              <textarea className="vl-input" id="review-clarification" rows={3} required
                value={clarification} onChange={(event) => setClarification(event.target.value)}
                disabled={Boolean(action)} placeholder="Specify the organization, date, location, or context" />
            </div>
            {reviewError && <p role="alert" className="ws-alert">{reviewError}</p>}
            <Button type="submit" disabled={Boolean(action)}>
              {action === 'review' ? 'Resuming…' : 'Submit Clarification & Resume'}
            </Button>
          </form>
        </Panel>
      )}
      <div className="case-grid">
        <section className="case-results" aria-label="Investigation results">
          <Tabs<DetailTab> label="Investigation sections" value={tab} onChange={setTab} tabs={[
            { value: 'claims', label: 'Claims & Verdicts (' + claims.length + ')', panel: panel('claims', <ClaimsPanel claims={claims} evidence={evidence} />) },
            { value: 'evidence', label: 'Evidence (' + evidence.length + ')', panel: panel('evidence', <EvidencePanel claims={claims} evidence={evidence} filter={stance} setFilter={setStance} />) },
            { value: 'timeline', label: 'Timeline', panel: panel('timeline', <TimelinePanel timeline={timeline} />) },
            { value: 'image', label: 'Image Forensics', panel: panel('image', <ImagePanel uploadId={detail.upload_id} token={token} image={image} />) },
            { value: 'report', label: 'Report & Export', panel: panel('report', <ReportPanel report={report} unavailable={Boolean(errors.report)} {...exports} />) },
          ]} />
        </section>
        <Panel aria-labelledby="execution-heading" className="case-events space-y-4">
          <h2 id="execution-heading" className="ws-section-title">Execution Events</h2>
          {events.length === 0 ? <p className="ws-muted">No events recorded yet.</p> : (
            <ol className="case-chronology">
              {events.map((event) => (
                <li key={event.id}>
                  <div className="case-meta">
                    <span className="font-mono">#{event.sequence}</span>
                    <DateTime value={event.created_at} />
                  </div>
                  <p className="font-semibold">{event.stage}</p>
                  <p className="ws-muted">{event.safe_message}</p>
                </li>
              ))}
            </ol>
          )}
        </Panel>
      </div>
    </div>
  );
}
