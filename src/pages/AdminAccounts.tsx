import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useSession } from '../auth/Session';
import { Badge, Button, Dialog, PageHeading } from '../components/ui';
import { apiRequest } from '../lib/api';
import { useResource } from '../lib/resources';
import { PageControls, ResourceMessage } from './Records';

type AdminAccount = { id: string; full_name: string; login_id: string; email: string; active: boolean };
const PAGE_SIZE = 50;

export default function AdminAccounts() {
  const { user } = useSession();
  const [page, setPage] = useState(0);
  const [retry, setRetry] = useState(0);
  const [action, setAction] = useState<'create' | AdminAccount>();
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const { data, error: loadError } = useResource<AdminAccount[]>(`/admin/accounts?offset=${page * PAGE_SIZE}`, retry);
  function open(next: typeof action) { setError(''); setAction(next); }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setPending(true);
    setError('');
    try {
      if (action === 'create') {
        await apiRequest('/admin/accounts', { method: 'POST', body: JSON.stringify(Object.fromEntries(form)) });
        setNotice('Administrator account created.');
        setPage(0);
      } else if (action) {
        await apiRequest(`/admin/accounts/${action.id}/status`, { method: 'PATCH', body: JSON.stringify({ active: !action.active }) });
        setNotice(`${action.full_name} was ${action.active ? 'deactivated' : 'activated'}.`);
      }
      setRetry(value => value + 1);
      setAction(undefined);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'The account could not be updated.'); }
    finally { setPending(false); }
  }
  const title = action === 'create' ? 'Add administrator' : action?.active ? 'Deactivate administrator?' : 'Activate administrator?';

  return <>
    <PageHeading eyebrow="SETTINGS" title="Administrator accounts" description="Manage access to the administration workspace."
      action={<Button onClick={() => open('create')}>Add administrator</Button>} />
    <p className="workspace-back"><Link to="/settings">Back to settings</Link></p>
    <section className="panel workspace-list">
      {notice && <p className="surveillance-message" role="status">{notice}</p>}
      <ResourceMessage data={data} error={loadError} empty="No administrator accounts found." />
      {loadError && <Button variant="secondary" onClick={() => setRetry(value => value + 1)}>Retry</Button>}
      {!!data?.length && <ul className="workspace-timeline">
        {data.slice(0, PAGE_SIZE).map(account => <li key={account.id}>
          <div><strong>{account.full_name}{account.id === user?.id ? ' (you)' : ''}</strong>
            <small>{account.login_id} · {account.email}</small></div>
          <div className="workspace-account-actions"><Badge tone={account.active ? 'green' : 'neutral'}>{account.active ? 'Active' : 'Inactive'}</Badge>
            {account.id !== user?.id && <Button variant="secondary" onClick={() => open(account)}>{account.active ? 'Deactivate' : 'Activate'}</Button>}
          </div>
        </li>)}
      </ul>}
      <PageControls page={page} move={setPage} hasNext={(data?.length ?? 0) > PAGE_SIZE} />
    </section>
    {action && <Dialog title={title} onClose={() => { if (!pending) open(undefined); }}>
      <form className="account-form" onSubmit={submit}>
        {action === 'create' ? <div className="form-grid">
          <label>Full name<input name="full_name" required maxLength={120} /></label>
          <label>Administrator ID<input name="login_id" required pattern="[A-Za-z0-9][A-Za-z0-9._\\-]*" maxLength={64} autoCapitalize="none" /></label>
          <label>Email<input type="email" name="email" required maxLength={254} /></label>
          <label>Initial password<input type="password" name="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
        </div> : <p>{action.active ? `${action.full_name} will be signed out and lose access immediately.` : `${action.full_name} will be able to sign in again.`}</p>}
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="dialog-actions"><Button type="button" variant="secondary" disabled={pending} onClick={() => open(undefined)}>Cancel</Button>
          <Button type="submit" disabled={pending}>{pending ? 'Saving…' : title.replace('?', '')}</Button></div>
      </form>
    </Dialog>}
  </>;
}
