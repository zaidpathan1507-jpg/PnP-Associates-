import { useEffect, useRef, useState } from 'react';
import type { ChangeEvent, DragEvent } from 'react';
import { Link } from 'react-router-dom';
import { CircleCheck, FileImage, Plus, Trash2, Upload } from 'lucide-react';
import { useSession } from '../auth/Session';
import { Button, PageHeading } from '../components/ui';
import { OriginalZedRecord } from '../components/SurveillanceDuplicates';
import { ApiError } from '../lib/api';
import { MAX_QUEUED_SCREENSHOTS, SCREENSHOT_ACCEPT, takeDashboardFiles } from '../lib/screenshotPicker';
import { formatUploadTime, useZedChecks, zedFingerprint } from '../lib/zedDuplicates';
import type { ZedCheck } from '../lib/zedDuplicates';
import { MAX_REVIEW_ROWS, MAX_SCREENSHOT_BYTES, confirmReview, runPreview } from '../lib/surveillanceOcr';
import type { OCRPreview, ReviewFields, ReviewedRow, SavedReview } from '../lib/surveillanceOcr';

type UploadItem = {
  id: string; file: File; state: 'queued' | 'uploading' | 'processing' | 'review' | 'error' | 'saving' | 'saved';
  percent?: number; preview?: OCRPreview; rows?: ReviewedRow[]; error?: string; result?: SavedReview; verified?: boolean;
  exactDuplicate?: boolean; validationVersion?: number; skippedBeforeSave?: number;
};

let nextKey = 0;
const key = () => String(++nextKey);
const errorMessage = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong. Please try again.';
function describeFailure(error: unknown) {
  const exactDuplicate = error instanceof ApiError && error.detail?.code === 'duplicate_screenshot';
  const uploadedAt = exactDuplicate ? error.detail?.uploaded_at : undefined;
  return {
    exactDuplicate,
    error: errorMessage(error) + (uploadedAt ? ' Original upload ' + formatUploadTime(uploadedAt) + '.' : ''),
  };
}

const blankRow = (): ReviewedRow => ({
  key: key(), candidate: null, zed_id: '', location: '', date: '', company: '',
  completion_status: '', outcome: '', confidence: {}, checkedFields: [],
});

function ScreenshotPreview({ file }: { file: File }) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    const objectUrl = URL.createObjectURL(file);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [file]);
  return <details className="ocr-original">
    <summary>View original screenshot</summary>
    {url && <a href={url} target="_blank" rel="noopener noreferrer"><img src={url} alt="Original screenshot for checking the OCR results" /></a>}
  </details>;
}

function FieldHint({ row, field, threshold }: { row: ReviewedRow; field: keyof ReviewFields; threshold: number }) {
  if (!row[field]) return <small className="ocr-field-hint">Required</small>;
  const confidence = row.confidence[field];
  if (confidence !== undefined && (confidence === null || confidence < threshold) && !row.checkedFields.includes(field)) {
    return <small className="ocr-field-hint">{confidence === null ? 'Check OCR' : 'Check OCR · ' + confidence + '%'}</small>;
  }
  return null;
}

