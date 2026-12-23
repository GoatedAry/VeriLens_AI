import { useEffect, useRef, useState } from 'react';
import { apiClient, ApiError } from '../api/client';
import type {
  ClaimWithVerdictResponse, EvidenceRecord, ImageAssessment, InvestigationDetail,
  InvestigationStatus, JobEventResponse, ReportSchema, TimelineResponse,
} from '../types/api';

export type DetailTab = 'claims' | 'evidence' | 'timeline' | 'image' | 'report';
type Action = 'cancel' | 'review';

interface Snapshot {
  detail: InvestigationDetail;
  events: JobEventResponse[];
  claims: ClaimWithVerdictResponse[];
  evidence: EvidenceRecord[];
  timeline: TimelineResponse | null;
  image: ImageAssessment | null;
  report: ReportSchema | null;
  errors: Partial<Record<DetailTab, string>>;
}

interface Requests {
  refresh: (force?: boolean) => Promise<void>;
  mutate: (action: Action, task: (signal: AbortSignal) => Promise<unknown>) => Promise<boolean>;
}

export function isTerminal(status: InvestigationStatus) {
  return status === 'completed' || status === 'partial' || status === 'canceled' || status === 'failed';
}

function isActive(status: InvestigationStatus) {
  return status === 'queued' || status === 'running';
}

function accessDenied(error: unknown): boolean {
  return error instanceof ApiError && [401, 403, 404].includes(error.status);
}

export function errorMessage(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback;
}

export function useInvestigationDetail(id: string, token: string) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [action, setAction] = useState<Action | null>(null);
  const requests = useRef<Requests | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let current: Snapshot | null = null;
    let timer: number | undefined;
    let flight: Promise<void> | null = null;
    let mutating = false;
    let retryRead = false;

    setSnapshot(null);
    setLoading(true);
    setError(null);
    setAction(null);
    setActionError(null);

    async function read(force: boolean) {
      try {
        const cursor = current?.events.at(-1)?.sequence ?? 0;
        const progress = await apiClient.getEvents(token, id, cursor, signal);
        if (signal.aborted) return;
        if (!force && !retryRead && current && !Object.keys(current.errors).length &&
            !progress.events.length && progress.status === current.detail.status &&
            progress.stage === current.detail.stage) return;

        const detail = await apiClient.getInvestigation(token, id, signal);
        if (signal.aborted) return;
        const errors: Snapshot['errors'] = {};
        let denied: unknown;
        const last = current;
        async function panel<T>(name: DetailTab, request: Promise<T>, fallback: T): Promise<T> {
          try {
            return await request;
          } catch (failure) {
            if (name === 'report' && failure instanceof ApiError && failure.status === 409) return fallback;
            if (accessDenied(failure)) denied = failure;
            errors[name] = errorMessage(failure, 'This section could not be updated.');
            return fallback;
          }
        }

        let events = [...(last?.events ?? []), ...progress.events];
        // The final state can be committed after the progress read and before the detail read.
        if (!isActive(detail.status) && progress.status !== detail.status) {
          const tail = await apiClient.getEvents(token, id, events.at(-1)?.sequence ?? 0, signal);
          if (signal.aborted) return;
          events = events.concat(tail.events);
        }
        const [claims, evidence, timeline, image, report] = await Promise.all([
          panel('claims', apiClient.getClaims(token, id, signal), last?.claims ?? []),
          panel('evidence', apiClient.getEvidence(token, id, signal), last?.evidence ?? []),
          panel('timeline', apiClient.getTimeline(token, id, signal), last?.timeline ?? null),
          panel('image', apiClient.getImageAnalysis(token, id, signal), last?.image ?? null),
          isTerminal(detail.status)
            ? panel('report', apiClient.getReport(token, id, signal), null as ReportSchema | null)
            : Promise.resolve(null),
        ]);
        if (signal.aborted) return;
        if (denied) throw denied;
        current = { detail, events, claims, evidence, timeline, image, report, errors };
        retryRead = false;
        setSnapshot(current);
        setError(null);
      } catch (failure) {
        if (signal.aborted) return;
        retryRead = true;
        if (accessDenied(failure)) {
          current = null;
          setSnapshot(null);
        }
        setError(errorMessage(failure, 'Failed to load investigation.'));
      }
    }

    function schedule() {
      window.clearTimeout(timer);
      if (!signal.aborted && !mutating && current && isActive(current.detail.status)) {
        timer = window.setTimeout(() => void refresh(), 2500);
      }
    }

    function refresh(force = false) {
      if (signal.aborted) return Promise.resolve();
      if (flight) return flight;
      window.clearTimeout(timer);
      setLoading(true);
      flight = read(force).finally(() => {
        flight = null;
        if (!signal.aborted) setLoading(false);
        schedule();
      });
      return flight;
    }

    async function mutate(name: Action, task: (signal: AbortSignal) => Promise<unknown>) {
      if (mutating || signal.aborted) return false;
      mutating = true;
      setAction(name);
      setActionError(null);
      window.clearTimeout(timer);
      try {
        await flight;
        if (signal.aborted || !current) return false;
        await task(signal);
        if (signal.aborted) return false;
        await refresh(true);
        return !signal.aborted;
      } catch (failure) {
        if (signal.aborted) return false;
        setActionError(errorMessage(failure, 'The action could not be completed.'));
        if (accessDenied(failure)) {
          current = null;
          setSnapshot(null);
          setError(errorMessage(failure, 'The investigation is unavailable.'));
        }
        return false;
      } finally {
        mutating = false;
        if (!signal.aborted) setAction(null);
        schedule();
      }
    }

    requests.current = { refresh: (force) => mutating ? Promise.resolve() : refresh(force), mutate };
    void refresh(true);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      requests.current = null;
    };
  }, [id, token]);

  return {
    snapshot, loading, error, action, actionError,
    retry: () => requests.current?.refresh(true),
    mutate: (name: Action, task: (signal: AbortSignal) => Promise<unknown>) =>
      requests.current?.mutate(name, task),
  };
}
