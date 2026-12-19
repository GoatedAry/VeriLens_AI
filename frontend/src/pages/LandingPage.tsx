import { ArrowRight, FileSearch, Lock, Scale } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';

export function LandingPage() {
  const { user } = useAuth();

  return (
    <div className="space-y-8">
      <section className="rounded-xl bg-white border border-slate-200 p-6 sm:p-10 shadow-sm">
        <div className="max-w-3xl space-y-4">
          <p className="text-xs font-semibold uppercase tracking-wider text-teal-700">
            Digital Evidence Verification Workspace
          </p>
          <h1 className="text-2xl sm:text-4xl font-bold text-navy-900 tracking-tight">
            Traceable claim investigation backed by retrieved sources and explicit limitations.
          </h1>
          <p className="text-slate-600 text-sm sm:text-base leading-relaxed">
            Submit a factual statement, public article URL, or image screenshot. VeriLens decomposes
            claims, retrieves source passages, checks entailment and contradictions, and abstains
            whenever evidence is insufficient.
          </p>
          <div className="pt-2 flex flex-wrap gap-3">
            <Link
              to={user ? '/investigations/new' : '/login'}
              className="inline-flex items-center gap-2 rounded-lg bg-navy-800 px-5 py-2.5 text-sm font-medium text-white hover:bg-navy-900"
            >
              <span>{user ? 'Start Investigation' : 'Sign in to Investigate'}</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
            {user && (
              <Link
                to="/dashboard"
                className="inline-flex items-center rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                View Dashboard
              </Link>
            )}
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="rounded-lg bg-white border border-slate-200 p-5 space-y-2">
          <FileSearch className="h-5 w-5 text-teal-700" aria-hidden="true" />
          <h2 className="font-semibold text-navy-900">Source-Linked Claims</h2>
          <p className="text-sm text-slate-600">
            Every verdict references persisted source excerpts, publication dates, and origin groups.
          </p>
        </div>
        <div className="rounded-lg bg-white border border-slate-200 p-5 space-y-2">
          <Scale className="h-5 w-5 text-teal-700" aria-hidden="true" />
          <h2 className="font-semibold text-navy-900">Principled Abstention</h2>
          <p className="text-sm text-slate-600">
            When retrieved sources are ambiguous or absent, VeriLens reports Insufficient Evidence
            instead of guessing.
          </p>
        </div>
        <div className="rounded-lg bg-white border border-slate-200 p-5 space-y-2">
          <Lock className="h-5 w-5 text-teal-700" aria-hidden="true" />
          <h2 className="font-semibold text-navy-900">Private by Default</h2>
          <p className="text-sm text-slate-600">
            Investigations and uploads are owner-scoped. External LLM/search providers are used only
            when configured in live mode.
          </p>
        </div>
      </section>

      <section
        aria-label="Scope and privacy notice"
        className="rounded-lg border border-slate-200 bg-slate-100 p-4 text-xs text-slate-700 space-y-1"
      >
        <p className="font-semibold text-slate-900">Limitations &amp; Privacy Notice</p>
        <p>
          VeriLens AI is an investigative assistant, not an arbiter of absolute truth. Image metadata
          may be absent or altered, and perceptual hashing checks only the authorized local index.
          Do not submit confidential secrets or personal data you do not wish processed.
        </p>
      </section>
    </div>
  );
}
