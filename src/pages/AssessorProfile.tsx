import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Badge, Button, Dialog, PageHeading } from '../components/ui';
import { apiPath, apiRequest } from '../lib/api';
import { PAGE_SIZE, useResource } from '../lib/resources';
import { PageControls, ResourceMessage } from './Records';
import AssessorEditDialog from './AssessorEditDialog';
import { formatDate, formatMoney, showBalance, statusLabel } from './assessorDetails';
import type { AssignedProject, HistoryEntry, Profile } from './assessorDetails';

const filterNames = ['start', 'end', 'project', 'location', 'completion'] as const;

function ProjectDialog({ accountId, projects, record, onClose, onSaved }: { accountId: string; projects: AssignedProject[]; record?: HistoryEntry; onClose: () => void; onSaved: () => void }) {
  const [selected, setSelected] = useState(record?.project_id ?? '');
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const available = useResource<Pick<AssignedProject, 'id' | 'project_code' | 'name'>[]>(`/projects?limit=100&search=${encodeURIComponent(search)}`);
  const choices = record ? projects : (available.data ?? []).filter(project => !projects.some(assigned => assigned.id === project.id));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || (!record && !selected)) return;
    setPending(true);
    setError('');
    try {
      const endpoint = record ? `/assessors/${accountId}/surveillance/${record.id}/project` : `/assessors/${accountId}/projects`;
      await apiRequest(endpoint, { method: record ? 'PATCH' : 'POST', body: JSON.stringify({ project_id: selected || null }) });
      onSaved();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save the project.');
    } finally { setPending(false); }
  }

  return <Dialog title={record ? `Project for ${record.zed_id}` : 'Assign audit project'} onClose={() => { if (!pending) onClose(); }}>
    {!record && <form className="assessor-search" onSubmit={event => { event.preventDefault(); setSelected(''); setSearch(query.trim()); }}>
      <label><span className="sr-only">Search projects</span><input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Find a project by name or code" maxLength={120} /></label>
      <Button type="submit" variant="secondary">Search</Button>
    </form>}
    <form className="account-form" onSubmit={submit}>
      <label>Audit project<select value={selected} required={!record} onChange={event => setSelected(event.target.value)}>
        <option value="">{record ? 'No project' : 'Select project'}</option>
        {choices.map(p => <option value={p.id} key={p.id}>{p.project_code} · {p.name}</option>)}
      </select></label>
      {!record && <ResourceMessage data={available.data && choices} error={available.error} empty="No unassigned audit projects matched." />}
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="dialog-actions"><Button type="button" variant="secondary" disabled={pending} onClick={onClose}>Cancel</Button><Button type="submit" disabled={pending || (!record && !selected)}>{pending ? 'Saving…' : 'Save'}</Button></div>
    </form>
  </Dialog>;
}

