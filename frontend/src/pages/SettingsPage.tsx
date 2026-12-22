import { LogOut } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Panel } from '../components/ui/Surface';

export function SettingsPage() {
  const { user, logout } = useAuth();
  if (!user) return null;

  const flags = [
    { label: 'OCR', enabled: user.capabilities.ocr_enabled, yes: 'Enabled', no: 'Disabled' },
    { label: 'Image classifier', enabled: user.capabilities.image_classifier_enabled, yes: 'Enabled', no: 'Not evaluated' },
    { label: 'Live language model', enabled: user.capabilities.llm_configured, yes: 'Configured', no: 'Unconfigured' },
    { label: 'Live search', enabled: user.capabilities.live_search_configured, yes: 'Configured', no: 'Unconfigured' },
    { label: 'Fact-check API', enabled: user.capabilities.fact_check_configured, yes: 'Configured', no: 'Unconfigured' },
  ];

  return (
    <>
      <header className="ws-heading">
        <div>
          <h1>Account &amp; Privacy Settings</h1>
          <p>Review your account, server capabilities, and investigation data policy.</p>
        </div>
      </header>
      <div className="ws-settings-grid">
        <Panel aria-labelledby="account-heading">
          <h2 id="account-heading" className="ws-section-title mb-2">Account</h2>
          <dl>
            <div className="ws-setting-row"><dt>Display Name</dt><dd>{user.display_name}</dd></div>
            <div className="ws-setting-row"><dt>User ID</dt><dd className="font-mono text-xs">{user.user_id}</dd></div>
            <div className="ws-setting-row"><dt>Role</dt><dd className="capitalize">{user.role}</dd></div>
            <div className="ws-setting-row"><dt>Runtime Mode</dt><dd><Badge tone={user.mode === 'demo' ? 'warning' : 'info'}>{user.mode === 'demo' ? 'Demo' : 'Live'}</Badge></dd></div>
          </dl>
        </Panel>
        <Panel aria-labelledby="capabilities-heading">
          <h2 id="capabilities-heading" className="ws-section-title mb-2">Server Capabilities</h2>
          <dl>
            {flags.map(({ label, enabled, yes, no }) => (
              <div key={label} className="ws-setting-row">
                <dt>{label}</dt><dd><Badge tone={enabled ? 'success' : 'neutral'}>{enabled ? yes : no}</Badge></dd>
              </div>
            ))}
          </dl>
        </Panel>
        <Panel aria-labelledby="privacy-heading" className="ws-privacy space-y-3">
          <h2 id="privacy-heading" className="ws-section-title">Data Retention &amp; Privacy</h2>
          <p className="ws-muted max-w-prose">
            Investigations, uploads, and derived vector indices are private to your account.
            Deleting an investigation purges its database records, derived embeddings, and checkpoints.
            The server manages API keys.
          </p>
          <Button variant="secondary" onClick={() => void logout()}><LogOut size={16} aria-hidden="true" />Sign out</Button>
        </Panel>
      </div>
    </>
  );
}
