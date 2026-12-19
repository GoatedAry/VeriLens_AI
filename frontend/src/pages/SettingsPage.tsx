import { useAuth } from '../auth/AuthContext';

export function SettingsPage() {
  const { user, logout } = useAuth();

  if (!user) return null;

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-3">
        <h1 className="text-xl font-bold text-navy-900">Account &amp; Privacy Settings</h1>
        <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
          <div>
            <dt className="text-xs text-slate-500">User ID</dt>
            <dd className="font-mono text-slate-900">{user.user_id}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Display Name</dt>
            <dd className="text-slate-900">{user.display_name}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Role</dt>
            <dd className="uppercase text-xs font-semibold text-slate-800">{user.role}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Runtime Mode</dt>
            <dd className="uppercase text-xs font-semibold text-slate-800">{user.mode}</dd>
          </div>
        </dl>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-2">
        <h2 className="text-sm font-semibold text-navy-900">Server Capabilities</h2>
        <ul className="text-xs text-slate-700 space-y-1">
          <li>OCR Enabled: {user.capabilities.ocr_enabled ? 'Yes' : 'No'}</li>
          <li>Image Classifier Enabled: {user.capabilities.image_classifier_enabled ? 'Yes' : 'No (not evaluated)'}</li>
          <li>Live LLM Configured: {user.capabilities.llm_configured ? 'Yes' : 'No'}</li>
          <li>Live Search Configured: {user.capabilities.live_search_configured ? 'Yes' : 'No'}</li>
          <li>Fact-Check API Configured: {user.capabilities.fact_check_configured ? 'Yes' : 'No'}</li>
        </ul>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-2 text-xs text-slate-700">
        <h2 className="text-sm font-semibold text-navy-900">Data Retention &amp; Privacy</h2>
        <p>
          Investigations, uploads, and derived vector indices are private to your account. Deleting
          an investigation purges its database records, derived embeddings, and checkpoints. API keys
          are managed strictly on the server and never accepted in the browser.
        </p>
        <div className="pt-2">
          <button
            type="button"
            onClick={() => void logout()}
            className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
          >
            Sign out
          </button>
        </div>
      </div>
    </div>
  );
}
