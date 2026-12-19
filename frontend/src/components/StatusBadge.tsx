import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  HelpCircle,
  Loader2,
  XCircle,
} from 'lucide-react';
import type { InvestigationStatus, VerdictLabel } from '../types/api';

const STATUS_CONFIG: Record<
  InvestigationStatus,
  { label: string; classes: string; icon: typeof Clock }
> = {
  queued: { label: 'Queued', classes: 'bg-slate-100 text-slate-700 border-slate-300', icon: Clock },
  running: {
    label: 'Running',
    classes: 'bg-teal-50 text-teal-800 border-teal-300',
    icon: Loader2,
  },
  completed: {
    label: 'Completed',
    classes: 'bg-emerald-50 text-emerald-800 border-emerald-300',
    icon: CheckCircle2,
  },
  partial: {
    label: 'Partial',
    classes: 'bg-amber-50 text-amber-800 border-amber-300',
    icon: AlertTriangle,
  },
  needs_review: {
    label: 'Needs Review',
    classes: 'bg-indigo-50 text-indigo-800 border-indigo-300',
    icon: HelpCircle,
  },
  failed: { label: 'Failed', classes: 'bg-rose-50 text-rose-800 border-rose-300', icon: XCircle },
  canceled: {
    label: 'Canceled',
    classes: 'bg-slate-100 text-slate-600 border-slate-300',
    icon: XCircle,
  },
};

export function StatusBadge({ status }: { status: InvestigationStatus }) {
  const cfg = STATUS_CONFIG[status] || STATUS_CONFIG.queued;
  const Icon = cfg.icon;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${cfg.classes}`}
    >
      <Icon className={`h-3.5 w-3.5 ${status === 'running' ? 'animate-spin' : ''}`} aria-hidden="true" />
      <span>{cfg.label}</span>
    </span>
  );
}

const VERDICT_CONFIG: Record<VerdictLabel, { label: string; classes: string }> = {
  supported: {
    label: 'Supported',
    classes: 'bg-emerald-50 text-emerald-800 border-emerald-300',
  },
  contradicted: {
    label: 'Contradicted',
    classes: 'bg-rose-50 text-rose-800 border-rose-300',
  },
  partially_supported: {
    label: 'Partially Supported',
    classes: 'bg-sky-50 text-sky-800 border-sky-300',
  },
  misleading_context: {
    label: 'Misleading Context',
    classes: 'bg-amber-50 text-amber-800 border-amber-300',
  },
  insufficient_evidence: {
    label: 'Insufficient Evidence',
    classes: 'bg-slate-100 text-slate-800 border-slate-300',
  },
};

export function VerdictBadge({ label }: { label: VerdictLabel }) {
  const cfg = VERDICT_CONFIG[label] || VERDICT_CONFIG.insufficient_evidence;
  return (
    <span className={`inline-flex items-center rounded-md border px-2.5 py-1 text-xs font-semibold ${cfg.classes}`}>
      {cfg.label}
    </span>
  );
}
