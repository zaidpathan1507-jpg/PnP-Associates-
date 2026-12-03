import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, ArrowUpDown, Image as ImageIcon, Pencil, Plus, Search, Upload } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { useSession } from '../auth/Session';
import { Avatar, Button, Dialog, PageHeading } from '../components/ui';
import { apiPath, apiRequest } from '../lib/api';
import { PAGE_SIZE, useResource } from '../lib/resources';
import { ResourceMessage } from './Records';
import type { Surveillance } from './Records';

type RecordRow = Surveillance & { assessor_name: string; assessor_login_id: string };
type RecordPage = { rows: RecordRow[]; total: number };
type Assessor = { id: string; full_name: string; login_id: string };
type Outcome = NonNullable<Surveillance['outcome']>;
const filters = ['search', 'assessor_id', 'location', 'start', 'end', 'status', 'verification'] as const;
const sortColumns = [
  ['zed_id', 'ZED ID'], ['assessor_name', 'Assessor name'], ['assessor_id', 'Assessor ID'],
  ['location', 'Location'], ['date', 'Surveillance date'], ['status', 'Status'],
] as const;
const localDate = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const message = (error: unknown) => error instanceof Error ? error.message : 'The request could not be completed.';

function AssessorFilter({ selected }: { selected: string }) {
  const { data, error } = useResource<Assessor[]>('/surveillance/manage/assessors');
  return <label>Assessor
    <select name="assessor_id" defaultValue={selected}>
      <option value="">All assessors</option>
      {selected && !data?.some(assessor => assessor.id === selected) && <option value={selected}>Selected assessor</option>}
      {data?.map(assessor => <option key={assessor.id} value={assessor.id}>{assessor.full_name} ({assessor.login_id})</option>)}
    </select>
    {error && <small className="form-error" role="alert">Assessor options could not be loaded.</small>}
  </label>;
}

function EditRecord({ record, close, saved }: { record: RecordRow; close: () => void; saved: (notice: string) => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    const form = new FormData(event.currentTarget);
    const fields = {
      zed_id: String(form.get('zed_id')).trim(),
      company: String(form.get('company')).trim() || null,
      location: String(form.get('location')).trim() || null,
      surveillance_date: String(form.get('surveillance_date')),
    };
    const previous = { zed_id: record.zed_id, company: record.company, location: record.location, surveillance_date: record.date };
    const changes = Object.fromEntries(Object.entries(fields).filter(([key, value]) => value !== previous[key as keyof typeof previous]));
    if (!Object.keys(changes).length) {
      close();
      return;
    }
    setSaving(true);
    try {
      await apiRequest<Surveillance>(`/surveillance/${record.id}`, { method: 'PATCH', body: JSON.stringify(changes) });
      saved('Record updated.');
    } catch (cause) {
      setError(message(cause));
    } finally {
      setSaving(false);
    }
  }

  return <Dialog title={`Edit ${record.zed_id}`} onClose={() => { if (!saving) close(); }}>
    <form className="account-form" onSubmit={submit}>
      <div className="form-grid">
        <label>ZED ID<input name="zed_id" defaultValue={record.zed_id} maxLength={120} required /></label>
        <label>Surveillance date<input name="surveillance_date" type="date" defaultValue={record.date} required /></label>
        <label>Location<input name="location" defaultValue={record.location ?? ''} maxLength={300} /></label>
        <label>Company<input name="company" defaultValue={record.company ?? ''} maxLength={200} /></label>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="dialog-actions"><Button type="button" variant="secondary" onClick={close} disabled={saving}>Cancel</Button>
        <Button type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save changes'}</Button></div>
    </form>
  </Dialog>;
}