export default function AssessorProfile() {
  const { assessorId = '' } = useParams();
  const endpoint = `/assessors/${encodeURIComponent(assessorId)}`;
  const [search, setSearch] = useSearchParams();
  const [surveillancePage, setSurveillancePage] = useState(0);
  const [paymentPage, setPaymentPage] = useState(0);
  const [revision, setRevision] = useState(0);
  const [edit, setEdit] = useState(false);
  const [assign, setAssign] = useState(false);
  const [linkRecord, setLinkRecord] = useState<HistoryEntry | null>(null);
  const [notice, setNotice] = useState('');
  const [exportError, setExportError] = useState('');
  const [exporting, setExporting] = useState(false);
  const query = new URLSearchParams(filterNames.flatMap(name => search.get(name) ? [[name, search.get(name)!]] : []));
  const pageQuery = new URLSearchParams(query);
  pageQuery.set('surveillance_offset', String(surveillancePage * PAGE_SIZE));
  pageQuery.set('payment_offset', String(paymentPage * PAGE_SIZE));
  pageQuery.set('limit', String(PAGE_SIZE + 1));
  const { data, error } = useResource<Profile>(`${endpoint}?${pageQuery}`, revision);
  const records = data?.surveillance.slice(0, PAGE_SIZE) ?? [];

  function resetPages() { setSurveillancePage(0); setPaymentPage(0); setExportError(''); }
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const updated = new URLSearchParams();
    for (const name of filterNames) {
      const value = String(form.get(name) ?? '').trim();
      if (value) updated.set(name, value);
    }
    resetPages();
    setSearch(updated, { replace: true });
  }
  function saved(message: string) {
    setNotice(message);
    setRevision(value => value + 1);
  }

  async function download() {
    setExporting(true);
    setExportError('');
    try {
      const response = await fetch(apiPath(`${endpoint}/report.xlsx?${query}`), { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(typeof body?.detail === 'string' ? body.detail : 'The Excel report could not be downloaded.');
      }
      const downloadUrl = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = downloadUrl;
      link.download = `assessor-${data?.assessor.login_id ?? 'report'}.xlsx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
    } catch (cause) {
      setExportError(cause instanceof Error ? cause.message : 'The Excel report could not be downloaded.');
    } finally { setExporting(false); }
  }

  return <div className="assessor-profile">
    <PageHeading eyebrow="ASSESSORS" title={data?.assessor.full_name ?? 'Assessor profile'} description={data ? `${data.assessor.login_id} · Surveillance, projects and payments` : ''}
      action={<div className="assessor-actions"><Link className="button button-secondary" to="/assessors">Back to directory</Link>{data && <>
        <Link className="button button-secondary" to={`/zed-surveillance?assessor_id=${data.assessor.id}`}>Manage records</Link>
        <Link className="button button-secondary" to={`/payments/ledger/${data.assessor.id}`}>Payment ledger</Link>
        <Button variant="secondary" onClick={() => setEdit(true)}>Edit profile</Button><Button disabled={exporting} onClick={() => void download()}>{exporting ? 'Preparing Excel…' : 'Download Excel'}</Button>
      </>}</div>} />
    {notice && <p className="account-notice" role="status">{notice}</p>}
    {exportError && <p className="form-error" role="alert">{exportError}</p>}
    <ResourceMessage data={data} error={error} empty="No profile found." />
    <form className="panel profile-filters account-form" key={search.toString()} onSubmit={apply}>
      <label>From<input type="date" name="start" defaultValue={search.get('start') ?? ''} /></label>
      <label>To<input type="date" name="end" defaultValue={search.get('end') ?? ''} /></label>
      <label>Audit project<select name="project" defaultValue={search.get('project') ?? ''}><option value="">All projects</option>
        {data?.projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
        {!data && search.get('project') && <option value={search.get('project')!}>Selected project</option>}
      </select></label>
      <label>Location<input name="location" defaultValue={search.get('location') ?? ''} maxLength={300} placeholder="Any location" /></label>
      <label>Completion<select name="completion" defaultValue={search.get('completion') ?? ''}><option value="">All statuses</option><option value="completed">Completed</option><option value="open">Not completed</option></select></label>
      <div className="assessor-actions"><Button type="submit">Apply</Button><Button type="button" variant="secondary" onClick={() => { resetPages(); setSearch('', { replace: true }); }}>Clear</Button></div>
    </form>

    {data && <>
      <section className="panel profile-card"><h2>Personal information</h2><dl>
        <div><dt>Assessor ID</dt><dd>{data.assessor.login_id}</dd></div><div><dt>Email</dt><dd>{data.assessor.email}</dd></div><div><dt>Phone</dt><dd>{data.assessor.phone ?? '—'}</dd></div>
        <div><dt>Account status</dt><dd><Badge tone={data.assessor.active ? 'green' : 'neutral'}>{data.assessor.active ? 'Active' : 'Inactive'}</Badge></dd></div><div><dt>Last activity</dt><dd>{formatDate(data.assessor.last_activity)}</dd></div>
      </dl></section>
      <section className="profile-stat-grid" aria-label="Filtered surveillance totals">
        {([['Total ZED IDs', data.totals.total_zed_ids], ['Completed ZED IDs', data.totals.completed_zed_ids], ['Full completed', data.totals.full_completed], ['NC records', data.totals.nc_count]] as const).map(([label, value]) => <article key={label} className="panel profile-stat"><h2>{label}</h2><strong>{value}</strong></article>)}
      </section>
      <section className="panel profile-card"><h2>Locations covered</h2>{data.locations.length ? <ul className="profile-locations">{data.locations.map(location => <li key={location}>{location}</li>)}</ul> : <p>No locations match these filters.</p>}</section>
      <section className="panel live-panel profile-table"><header><h2>Surveillance history</h2><p>Newest surveillance dates first. Open a ZED ID to view its record.</p></header>
        <ResourceMessage data={records} empty="No surveillance records match these filters." />
        {records.length > 0 && <div className="table-scroll"><table><thead><tr><th>Date</th><th>ZED ID / Company</th><th>Location</th><th>Project</th><th>Completion</th><th>Outcome</th><th>Screenshots</th></tr></thead>
          <tbody>{records.map(record => <tr key={record.id}><td>{formatDate(record.date)}</td><td><Link className="company-link" to={`/zed-surveillance/${record.id}`}>{record.zed_id}</Link><small>{record.company}</small></td><td>{record.location ?? '—'}</td><td>{record.project_name ?? 'Unlinked'}<Button variant="secondary" onClick={() => setLinkRecord(record)}>Change project</Button></td><td>{statusLabel(record.status)}</td><td>{record.outcome?.toUpperCase() ?? '—'}</td><td><div className="profile-screenshots">{record.screenshots.map((id, index) => <a href={apiPath(`/screenshots/${id}`)} key={id} target="_blank" rel="noopener noreferrer" aria-label={`Open ${record.zed_id} screenshot ${index + 1}`}><img loading="lazy" src={apiPath(`/screenshots/${id}`)} alt="" /></a>)}</div>{record.screenshots.length === 0 && '—'}</td></tr>)}</tbody>
        </table></div>}
        <PageControls page={surveillancePage} move={setSurveillancePage} hasNext={data.surveillance.length > PAGE_SIZE} />
      </section>
      <section className="panel live-panel profile-table"><header><h2>Assigned audit projects</h2>{data.assessor.active && <Button variant="secondary" onClick={() => setAssign(true)}>Assign project</Button>}</header>
        {data.projects.length ? <div className="table-scroll"><table><thead><tr><th>Project</th><th>Client</th><th>Assigned</th><th>Status</th></tr></thead><tbody>{data.projects.map(project => <tr key={project.id}><td><Link className="company-link" to={`/audit-projects/${project.id}`}>{project.project_code} · {project.name}</Link></td><td>{project.client_name}</td><td>{formatDate(project.assigned_at)}</td><td>{statusLabel(project.status)}</td></tr>)}</tbody></table></div> : <p className="resource-message">No projects are assigned.</p>}
      </section>
      <section className="panel live-panel profile-table"><header><div><h2>Payment history</h2><p>Date and project filters apply to payments.</p></div><strong>All-time outstanding: {showBalance(data.assessor.outstanding)}</strong></header>
        <ResourceMessage data={data.payments} empty="No payments match these filters." />
        {data.payments.length > 0 && <div className="table-scroll"><table><thead><tr><th>Date</th><th>Reference</th><th>Amount</th><th>Status</th></tr></thead><tbody>{data.payments.slice(0, PAGE_SIZE).map(payment => <tr key={payment.id}><td>{formatDate(payment.date)}</td><td>{payment.reference}</td><td>{formatMoney(payment)}</td><td>{statusLabel(payment.status)}</td></tr>)}</tbody></table></div>}
        <PageControls page={paymentPage} move={setPaymentPage} hasNext={data.payments.length > PAGE_SIZE} />
      </section>
      {edit && <AssessorEditDialog account={data.assessor} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); saved('Assessor profile updated.'); }} />}
      {(assign || linkRecord) && <ProjectDialog accountId={data.assessor.id} record={linkRecord ?? undefined} projects={data.projects} onClose={() => { setAssign(false); setLinkRecord(null); }} onSaved={() => { setAssign(false); setLinkRecord(null); saved('Project saved.'); }} />}
    </>}
  </div>;
}
