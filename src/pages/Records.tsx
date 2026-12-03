import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useSession } from '../auth/Session';
import { Button, Dialog, PageHeading } from '../components/ui';
import { apiPath, apiRequest } from '../lib/api';
import { useResource } from '../lib/resources';

const labelStatus = (status: string) => status.replaceAll('_', ' ');

export type Surveillance = {
  id: string; assessor_id: string; zed_id: string; company: string | null; date: string; status: string;
  location: string | null; uploaded_at: string | null; original_screenshot_id: string | null;
  ocr_confidence: string | null; verification_status: 'pending' | 'verified' | 'rejected';
  outcome: 'full' | 'nc' | null;
};

export function ResourceMessage({ data, error, empty }: { data?: unknown; error?: string; empty: string }) {
  if (error) return <p role="alert" className="resource-message form-error">{error}</p>;
  if (data === undefined) return <div role="status" className="skeleton-block" aria-label="Loading"><span /><span /><span /><span /></div>;
  if (Array.isArray(data) && !data.length) return <p className="resource-message">{empty}</p>;
  return null;
}

export function PageControls({ page, move, hasNext }: { page: number; move: (page: number) => void; hasNext: boolean }) {
  if (!page && !hasNext) return null;
  return <div className="page-controls"><Button variant="secondary" disabled={!page} onClick={() => move(page - 1)}>Previous</Button><span>Page {page + 1}</span><Button variant="secondary" disabled={!hasNext} onClick={() => move(page + 1)}>Next</Button></div>;
}

export function SurveillanceTable({ records }: { records: Surveillance[] }) {
  return <div className="table-scroll"><table><thead><tr><th>ZED ID</th><th>Company</th><th>Location</th><th>Surveillance date</th><th>Completion</th><th>Verification</th></tr></thead>
    <tbody>{records.map(record => <tr key={record.id}><td><Link className="company-link" to={`/zed-surveillance/${record.id}`}>{record.zed_id}</Link></td><td>{record.company ?? '—'}</td><td>{record.location ?? '-'}</td><td>{record.date}</td><td>{labelStatus(record.status)}</td><td>{record.verification_status}</td></tr>)}</tbody>
  </table></div>;
}

export function SurveillanceDetailPage() {
  const { recordId } = useParams();
  const admin = useSession().user?.role === 'administrator';
  const [revision, setRevision] = useState(0);
  const [verification, setVerification] = useState<'verified' | 'rejected'>();
  const [pending, setPending] = useState(false);
  const [verificationError, setVerificationError] = useState('');
  async function saveVerification() {
    setPending(true);
    setVerificationError('');
    try {
      await apiRequest(`/surveillance/${encodeURIComponent(recordId ?? '')}/verification`, {
        method: 'PATCH', body: JSON.stringify({ status: verification }),
      });
      setVerification(undefined);
      setRevision(value => value + 1);
      window.dispatchEvent(new Event('pp-workspace-refresh'));
    } catch (cause) { setVerificationError(cause instanceof Error ? cause.message : 'Verification could not be updated.'); }
    finally { setPending(false); }
  }
  const { data, error } = useResource<Surveillance & { screenshots: string[] }>(`/surveillance/${encodeURIComponent(recordId ?? '')}`, revision);
  return <><PageHeading eyebrow="SURVEILLANCE RECORD" title={data?.zed_id ?? 'Surveillance record'} description={data?.company ?? ''} action={<Link className="button button-secondary" to="/zed-surveillance">Back to records</Link>} />
    <section className="panel live-panel"><ResourceMessage data={data} error={error} empty="Record unavailable." />
      {data && <div className="record-detail"><dl><div><dt>Surveillance date</dt><dd>{data.date}</dd></div><div><dt>Location</dt><dd>{data.location ?? '-'}</dd></div><div><dt>Uploaded at</dt><dd>{data.uploaded_at ? new Date(data.uploaded_at).toLocaleString() : '-'}</dd></div><div><dt>Completion</dt><dd>{labelStatus(data.status)}</dd></div><div><dt>Verification</dt><dd>{data.verification_status}</dd></div><div><dt>OCR confidence</dt><dd>{data.ocr_confidence === null ? '-' : new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 2 }).format(Number(data.ocr_confidence))}</dd></div></dl>
        <dl><div><dt>Outcome</dt><dd>{data.outcome === 'nc' ? 'NC (non-conformity)' : data.outcome === 'full' ? 'Full' : 'Not recorded'}</dd></div></dl>
        {admin && <div className="workspace-account-actions">
          {data.verification_status !== 'verified' && <Button onClick={() => { setVerificationError(''); setVerification('verified'); }}>Mark verified</Button>}
          {data.verification_status !== 'rejected' && <Button variant="secondary" onClick={() => { setVerificationError(''); setVerification('rejected'); }}>Reject verification</Button>}
        </div>}
        <h2>Screenshots</h2>
        {data.screenshots.length ? <div className="record-screenshots">{data.screenshots.map((id, index) => <a key={id} href={apiPath(`/screenshots/${id}`)} target="_blank" rel="noopener noreferrer"><img src={apiPath(`/screenshots/${id}`)} alt={id === data.original_screenshot_id ? 'Original surveillance screenshot' : `Surveillance screenshot ${index + 1}`} loading="lazy" />{id === data.original_screenshot_id && <span>Original screenshot</span>}</a>)}</div> : <p>No screenshots attached.</p>}
      </div>}
    </section>
    {verification && <Dialog title={verification === 'verified' ? 'Verify this record?' : 'Reject verification?'} onClose={() => { if (!pending) setVerification(undefined); }}>
      <p>The record will be marked {verification}. The change will be recorded in the activity log.</p>
      {verificationError && <p role="alert" className="form-error">{verificationError}</p>}
      <div className="dialog-actions"><Button variant="secondary" disabled={pending} onClick={() => setVerification(undefined)}>Cancel</Button>
        <Button disabled={pending} onClick={() => void saveVerification()}>{pending ? 'Saving…' : 'Confirm'}</Button></div>
    </Dialog>}
  </>;
}

