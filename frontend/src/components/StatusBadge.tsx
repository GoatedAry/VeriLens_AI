import { AlertTriangle, CheckCircle2, Clock, HelpCircle, Loader2, XCircle } from 'lucide-react';
import type { InvestigationStatus, VerdictLabel } from '../types/api';
import { Badge } from './ui/Badge';

const statuses = {
  queued: ['Queued', 'neutral', Clock],
  running: ['Running', 'info', Loader2],
  completed: ['Completed', 'success', CheckCircle2],
  partial: ['Partial', 'warning', AlertTriangle],
  needs_review: ['Needs Review', 'warning', HelpCircle],
  failed: ['Failed', 'danger', XCircle],
  canceled: ['Canceled', 'neutral', XCircle],
} as const;

const verdicts = {
  supported: ['Supported', 'success'],
  contradicted: ['Contradicted', 'danger'],
  partially_supported: ['Partially Supported', 'info'],
  misleading_context: ['Misleading Context', 'warning'],
  insufficient_evidence: ['Insufficient Evidence', 'neutral'],
} as const;

export function StatusBadge({ status }: { status: InvestigationStatus }) {
  const [label, tone, Icon] = statuses[status] ?? statuses.queued;
  return (
    <Badge tone={tone}>
      <Icon size={14} aria-hidden="true" className={status === 'running' ? 'motion-safe:animate-spin' : undefined} />
      {label}
    </Badge>
  );
}

export function VerdictBadge({ label }: { label: VerdictLabel }) {
  const [text, tone] = verdicts[label] ?? verdicts.insufficient_evidence;
  return <Badge tone={tone}>{text}</Badge>;
}
