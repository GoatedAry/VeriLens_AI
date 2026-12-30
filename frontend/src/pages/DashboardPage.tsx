import { ArrowUpRight, Plus, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiClient } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Input } from '../components/ui/Input';
import { LoadingState } from '../components/ui/LoadingState';
import { Panel } from '../components/ui/Surface';
import type { InputType, InvestigationStatus, InvestigationSummary } from '../types/api';

const statuses = {
  queued: ['Queued', 'neutral'],
  running: ['Running', 'info'],
  completed: ['Completed', 'success'],
  partial: ['Partial', 'warning'],
  needs_review: ['Needs Review', 'warning'],
  failed: ['Failed', 'danger'],
  canceled: ['Canceled', 'neutral'],
} as const satisfies Record<InvestigationStatus, readonly [string, string]>;

const inputLabels = { text: 'Text', url: 'URL', image: 'Image' };

export function DashboardPage() {
  const { token } = useAuth();
  const [items, setItems] = useState<InvestigationSummary[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [listError, setListError] = useState<string | null>(null);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [status, setStatus] = useState<InvestigationStatus | ''>('');
  const [inputType, setInputType] = useState<InputType | ''>('');
  const [search, setSearch] = useState('');
  const [deleting, setDeleting] = useState<string | null>(null);
  const deleteLock = useRef(false);
  const loadMoreLock = useRef(false);
  const queryEpoch = useRef(0);
  const removed = useRef(new Set<string>());

  useEffect(() => {
    if (!token) return;
    let active = true;
    const epoch = ++queryEpoch.current;
    setLoading(true);
    setListError(null);
    setLoadMoreError(null);
    setNextCursor(null);

    void apiClient.listInvestigations(token, { status, input_type: inputType })
      .then(({ items: fetched, next_cursor }) => {
        if (active && queryEpoch.current === epoch) {
          setItems(fetched.filter((item) => !removed.current.has(item.id)));
          setNextCursor(next_cursor);
        }
      })
      .catch((error: unknown) => {
        if (active && queryEpoch.current === epoch) {
          setListError(error instanceof Error ? error.message : 'Failed to load investigations.');
        }
      })
      .finally(() => {
        if (active && queryEpoch.current === epoch) setLoading(false);
      });

    return () => { active = false; };
  }, [token, status, inputType, retry]);

  async function loadMore() {
    if (!token || !nextCursor || loadMoreLock.current) return;
    loadMoreLock.current = true;
    const epoch = queryEpoch.current;
    setLoadingMore(true);
    setLoadMoreError(null);
    try {
      const { items: moreItems, next_cursor } = await apiClient.listInvestigations(token, {
        status,
        input_type: inputType,
        cursor: nextCursor,
      });
      if (queryEpoch.current !== epoch) return;
      setItems((current) => {
        const seen = new Set(current.map((item) => item.id));
        const fresh = moreItems.filter((item) => !removed.current.has(item.id) && !seen.has(item.id));
        return [...current, ...fresh];
      });
      setNextCursor(next_cursor);
    } catch (error) {
      if (queryEpoch.current === epoch) {
        setLoadMoreError(error instanceof Error ? error.message : 'Failed to load more investigations.');
      }
    } finally {
      loadMoreLock.current = false;
      if (queryEpoch.current === epoch) setLoadingMore(false);
    }
  }

  async function removeInvestigation(id: string) {
    if (!token || deleteLock.current) return;
    deleteLock.current = true;
    setDeleting(id);
    setDeleteError(null);
    try {
      await apiClient.deleteInvestigation(token, id);
      removed.current.add(id);
      setItems((current) => current.filter((item) => item.id !== id));
    } catch (error) {
      setDeleteError(error instanceof Error ? error.message : 'Failed to delete investigation.');
    } finally {
      deleteLock.current = false;
      setDeleting(null);
    }
  }

  const query = search.trim().toLowerCase();
  const visible = items.filter(({ id, input_preview, stage }) =>
    [id, input_preview, stage].some((value) => value.toLowerCase().includes(query)),
  );
  const hasFilters = Boolean(query || status || inputType);

  return (
    <>
      <header className="ws-heading">
        <div><h1>Your Investigations</h1><p>Search and revisit your private investigation history.</p></div>
        <Link to="/investigations/new" className="vl-button" data-variant="primary">
          <Plus size={18} aria-hidden="true" />New Investigation
        </Link>
      </header>
      <Panel aria-label="Investigation filters" className="ws-filters">
        <div className="ws-field">
          <label htmlFor="search-history">Search</label>
          <Input id="search-history" type="search" placeholder="Excerpt, ID, or stage" value={search}
            onChange={(event) => setSearch(event.target.value)} />
        </div>
        <div className="ws-field">
          <label htmlFor="filter-status">Status</label>
          <select id="filter-status" className="vl-input" value={status}
            onChange={(event) => setStatus(event.target.value as InvestigationStatus | '')}>
            <option value="">All statuses</option>
            {Object.entries(statuses).map(([value, [label]]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </div>
        <div className="ws-field">
          <label htmlFor="filter-type">Input type</label>
          <select id="filter-type" className="vl-input" value={inputType}
            onChange={(event) => setInputType(event.target.value as InputType | '')}>
            <option value="">All inputs</option>
            {Object.entries(inputLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </div>
      </Panel>
      <section className="ws-history space-y-3" aria-labelledby="history-heading" aria-busy={loading}>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="history-heading" className="ws-section-title">History</h2>
          {!loading && !listError && <p className="ws-muted" role="status">{visible.length} shown</p>}
        </div>
        {deleteError && <p role="alert" className="ws-alert">{deleteError}</p>}
        {loading ? <LoadingState label="Loading investigations…" /> : listError ? (
          <Panel className="space-y-3">
            <p role="alert" className="ws-alert">{listError}</p>
            <Button variant="secondary" onClick={() => setRetry((value) => value + 1)}>Try again</Button>
          </Panel>
        ) : visible.length === 0 ? (
          <Panel className="space-y-3">
            <p className="font-semibold">No investigations found.</p>
            <p className="ws-muted">{hasFilters ? 'Try another search or clear the filters.' :
              'Submit a text claim, public URL, or image to start your first investigation.'}</p>
            {hasFilters && <Button variant="secondary" onClick={() => { setSearch(''); setStatus(''); setInputType(''); }}>
              Clear filters
            </Button>}
          </Panel>
        ) : (
          <>
            <ul className="space-y-2">
              {visible.map((item) => {
                const [label, tone] = statuses[item.status] ?? statuses.queued;
                const to = '/investigations/' + item.id;
                return (
                  <li key={item.id} className="vl-card">
                    <div className="min-w-0">
                      <div className="ws-row-meta">
                        <Badge tone={tone}>{label}</Badge>
                        <span className="ws-muted">{inputLabels[item.input_type]}</span>
                        <span className="ws-muted">Stage: {item.stage}</span>
                      </div>
                      <Link to={to}>{item.input_preview || 'Investigation ' + item.id}</Link>
                      <p className="ws-row-time">Created <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString()}</time></p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Link to={to} className="vl-button" data-variant="secondary">Open <ArrowUpRight size={15} aria-hidden="true" /></Link>
                      <Button variant="danger" disabled={deleting !== null} aria-label={'Delete investigation ' + item.id}
                        onClick={() => void removeInvestigation(item.id)}>
                        <Trash2 size={16} aria-hidden="true" />{deleting === item.id ? 'Deleting…' : 'Delete'}
                      </Button>
                    </div>
                  </li>
                );
              })}
            </ul>
            {loadMoreError && <p role="alert" className="ws-alert">{loadMoreError}</p>}
            {nextCursor && (
              <div className="pt-2">
                <Button variant="secondary" disabled={loadingMore} onClick={() => void loadMore()}>
                  {loadingMore ? 'Loading more…' : 'Load more'}
                </Button>
              </div>
            )}
          </>
        )}
      </section>
    </>
  );
}
