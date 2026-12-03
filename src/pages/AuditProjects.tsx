import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ClipboardCheck, Plus, Search, Users } from 'lucide-react';
import { Badge, Button, Dialog, PageHeading } from '../components/ui';
import { apiPath, apiRequest } from '../lib/api';
import { PAGE_SIZE, pageQuery, useResource } from '../lib/resources';
import { PROJECT_STATUSES, dateInIndia, errorText, money, projectStatusLabel } from '../lib/auditProjects';
import type { Assignment, AuditProject, ManagedPayment, ProjectDetail, ProjectOptions, ProjectPerson, WorkEntry } from '../lib/auditProjects';
import { PageControls, ResourceMessage } from './Records';

function ProjectStatusOptions() {
  return <>{Object.entries(PROJECT_STATUSES).map(([status, label]) => <option key={status} value={status}>{label}</option>)}</>;
}

function PeopleFields({ options, assignments = [] }: { options?: ProjectOptions; assignments?: Assignment[] }) {
  const groups: { label: string; field: string; people?: ProjectPerson[] }[] = [
    { label: 'Assessors', field: 'assessor_ids', people: options?.assessors.filter(person => !assignments.some(item => item.assessor_id === person.id)) },
    { label: 'Existing workers', field: 'worker_ids', people: options?.workers.filter(person => !assignments.some(item => item.worker_id === person.id)) },
  ];
  return <div className="audit-people-fields">
    {groups.map(group => <fieldset key={group.field}>
      <legend>{group.label}</legend>
      <div className="audit-people-list">{group.people?.length
        ? group.people.map(person => <label key={person.id}><input type="checkbox" name={group.field} value={person.id} />
            <span>{person.full_name}{person.login_id && <small>{person.login_id}</small>}</span></label>)
        : <small>{options ? 'No available people in this group.' : 'Loading people…'}</small>}</div>
    </fieldset>)}
    <label className="audit-span">New worker names
      <textarea name="new_workers" rows={3} maxLength={6050} placeholder="One name per line" />
    </label>
  </div>;
}

function peopleInput(form: FormData) {
  const names = String(form.get('new_workers') ?? '').split(/\r?\n/).map(name => name.trim()).filter(Boolean);
  if (names.length > 50 || names.some(name => name.length > 120)) throw new Error('Enter up to 50 new worker names, with up to 120 characters per name.');
  return { assessor_ids: form.getAll('assessor_ids'), worker_ids: form.getAll('worker_ids'), new_workers: names };
}

export function ProjectCreate() {
  const navigate = useNavigate();
  const { data: options, error: optionsError } = useResource<ProjectOptions>('/projects/options');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setSaving(true);
    setError('');
    try {
      const optionalFields = ['start_date', 'end_date', 'location', 'description', 'project_code', 'payment_rate', 'total_amount', 'target_units'];
      const fields = Object.fromEntries(optionalFields.map(field => [field, String(data.get(field) ?? '').trim() || null]));
      if (fields.start_date && fields.end_date && fields.end_date < fields.start_date) throw new Error('The deadline must be on or after the start date.');
      const result = await apiRequest<AuditProject>('/projects', {
        method: 'POST', body: JSON.stringify({ ...fields, ...peopleInput(data), name: data.get('name'), client_name: data.get('client_name'),
          project_type: data.get('project_type'), status: data.get('status') }),
      });
      navigate('/audit-projects/' + result.id, { replace: true });
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setSaving(false);
    }
  }

  return <>
    <PageHeading eyebrow="AUDIT PROJECTS" title="Create audit project" description="Set up the client, schedule, team and payment terms."
      action={<Link className="button button-secondary" to="/audit-projects">Back to projects</Link>} />
    <section className="panel audit-form-panel"><form className="account-form audit-form" onSubmit={submit}>
      <div className="form-grid">
        <label>Project name<input name="name" required maxLength={200} /></label>
        <label>Client or company<input name="client_name" required maxLength={200} /></label>
        <label>Project type<input name="project_type" list="project-types" required maxLength={120} placeholder="e.g. Flipkart Audit" />
          <datalist id="project-types">{(options?.project_types ?? ['ZED Surveillance', 'Flipkart Audit', 'General audit']).map(type => <option key={type} value={type} />)}</datalist>
          <small>Choose a suggestion or type a new project type.</small></label>
        <label>Project status<select name="status" defaultValue="pending"><ProjectStatusOptions /></select></label>
        <label className="audit-span">Description<textarea name="description" rows={3} maxLength={4000} /></label>
        <label>Start date<input name="start_date" type="date" /></label>
        <label>Deadline<input name="end_date" type="date" /></label>
        <label>Location<input name="location" maxLength={300} /></label>
        <label>Project code<input name="project_code" maxLength={64} placeholder="Generated if left blank" /></label>
        <label>Payment rate per unit (INR)<input name="payment_rate" type="number" step="0.01" min="0" max="999999999999.99" /></label>
        <label>Total project amount (INR)<input name="total_amount" type="number" step="0.01" min="0" max="999999999999.99" /></label>
        <label>Target work units<input name="target_units" type="number" step="1" min="1" max="10000000" placeholder="Optional" /></label>
      </div>
      <div className="audit-form-section"><h2>Assigned people</h2><PeopleFields options={options} /></div>
      {(error || optionsError) && <p className="form-error" role="alert">{error || optionsError}</p>}
      <div className="dialog-actions"><Button type="submit" disabled={saving}>{saving ? 'Creating…' : 'Create project'}</Button></div>
    </form></section>
  </>;
}