function ReviewTable({ rows, checks, threshold, assessorId, disabled, change, remove }: {
  rows: ReviewedRow[]; checks?: ZedCheck[]; threshold: number; assessorId: string; disabled: boolean;
  change: (key: string, patch: Partial<ReviewFields>) => void; remove: (key: string) => void;
}) {
  return <div className="table-scroll"><table className="ocr-table">
    <thead><tr>{['No.', 'ZED ID', 'Location', 'Assessor ID', 'Surveillance date', 'Completion status', 'Result', 'Company (optional)', ''].map(heading => <th key={heading} scope="col">{heading}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => {
      const check = checks?.[index];
      const duplicate = check?.status === 'duplicate' || check?.status === 'repeat';
      function attributes(field: keyof ReviewFields, label: string, required = true) {
        const confidence = row.confidence[field];
        const low = confidence !== undefined && (confidence === null || confidence < threshold) && !row.checkedFields.includes(field);
        return { 'aria-label': label + ' for row ' + (index + 1), 'aria-invalid': (field === 'zed_id' || !duplicate) && (low || (required && !row[field])),
          value: row[field], disabled: disabled || (duplicate && field !== 'zed_id') };
      }
      const hint = (field: keyof ReviewFields) => !duplicate && <FieldHint row={row} field={field} threshold={threshold} />;
      return <tr key={row.key} className={duplicate ? 'ocr-duplicate-row' : undefined}>
        <td data-label="Record">{index + 1}</td>
        <td data-label="ZED ID"><input {...attributes('zed_id', 'ZED ID')} maxLength={120} onChange={event => change(row.key, { zed_id: event.target.value })} />
          {hint('zed_id')}
          {duplicate && <span className="ocr-duplicate-meta">
            <strong>{check.status === 'duplicate' ? 'Duplicate ZED ID' : 'Repeated in this screenshot'}</strong>
            {check.original && <OriginalZedRecord original={check.original} />}
          </span>}
        </td>
        <td data-label="Location"><input {...attributes('location', 'Location')} maxLength={300} onChange={event => change(row.key, { location: event.target.value })} />{hint('location')}</td>
        <td className="ocr-assessor" data-label="Assessor ID">{assessorId}</td>
        <td data-label="Surveillance date"><input {...attributes('date', 'Surveillance date')} type="date" onChange={event => change(row.key, { date: event.target.value })} />{hint('date')}</td>
        <td data-label="Completion status"><select {...attributes('completion_status', 'Completion status')} onChange={event => {
          const value = event.target.value as ReviewFields['completion_status'];
          change(row.key, value === 'completed' ? { completion_status: value } : { completion_status: value, outcome: '' });
        }}>
          <option value="">Select status</option><option value="completed">Completed</option><option value="pending">Pending</option><option value="in_progress">In progress</option>
        </select>{hint('completion_status')}</td>
        <td data-label="Result"><select {...attributes('outcome', 'Result', row.completion_status === 'completed')} disabled={disabled || duplicate || row.completion_status !== 'completed'} onChange={event => change(row.key, { outcome: event.target.value as ReviewFields['outcome'] })}>
          <option value="">Select result</option><option value="full">Full</option><option value="nc">NC</option>
        </select>{row.completion_status === 'completed' && hint('outcome')}</td>
        <td data-label="Company (optional)"><input {...attributes('company', 'Company', false)} maxLength={200} onChange={event => change(row.key, { company: event.target.value })} />{row.company && hint('company')}</td>
        <td><button className="icon-button ocr-remove" type="button" disabled={disabled} onClick={() => remove(row.key)} aria-label={'Remove row ' + (index + 1)}><Trash2 size={17} /></button></td>
      </tr>;
    })}</tbody>
  </table></div>;
}

