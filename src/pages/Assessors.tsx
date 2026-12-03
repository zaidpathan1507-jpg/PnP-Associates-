import { useState } from 'react';
import type { FormEvent } from 'react';
import { Search, UserRoundPlus } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { Avatar, Button, Badge, Dialog, PageHeading } from '../components/ui';
import { apiRequest } from '../lib/api';
import { PAGE_SIZE, pageQuery, useResource } from '../lib/resources';
import { PageControls, ResourceMessage } from './Records';
import AssessorEditDialog from './AssessorEditDialog';
import { formatDate, showBalance } from './assessorDetails';
import type { Assessor, DirectoryEntry } from './assessorDetails';

type AccessChange = { account: Assessor; active: boolean; label: string };

export default function Assessors() {
  const [page, setPage] = useState(0);
  const [revision, setRevision] = useState(0);
  const [search, setSearch] = useSearchParams();
  const showForm = search.get('new') === '1';
  const [pending, setPending] = useState(false);
  const [formError, setFormError] = useState('');
  const [notice, setNotice] = useState('');
  const [statusChange, setStatusChange] = useState<AccessChange | null>(null);
  const [edit, setEdit] = useState<Assessor | null>(null);
  const [query, setQuery] = useState(search.get('search') ?? '');
  const { data, error } = useResource<DirectoryEntry[]>(`/assessors${pageQuery(page)}&search=${encodeURIComponent(search.get('search') ?? '')}`, revision);

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = String(new FormData(event.currentTarget).get('assessor-search') ?? '').trim();
    const updated = new URLSearchParams(search);
    if (value) updated.set('search', value);
    else updated.delete('search');
    setPage(0);
    setSearch(updated, { replace: true });
  }

  function setShowForm(open: boolean) {
    const updated = new URLSearchParams(search);
    if (open) updated.set('new', '1');
    else updated.delete('new');
    setSearch(updated, { replace: true });
  }

  function refresh(message: string) {
    setNotice(message);
    setRevision(value => value + 1);
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    setPending(true);
    setFormError('');
    try {
      const account = await apiRequest<Assessor>('/assessors', {
        method: 'POST', body: JSON.stringify({ ...fields, active: fields.active === 'active' }),
      });
      setShowForm(false);
      refresh(`Assessor ${account.login_id} created.`);
    } catch (cause) {
      setFormError(cause instanceof Error ? cause.message : 'Account creation failed.');
    } finally {
      setPending(false);
    }
  }

  async function changeStatus({ account, active }: AccessChange) {
    setPending(true);
    setFormError('');
    try {
      await apiRequest(`/assessors/${account.id}/status`, { method: 'PATCH', body: JSON.stringify({ active }) });
      setStatusChange(null);
      refresh(`${account.login_id} ${active ? 'activated' : 'deactivated'}.`);
    } catch (cause) {
      setFormError(cause instanceof Error ? cause.message : 'Account status could not be updated.');
    } finally {
      setPending(false);
    }
  }

  return <>
    <PageHeading eyebrow="ADMINISTRATION" title="Assessor directory" description="Review workloads, balances and account access."
      action={<Button onClick={() => { setFormError(''); setShowForm(true); }}><UserRoundPlus size={17} />Create assessor</Button>} />
    {notice && <p className="account-notice" role="status">{notice}</p>}
    <section className="panel live-panel" aria-label="Assessor accounts">
      <form className="assessor-search" onSubmit={submitSearch}><label><Search size={17} aria-hidden="true" /><span className="sr-only">Search by name or Assessor ID</span><input value={query} onChange={event => setQuery(event.target.value)} name="assessor-search" type="search" placeholder="Search by name or Assessor ID" maxLength={120} /></label><Button type="submit" variant="secondary">Search</Button></form>
      <ResourceMessage data={data} error={error} empty={search.get('search') ? 'No assessors match your search.' : 'No assessor accounts yet.'} />
      {!!data?.length && <div className="table-scroll"><table><thead><tr><th>Assessor name</th><th>Assessor ID</th><th>Total ZED IDs</th><th>Full completed</th><th>NC</th><th>Last activity</th><th>Outstanding payment</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>{data.slice(0, PAGE_SIZE).map(account => <tr key={account.id}>
          <td><Link className="company-link person-cell" to={`/assessors/${account.id}`}><Avatar name={account.full_name} />{account.full_name}</Link></td><td>{account.login_id}</td>
          <td>{account.total_zed_ids}</td><td>{account.full_completed}</td><td>{account.nc_count}</td><td>{formatDate(account.last_activity)}</td><td>{showBalance(account.outstanding)}</td>
          <td><Badge tone={account.active ? 'green' : 'neutral'}>{account.active ? 'Active' : 'Inactive'}</Badge></td>
          <td><div className="assessor-actions"><Button variant="secondary" onClick={() => setEdit(account)}>Edit</Button><Button variant="secondary" onClick={() => {
            setFormError('');
            setStatusChange({ account, active: !account.active, label: account.active ? 'Deactivate' : 'Activate' });
          }}>{account.active ? 'Deactivate' : 'Activate'}</Button></div></td>
        </tr>)}</tbody></table></div>}
      {data && <PageControls page={page} move={setPage} hasNext={data.length > PAGE_SIZE} />}
    </section>
    {edit && <AssessorEditDialog account={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); refresh('Assessor profile updated.'); }} />}
    {showForm && <Dialog title="Create assessor account" onClose={() => { if (!pending) setShowForm(false); }}>
      <form className="account-form" onSubmit={create}>
        <div className="form-grid">
          <label>Full name<input name="full_name" required maxLength={120} /></label>
          <label>Assessor ID<input name="assessor_id" required maxLength={64} placeholder="e.g. ASR-001" /></label>
          <label>Phone number<input name="phone" type="tel" required maxLength={16} placeholder="e.g. +919876543210" /></label>
          <label>Email address<input name="email" type="email" required maxLength={254} /></label>
          <label>Password<input name="password" type="password" autoComplete="new-password" required minLength={12} maxLength={128} /><small>Use at least 12 characters.</small></label>
          <label>Account status<select name="active" defaultValue="active"><option value="active">Active</option><option value="inactive">Inactive</option></select></label>
        </div>
        {formError && <p className="form-error" role="alert">{formError}</p>}
        <div className="dialog-actions"><Button type="button" variant="secondary" disabled={pending} onClick={() => setShowForm(false)}>Cancel</Button><Button disabled={pending}>{pending ? 'Creating…' : 'Create account'}</Button></div>
      </form>
    </Dialog>}
    {statusChange && <Dialog title={`${statusChange.label} ${statusChange.account.login_id}?`} onClose={() => { if (!pending) setStatusChange(null); }}>
      <p>{statusChange.active ? 'This lets the assessor sign in.' : 'This ends the assessor’s active sessions and blocks new sign-ins.'}</p>
      {formError && <p className="form-error" role="alert">{formError}</p>}
      <div className="dialog-actions"><Button variant="secondary" disabled={pending} onClick={() => setStatusChange(null)}>Cancel</Button><Button disabled={pending} onClick={() => void changeStatus(statusChange)}>{pending ? 'Updating…' : statusChange.label}</Button></div>
    </Dialog>}
  </>;
}