function ProjectBadge({ status }: { status: AuditProject['status'] }) {
  return <Badge tone={status === 'completed' ? 'green' : status === 'in_progress' ? 'blue' : status === 'on_hold' ? 'amber' : 'neutral'}>{projectStatusLabel(status)}</Badge>;
}

export function ProjectsPage() {
  const [page, setPage] = useState(0);
  const [search, setSearch] = useState('');
  const { data, error } = useResource<AuditProject[]>(`/projects${pageQuery(page)}&search=${encodeURIComponent(search)}`);
  return <>
    <PageHeading eyebrow="ADMINISTRATION" title="Audit projects" description="Manage ZED surveillance and external client audits."
      action={<Link className="button button-primary" to="/audit-projects/new"><Plus size={16} aria-hidden="true" /> Create project</Link>} />
    <section className="panel live-panel">
      <form className="audit-directory-search" onSubmit={event => {
        event.preventDefault(); setSearch(String(new FormData(event.currentTarget).get('search') ?? '').trim()); setPage(0);
      }}>
        <label><Search size={16} aria-hidden="true" /><input type="search" name="search" aria-label="Search audit projects" placeholder="Search projects, clients or types" maxLength={120} /></label>
        <Button variant="secondary" type="submit">Search</Button>
      </form>
      <ResourceMessage data={data} error={error} empty={search ? 'No projects match this search.' : 'No audit projects have been created.'} />
      {!!data?.length && <div className="table-scroll"><table className="audit-table">
        <thead><tr>{['Project', 'Client', 'Project type', 'Deadline', 'Status'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{data.slice(0, PAGE_SIZE).map(project => <tr key={project.id}><td>
          <Link className="company-link" to={`/audit-projects/${project.id}`}>{project.name}</Link><small className="audit-cell-caption">{project.project_code}</small></td>
          <td>{project.client_name}</td><td>{project.project_type}</td><td>{project.end_date ?? '—'}</td><td><ProjectBadge status={project.status} /></td>
        </tr>)}</tbody>
      </table></div>}
      {data && <PageControls page={page} move={setPage} hasNext={data.length > PAGE_SIZE} />}
    </section>
  </>;
}

function fileBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('The screenshot could not be read.'));
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1]);
    reader.readAsDataURL(file);
  });
}

type ProjectAction = 'assignments' | 'work';
const actionLabels = { assignments: 'Assign people', work: 'Log completed work' };

function ProjectActionDialog({ action, project, close, saved }: { action: ProjectAction; project: ProjectDetail; close: () => void; saved: () => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const today = dateInIndia();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSaving(true);
    setError('');
    try {
      let body: Record<string, unknown>;
      if (action === 'assignments') {
        const people = peopleInput(form);
        if (!Object.values(people).some(items => items.length)) throw new Error('Choose at least one person or enter a new worker.');
        body = people;
      } else {
        body = { assignment_id: form.get('assignment_id') };
        const photo = form.get('screenshot');
        if (photo instanceof File && photo.size > 5 * 1024 * 1024) throw new Error('Choose a screenshot of 5 MB or less.');
        Object.assign(body, { title: form.get('title'), completed_on: form.get('completed_on'), units: Number(form.get('units')),
          screenshot_base64: photo instanceof File && photo.size ? await fileBase64(photo) : null });
      }
      await apiRequest(`/projects/${project.id}/${action}`, { method: 'POST', body: JSON.stringify(body) });
      saved();
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setSaving(false);
    }
  }
  return <Dialog title={actionLabels[action]} onClose={() => { if (!saving) close(); }}>
    <form className="account-form audit-form" onSubmit={submit}>
      {action === 'assignments' ? <AssignPeoplePanel assignments={project.assignments} /> : <>
        <label>Completed by<select name="assignment_id" required defaultValue="">
          <option value="" disabled>Select assigned person</option>{project.assignments.map(item => <option key={item.id} value={item.id}>
            {item.full_name} ({item.login_id ?? 'Worker'})
          </option>)}
        </select></label>
          <label>Audit or work reference<input name="title" required maxLength={200} /></label>
          <div className="form-grid">
            <label>Completed on<input name="completed_on" type="date" defaultValue={today} required /></label>
            <label>Completed units<input name="units" type="number" min="1" max="1000000" step="1" defaultValue="1" required /></label>
          </div>
          <label>Supporting screenshot<input name="screenshot" type="file" accept="image/png,image/jpeg,image/webp" /><small>PNG, JPEG or WebP, up to 5 MB.</small></label>

      </>}
      {error && <p role="alert" className="form-error">{error}</p>}
      <div className="dialog-actions"><Button type="button" variant="secondary" onClick={close} disabled={saving}>Cancel</Button>
        <Button type="submit" disabled={saving}>{saving ? 'Saving…' : actionLabels[action]}</Button></div>
    </form>
  </Dialog>;
}

