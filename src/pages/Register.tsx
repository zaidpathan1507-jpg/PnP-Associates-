import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { UserRoundPlus } from 'lucide-react';
import { dashboardPath, useSession } from '../auth/Session';
import { Brand } from '../components/Layout';
import { Button } from '../components/ui';
import { apiRequest } from '../lib/api';

export default function Register() {
  const { user } = useSession();
  const navigate = useNavigate();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  if (user) return <Navigate to={dashboardPath(user.role)} replace />;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    setPending(true);
    setError('');
    try {
      await apiRequest('/auth/register', { method: 'POST', body: JSON.stringify(fields) });
      navigate('/login', { replace: true, state: { email: String(fields.email).trim(), signedUp: true } });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not sign up. Try again.');
    } finally {
      setPending(false);
    }
  }

  return <main className="login-screen">
    <section className="login-brand"><Brand /><div><h2>Audit & surveillance workspace</h2><p>Internal access for administrators and assessors.</p></div></section>
    <section className="login-panel"><div className="login-form-wrap">
      <div className="login-mark"><UserRoundPlus size={22} /></div>
      <h1>Create your account</h1>
      <form className="account-form" onSubmit={submit}>
        <label>Full name<input name="full_name" autoComplete="name" required maxLength={120} /></label>
        <label>Email address<input name="email" type="email" autoComplete="email" autoCapitalize="none" required maxLength={254} /></label>
        <label>Password<input name="password" type="password" autoComplete="new-password" required minLength={12} maxLength={128} /><small>Use at least 12 characters.</small></label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <Button type="submit" disabled={pending}>{pending ? 'Signing up…' : 'Sign up'}</Button>
      </form>
      <p className="account-switch">Already have an account? <Link to="/login">Sign in</Link></p>
    </div></section>
  </main>;
}
