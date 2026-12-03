import { Link } from 'react-router-dom';
import { formatUploadTime } from '../lib/zedDuplicates';
import type { ZedCheck } from '../lib/zedDuplicates';

export function OriginalZedRecord({ original }: { original: NonNullable<ZedCheck['original']> }) {
  return <span className="ocr-duplicate-meta">
    {original.uploaded_at ? 'Original upload ' + formatUploadTime(original.uploaded_at) : 'Original upload time unavailable'}
    {' · '}<span className="ocr-verification-status">{original.verification_status}</span>
    {' · '}<Link className="company-link" to={'/zed-surveillance/' + original.record_id}>View record</Link>
  </span>;
}
