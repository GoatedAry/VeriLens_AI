import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Link, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient, ApiError } from '../src/api/client';
import { InvestigationDetailPage } from '../src/pages/InvestigationDetailPage';
import type { ClaimWithVerdictResponse, EvidenceRecord, InvestigationDetail, InvestigationStatus, ReportSchema } from '../src/types/api';

const auth = vi.hoisted(() => ({ token: 'case-token' as string | null, user: { user_id: 'owner' } }));
vi.mock('../src/auth/AuthContext', () => ({ useAuth: () => auth }));

const date = '2026-04-01T12:00:00Z';
function detail(status: InvestigationStatus, overrides: Partial<InvestigationDetail> = {}): InvestigationDetail {
  return {
    id: 'case-a', input_type: 'text', input_text: 'A civic claim', input_url: null, upload_id: null,
    status, stage: status, mode: 'demo', error_code: null, version: 1, created_at: date, updated_at: date,
    claims: [], limitations: ['Only retrieved documents were examined.'], pending_review: null, ...overrides,
  };
}
const documentA: EvidenceRecord = {
  evidence_id: 'e-a', investigation_id: 'case-a', source_id: 's-a', title: 'City bulletin',
  canonical_url: 'https://example.test/bulletin', source_kind: 'web', published_at: date,
  retrieved_at: date, content_hash: 'fixture', passage: 'Council released a bulletin.',
  locator: 'paragraph 2', retrieval_score: 0.8, quality_flags: {}, origin_group: 'city', fetch_status: 'ok',
};
const documentB: EvidenceRecord = {
  ...documentA, evidence_id: 'e-b', source_id: 's-b', title: 'Local minutes',
  canonical_url: 'javascript:alert(1)', passage: 'Minutes describe a different vote.',
};
const claim: ClaimWithVerdictResponse = {
  claim: {
    id: 'claim-a', investigation_id: 'case-a', ordinal: 1, original_span: 'A civic claim',
    normalized_claim: 'The council held a vote.', checkable: true, uncertainty: 'Meeting date unclear.',
  },
  verdict: {
    claim_id: 'claim-a', label: 'partially_supported', rationale: 'The documents describe different events.',
    supporting_evidence_ids: ['e-a'], contradictory_evidence_ids: ['e-b'], context_evidence_ids: [],
    limitations: ['The draft was unavailable.'], verification_status: 'verified',
  },
  evidence: [documentA, documentB],
};
const report: ReportSchema = {
  investigation_id: 'case-a', version: 2, mode: 'demo', generated_at: date, sha256: 'fixture-hash',
  input_type: 'text', input_summary: '<img src=x onerror=alert(1)>', claims: [claim], image_analysis: null,
  methodology: ['Compared retrieved passages.'], limitations: ['Report limitation.'], demo_watermark: 'DEMO — test report',
};
let current: InvestigationDetail;
const getProgress = (id: string, sequence = 0) => ({
  investigation_id: id, status: current.status, stage: current.stage,
  events: sequence >= current.version ? [] : [{
    id: 'event-' + current.version, sequence: current.version, stage: current.stage,
    event_type: 'stage', safe_message: 'Persisted worker event', created_at: date,
  }],
});

function show() {
  const tree = () => (
    <MemoryRouter initialEntries={['/investigations/case-a']}>
      <Link to="/investigations/case-b">Open another case</Link>
      <Routes><Route path="/investigations/:id" element={<InvestigationDetailPage />} /></Routes>
    </MemoryRouter>
  );
  return { tree, ...render(tree()) };
}

async function openTab(name: RegExp) {
  fireEvent.click(await screen.findByRole('tab', { name }));
}

