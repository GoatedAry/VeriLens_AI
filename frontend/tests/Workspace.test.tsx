import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from '../src/api/client';
import { DashboardPage } from '../src/pages/DashboardPage';
import { NewInvestigationPage } from '../src/pages/NewInvestigationPage';
import { SettingsPage } from '../src/pages/SettingsPage';
import type { InvestigationListResponse, InvestigationSummary, MeResponse } from '../src/types/api';

const account: MeResponse = {
  user_id: 'private-user', display_name: 'Ada Verifier', role: 'user', mode: 'demo',
  capabilities: { ocr_enabled: true, image_classifier_enabled: false, live_search_configured: false,
    fact_check_configured: true, llm_configured: false },
};
const logout = vi.fn();
vi.mock('../src/auth/AuthContext', () => ({
  useAuth: () => ({ token: 'workspace-token', user: account, logout }),
}));

const row: InvestigationSummary = {
  id: 'case-text', input_type: 'text', input_preview: 'Civic bridge records', status: 'completed',
  stage: 'report', mode: 'demo', created_at: '2026-04-01T12:00:00Z', updated_at: '2026-04-01T12:00:00Z',
};
const list = (items: InvestigationSummary[]): InvestigationListResponse => ({ items, next_cursor: null });
const uploaded: Awaited<ReturnType<typeof apiClient.uploadImage>> = {
  id: 'upload-a', mime_type: 'image/png', byte_size: 9, width: 1, height: 1,
  sha256: 'test', status: 'ready', created_at: row.created_at,
};
const created: Awaited<ReturnType<typeof apiClient.createInvestigation>> = {
  investigation_id: 'created', job_id: 'job', status: 'queued', stage: 'queued',
  mode: 'demo', status_url: '/api/v1/investigations/created',
};

function DetailDestination() {
  return <h1>Detail {useParams().id}</h1>;
}

function show(page: 'dashboard' | 'investigations/new' | 'settings') {
  return render(
    <MemoryRouter initialEntries={['/' + page]}>
      <div data-verilens-route="workspace">
        <Routes>
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/investigations/new" element={<NewInvestigationPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/investigations/:id" element={<DetailDestination />} />
        </Routes>
      </div>
    </MemoryRouter>,
  );
}

async function uploadSelection() {
  fireEvent.click(screen.getByRole('tab', { name: 'Image / Screenshot' }));
  const file = new File(['fixture'], 'sample.png', { type: 'image/png' });
  fireEvent.change(screen.getByLabelText('Upload an image'), { target: { files: [file] } });
  await screen.findByAltText('Selected upload preview');
  return file;
}

function submit() {
  fireEvent.click(screen.getByRole('button', { name: 'Submit Investigation' }));
}

