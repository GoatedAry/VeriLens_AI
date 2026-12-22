import { ExternalLink } from 'lucide-react';
import { useEffect, useState } from 'react';
import { apiClient } from '../api/client';
import { VerdictBadge } from '../components/StatusBadge';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { LoadingState } from '../components/ui/LoadingState';
import { Panel } from '../components/ui/Surface';
import type {
  ClaimWithVerdictResponse, EvidenceRecord, ImageAssessment, ReportSchema, TimelineResponse,
} from '../types/api';
import { errorMessage } from './useInvestigationDetail';

export type StanceFilter = 'all' | 'supports' | 'contradicts';

const stances = { all: 'All', supports: 'Supporting', contradicts: 'Contradicting' } as const;

export function DateTime({ value, dateOnly = false }: { value: string | null; dateOnly?: boolean }) {
  if (!value || Number.isNaN(Date.parse(value))) return <>Unknown</>;
  const date = new Date(value);
  return <time dateTime={value}>{dateOnly ? date.toLocaleDateString() : date.toLocaleString()}</time>;
}

export function Limitations({ items }: { items: string[] }) {
  if (!items.length) return null;
  return (
    <div className="case-note space-y-2">
      <p className="font-semibold">Limitations</p>
      <ul className="list-disc space-y-1 ps-5">{items.map((item, index) => <li key={index}>{item}</li>)}</ul>
    </div>
  );
}

function SourceLink({ value, title }: { value: string | null; title: string }) {
  if (!value) return null;
  try {
    const source = new URL(value);
    if (!['http:', 'https:'].includes(source.protocol) || source.username || source.password) return null;
    return (
      <a className="case-source" href={source.href} target="_blank" rel="noopener noreferrer"
        aria-label={'Source: ' + title}>
        Source <ExternalLink size={14} aria-hidden="true" />
      </a>
    );
  } catch {
    return null;
  }
}