export default function SurveillanceRecords() {
  const { user } = useSession();
  const admin = user?.role === 'administrator';
  const [params, setParams] = useSearchParams();
  const [revision, setRevision] = useState(0);
  const [editing, setEditing] = useState<RecordRow>();
  const [pending, setPending] = useState<Set<string>>(new Set());
  const [notice, setNotice] = useState('');
  const [actionError, setActionError] = useState('');
  const [filterError, setFilterError] = useState('');
  const page = Math.max(1, Number.parseInt(params.get('page') ?? '', 10) || 1);
  const offset = (page - 1) * PAGE_SIZE;
  const activeSort = sortColumns.find(([key]) => key === params.get('sort'))?.[0] ?? 'date';
  const direction = params.get('direction') === 'asc' ? 'asc' : 'desc';
  const filterValues = new URLSearchParams();
  for (const field of filters) {
    const value = params.get(field);
    if (value && (field !== 'assessor_id' || admin)) filterValues.set(field, value);
  }
  const query = new URLSearchParams(filterValues);
  query.set('sort', activeSort);
  query.set('direction', direction);
  query.set('offset', String(offset));
  query.set('limit', String(PAGE_SIZE));
  const { data, error } = useResource<RecordPage>(`/surveillance/manage?${query}`, revision);
  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));

  useEffect(() => {
    if (data && page > lastPage) {
      setParams(current => {
        const next = new URLSearchParams(current);
        next.set('page', String(lastPage));
        return next;
      }, { replace: true });
    }
  }, [data, lastPage, page, setParams]);

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const start = String(form.get('start') ?? '');
    const end = String(form.get('end') ?? '');
    if (start && end && end < start) {
      setFilterError('End date must be on or after the start date.');
      return;
    }
    setFilterError('');
    const next = new URLSearchParams(params);
    for (const field of filters) {
      const value = String(form.get(field) ?? '').trim();
      if (value) next.set(field, value);
      else next.delete(field);
    }
    next.delete('page');
    setParams(next);
  }

  function resetFilters() {
    const next = new URLSearchParams(params);
    for (const field of filters) next.delete(field);
    next.delete('page');
    setFilterError('');
    setParams(next);
  }

  function sortBy(column: typeof activeSort) {
    const next = new URLSearchParams(params);
    next.set('sort', column);
    next.set('direction', column === activeSort && direction === 'asc' ? 'desc' : 'asc');
    next.delete('page');
    setParams(next);
  }

  function move(pageNumber: number) {
    const next = new URLSearchParams(params);
    next.set('page', String(pageNumber));
    setParams(next);
  }

  function saved(text: string) {
    setNotice(text);
    setActionError('');
    setRevision(value => value + 1);
  }

  async function setStatus(record: RecordRow, outcome: Outcome) {
    setNotice('');
    setActionError('');
    setPending(current => new Set(current).add(record.id));
    try {
      await apiRequest<Surveillance>(`/surveillance/${record.id}`, { method: 'PATCH', body: JSON.stringify({ outcome }) });
      saved(`${record.zed_id} updated to ${outcome === 'nc' ? 'NC' : 'Full'}.`);
    } catch (cause) {
      setActionError(`${record.zed_id} · ${message(cause)}`);
    } finally {
      setPending(current => new Set([...current].filter(id => id !== record.id)));
    }
  }

  function assessorView(assessorId: string) {
    const next = new URLSearchParams(filterValues);
    next.set('assessor_id', assessorId);
    return `/zed-surveillance?${next}`;
  }

  return <>
    <PageHeading eyebrow="SURVEILLANCE" title={admin ? 'ZED surveillance records' : 'My surveillance records'}
      description={admin ? 'Review records across assessors and update completion status.' : 'Review and update your assigned surveillance records.'}
      action={admin
        ? <Link to="/zed-surveillance/new" className="button button-primary"><Plus size={16} aria-hidden="true" /> Add record</Link>
        : <Link to="/zed-surveillance/upload" className="button button-primary"><Upload size={16} aria-hidden="true" /> Upload screenshots</Link>} />
    <section className="panel surveillance-manager" aria-label="Surveillance records">
      <form key={filterValues.toString()} className="surveillance-filters" onSubmit={applyFilters} aria-label="Filter records">
        <label className="surveillance-search">Search records
          <span><Search size={16} aria-hidden="true" />
            <input name="search" type="search" placeholder="ZED ID, assessor, location or company" defaultValue={filterValues.get('search') ?? ''} maxLength={200} />
          </span>
        </label>
        {admin && <AssessorFilter selected={filterValues.get('assessor_id') ?? ''} />}
        <label>Location<input name="location" defaultValue={filterValues.get('location') ?? ''} maxLength={300} placeholder="Any location" /></label>
        <label>From date<input name="start" type="date" defaultValue={filterValues.get('start') ?? ''} /></label>
        <label>To date<input name="end" type="date" defaultValue={filterValues.get('end') ?? ''} /></label>
        <label>Status<select name="status" defaultValue={filterValues.get('status') ?? ''}>
          <option value="">All statuses</option><option value="nc">NC</option><option value="full">Full</option><option value="unclassified">Unclassified</option>
        </select></label>
        <label>Verification<select name="verification" defaultValue={filterValues.get('verification') ?? ''}>
          <option value="">All verification states</option><option value="pending">Pending</option><option value="verified">Verified</option><option value="rejected">Rejected</option>
        </select></label>
        <div className="surveillance-filter-actions"><Button type="submit">Apply filters</Button>
          <Button type="button" variant="ghost" onClick={resetFilters}>Clear</Button></div>
        {filterError && <p role="alert" className="form-error">{filterError}</p>}
      </form>
      {notice && <p className="surveillance-message" role="status">{notice}</p>}
      {actionError && <p className="surveillance-message form-error" role="alert">{actionError}</p>}
      <ResourceMessage data={data?.rows} error={error} empty={filterValues.size ? 'No records match these filters.' : 'No surveillance records yet.'} />
      {error && <Button className="surveillance-retry" variant="secondary" onClick={() => setRevision(value => value + 1)}>Retry</Button>}
      {!admin && !!data?.rows.length && <label className="assessor-mobile-sort">Sort records<select value={`${activeSort}:${direction}`} onChange={event => {
        const [column, ordering] = event.target.value.split(':');
        const next = new URLSearchParams(params);
        next.set('sort', column); next.set('direction', ordering); next.delete('page');
        setParams(next);
      }}>
        <option value="date:desc">Newest first</option><option value="date:asc">Oldest first</option>
        {sortColumns.filter(([column]) => column !== 'date').map(([column, label]) => <optgroup key={column} label={label}>
          <option value={column + ':asc'}>{label} ascending</option><option value={column + ':desc'}>{label} descending</option>
        </optgroup>)}
      </select></label>}
      {!!data?.rows.length && <div className="table-scroll" tabIndex={0} role="region" aria-label="Surveillance results">
        <table className="surveillance-table">
          <thead><tr>
            <th scope="col">No.</th>
            {sortColumns.map(([column, label]) => {
              const selected = column === activeSort;
              const Icon = selected ? direction === 'asc' ? ArrowUp : ArrowDown : ArrowUpDown;
              return <th scope="col" key={column} aria-sort={selected ? direction === 'asc' ? 'ascending' : 'descending' : undefined}>
                <button type="button" className="surveillance-sort" onClick={() => sortBy(column)}>{label}<Icon size={13} aria-hidden="true" /></button>
              </th>;
            })}
            <th scope="col">Screenshot</th><th scope="col">Actions</th>
          </tr></thead>
          <tbody>{data.rows.map((record, index) => <tr key={record.id}>
            <td className="surveillance-serial" data-label="No.">{offset + index + 1}</td>
            <td data-label="ZED ID"><Link className="company-link" to={`/zed-surveillance/${record.id}`}>{record.zed_id}</Link></td>
            <td data-label="Assessor name">{admin ? <Link className="surveillance-assessor person-cell" to={assessorView(record.assessor_id)}><Avatar name={record.assessor_name} />{record.assessor_name}</Link> : record.assessor_name}</td>
            <td data-label="Assessor ID">{record.assessor_login_id}</td>
            <td data-label="Location">{record.location ?? '—'}</td>
            <td className="surveillance-date" data-label="Date">{localDate.format(new Date(record.date))}</td>
            <td data-label="Status"><select className={`surveillance-outcome surveillance-${record.outcome ?? 'unset'}`}
              aria-label={`Status for ${record.zed_id}`} value={record.outcome ?? ''} disabled={pending.has(record.id)}
              onChange={event => { const value = event.target.value; if (value === 'nc' || value === 'full') void setStatus(record, value); }}>
              <option value="" disabled>Set status</option><option value="nc">NC</option><option value="full">Full</option>
            </select></td>
            <td data-label="Screenshot">{record.original_screenshot_id
              ? <a className="surveillance-table-action" href={apiPath(`/screenshots/${record.original_screenshot_id}`)}
                  target="_blank" rel="noopener noreferrer" aria-label={`View original screenshot for ${record.zed_id}`}><ImageIcon size={16} aria-hidden="true" /> View</a>
              : <span className="surveillance-serial">—</span>}</td>
            <td className="assessor-record-edit"><button className="surveillance-table-action" type="button" aria-label={`Edit ${record.zed_id}`}
              disabled={pending.has(record.id)} onClick={() => setEditing(record)}><Pencil size={15} aria-hidden="true" /> Edit</button></td>
          </tr>)}</tbody>
        </table>
      </div>}
      {!!data?.total && <div className="surveillance-pagination">
        <span>{offset + 1}–{Math.min(offset + PAGE_SIZE, data.total)} of {data.total} records</span>
        <div><Button variant="secondary" disabled={page <= 1} onClick={() => move(page - 1)} aria-label="Previous page"><ArrowLeft size={15} aria-hidden="true" /></Button>
          <span>Page {page} of {lastPage}</span>
          <Button variant="secondary" disabled={page >= lastPage} onClick={() => move(page + 1)} aria-label="Next page"><ArrowRight size={15} aria-hidden="true" /></Button></div>
      </div>}
    </section>
    {editing && <EditRecord record={editing} close={() => setEditing(undefined)} saved={text => { setEditing(undefined); saved(text); }} />}
  </>;
}