function AssignPeoplePanel({ assignments }: { assignments: Assignment[] }) {
  const { data, error } = useResource<ProjectOptions>('/projects/options');
  return <>{error && <p className="form-error" role="alert">{error}</p>}<PeopleFields options={data} assignments={assignments} /></>;
}

function ProjectWork({ project, revision, open }: { project: ProjectDetail; revision: number; open: () => void }) {
  const [page, setPage] = useState(0);
  const { data, error } = useResource<WorkEntry[]>(`/projects/${project.id}/work${pageQuery(page)}`, revision);
  return <section className="panel live-panel audit-section">
    <div className="audit-section-heading"><div><h2>Completed work</h2><p>External entries and completed ZED surveillance records linked to this project.</p></div>
      <Button variant="secondary" disabled={!project.assignments.length} onClick={open}><ClipboardCheck size={16} aria-hidden="true" /> Log completed work</Button></div>
    <ResourceMessage data={data} error={error} empty="No completed work recorded." />
    {!!data?.length && <div className="table-scroll"><table className="audit-table"><thead><tr>{['Work', 'Completed by', 'Date', 'Units', 'Screenshot'].map(key => <th scope="col" key={key}>{key}</th>)}</tr></thead>
      <tbody>{data.slice(0, PAGE_SIZE).map(work => <tr key={work.kind + work.id}>
        <td>{work.kind === 'zed' ? <Link className="company-link" to={`/zed-surveillance/${work.id}`}>{work.title}</Link> : work.title}</td>
        <td>{work.full_name}</td><td>{work.date}</td><td>{work.units}</td>
        <td>{work.has_evidence ? <a className="company-link" href={apiPath(work.kind === 'zed' ? `/screenshots/${work.screenshot_id}`
          : `/projects/${project.id}/work/${work.id}/screenshot`)} target="_blank" rel="noopener noreferrer">View screenshot</a> : '—'}</td>
      </tr>)}</tbody></table></div>}
    {data && <PageControls page={page} move={setPage} hasNext={data.length > PAGE_SIZE} />}
  </section>;
}

function ProjectPayments({ project, revision }: { project: ProjectDetail; revision: number }) {
  const { data, error } = useResource<ManagedPayment[]>(`/payments/manage?project=${project.id}&limit=6`, revision);
  return <section className="panel live-panel audit-section">
    <div className="audit-section-heading"><div><h2>Payments</h2><p>Paid and outstanding entries linked to the project.</p></div>
      <div className="audit-actions"><Link className="button button-secondary" to={`/payments?project=${project.id}`}>Manage payments</Link></div></div>
    <div className="audit-expenses">{(project.expense_totals.length ? project.expense_totals
      : [{ currency: 'INR', expenses: '0', paid: '0', outstanding: '0' }]).map(entry => <dl key={entry.currency}>
      <div><dt>Total recorded expenses</dt><dd>{money(entry.expenses, entry.currency)}</dd></div>
      <div><dt>Paid</dt><dd>{money(entry.paid, entry.currency)}</dd></div>
      <div><dt>Outstanding</dt><dd>{money(entry.outstanding, entry.currency)}</dd></div>
    </dl>)}</div>
    <ResourceMessage data={data} error={error} empty="No payments recorded for this project." />
    {!!data?.length && <div className="table-scroll"><table className="audit-table"><thead><tr>{['Reference', 'Payee', 'Date', 'Amount', 'Status'].map(key => <th scope="col" key={key}>{key}</th>)}</tr></thead>
      <tbody>{data.map(item => <tr key={item.id}><td>{item.reference}</td><td>{item.payee}</td><td>{item.date}</td>
        <td>{money(item.amount, item.currency)}</td><td className="audit-display-status">{item.status}</td></tr>)}</tbody></table></div>}
  </section>;
}

