import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { Eye, EyeOff, LockKeyhole, Shield, Sparkles, UserRound } from 'lucide-react';
import { dashboardPath, useSession } from '../auth/Session';
import { Brand } from '../components/Layout';
import { Button } from '../components/ui';
import { ApiError } from '../lib/api';

export default function Login() {
  const { user, login } = useSession();
  const { state } = useLocation();
  const email = typeof state?.email === 'string' ? state.email : '';
  const [passwordVisible, setPasswordVisible] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [picked, setPicked] = useState<'admin' | 'assessor' | null>(null);
  const [fill, setFill] = useState({ email: '', password: '' });
  const demo = import.meta.env.VITE_DEMO_LOGIN === '1' ? {
    admin: String(import.meta.env.VITE_DEMO_ADMIN ?? ''), assessor: String(import.meta.env.VITE_DEMO_ASSESSOR ?? ''), password: String(import.meta.env.VITE_DEMO_PASSWORD ?? ''),
  } : null;
  if (user) return <Navigate to={dashboardPath(user.role)} replace />;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setPending(true);
    setError('');
    try {
      await login(String(form.get('email')).trim(), String(form.get('password')));
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not reach the sign-in service. Try again.');
    } finally {
      setPending(false);
    }
  }

  return <main className="login-screen">
    <section className="login-brand"><Brand /><div><h2>Audit & surveillance workspace</h2><p>Internal access for administrators and assessors.</p></div></section>
    <section className="login-panel">
      <div className="login-form-wrap">
        <div className="login-mark"><LockKeyhole size={22} /></div>
        <h1>Sign in</h1>
        <p role={state?.signedUp === true ? 'status' : undefined}>{state?.signedUp === true ? 'Account created. Sign in with your email and password.' : 'Use your email address and password to sign in.'}</p>
        {demo && <div className="demo-card">
          <strong><Sparkles size={15} /> Demo workspace</strong>
          <small>Click a role to fill the sign-in form, then press Sign in.</small>
          <div className="demo-roles">
            <button type="button" className={`demo-role${picked === 'admin' ? ' picked' : ''}`} onClick={() => { setPicked('admin'); setFill({ email: demo.admin, password: demo.password }); }}><b><Shield size={14} /> Administrator</b><span>Sees everything</span></button>
            <button type="button" className={`demo-role${picked === 'assessor' ? ' picked' : ''}`} onClick={() => { setPicked('assessor'); setFill({ email: demo.assessor, password: demo.password }); }}><b><UserRound size={14} /> Assessor</b><span>Own work only</span></button>
          </div>
          <div className="demo-creds"><span>Admin ID: <code>{demo.admin}</code></span><span>Assessor ID: <code>{demo.assessor}</code></span><span>Password: <code>{demo.password}</code></span></div>
        </div>}
        <form className="account-form" onSubmit={submit}>
          <label>Email address<input name="email" type="email" autoComplete="username" autoCapitalize="none" value={fill.email || email} onChange={event => setFill({ ...fill, email: event.target.value })} required maxLength={254} /></label>
          <label>Password<span className="password-field"><input aria-label="Password" name="password" autoComplete="current-password" type={passwordVisible ? 'text' : 'password'} value={fill.password} onChange={event => setFill({ ...fill, password: event.target.value })} required maxLength={128} />
            <button type="button" className="icon-button" aria-label={passwordVisible ? 'Hide password' : 'Show password'} onClick={() => setPasswordVisible(!passwordVisible)}>{passwordVisible ? <EyeOff size={18} /> : <Eye size={18} />}</button>
          </span></label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <Button type="submit" disabled={pending}>{pending ? 'Signing in…' : 'Sign in'}</Button>
        </form>
        <p className="account-switch"><Link to="/forgot-password">Forgot your password?</Link></p>
        <p className="account-switch">New here? <Link to="/register">Sign up</Link></p>
      </div>
    </section>
  </main>;
}
