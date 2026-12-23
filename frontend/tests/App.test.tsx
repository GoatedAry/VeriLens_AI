import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { AppRoutes } from '../src/App';
import { AuthProvider } from '../src/auth/AuthContext';

describe('VeriLens Frontend Phase 1 Shell', () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.restoreAllMocks();
    vi.stubEnv('VITE_APP_MODE', 'demo');
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query === '(prefers-reduced-motion: reduce)',
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
  });
  afterEach(() => vi.unstubAllGlobals());

  it('renders landing page with demo banner and limitations notice', async () => {
    render(
      <MemoryRouter initialEntries={['/']}>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/DEMO — fixture data mode active/i)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Limitations & Privacy Notice/i })).toBeInTheDocument();
    for (const action of screen.getAllByRole('link', { name: 'Start Investigation' })) {
      expect(action).toHaveAttribute('href', '/login');
    }
    expect(screen.queryByRole('link', { name: 'View Dashboard' })).not.toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(document.querySelector('.scene-robot')).toHaveAttribute('src', '/landing-assets/hero-robot.png');
    expect(document.querySelector('canvas')).toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: /Verify/i }));
    expect(screen.getByText(/Test every layer of the claim\./i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Inspect 03 Natural Language Inference/i }));
    expect(screen.getByText(/Subsystem 03 \/ 06/i)).toBeInTheDocument();

    const scanTrigger = screen.getByRole('button', { name: /Inspect VeriLens Sentinel investigation unit/i });
    fireEvent.click(scanTrigger);
    expect(screen.getByRole('complementary', { name: /Investigation unit telemetry/i })).toBeVisible();
    const closeScan = screen.getByRole('button', { name: /Close unit inspection/i });
    closeScan.focus();
    fireEvent.click(closeScan);
    expect(scanTrigger).toHaveFocus();

    fireEvent.click(screen.getAllByRole('link', { name: 'Start Investigation' })[0]);
    expect(await screen.findByRole('heading', { name: 'Demo workspace' })).toBeInTheDocument();
  });

  it('offers the investigation form and dashboard to an authenticated landing visitor', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(
      JSON.stringify({ user_id: 'demo-analyst-1', display_name: 'Demo Analyst', role: 'user', mode: 'demo' }),
      { headers: { 'Content-Type': 'application/json' } },
    ));
    sessionStorage.setItem('verilens_access_token', 'fake-token');

    render(
      <MemoryRouter initialEntries={['/']}>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </MemoryRouter>,
    );

    const dashboard = await screen.findByRole('link', { name: 'View Dashboard' });
    expect(dashboard).toHaveAttribute('href', '/dashboard');
    for (const action of screen.getAllByRole('link', { name: 'Start Investigation' })) {
      expect(action).toHaveAttribute('href', '/investigations/new');
    }
    fireEvent.click(screen.getAllByRole('link', { name: 'Start Investigation' })[0]);
    expect(await screen.findByRole('heading', { name: 'New Investigation' })).toBeInTheDocument();
  });

  it('redirects unauthenticated users from /dashboard to /login', async () => {
    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByRole('heading', { name: 'Demo workspace' })).toBeInTheDocument();
  });

  it('validates empty text submission in NewInvestigationPage when authenticated', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          user_id: 'demo-analyst-1',
          display_name: 'Demo Analyst',
          role: 'user',
          mode: 'demo',
          capabilities: {
            ocr_enabled: true,
            image_classifier_enabled: false,
            live_search_configured: false,
            fact_check_configured: false,
            llm_configured: false,
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    sessionStorage.setItem('verilens_access_token', 'fake-token');

    render(
      <MemoryRouter initialEntries={['/investigations/new']}>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </MemoryRouter>,
    );

    const submitBtn = await screen.findByRole('button', { name: /Submit Investigation/i });
    fireEvent.click(submitBtn);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Text must be between 1 and 12,000 characters/i,
    );

    const urlTab = screen.getByRole('tab', { name: /Article URL/i });
    fireEvent.click(urlTab);
    expect(screen.getByLabelText(/Public article URL/i)).toBeInTheDocument();
  });

  it('renders InvestigationDetailPage tabs, evidence, timeline, image, and report export', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      const jsonResp = (data: unknown) =>
        new Response(JSON.stringify(data), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      if (url.endsWith('/api/v1/me')) {
        return jsonResp({
          user_id: 'demo-analyst-1',
          display_name: 'Demo Analyst',
          role: 'user',
          mode: 'demo',
          capabilities: {
            ocr_enabled: true,
            image_classifier_enabled: false,
            live_search_configured: false,
            fact_check_configured: false,
            llm_configured: false,
          },
        });
      }
      if (url.endsWith('/api/v1/investigations/inv-123')) {
        return jsonResp({
          id: 'inv-123',
          input_type: 'text',
          input_text: 'Harbor District built a 12 MW solar microgrid.',
          input_url: null,
          upload_id: null,
          status: 'completed',
          stage: 'completed',
          mode: 'demo',
          error_code: null,
          version: 2,
          created_at: '2026-04-02T10:00:00Z',
          updated_at: '2026-04-02T10:01:00Z',
          claims: [],
          limitations: ['DEMO — fixture data mode active.'],
          pending_review: null,
        });
      }
      if (url.includes('/events')) {
        return jsonResp({
          investigation_id: 'inv-123',
          status: 'completed',
          stage: 'completed',
          events: [
            {
              id: 'ev-1',
              sequence: 1,
              stage: 'planner',
              event_type: 'node_stage',
              safe_message: 'Planner routing text investigation.',
              created_at: '2026-04-02T10:00:05Z',
            },
          ],
        });
      }
      if (url.endsWith('/claims')) {
        return jsonResp([
          {
            claim: {
              id: 'c-1',
              investigation_id: 'inv-123',
              ordinal: 1,
              original_span: 'Harbor District built a 12 MW solar microgrid.',
              normalized_claim: 'Harbor District built a 12 MW solar microgrid.',
              checkable: true,
            },
            verdict: {
              claim_id: 'c-1',
              label: 'supported',
              rationale: 'Verified by utility and comptroller records.',
              supporting_evidence_ids: ['e-1'],
              contradictory_evidence_ids: [],
              context_evidence_ids: [],
              limitations: [],
              verification_status: 'verified',
            },
            evidence: [],
          },
        ]);
      }
      if (url.endsWith('/evidence')) {
        return jsonResp([
          {
            evidence_id: 'e-1',
            investigation_id: 'inv-123',
            source_id: 's-1',
            title: 'Regional Energy Monitor',
            canonical_url: 'https://demo.verilens.local/articles/solar-microgrid-pilot',
            source_kind: 'web',
            published_at: '2026-04-02T09:00:00Z',
            retrieved_at: '2026-04-02T10:00:10Z',
            content_hash: 'abc123',
            passage: 'Harbor District Utilities Authority commissioned a 12-megawatt solar microgrid.',
            locator: 'chunk:0;chars:0-80',
            retrieval_score: 0.92,
            quality_flags: {},
            origin_group: 'regional-energy-monitor',
            fetch_status: 'ok',
          },
        ]);
      }
      if (url.endsWith('/timeline')) {
        return jsonResp({
          investigation_id: 'inv-123',
          dated_sources: [
            {
              source_id: 's-1',
              title: 'Regional Energy Monitor',
              canonical_url: null,
              publisher: 'Regional Energy Monitor',
              origin_group: 'regional-energy-monitor',
              published_at: '2026-04-02T09:00:00Z',
              retrieved_at: '2026-04-02T10:00:10Z',
              fetch_status: 'ok',
            },
          ],
          unknown_date_sources: [],
          qualification: 'Earliest date shown reflects retrieved sources only.',
        });
      }
      if (url.endsWith('/image')) {
        return jsonResp(null);
      }
      if (url.endsWith('/report')) {
        return jsonResp({
          investigation_id: 'inv-123',
          version: 1,
          mode: 'demo',
          generated_at: '2026-04-02T10:01:00Z',
          sha256: 'deadbeef1234',
          input_type: 'text',
          input_summary: 'Harbor District built a 12 MW solar microgrid.',
          claims: [],
          image_analysis: null,
          methodology: ['NLI + citation checks'],
          limitations: ['DEMO — fixture data'],
          demo_watermark: 'DEMO — fixture data',
        });
      }
      return jsonResp({});
    });

    sessionStorage.setItem('verilens_access_token', 'fake-token');
    render(
      <MemoryRouter initialEntries={['/investigations/inv-123']}>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Verified by utility and comptroller records/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: /Timeline/i }));
    expect(await screen.findByText(/Dated Sources \(1\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /Report & Export/i }));
    expect(await screen.findByRole('button', { name: /Download PDF/i })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalled();
  });
});