beforeEach(() => {
  auth.token = 'case-token';
  current = detail('completed');
  vi.spyOn(apiClient, 'getEvents').mockImplementation(async (_token, id, sequence) => getProgress(id, sequence));
  vi.spyOn(apiClient, 'getInvestigation').mockImplementation(async (_token, id) =>
    id === 'case-a' ? current : { ...current, id, input_text: 'Second investigation' });
  vi.spyOn(apiClient, 'getClaims').mockResolvedValue([claim]);
  vi.spyOn(apiClient, 'getEvidence').mockResolvedValue([documentA, documentB]);
  vi.spyOn(apiClient, 'getTimeline').mockResolvedValue({
    investigation_id: 'case-a', qualification: 'Earliest date reflects retrieved sources only.',
    dated_sources: [{ ...documentA, publisher: 'City Clerk' }],
    unknown_date_sources: [{ ...documentB, publisher: null, published_at: null }],
  });
  vi.spyOn(apiClient, 'getImageAnalysis').mockResolvedValue(null);
  vi.spyOn(apiClient, 'getReport').mockResolvedValue(report);
  const NativeURL = URL;
  vi.stubGlobal('URL', class extends NativeURL {
    static createObjectURL = vi.fn(() => 'blob:test');
    static revokeObjectURL = vi.fn();
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('investigation detail with mocked API', () => {
  it.each([
    ['queued', 'Queued', true], ['running', 'Running', true], ['needs_review', 'Needs Review', true],
    ['completed', 'Completed', false], ['partial', 'Partial', false], ['failed', 'Failed', false],
    ['canceled', 'Canceled', false],
  ] satisfies [InvestigationStatus, string, boolean][])('renders the %s lifecycle state', async (status, label, cancellable) => {
    current = detail(status);
    show();
    expect(await screen.findByText(label, { exact: true })).toBeVisible();
    expect(Boolean(screen.queryByRole('button', { name: 'Cancel Investigation' }))).toBe(cancellable);
    expect(Boolean(screen.queryByRole('heading', { name: 'Human Clarification Required' }))).toBe(status === 'needs_review');
  });

  it('shows real claim associations, filters evidence, validates source links, and preserves timeline qualification', async () => {
    show();
    expect(await screen.findByText('Meeting date unclear.', { exact: false })).toBeVisible();
    expect(screen.getByText('Supporting evidence (1)')).toBeVisible();
    const claims = screen.getByRole('tab', { name: /Claims/ });
    claims.focus();
    fireEvent.keyDown(claims, { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: /Evidence/ })).toHaveFocus();
    expect(screen.getByRole('link', { name: 'Source: City bulletin' })).toHaveAttribute('href', documentA.canonical_url);
    expect(screen.queryByRole('link', { name: 'Source: Local minutes' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Contradicting' }));
    expect(screen.getByText('Claim #1 · Contradicting')).toBeVisible();
    expect(screen.queryByText('City bulletin')).not.toBeInTheDocument();
    await openTab(/Timeline/);
    expect(screen.getByText('Earliest date reflects retrieved sources only.')).toBeVisible();
    expect(screen.getByText('Unknown Publication Date (1)')).toBeVisible();
  });

  it('keeps loaded data visible when a panel fails and retries that presentation', async () => {
    vi.mocked(apiClient.getEvidence).mockRejectedValueOnce(new Error('Evidence unavailable'));
    show();
    await openTab(/Evidence/);
    expect(screen.getByRole('heading', { name: 'A civic claim' })).toBeVisible();
    expect(screen.getByRole('alert')).toHaveTextContent('Evidence unavailable');
    fireEvent.click(screen.getByRole('button', { name: 'Retry section' }));
    expect(await screen.findByText('City bulletin')).toBeVisible();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('validates and submits clarification, then refreshes and can cancel the queued case', async () => {
    current = detail('needs_review');
    const submit = vi.spyOn(apiClient, 'submitReview').mockImplementation(async () => {
      current = detail('queued', { version: 2 });
      return { investigation_id: 'case-a', review_id: 'review-a', status: 'queued', message: 'Accepted' };
    });
    const cancel = vi.spyOn(apiClient, 'cancelInvestigation').mockImplementation(async () => {
      current = detail('canceled', { version: 3 });
      return { status: 'canceled' };
    });
    show();
    const button = await screen.findByRole('button', { name: 'Submit Clarification & Resume' });
    fireEvent.click(button);
    expect(screen.getByRole('alert')).toHaveTextContent('2,000 characters');
    fireEvent.change(screen.getByLabelText('Clarification details'), { target: { value: '  The March vote  ' } });
    fireEvent.click(button);
    await screen.findByText('Queued', { exact: true });
    expect(submit).toHaveBeenCalledWith('case-token', 'case-a', 'The March vote', 'provide_context', expect.any(AbortSignal));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel Investigation' }));
    await screen.findByText('Canceled', { exact: true });
    expect(cancel).toHaveBeenCalledWith('case-token', 'case-a', expect.any(AbortSignal));
  });

  it('checks changes with a cursor, does not overlap slow polls, and cleans up on sign-out', async () => {
    vi.useFakeTimers();
    current = detail('running');
    const app = show();
    await act(async () => {});
    const progress = vi.mocked(apiClient.getEvents);
    let signal: AbortSignal | undefined;
    progress.mockImplementationOnce((_token, _id, _cursor, nextSignal) => {
      signal = nextSignal;
      return new Promise(() => {});
    });
    await act(async () => vi.advanceTimersByTimeAsync(2500));
    await act(async () => vi.advanceTimersByTimeAsync(10_000));
    expect(progress).toHaveBeenCalledTimes(2);
    expect(progress.mock.calls[1][2]).toBe(1);
    expect(apiClient.getClaims).toHaveBeenCalledTimes(1);
    auth.token = null;
    app.rerender(app.tree());
    expect(signal?.aborted).toBe(true);
    await act(async () => vi.advanceTimersByTimeAsync(10_000));
    expect(progress).toHaveBeenCalledTimes(2);
  });

  it('refreshes results on a progress transition and stops polling a terminal case', async () => {
    vi.useFakeTimers();
    current = detail('running');
    show();
    await act(async () => {});
    current = detail('partial', { version: 2 });
    await act(async () => vi.advanceTimersByTimeAsync(2500));
    expect(screen.getByText('Partial', { exact: true })).toBeVisible();
    expect(apiClient.getClaims).toHaveBeenCalledTimes(2);
    expect(apiClient.getReport).toHaveBeenCalledTimes(1);
    await act(async () => vi.advanceTimersByTimeAsync(10_000));
    expect(apiClient.getEvents).toHaveBeenCalledTimes(2);
  });

  it('discards a response from a previous route even if the transport resolves after abort', async () => {
    const previous = getProgress('case-a');
    let resolve!: (value: typeof previous) => void;
    vi.mocked(apiClient.getEvents).mockReturnValueOnce(new Promise(done => { resolve = done; }));
    show();
    const signal = vi.mocked(apiClient.getEvents).mock.calls[0][3];
    fireEvent.click(screen.getByRole('link', { name: 'Open another case' }));
    await screen.findByRole('heading', { name: 'Second investigation' });
    expect(signal?.aborted).toBe(true);
    await act(async () => resolve(previous));
    expect(screen.queryByText('A civic claim')).not.toBeInTheDocument();
    expect(apiClient.getInvestigation).not.toHaveBeenCalledWith('case-token', 'case-a', expect.anything());
  });

  it('revokes authenticated image previews on exit and keeps OCR and metadata as text', async () => {
    current = detail('completed', { input_type: 'image', upload_id: 'upload-a' });
    vi.mocked(apiClient.getImageAnalysis).mockResolvedValue({
      id: 'assessment', investigation_id: 'case-a', upload_id: 'upload-a', metadata_summary: { make: '<camera>' },
      ocr_text: 'Recorded OCR', hash_matches: [], classifier_status: 'not_evaluated',
      signals: {}, limitations: [], created_at: date,
    });
    const blob = vi.spyOn(apiClient, 'fetchProtectedBlob').mockResolvedValue(new Blob(['fixture'], { type: 'image/png' }));
    show();
    const imageTab = await screen.findByRole('tab', { name: /Image Forensics/ });
    await act(async () => { fireEvent.click(imageTab); });
    expect(await screen.findByAltText('Uploaded investigation asset')).toHaveAttribute('src', 'blob:test');
    expect(screen.getByText('Recorded OCR')).toBeVisible();
    expect(screen.getByText(/<camera>/)).toBeVisible();
    const request = blob.mock.calls[0];
    expect(request.slice(0, 2)).toEqual(['case-token', apiClient.getUploadPreviewUrl('upload-a')]);
    await openTab(/Timeline/);
    expect(request[2]?.aborted).toBe(true);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:test');
  });

  it('distinguishes a report that is not ready and downloads both formats as files', async () => {
    vi.mocked(apiClient.getReport).mockRejectedValueOnce(new ApiError(409, 'pending', 'Report is not ready.'));
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download);
    });
    const fetch = vi.spyOn(apiClient, 'fetchProtectedBlob').mockResolvedValue(new Blob(['<html>report</html>']));
    const app = show();
    await openTab(/Report & Export/);
    expect(screen.getByText(/Report is not ready yet/)).toBeVisible();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: 'Open another case' }));
    await openTab(/Report & Export/);
    const panel = screen.getByRole('tabpanel', { name: 'Report & Export' });
    expect(within(panel).getByText(report.input_summary)).toBeVisible();
    expect(panel.querySelector('img')).toBeNull();
    fireEvent.click(within(panel).getByRole('button', { name: 'Download HTML' }));
    await waitFor(() => expect(names).toContain('verilens-report-case-b.html'));
    fireEvent.click(within(panel).getByRole('button', { name: 'Download PDF' }));
    await waitFor(() => expect(names).toContain('verilens-report-case-b.pdf'));
    expect(fetch.mock.calls.map((call) => call.slice(0, 2))).toEqual([
      ['case-token', apiClient.getReportDownloadUrl('case-b', 'html')],
      ['case-token', apiClient.getReportDownloadUrl('case-b', 'pdf')],
    ]);
    app.unmount();
    expect(fetch.mock.calls[1][2]?.aborted).toBe(true);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:test');
  });
});
