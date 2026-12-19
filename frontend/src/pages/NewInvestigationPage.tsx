import { FileText, Image as ImageIcon, Link2 } from 'lucide-react';
import { useState, type ChangeEvent, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiClient } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import type { InputType } from '../types/api';

export function NewInvestigationPage() {
  const { token } = useAuth();
  const navigate = useNavigate();

  const [inputType, setInputType] = useState<InputType>('text');
  const [text, setText] = useState('');
  const [url, setUrl] = useState('');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0] || null;
    setError(null);
    setSelectedFile(file);
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      setPreviewUrl(null);
    }
    if (file) {
      if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
        setError('Please select a JPEG, PNG, or WebP image.');
        setSelectedFile(null);
        return;
      }
      if (file.size > 10 * 1024 * 1024) {
        setError('Image exceeds the 10 MB limit.');
        setSelectedFile(null);
        return;
      }
      setPreviewUrl(URL.createObjectURL(file));
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);

    if (inputType === 'text') {
      const trimmed = text.trim();
      if (trimmed.length < 1 || trimmed.length > 12_000) {
        setError('Text must be between 1 and 12,000 characters.');
        return;
      }
    } else if (inputType === 'url') {
      const trimmed = url.trim();
      if (!/^https?:\/\/\S+/i.test(trimmed) || trimmed.length > 2048) {
        setError('Enter a valid public http(s) URL (max 2,048 characters).');
        return;
      }
    } else if (!selectedFile) {
      setError('Please choose an image file to upload.');
      return;
    }

    setSubmitting(true);
    try {
      let uploadId: string | undefined;
      if (inputType === 'image' && selectedFile) {
        const up = await apiClient.uploadImage(token, selectedFile);
        uploadId = up.id;
      }

      const created = await apiClient.createInvestigation(token, {
        input_type: inputType,
        text: inputType === 'text' ? text.trim() : inputType === 'image' && text.trim() ? text.trim() : undefined,
        url: inputType === 'url' ? url.trim() : undefined,
        upload_id: uploadId,
        options: { include_image_analysis: inputType === 'image' },
        idempotency_key: crypto.randomUUID(),
      });
      navigate(`/investigations/${created.investigation_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Submission failed.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl rounded-xl border border-slate-200 bg-white p-6 shadow-sm space-y-5">
      <div>
        <h1 className="text-xl font-bold text-navy-900">New Investigation</h1>
        <p className="text-sm text-slate-600 mt-1">
          Submit a factual claim, article URL, or uploaded image/screenshot.
        </p>
      </div>

      <div role="tablist" aria-label="Investigation input type" className="grid grid-cols-3 gap-2">
        {(
          [
            { id: 'text', label: 'Text Claim', icon: FileText },
            { id: 'url', label: 'Article URL', icon: Link2 },
            { id: 'image', label: 'Image / Screenshot', icon: ImageIcon },
          ] as const
        ).map((tab) => {
          const Icon = tab.icon;
          const active = inputType === tab.id;
          return (
            <button
              key={tab.id}
              role="tab"
              type="button"
              aria-selected={active}
              onClick={() => {
                setInputType(tab.id);
                setError(null);
              }}
              className={`flex items-center justify-center gap-2 rounded-lg border px-3 py-2 text-xs sm:text-sm font-medium ${
                active
                  ? 'border-teal-600 bg-teal-50 text-teal-800'
                  : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
              }`}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        {inputType === 'text' && (
          <div>
            <label htmlFor="claim-text" className="block text-sm font-medium text-slate-700">
              Claim or excerpt (1–12,000 characters)
            </label>
            <textarea
              id="claim-text"
              rows={6}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Paste a factual statement or short article excerpt..."
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <p className="mt-1 text-xs text-slate-500">{text.trim().length} / 12,000 characters</p>
          </div>
        )}

        {inputType === 'url' && (
          <div>
            <label htmlFor="article-url" className="block text-sm font-medium text-slate-700">
              Public article URL (HTTP or HTTPS)
            </label>
            <input
              id="article-url"
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://example.org/news/statement"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <p className="mt-1 text-xs text-slate-500">
              Only public HTTP(S) pages are fetched; paywalled or private addresses are rejected.
            </p>
          </div>
        )}

        {inputType === 'image' && (
          <div className="space-y-3">
            <div>
              <label htmlFor="image-file" className="block text-sm font-medium text-slate-700">
                Upload JPEG, PNG, or WebP (max 10 MB, 20 MP)
              </label>
              <input
                id="image-file"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={handleFileChange}
                className="mt-1 block w-full text-sm text-slate-600"
              />
            </div>
            {previewUrl && (
              <div className="rounded-lg border border-slate-200 p-2 bg-slate-50">
                <img
                  src={previewUrl}
                  alt="Selected upload preview"
                  className="max-h-56 mx-auto rounded object-contain"
                />
              </div>
            )}
            <div>
              <label htmlFor="image-context" className="block text-sm font-medium text-slate-700">
                Optional contextual note
              </label>
              <textarea
                id="image-context"
                rows={3}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="Where was this image encountered or what claim accompanies it?"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-lg bg-navy-800 px-4 py-2.5 text-sm font-medium text-white hover:bg-navy-900 disabled:opacity-50"
        >
          {submitting ? 'Submitting investigation...' : 'Submit Investigation'}
        </button>
      </form>
    </div>
  );
}