beforeEach(() => {
  logout.mockReset();
  const NativeURL = URL;
  vi.stubGlobal('URL', class extends NativeURL {
    static createObjectURL = vi.fn(() => 'blob:workspace-test');
    static revokeObjectURL = vi.fn();
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('workspace with mocked API', () => {
  it('loads real response fields into history, searches the current results, filters, and opens a case', async () => {
    const pending = vi.spyOn(apiClient, 'listInvestigations').mockResolvedValue(list([row]));
    show('dashboard');
    expect(screen.getByText('Loading investigations…')).toBeInTheDocument();
    await screen.findByRole('link', { name: row.input_preview });
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'missing' } });
    expect(screen.getByText('No investigations found.')).toBeInTheDocument();
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: ' REPORT ' } });
    expect(screen.getByRole('link', { name: row.input_preview })).toBeVisible();
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'completed' } });
    fireEvent.change(screen.getByLabelText('Input type'), { target: { value: 'text' } });
    await waitFor(() => expect(pending).toHaveBeenLastCalledWith('workspace-token', { status: 'completed', input_type: 'text' }));
    fireEvent.click(await screen.findByRole('link', { name: 'Open' }));
    expect(screen.getByRole('heading', { name: 'Detail case-text' })).toBeVisible();
  });

  it('recovers from list and deletion failures and removes the case after success', async () => {
    vi.spyOn(apiClient, 'listInvestigations').mockRejectedValueOnce(new Error('List unavailable')).mockResolvedValue(list([row]));
    const remove = vi.spyOn(apiClient, 'deleteInvestigation').mockRejectedValueOnce(new Error('Delete unavailable')).mockResolvedValue(undefined);
    show('dashboard');
    expect(await screen.findByRole('alert')).toHaveTextContent('List unavailable');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    const action = await screen.findByRole('button', { name: 'Delete investigation case-text' });
    fireEvent.click(action);
    expect(await screen.findByRole('alert')).toHaveTextContent('Delete unavailable');
    fireEvent.click(action);
    expect(await screen.findByText('No investigations found.')).toBeVisible();
    expect(remove).toHaveBeenCalledTimes(2);
  });

  it('ignores a stale list response after the filter changes', async () => {
    let finish!: (result: InvestigationListResponse) => void;
    vi.spyOn(apiClient, 'listInvestigations').mockReturnValueOnce(new Promise(resolve => { finish = resolve; }))
      .mockResolvedValue(list([]));
    show('dashboard');
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'failed' } });
    await screen.findByText('No investigations found.');
    await act(async () => finish(list([row])));
    expect(screen.queryByText(row.input_preview)).not.toBeInTheDocument();
  });

  it('uses keyboard tabs, validates URLs, and submits only the selected input', async () => {
    const create = vi.spyOn(apiClient, 'createInvestigation').mockResolvedValue(created);
    show('investigations/new');
    const textTab = screen.getByRole('tab', { name: 'Text Claim' });
    textTab.focus();
    fireEvent.keyDown(textTab, { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: 'Article URL' })).toHaveFocus();
    const field = screen.getByLabelText(/Public article URL/);
    fireEvent.change(field, { target: { value: 'https://user:secret@example.test/article' } });
    submit();
    expect(screen.getByRole('alert')).toHaveTextContent('without credentials');
    expect(create).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: 'https://example.test/article' } });
    submit();
    expect(await screen.findByRole('heading', { name: 'Detail created' })).toBeVisible();
    expect(create).toHaveBeenCalledWith('workspace-token', expect.objectContaining({
      input_type: 'url', url: 'https://example.test/article', text: undefined,
      options: { include_image_analysis: false }, idempotency_key: expect.any(String),
    }));
  });

  it('prevents duplicate text submissions and keeps the same key on retry', async () => {
    let fail!: (error: Error) => void;
    const create = vi.spyOn(apiClient, 'createInvestigation')
      .mockReturnValueOnce(new Promise((_, reject) => { fail = reject; })).mockResolvedValue(created);
    show('investigations/new');
    fireEvent.change(screen.getByLabelText('Claim or excerpt'), { target: { value: '  A claim  ' } });
    submit();
    fireEvent.submit(screen.getByRole('button', { name: 'Submit Investigation' }).closest('form')!);
    expect(create).toHaveBeenCalledTimes(1);
    await act(async () => fail(new Error('Network interrupted')));
    expect(await screen.findByRole('alert')).toHaveTextContent('Network interrupted');
    submit();
    await screen.findByRole('heading', { name: 'Detail created' });
    expect(create.mock.calls[0][1]).toEqual(create.mock.calls[1][1]);
    expect(create.mock.calls[1][1].text).toBe('A claim');
  });

  it('keeps the preview after upload failure and reuses a successful upload when creation fails', async () => {
    const upload = vi.spyOn(apiClient, 'uploadImage').mockRejectedValueOnce(new Error('Upload unavailable')).mockResolvedValue(uploaded);
    const create = vi.spyOn(apiClient, 'createInvestigation').mockRejectedValueOnce(new Error('Creation unavailable')).mockResolvedValue(created);
    show('investigations/new');
    const file = await uploadSelection();
    fireEvent.change(screen.getByLabelText('Optional contextual note'), { target: { value: 'Context from the image' } });
    submit();
    expect(await screen.findByRole('alert')).toHaveTextContent('Image upload failed');
    expect(create).not.toHaveBeenCalled();
    expect(screen.getByAltText('Selected upload preview')).toBeVisible();
    submit();
    expect(await screen.findByRole('alert')).toHaveTextContent('Creation unavailable');
    submit();
    await screen.findByRole('heading', { name: 'Detail created' });
    expect(upload).toHaveBeenCalledTimes(2);
    expect(upload).toHaveBeenCalledWith('workspace-token', file);
    expect(create.mock.calls[0][1]).toEqual(create.mock.calls[1][1]);
    expect(create.mock.calls[1][1]).toMatchObject({
      input_type: 'image', upload_id: 'upload-a', text: 'Context from the image', options: { include_image_analysis: true },
    });
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:workspace-test');
  });

  it('renders settings from the account and calls the existing sign-out action', () => {
    show('settings');
    expect(screen.getByText('Ada Verifier')).toBeVisible();
    expect(screen.getByText('private-user')).toBeVisible();
    const flags = within(screen.getByRole('region', { name: 'Server Capabilities' }));
    expect(flags.getByText('Not evaluated')).toBeVisible();
    expect(flags.getByText('Configured')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(logout).toHaveBeenCalledTimes(1);
  });
});
