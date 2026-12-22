import { ArrowRight } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiClient, ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Button } from '../components/ui/Button';
import { Input } from '../components/ui/Input';
import { LoadingState } from '../components/ui/LoadingState';
import { Panel } from '../components/ui/Surface';
import { Tabs } from '../components/ui/Tabs';
import type { InputType } from '../types/api';

const imageTypes = ['image/jpeg', 'image/png', 'image/webp'];

function isPublicUrl(value: string) {
  if (!/^https?:\/\/[^\s]+$/i.test(value) || value.length > 2048) return false;
  try {
    const parsed = new URL(value);
    return Boolean(parsed.hostname && !parsed.username && !parsed.password);
  } catch {
    return false;
  }
}

export function NewInvestigationPage() {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [inputType, setInputType] = useState<InputType>('text');
  const [text, setText] = useState('');
  const [url, setUrl] = useState('');
  const [context, setContext] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<string | null>(null);
  const busy = useRef(false);
  const mounted = useRef(false);
  const upload = useRef<{ file: File; id: string } | null>(null);
  const attempt = useRef<{ signature: string; key: string } | null>(null);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    const objectUrl = file ? URL.createObjectURL(file) : null;
    setPreview(objectUrl);
    return () => { if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [file]);

  function selectFile(selected: File | null) {
    setError(null);
    upload.current = null;
    if (selected && !imageTypes.includes(selected.type)) {
      setFile(null);
      setError('Please select a JPEG, PNG, or WebP image.');
    } else if (selected && selected.size > 10 * 1024 * 1024) {
      setFile(null);
      setError('Image exceeds the 10 MB limit.');
    } else {
      setFile(selected);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token || busy.current) return;
    setError(null);

    const claim = text.trim();
    const article = url.trim();
    const note = context.trim();
    if (inputType === 'text' && (!claim || Array.from(claim).length > 12_000)) {
      setError('Text must be between 1 and 12,000 characters.');
      return;
    }
    if (inputType === 'url' && !isPublicUrl(article)) {
      setError('Enter a valid public HTTP(S) URL without credentials (max 2,048 characters).');
      return;
    }
    if (inputType === 'image' && (!file || Array.from(note).length > 12_000)) {
      setError(file ? 'Context must be 12,000 characters or fewer.' : 'Please choose an image file to upload.');
      return;
    }

    busy.current = true;
    let stage = 'Creating investigation';
    try {
      let uploadId: string | undefined;
      if (inputType === 'image' && file) {
        if (upload.current?.file !== file) {
          stage = 'Uploading image';
          setProgress(stage + '…');
          const result = await apiClient.uploadImage(token, file);
          if (!mounted.current) return;
          upload.current = { file, id: result.id };
        }
        uploadId = upload.current.id;
      }

      stage = 'Creating investigation';
      setProgress(stage + '…');
      const payload = {
        input_type: inputType,
        text: inputType === 'text' ? claim : inputType === 'image' ? note || undefined : undefined,
        url: inputType === 'url' ? article : undefined,
        upload_id: uploadId,
        options: { include_image_analysis: inputType === 'image' },
      };
      const signature = JSON.stringify(payload);
      if (attempt.current?.signature !== signature) attempt.current = { signature, key: crypto.randomUUID() };
      const result = await apiClient.createInvestigation(token, { ...payload, idempotency_key: attempt.current.key });
      if (mounted.current) navigate('/investigations/' + result.investigation_id);
    } catch (failure) {
      if (stage === 'Creating investigation' && failure instanceof ApiError && failure.status === 404) {
        upload.current = null;
      }
      if (mounted.current) {
        const message = failure instanceof Error ? failure.message : 'Please try again.';
        setError((stage === 'Uploading image' ? 'Image upload failed. ' : 'Investigation could not be submitted. ') + message);
      }
    } finally {
      busy.current = false;
      if (mounted.current) setProgress(null);
    }
  }

  return (
    <div className="ws-narrow">
      <header className="ws-heading">
        <div><h1>New Investigation</h1><p>Choose the material you want to verify.</p></div>
        <Link to="/dashboard" className="vl-button" data-variant="secondary">Back to history</Link>
      </header>
      <Panel aria-label="Investigation submission" className="ws-compose">
        <form onSubmit={(event) => void submit(event)} noValidate aria-busy={Boolean(progress)}>
          <fieldset disabled={Boolean(progress)} className="min-w-0">
            <legend className="ws-section-title mb-3">Investigation input</legend>
            <Tabs<InputType> label="Investigation input type" value={inputType}
              onChange={(value) => { setInputType(value); setError(null); }}
              tabs={[
                { value: 'text', label: 'Text Claim', panel: (
                  <div className="ws-field">
                    <label htmlFor="claim-text">Claim or excerpt</label>
                    <textarea id="claim-text" className="vl-input" rows={7} value={text} aria-describedby="claim-limit"
                      onChange={(event) => setText(event.target.value)} placeholder="Paste a factual statement or short article excerpt" />
                    <p id="claim-limit" className="ws-muted">{Array.from(text.trim()).length.toLocaleString()} / 12,000 characters</p>
                  </div>
                ) },
                { value: 'url', label: 'Article URL', panel: (
                  <div className="ws-field">
                    <label htmlFor="article-url">Public article URL (HTTP or HTTPS)</label>
                    <Input id="article-url" type="url" value={url} onChange={(event) => setUrl(event.target.value)}
                      aria-describedby="url-help" placeholder="https://example.org/news/article" />
                    <p id="url-help" className="ws-muted">Use a publicly accessible article URL. Private addresses and paywalled pages can’t be investigated.</p>
                  </div>
                ) },
                { value: 'image', label: 'Image / Screenshot', panel: (
                  <div className="space-y-4">
                    <div className="ws-field">
                      <input id="image-file" type="file" className="sr-only ws-file-input"
                        accept={imageTypes.join(',')} aria-describedby="file-help"
                        onChange={(event) => {
                          const input = event.currentTarget;
                          if (input.files?.[0]) selectFile(input.files[0]);
                          input.value = '';
                        }} />
                      <label htmlFor="image-file" className="vl-button ws-file-action" data-variant="secondary">
                        {file ? 'Replace image' : 'Upload an image'}
                      </label>
                      <p id="file-help" className="ws-muted">JPEG, PNG, or WebP. Up to 10 MB and 20 megapixels.</p>
                    </div>
                    {file && (
                      <figure className="ws-preview space-y-2">
                        {preview && <img src={preview} alt="Selected upload preview" />}
                        <figcaption className="flex flex-wrap items-center justify-between gap-2 p-2">
                          <span className="ws-muted break-all">{file.name}</span>
                          <Button variant="secondary" onClick={() => selectFile(null)}>Remove image</Button>
                        </figcaption>
                      </figure>
                    )}
                    <div className="ws-field">
                      <label htmlFor="image-context">Optional contextual note</label>
                      <textarea id="image-context" className="vl-input" rows={4} value={context}
                        onChange={(event) => setContext(event.target.value)}
                        placeholder="Where did you find this image? What claim accompanies it?" />
                    </div>
                  </div>
                ) },
              ]} />
          </fieldset>

          {error && <p className="ws-alert mt-4" role="alert">{error}</p>}
          <div className="mt-6 flex flex-wrap items-center gap-3 border-t border-[var(--vl-border)] pt-4">
            <Button type="submit" disabled={Boolean(progress)}>Submit Investigation <ArrowRight size={17} aria-hidden="true" /></Button>
            {progress && <LoadingState label={progress} />}
          </div>
        </form>
      </Panel>
    </div>
  );
}
