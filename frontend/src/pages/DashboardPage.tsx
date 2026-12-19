import { Plus, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiClient } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { StatusBadge } from '../components/StatusBadge';
import type { InputType, InvestigationStatus, InvestigationSummary } from '../types/api';

export function DashboardPage() {
  const { token } = useAuth();
  const [items, setItems] = useState<InvestigationSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<InvestigationStatus | ''>('');
  const [typeFilter, setTypeFilter] = useState<InputType | ''>('');
  const [searchTerm, setSearchTerm] = useState('');

  const loadList = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listInvestigations(token, {
        status: statusFilter,
        input_type: typeFilter,
      });
      setItems(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load investigations.');
    } finally {
      setLoading(false);
    }
  }, [token, statusFilter, typeFilter]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  async function handleDelete(id: string) {
    if (!token) return;
    try {
      await apiClient.deleteInvestigation(token, id);
      setItems((prev) => prev.filter((item) => item.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Delete failed.');
    }
  }

  const filtered = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) =>
        item.input_preview.toLowerCase().includes(q) ||
        item.id.toLowerCase().includes(q) ||
        item.stage.toLowerCase().includes(q),
    );
  }, [items, searchTerm]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-navy-900">Your Investigations</h1>
          <p className="text-sm text-slate-600">
            Private investigation history ({filtered.length} shown).
          </p>
        </div>
        <Link
          to="/investigations/new"
          className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-medium text-white hover:bg-teal-700"
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          <span>New Investigation</span>
        </Link>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 rounded-lg border border-slate-200 bg-white p-4">
        <div>
          <label htmlFor="search-history" className="block text-xs font-medium text-slate-600">
            Search
          </label>
          <input
            id="search-history"
            type="search"
            placeholder="Filter by excerpt or ID..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label htmlFor="filter-status" className="block text-xs font-medium text-slate-600">
            Status
          </label>
          <select
            id="filter-status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as InvestigationStatus | '')}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm bg-white"
          >
            <option value="">All statuses</option>
            <option value="queued">Queued</option>
            <option value="running">Running</option>
            <option value="completed">Completed</option>
            <option value="partial">Partial</option>
            <option value="needs_review">Needs Review</option>
            <option value="failed">Failed</option>
            <option value="canceled">Canceled</option>
          </select>
        </div>
        <div>
          <label htmlFor="filter-type" className="block text-xs font-medium text-slate-600">
            Input Type
          </label>
          <select
            id="filter-type"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value as InputType | '')}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm bg-white"
          >
            <option value="">All inputs</option>
            <option value="text">Text</option>
            <option value="url">URL</option>
            <option value="image">Image</option>
          </select>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Loading investigations...
        </div>
      ) : filtered.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center space-y-3">
          <p className="text-sm font-medium text-slate-800">No investigations found.</p>
          <p className="text-xs text-slate-500">
            Submit a factual statement, article URL, or image screenshot to begin.
          </p>
        </div>
      ) : (
        <ul className="space-y-3">
          {filtered.map((item) => (
            <li
              key={item.id}
              className="rounded-lg border border-slate-200 bg-white p-4 flex flex-wrap items-center justify-between gap-3"
            >
              <div className="space-y-1 min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={item.status} />
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium uppercase text-slate-700">
                    {item.input_type}
                  </span>
                  <span className="text-xs text-slate-500">
                    Stage: {item.stage}
                  </span>
                </div>
                <Link
                  to={`/investigations/${item.id}`}
                  className="block text-sm font-medium text-navy-900 hover:underline break-words"
                >
                  {item.input_preview || `Investigation ${item.id}`}
                </Link>
                <p className="text-xs text-slate-500">
                  Created {new Date(item.created_at).toLocaleString()}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Link
                  to={`/investigations/${item.id}`}
                  className="rounded border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Open
                </Link>
                <button
                  type="button"
                  aria-label={`Delete investigation ${item.id}`}
                  onClick={() => void handleDelete(item.id)}
                  className="rounded border border-rose-200 p-1.5 text-rose-700 hover:bg-rose-50"
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
