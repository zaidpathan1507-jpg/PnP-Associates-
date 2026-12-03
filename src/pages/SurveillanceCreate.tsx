import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Button, PageHeading } from '../components/ui';
import { OriginalZedRecord } from '../components/SurveillanceDuplicates';
import { ApiError, apiRequest } from '../lib/api';
import { formatUploadTime } from '../lib/zedDuplicates';
import type { ZedCheck } from '../lib/zedDuplicates';
import { useResource } from '../lib/resources';
import type { Surveillance } from './Records';

type AssessorOption = { id: string; full_name: string; login_id: string };
const MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024;

function encodeScreenshot(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('The screenshot could not be read.'));
    reader.onload = () => {
      const content = typeof reader.result === 'string' ? reader.result.split(',', 2)[1] : undefined;
      if (content) resolve(content);
      else reject(new Error('The screenshot could not be read.'));
    };
    reader.readAsDataURL(file);
  });
}

export default function SurveillanceCreate() {
  const navigate = useNavigate();
  const [search, setSearch] = useState('');
  const [assessorId, setAssessorId] = useState('');
  const [completion, setCompletion] = useState('pending');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [original, setOriginal] = useState<ZedCheck['original']>(null);
  const assessors = useResource<AssessorOption[]>(`/assessors?active=true&limit=26&search=${encodeURIComponent(search.trim())}`);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const screenshot = fields.get('screenshot');
    setError('');
    setOriginal(null);
    if (!(screenshot instanceof File) || !screenshot.size || screenshot.size > MAX_SCREENSHOT_BYTES) {
      setError('Choose a screenshot no larger than 5 MB.');
      return;
    }
    setPending(true);
    try {
      const record = await apiRequest<Surveillance>('/surveillance', {
        method: 'POST',
        body: JSON.stringify({
          assessor_id: assessorId,
          zed_id: fields.get('zed_id'),
          company: fields.get('company'),
          location: fields.get('location'),
          surveillance_date: fields.get('surveillance_date'),
          completion_status: fields.get('completion_status'),
          outcome: fields.get('outcome') || null,
          screenshot_base64: await encodeScreenshot(screenshot),
        }),
      });
      navigate(`/zed-surveillance/${record.id}`, { replace: true });
    } catch (cause) {
      if (cause instanceof ApiError && cause.detail?.code === 'duplicate_zed_ids') {
        const matches = cause.detail.checks as ZedCheck[] | undefined;
        setOriginal(matches?.[0]?.original ?? null);
        setError('This ZED ID is already recorded.');
      } else if (cause instanceof ApiError && cause.detail?.uploaded_at) {
        setError(cause.message + ' Original upload ' + formatUploadTime(cause.detail.uploaded_at) + '.');
      } else {
        setError(cause instanceof Error ? cause.message : 'Could not save the surveillance record.');
      }
    } finally {
      setPending(false);
    }
  }

  return <>
    <PageHeading eyebrow="ZED SURVEILLANCE" title="Add surveillance record" description="Assign the record and attach the original screenshot."
      action={<Link to="/zed-surveillance" className="button button-secondary">Back to records</Link>} />
    <section className="panel live-panel surveillance-intake">
      <form className="account-form" onSubmit={submit}>
        <div className="form-grid">
          <label>Search assessors<input type="search" value={search} maxLength={120} placeholder="Name or Assessor ID" onChange={event => { setSearch(event.target.value); setAssessorId(''); }} /></label>
          <label>Assessor<select value={assessorId} onChange={event => setAssessorId(event.target.value)} disabled={!assessors.data?.length} required>
            <option value="">{!assessors.data && !assessors.error ? 'Loading assessors…' : 'Select an assessor'}</option>
            {assessors.data?.slice(0, 25).map(assessor => <option value={assessor.id} key={assessor.id}>{assessor.full_name} ({assessor.login_id})</option>)}
          </select>
            {assessors.data?.length === 26 && <small>Search by name or ID to narrow the list.</small>}
            {assessors.data?.length === 0 && <small>No active assessors match your search.</small>}
          </label>
          <label>ZED ID<input name="zed_id" maxLength={120} required /></label>
          <label>Company<input name="company" maxLength={200} required /></label>
          <label>Location<input name="location" maxLength={300} required /></label>
          <label>Surveillance date<input name="surveillance_date" type="date" required /></label>
          <label>Completion status<select name="completion_status" value={completion} onChange={event => setCompletion(event.target.value)}><option value="pending">Pending</option><option value="in_progress">In progress</option><option value="completed">Completed</option></select></label>
          {completion === 'completed' && <label>Outcome<select name="outcome" defaultValue=""><option value="">Not recorded</option><option value="full">Full</option><option value="nc">NC (non-conformity)</option></select></label>}
          <label>Original screenshot<input name="screenshot" type="file" accept="image/png,image/jpeg,image/webp" required /><small>PNG, JPEG or WebP, up to 5 MB.</small></label>
        </div>
        {(error || assessors.error) && <p className="form-error" role="alert">{error || assessors.error}</p>}
        {original && <OriginalZedRecord original={original} />}
        <div className="dialog-actions"><Button type="submit" disabled={pending || !assessorId}>{pending ? 'Saving…' : 'Save record'}</Button></div>
      </form>
    </section>
  </>;
}
