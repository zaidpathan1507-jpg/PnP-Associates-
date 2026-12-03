import { useState } from 'react';
import type { FormEvent } from 'react';
import { Button, Dialog } from '../components/ui';
import { apiRequest } from '../lib/api';
import type { Assessor } from './assessorDetails';

export default function AssessorEditDialog({ account, onClose, onSaved }: { account: Assessor; onClose: () => void; onSaved: () => void }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    setPending(true);
    setError('');
    try {
      await apiRequest(`/assessors/${account.id}`, {
        method: 'PATCH', body: JSON.stringify({ ...fields, phone: String(fields.phone ?? '').trim() || null }),
      });
      onSaved();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The profile could not be updated.');
    } finally { setPending(false); }
  }

  return <Dialog title="Edit assessor" onClose={() => { if (!pending) onClose(); }}>
    <form className="account-form" onSubmit={submit}>
      <div className="form-grid">
        <label>Full name<input name="full_name" defaultValue={account.full_name} maxLength={120} required /></label>
        <label>Assessor ID<input name="assessor_id" defaultValue={account.login_id} maxLength={64} required /></label>
        <label>Email address<input name="email" type="email" defaultValue={account.email} maxLength={254} required /></label>
        <label>Phone number<input name="phone" type="tel" defaultValue={account.phone ?? ''} maxLength={16} /></label>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="dialog-actions"><Button type="button" variant="secondary" disabled={pending} onClick={onClose}>Cancel</Button><Button type="submit" disabled={pending}>{pending ? 'Saving…' : 'Save changes'}</Button></div>
    </form>
  </Dialog>;
}
