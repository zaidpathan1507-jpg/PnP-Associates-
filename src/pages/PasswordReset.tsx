import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { LockKeyhole } from 'lucide-react';
import { Brand } from '../components/Layout';
import { Button } from '../components/ui';
import { apiRequest } from '../lib/api';

export default function PasswordReset({ confirm = false }: { confirm?: boolean }) {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '');
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const missingToken = confirm && !/^[A-Za-z0-9_-]{43}$/.test(token);

  useEffect(() => {
    if (confirm && window.location.hash) window.history.replaceState(window.history.state, '', window.location.pathname);
  }, [confirm]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError('');
    const password = String(form.get('password') ?? '');
    if (confirm && password !== form.get('confirmation')) {
      setError('The passwords must match.');
      return;
    }
    setPending(true);
    try {
      if (confirm) {
        await apiRequest('/auth/password-reset/confirm', { method: 'POST', body: JSON.stringify({ token, password }) });
        window.dispatchEvent(new Event('pp-session-ended'));
        setNotice('Your password was updated and previous sessions were signed out.');
      } else {
        const response = await apiRequest<{ message: string }>('/auth/password-reset/request', {
          method: 'POST', body: JSON.stringify({ identifier: form.get('identifier') }),
        });
        setNotice(response.message);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not reset your password. Try again.');
    } finally { setPending(false); }
  }

  return <main className="login-screen">
    <section className="login-brand"><Brand /><div><h2>Audit & surveillance workspace</h2><p>Internal access for administrators and assessors.</p></div></section>
    <section className="login-panel"><div className="login-form-wrap">
      <div className="login-mark"><LockKeyhole size={22} /></div>
      <h1>{confirm ? 'Choose a new password' : 'Reset your password'}</h1>
      {notice && <p role="status">{notice}</p>}
      {missingToken && <p className="form-error" role="alert">This reset link is missing or invalid.</p>}
      {!notice && !missingToken && <form className="account-form" onSubmit={submit}>
        {confirm ? <>
          <label>New password<input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={128} required /></label>
          <label>Confirm password<input name="confirmation" type="password" autoComplete="new-password" minLength={12} maxLength={128} required /></label>
        </> : <label>Email address<input name="identifier" type="email" autoComplete="email" autoCapitalize="none" required maxLength={254} /></label>}
        {error && <p className="form-error" role="alert">{error}</p>}
        <Button type="submit" disabled={pending}>{pending ? 'Submitting…' : confirm ? 'Update password' : 'Request reset link'}</Button>
      </form>}
      {confirm && !notice && <p className="account-switch"><Link to="/forgot-password">Request a new link</Link></p>}
      <p className="account-switch"><Link to="/login">Back to sign in</Link></p>
    </div></section>
  </main>;
}