function ReviewEditor({ item, assessorId, modifyRows, verify, save, rerun }: {
  item: UploadItem & { preview: OCRPreview };
  assessorId: string;
  modifyRows: (apply: (rows: ReviewedRow[]) => ReviewedRow[]) => void;
  verify: (value: boolean) => void;
  save: (rows: ReviewedRow[], skipped: number) => void;
  rerun: () => void;
}) {
  const rows = item.rows ?? [];
  const busy = item.state === 'saving';
  const { checks, error, retry } = useZedChecks(rows.map(row => row.zed_id), {
    fingerprint: zedFingerprint(item.preview.rows.map(row => row.zed_id ?? '')),
    values: item.preview.duplicate_checks,
  }, item.validationVersion ?? 0);
  const newRows = rows.filter((_, index) => checks?.[index]?.status === 'available');
  const skipped = checks?.filter(check => check.status === 'duplicate' || check.status === 'repeat').length ?? 0;
  const complete = !error && !!checks && newRows.length > 0 && !checks.some(check => check.status === 'blank')
    && newRows.every(row => row.location.trim() && row.date && row.completion_status
      && (row.completion_status !== 'completed' || row.outcome));

  return <>
    <ScreenshotPreview file={item.file} />
    <p className="ocr-review-note">{rows.length ? 'Check highlighted cells against the original. Add any ZED IDs OCR missed.' : 'OCR did not find a ZED ID. Add rows from the original screenshot.'}</p>
    {!!rows.length && <ReviewTable rows={rows} checks={checks} assessorId={assessorId}
      threshold={item.preview.low_confidence_threshold} disabled={busy}
      change={(id, patch) => modifyRows(current => current.map(row => row.key === id
        ? { ...row, ...patch, checkedFields: [...new Set([...row.checkedFields, ...Object.keys(patch) as (keyof ReviewFields)[]])] } : row))}
      remove={id => modifyRows(current => current.filter(row => row.key !== id))} />}
    <div className="ocr-review-tools">
      <Button variant="secondary" disabled={busy || rows.length >= MAX_REVIEW_ROWS} onClick={() => modifyRows(current => [...current, blankRow()])}><Plus size={16} /> Add row</Button>
      {item.error?.includes('Run OCR again') && <Button variant="secondary" onClick={rerun}>Run OCR again</Button>}
      {error && <><p className="form-error" role="alert">{error}</p><Button variant="secondary" onClick={retry}>Retry duplicate check</Button></>}
    </div>
    {!!rows.length && !error && <p className="ocr-review-note" role="status">
      {!checks ? 'Checking ZED IDs for duplicates.' :
        skipped ? (newRows.length ? newRows.length + ' new · ' + skipped + ' duplicate rows will be skipped.' : 'The marked duplicates will be skipped. No new ZED IDs are ready to save.') :
          newRows.length > 0 ? 'Duplicate check passed for ' + newRows.length + (newRows.length === 1 ? ' ZED ID.' : ' ZED IDs.') : 'Enter a ZED ID to check.'}
    </p>}
    <div className="ocr-confirm">
      <label><input type="checkbox" checked={!!item.verified} disabled={busy || !complete}
        onChange={event => verify(event.target.checked)} /> I checked the new records against the original screenshot.</label>
      <Button disabled={!complete || !item.verified || busy}
        onClick={() => save(newRows, skipped)}>{busy ? 'Saving records.' : 'Confirm & save'}</Button>
    </div>
  </>;
}