export function ProjectPage() {
  const { projectId } = useParams();
  const [revision, setRevision] = useState(0);
  const [action, setAction] = useState<ProjectAction>();
  const [savingStatus, setSavingStatus] = useState(false);
  const [statusError, setStatusError] = useState('');
  const [notice, setNotice] = useState('');
  const { data: project, error } = useResource<ProjectDetail>(`/projects/${encodeURIComponent(projectId ?? '')}`, revision);
  async function updateStatus(status: string) {
    setStatusError('');
    setSavingStatus(true);
    try {
      await apiRequest(`/projects/${projectId}/status`, { method: 'PATCH', body: JSON.stringify({ status }) });
      setNotice('Project status updated.');
      setRevision(previous => previous + 1);
    } catch (cause) {
      setStatusError(errorText(cause));
    } finally {
      setSavingStatus(false);
    }
  }
  const percentage = project?.target_units ? Math.min(100, Math.round(project.completed_units * 100 / project.target_units)) : null;
  return <>
    <PageHeading eyebrow="AUDIT PROJECT" title={project?.name ?? 'Audit project'}
      description={project ? `${project.client_name} · ${project.project_code}` : ''}
      action={<Link className="button button-secondary" to="/audit-projects">Back to projects</Link>} />
    {notice && <p className="account-notice" role="status">{notice}</p>}
    <ResourceMessage data={project} error={error} empty="Project unavailable." />
    {project && <div className="audit-project-layout">
      <section className="panel audit-section">
        <div className="audit-section-heading"><div><h2>Project overview</h2><p>{project.project_type}</p></div>
          <label className="audit-status">Project status<select value={project.status} onChange={event => void updateStatus(event.target.value)} disabled={savingStatus}>
            {project.status === 'cancelled' && <option value="cancelled" disabled>Cancelled</option>}<ProjectStatusOptions />
          </select></label>
        </div>
        {statusError && <p className="form-error audit-inset" role="alert">{statusError}</p>}
        {project.description && <p className="audit-description audit-inset">{project.description}</p>}
        <dl className="audit-overview audit-inset">
          <div><dt>Start date</dt><dd>{project.start_date ?? '—'}</dd></div><div><dt>Deadline</dt><dd>{project.end_date ?? '—'}</dd></div>
          <div><dt>Location</dt><dd>{project.location || '—'}</dd></div>
          <div><dt>Payment rate per unit</dt><dd>{money(project.payment_rate)}</dd></div>
          <div><dt>Total project amount</dt><dd>{money(project.total_amount)}</dd></div>
        </dl>
        <div className="audit-progress audit-inset">
          <strong>Work progress</strong>
          <span>{project.completed_units.toLocaleString('en-IN')} {project.target_units ? `of ${project.target_units.toLocaleString('en-IN')} units completed` : 'units completed · No target set'}</span>
          {percentage !== null && <><progress max={100} value={percentage} aria-label="Work progress" /><span>{percentage}% of target</span></>}
        </div>
      </section>
      <section className="panel live-panel audit-section">
        <div className="audit-section-heading"><div><h2>Assigned people</h2><p>{project.assignments.length} assigned</p></div>
          <Button variant="secondary" onClick={() => setAction('assignments')}><Users size={16} aria-hidden="true" /> Assign people</Button></div>
        {project.assignments.length ? <div className="table-scroll"><table className="audit-table"><thead><tr>{['Name', 'Role', 'Assessor ID', 'Assigned on'].map(key => <th scope="col" key={key}>{key}</th>)}</tr></thead>
          <tbody>{project.assignments.map(person => <tr key={person.id}>
            <td>{person.assessor_id ? <Link className="company-link" to={`/assessors/${person.assessor_id}`}>{person.full_name}</Link> : person.full_name}</td>
            <td>{person.assessor_id ? 'Assessor' : 'Worker'}</td><td>{person.login_id ?? '—'}</td><td>{new Date(person.assigned_at).toLocaleDateString('en-IN')}</td>
          </tr>)}</tbody></table></div> : <p className="resource-message">No assessors or workers assigned.</p>}
      </section>
      <ProjectWork project={project} revision={revision} open={() => setAction('work')} />
      <ProjectPayments project={project} revision={revision} />
      {action && <ProjectActionDialog action={action} project={project} close={() => setAction(undefined)} saved={() => {
        setNotice(action === 'assignments' ? 'Project assignments updated.' : 'Completed work recorded.');
        setAction(undefined);
        setRevision(previous => previous + 1);
      }} />}
    </div>}
  </>;
}