export function ClaimsPanel({ claims, evidence }: {
  claims: ClaimWithVerdictResponse[]; evidence: EvidenceRecord[];
}) {
  const byId = new Map(evidence.map((record) => [record.evidence_id, record]));
  return (
    <div className="space-y-3">
      {claims.length === 0 && <Panel><p className="ws-muted">No textual claims extracted or verified yet.</p></Panel>}
      {claims.map(({ claim, verdict, evidence: associated }) => {
        const groups = verdict ? [
          { name: 'Supporting evidence', ids: verdict.supporting_evidence_ids },
          { name: 'Contradictory evidence', ids: verdict.contradictory_evidence_ids },
          { name: 'Context evidence', ids: verdict.context_evidence_ids },
        ] : [];
        const linked = new Map(associated.map((record) => [record.evidence_id, record]));
        return (
          <Panel key={claim.id} className="space-y-4">
            <div className="case-row">
              <p className="ws-muted">Claim #{claim.ordinal}</p>
              {verdict && <VerdictBadge label={verdict.label} />}
            </div>
            <h2 className="case-claim">{claim.normalized_claim}</h2>
            {claim.uncertainty && <p className="case-note"><strong>Uncertainty:</strong> {claim.uncertainty}</p>}
            {verdict && (
              <>
                <p>{verdict.rationale}</p>
                <p className="ws-muted">Verification: {verdict.verification_status.replaceAll('_', ' ')}</p>
                <Limitations items={verdict.limitations} />
                {groups.some(({ ids }) => ids.length > 0) && (
                  <div className="case-evidence-groups">
                    {groups.filter(({ ids }) => ids.length).map(({ name, ids }) => (
                      <div key={name} className="vl-card space-y-3">
                        <h3 className="ws-section-title">{name} ({ids.length})</h3>
                        <ul className="space-y-3">
                          {ids.map((id) => {
                            const record = linked.get(id) ?? byId.get(id);
                            return (
                              <li key={id} className="space-y-1">
                                {record ? <>
                                  <p className="font-semibold">{record.title}</p>
                                  <p className="ws-muted">{record.passage.slice(0, 180)}</p>
                                  <SourceLink value={record.canonical_url} title={record.title} />
                                </> : <p className="ws-muted">Linked evidence unavailable.</p>}
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </Panel>
        );
      })}
    </div>
  );
}

export function EvidencePanel({ claims, evidence, filter, setFilter }: {
  claims: ClaimWithVerdictResponse[];
  evidence: EvidenceRecord[];
  filter: StanceFilter;
  setFilter: (stance: StanceFilter) => void;
}) {
  const associations = new Map<string, { ordinal: number; stance: string }[]>();
  for (const { claim, verdict } of claims) {
    if (!verdict) continue;
    for (const [stance, ids] of [
      ['Supporting', verdict.supporting_evidence_ids],
      ['Contradicting', verdict.contradictory_evidence_ids],
      ['Context', verdict.context_evidence_ids],
    ] as const) {
      for (const id of ids) {
        const current = associations.get(id) ?? [];
        current.push({ ordinal: claim.ordinal, stance });
        associations.set(id, current);
      }
    }
  }
  const visible = filter === 'all' ? evidence : evidence.filter((record) =>
    associations.get(record.evidence_id)?.some(({ stance }) => stance === stances[filter]),
  );
  return (
    <Panel className="space-y-4">
      <div className="case-row">
        <h2 className="ws-section-title">Retrieved Evidence Passages</h2>
        <div role="group" aria-label="Evidence stance" className="flex flex-wrap gap-2">
          {(Object.keys(stances) as StanceFilter[]).map((stance) => (
            <Button key={stance} aria-pressed={filter === stance} variant={filter === stance ? 'primary' : 'secondary'}
              onClick={() => setFilter(stance)}>{stances[stance]}</Button>
          ))}
        </div>
      </div>
      {visible.length === 0 && <p className="ws-muted">No matching evidence records retrieved.</p>}
      <ul className="space-y-3">
        {visible.map((record) => (
          <li className="vl-card space-y-3" key={record.evidence_id}>
            <div className="case-row">
              <h3 className="ws-section-title">{record.title}</h3>
              <Badge>Origin: {record.origin_group}</Badge>
            </div>
            <blockquote className="case-passage">{record.passage}</blockquote>
            <div className="case-meta">
              <span>Locator: {record.locator}</span>
              <span>Published: <DateTime value={record.published_at} dateOnly /></span>
              <SourceLink value={record.canonical_url} title={record.title} />
            </div>
            {associations.get(record.evidence_id)?.map(({ ordinal, stance }) => (
              <Badge className="me-2" key={ordinal + stance}>Claim #{ordinal} · {stance}</Badge>
            ))}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function TimelinePanel({ timeline }: { timeline: TimelineResponse | null }) {
  return (
    <Panel className="space-y-5">
      <h2 className="ws-section-title">Source Timeline</h2>
      {!timeline ? <p className="ws-muted">Timeline data unavailable.</p> : <>
        <p className="case-note">{timeline.qualification}</p>
        {([
          ['Dated Sources', timeline.dated_sources, true],
          ['Unknown Publication Date', timeline.unknown_date_sources, false],
        ] as const).map(([heading, sources, dated]) => (
          <section key={heading} className="space-y-3">
            <h3 className="ws-section-title">{heading} ({sources.length})</h3>
            {sources.length === 0 ? <p className="ws-muted">No sources in this group.</p> : (
              <ol className="case-chronology">
                {sources.map((source) => (
                  <li key={source.source_id}>
                    <p className="ws-muted">{!dated && 'Retrieved '}<DateTime value={dated ? source.published_at : source.retrieved_at} /></p>
                    <p className="font-semibold">{source.title}</p>
                    <div className="case-meta">
                      {source.publisher && <span>{source.publisher}</span>}
                      <span>{source.origin_group}</span>
                      <SourceLink value={source.canonical_url} title={source.title} />
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>
        ))}
      </>}
    </Panel>
  );
}

function ProtectedImage({ uploadId, token }: { uploadId: string; token: string }) {
  const [preview, setPreview] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | undefined;
    setPreview(null);
    setError(null);
    void apiClient.fetchProtectedBlob(token, apiClient.getUploadPreviewUrl(uploadId), controller.signal)
      .then((blob) => {
        if (controller.signal.aborted) return;
        if (!['image/jpeg', 'image/png', 'image/webp'].includes(blob.type)) {
          throw new Error('The preview returned an unsupported image format.');
        }
        objectUrl = URL.createObjectURL(blob);
        setPreview(objectUrl);
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) setError(errorMessage(failure, 'Image preview unavailable.'));
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [token, uploadId, attempt]);

  if (error) return (
    <div className="space-y-2">
      <p role="alert" className="ws-alert">{error}</p>
      <Button variant="secondary" onClick={() => setAttempt(attempt + 1)}>Retry preview</Button>
    </div>
  );
  if (!preview) return <LoadingState label="Loading protected image…" />;
  return <figure className="case-preview"><img src={preview} alt="Uploaded investigation asset" /></figure>;
}

export function ImagePanel({ uploadId, token, image }: {
  uploadId: string | null; token: string; image: ImageAssessment | null;
}) {
  return (
    <Panel className="space-y-4">
      <h2 className="ws-section-title">Image Forensics Panel</h2>
      {uploadId && <ProtectedImage key={uploadId} uploadId={uploadId} token={token} />}
      {image ? <>
        <dl className="case-meta">
          <div><dt>Classifier status</dt><dd><Badge>{image.classifier_status.replaceAll('_', ' ')}</Badge></dd></div>
          <div><dt>Perceptual hash matches (authorized index)</dt><dd>{image.hash_matches.length}</dd></div>
        </dl>
        <section className="space-y-2">
          <h3 className="ws-section-title">OCR Extracted Text</h3>
          <p className="case-passage whitespace-pre-wrap">{image.ocr_text || 'None extracted'}</p>
        </section>
        <section className="space-y-2">
          <h3 className="ws-section-title">Safe Metadata Summary</h3>
          <pre className="vl-card case-metadata">{JSON.stringify(image.metadata_summary, null, 2)}</pre>
        </section>
        <Limitations items={image.limitations} />
      </> : <p className="ws-muted">No image forensics record for this investigation.</p>}
    </Panel>
  );
}

export type ExportFormat = 'html' | 'pdf';

export function ReportPanel({ report, unavailable, downloading, error, download }: {
  report: ReportSchema | null; unavailable: boolean; downloading: boolean; error: string | null;
  download: (format: ExportFormat) => Promise<void>;
}) {
  return (
    <Panel className="space-y-4">
      <div className="case-row">
        <h2 className="ws-section-title">Persisted Report &amp; Export</h2>
        {report && <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={downloading} onClick={() => void download('html')}>Download HTML</Button>
          <Button disabled={downloading} onClick={() => void download('pdf')}>Download PDF</Button>
        </div>}
      </div>
      {error && <p role="alert" className="ws-alert">{error}</p>}
      {downloading && <LoadingState label="Preparing download…" />}
      {!report ? <p className="ws-muted">{unavailable ? 'Report data unavailable.' :
        'Report is not ready yet. Complete or resolve pending review to generate the report.'}</p> : <>
        {report.demo_watermark && <p className="case-note">{report.demo_watermark}</p>}
        <p>{report.input_summary}</p>
        <dl className="case-meta">
          <div><dt>Version</dt><dd>{report.version}</dd></div>
          <div><dt>Generated</dt><dd><DateTime value={report.generated_at} /></dd></div>
          <div className="min-w-0"><dt>SHA-256</dt><dd><code className="break-all">{report.sha256}</code></dd></div>
        </dl>
        <div className="space-y-2">
          <h3 className="ws-section-title">Methodology</h3>
          <ul className="list-disc space-y-1 ps-5">{report.methodology.map((item, index) => <li key={index}>{item}</li>)}</ul>
        </div>
        <Limitations items={report.limitations} />
      </>}
    </Panel>
  );
}