export default function SurveillanceUpload() {
  const { user } = useSession();
  const [items, setItems] = useState<UploadItem[]>([]);
  const [dragging, setDragging] = useState(false);
  const [selectionErrors, setSelectionErrors] = useState<string[]>([]);
  const requests = useRef(new Map<string, AbortController>());
  const queue = useRef(Promise.resolve());
  const input = useRef<HTMLInputElement>(null);
  const owner = user?.id;
  const receiveFiles = useRef<(files: File[]) => void>(() => {});
  useEffect(() => { receiveFiles.current = selectFiles; });
  useEffect(() => {
    if (!owner) return;
    const timer = window.setTimeout(() => receiveFiles.current(takeDashboardFiles(owner)), 0);
    return () => window.clearTimeout(timer);
  }, [owner]);

  useEffect(() => {
    const running = requests.current;
    return () => { for (const controller of running.values()) controller.abort(); };
  }, []);

  function update(id: string, apply: (item: UploadItem) => UploadItem) {
    setItems(current => current.map(item => item.id === id ? apply(item) : item));
  }

  function enqueue(item: UploadItem) {
    if (requests.current.has(item.id)) return;
    const controller = new AbortController();
    requests.current.set(item.id, controller);
    queue.current = queue.current.then(async () => {
      if (controller.signal.aborted) return;
      update(item.id, current => ({ ...current, state: 'uploading', percent: 0, verified: false, error: undefined, exactDuplicate: false }));
      try {
        const preview = await runPreview(item.file, controller.signal, percent => {
          update(item.id, current => ({ ...current, state: percent === null ? 'processing' : 'uploading', percent: percent ?? 100 }));
        });
        const rows = preview.rows.map<ReviewedRow>(candidate => ({
          ...blankRow(), candidate: candidate.candidate, confidence: candidate.confidence,
          zed_id: candidate.zed_id ?? '', company: candidate.company ?? '', location: candidate.location ?? '',
          date: candidate.date ?? '', completion_status: candidate.completion_status ?? '', outcome: candidate.outcome ?? '',
        }));
        if (!controller.signal.aborted) update(item.id, current => ({
          ...current, state: 'review', preview,
          rows: item.preview && item.rows ? item.rows.map(row => ({ ...row, candidate: null, confidence: {} })) : rows,
        }));
      } catch (error) {
        if (!controller.signal.aborted) update(item.id, current => ({ ...current, state: 'error', ...describeFailure(error) }));
      } finally {
        requests.current.delete(item.id);
      }
    });
  }

  function selectFiles(files: FileList | File[] | null) {
    if (!files?.length) return;
    const errors: string[] = [];
    const additions: UploadItem[] = [];
    const queuedOrReviewing = items.filter(item => item.state !== 'saved');
    for (const file of Array.from(files)) {
      if (!/\.(png|jpe?g)$/i.test(file.name) && !['image/png', 'image/jpeg'].includes(file.type)) errors.push(file.name + ' · Select a PNG, JPG or JPEG file.');
      else if (!file.size || file.size > MAX_SCREENSHOT_BYTES) errors.push(file.name + ' · Select a file between 1 byte and 5 MB.');
      else if ([...queuedOrReviewing, ...additions].some(item => item.file.name === file.name && item.file.size === file.size && item.file.lastModified === file.lastModified)) {
        errors.push(file.name + ' · This file is already in your review queue.');
      } else if (queuedOrReviewing.length + additions.length >= MAX_QUEUED_SCREENSHOTS) {
        errors.push('Review or remove files to make room for more. Up to 10 screenshots can be queued.');
        break;
      } else additions.push({ id: key(), file, state: 'queued' });
    }
    setSelectionErrors(errors);
    setItems(current => [...current, ...additions]);
    additions.forEach(enqueue);
  }

  function pick(event: ChangeEvent<HTMLInputElement>) {
    selectFiles(event.currentTarget.files);
    event.currentTarget.value = '';
  }

  function drop(event: DragEvent<HTMLElement>) {
    event.preventDefault();
    setDragging(false);
    selectFiles(event.dataTransfer.files);
  }

  function removeItem(id: string) {
    requests.current.get(id)?.abort();
    requests.current.delete(id);
    setItems(current => current.filter(item => item.id !== id));
  }

  async function save(item: UploadItem, newRows: ReviewedRow[], skippedBeforeSave: number) {
    if (!item.preview || !newRows.length || !item.verified || requests.current.has(item.id)) return;
    const controller = new AbortController();
    requests.current.set(item.id, controller);
    update(item.id, current => ({ ...current, state: 'saving', error: undefined }));
    try {
      const result = await confirmReview(item.file, item.preview.review_ticket, newRows, controller.signal);
      if (!controller.signal.aborted) update(item.id, current => ({ ...current, state: 'saved', result, skippedBeforeSave }));
    } catch (error) {
      if (!controller.signal.aborted) {
        const failure = describeFailure(error);
        const refresh = error instanceof ApiError && error.detail?.code === 'duplicate_zed_ids';
        update(item.id, current => ({
          ...current, ...failure, state: failure.exactDuplicate ? 'error' : 'review', verified: false,
          validationVersion: (current.validationVersion ?? 0) + Number(refresh),
        }));
      }
    } finally {
      requests.current.delete(item.id);
    }
  }

  return <>
    <PageHeading eyebrow="ZED SURVEILLANCE" title="Upload surveillance screenshots" description="Extract ZED records from your screenshots, then check each row before saving."
      action={<Link className="button button-secondary" to="/zed-surveillance">Back to records</Link>} />
    <section className={dragging ? 'panel ocr-drop ocr-drop-active' : 'panel ocr-drop'} onDragOver={event => { event.preventDefault(); setDragging(true); }}
      onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }} onDrop={drop}
      aria-label="Screenshot upload">
      <Upload size={26} aria-hidden="true" />
      <h2>Upload from your gallery or files</h2>
      <p>PNG, JPG or JPEG · up to 5 MB per file</p>
      <input ref={input} type="file" accept={SCREENSHOT_ACCEPT} multiple hidden onChange={pick} />
      <Button onClick={() => input.current?.click()}>Choose screenshots</Button>
    </section>
    {!!selectionErrors.length && <ul className="ocr-selection-errors form-error" role="alert">{selectionErrors.map((message, index) => <li key={index}>{message}</li>)}</ul>}
    <div className="ocr-queue">
      {items.map(item => {
        const reviewing = item.state === 'review' || item.state === 'saving';
        const busy = item.state === 'saving';
        const modifyRows = (apply: (rows: ReviewedRow[]) => ReviewedRow[]) => update(item.id, current => ({
          ...current, rows: apply(current.rows ?? []), verified: false, error: undefined,
        }));
        return <section key={item.id} className="panel ocr-item" aria-label={item.file.name}>
          <header className="ocr-item-header">
            <div><FileImage aria-hidden="true" size={19} /><h2>{item.file.name}</h2></div>
            {!busy && <Button variant="secondary" onClick={() => removeItem(item.id)}>{item.state === 'saved' ? 'Dismiss' : 'Remove file'}</Button>}
          </header>
          {item.state === 'queued' && <p role="status">Waiting to upload</p>}
          {item.state === 'uploading' && <div role="status"><p>Uploading · {item.percent ?? 0}%</p><progress max={100} value={item.percent ?? 0} aria-label="Screenshot upload progress" /></div>}
          {item.state === 'processing' && <div role="status"><p>Reading screenshot with OCR…</p><progress aria-label="OCR processing" /></div>}
          {item.error && <p className="form-error" role="alert">{item.error}</p>}
          {item.state === 'error' && !item.exactDuplicate && <Button variant="secondary" onClick={() => enqueue(item)}>Retry OCR</Button>}
          {reviewing && item.preview && <ReviewEditor item={{ ...item, preview: item.preview }}
            assessorId={user?.login_id ?? item.preview.assessor_id} modifyRows={modifyRows}
            verify={verified => update(item.id, current => ({ ...current, verified }))}
            save={(rows, skipped) => void save(item, rows, skipped)} rerun={() => enqueue(item)} />}
          {item.result && <>
            <div className="ocr-saved" role="status"><CircleCheck size={20} aria-hidden="true" />
              <span>{item.result.record_ids.length} verified {item.result.record_ids.length === 1 ? 'record' : 'records'} saved.{(item.skippedBeforeSave ?? 0) + item.result.skipped.length > 0 && ' ' + ((item.skippedBeforeSave ?? 0) + item.result.skipped.length) + ' duplicate rows skipped.'}</span>
              <Link className="company-link" to={item.result.record_ids.length === 1 ? '/zed-surveillance/' + item.result.record_ids[0] : '/zed-surveillance'}>View {item.result.record_ids.length === 1 ? 'record' : 'records'}</Link>
            </div>
            {!!item.result.skipped.length && <ul className="ocr-skipped">
              {item.result.skipped.map((check, index) => <li key={index}>
                {check.zed_id} · Duplicate ZED ID {check.original && <OriginalZedRecord original={check.original} />}
              </li>)}
            </ul>}
          </>}
        </section>;
      })}
    </div>
  </>;
}
