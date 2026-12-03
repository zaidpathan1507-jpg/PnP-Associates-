import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { ChevronRight, LogOut, Menu, X } from 'lucide-react';
import { dashboardPath, useSession } from '../auth/Session';
import { navigation } from '../config/navigation';
import { assessorNavigation } from '../config/assessorNavigation';
import { Button, Dialog } from './ui';
import WorkspaceTools from './WorkspaceTools';
import ThemeToggle from './ThemeToggle';

export function Brand() {
  return <div className="brand"><div className="brand-mark" aria-hidden="true"><span>P</span><i /></div><strong>P & P Associates</strong></div>;
}

export default function Layout() {
  const { user, logout } = useSession();
  const { pathname } = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [showLogout, setShowLogout] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const menuRef = useRef<HTMLElement>(null);
  const menuTrigger = useRef<HTMLButtonElement>(null);
  const admin = user?.role === 'administrator';
  const home = dashboardPath(user?.role ?? 'assessor');
  const items = admin ? navigation.map(item => ({ ...item, path: item.path === '/' ? home : item.path })) : assessorNavigation;
  const active = items.find(item => pathname === item.path || pathname.startsWith(`${item.path}/`));
  useEffect(() => { setMobileOpen(false); setShowLogout(false); }, [pathname]);
  useEffect(() => {
    if (!mobileOpen) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const focusables = () => Array.from(menuRef.current?.querySelectorAll<HTMLElement>('a, button') ?? []);
    focusables()[0]?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setMobileOpen(false);
        menuTrigger.current?.focus();
      }
      if (event.key !== 'Tab') return;
      const nodes = focusables();
      const first = nodes.at(0);
      const last = nodes.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }
    window.addEventListener('keydown', onKey);
    return () => { document.body.style.overflow = previous; window.removeEventListener('keydown', onKey); };
  }, [mobileOpen]);

  async function signOut() {
    setPending(true);
    setError('');
    try { await logout(); }
    catch { setError('Could not end your session. Try again.'); }
    finally { setPending(false); }
  }

  return <div className={`app-shell${admin ? '' : ' assessor-shell'}`}>
    <a href="#main-content" className="skip-link">Skip to content</a>
    {mobileOpen && <div className="sidebar-overlay" onClick={() => setMobileOpen(false)} />}
    <aside ref={menuRef} className={`sidebar ${mobileOpen ? 'sidebar-open' : ''}`} aria-label="Workspace sidebar">
      <Link to={home} onClick={() => setMobileOpen(false)} className="brand-link" aria-label="P & P Associates dashboard"><Brand /></Link>
      <button className="mobile-close icon-button" aria-label="Close navigation" onClick={() => { setMobileOpen(false); menuTrigger.current?.focus(); }}><X size={20} /></button>
      <nav className="workspace-navigation" aria-label="Main navigation">
        {(['workspace', 'finance', 'system'] as const).map(group => {
          const grouped = items.filter(item => item.group === group);
          return grouped.length > 0 && <div className="nav-group" key={group}>
            <p className="nav-label">{group === 'workspace' ? 'WORKSPACE' : group === 'finance' ? 'FINANCE & INSIGHTS' : 'PREFERENCES'}</p>
            {grouped.map(item => <NavLink key={item.path} to={item.path} end={item.path === '/zed-surveillance' && pathname === '/zed-surveillance/upload'} onClick={() => setMobileOpen(false)} className={({ isActive }) => `nav-item ${isActive ? 'nav-active' : ''}`}><item.icon size={19} strokeWidth={1.7} /><span>{item.label}</span></NavLink>)}
          </div>;
        })}
      </nav>
      <div className="sidebar-bottom"><button className="nav-item logout-button" onClick={() => { setMobileOpen(false); setError(''); setShowLogout(true); }}><LogOut size={19} />Logout</button></div>
    </aside>
    <div className="main-shell">
      <header className="topbar">
        <div className="breadcrumb"><button ref={menuTrigger} className="icon-button menu-toggle" aria-label="Open navigation" aria-expanded={mobileOpen} onClick={() => setMobileOpen(true)}><Menu size={22} /></button><span className="header-company">P & P Associates</span><ChevronRight size={14} /><span>{active?.label ?? 'Workspace'}</span></div>
        <div className="topbar-actions">
          <WorkspaceTools pages={items} /><ThemeToggle />
          <div className="signed-in-user"><span className="avatar avatar-admin" aria-hidden="true">{user?.full_name.split(/\s+/).slice(0, 2).map(part => part[0]).join('').toUpperCase()}</span><div className="profile-copy"><strong>{user?.full_name}</strong><small>{admin ? 'Administrator' : 'Assessor'}</small></div></div>
        </div>
      </header>
      <div className="route-progress" key={`p-${pathname}`} aria-hidden="true" />
      <main id="main-content" className="main-content" key={pathname}><Outlet /></main>
      <footer className="page-footer">© {new Date().getFullYear()} P & P Associates</footer>
    </div>
    {showLogout && <Dialog title="Log out?" onClose={() => { if (!pending) setShowLogout(false); }}>
      <p>Your current session will end.</p>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="dialog-actions"><Button variant="secondary" disabled={pending} onClick={() => setShowLogout(false)}>Cancel</Button><Button disabled={pending} onClick={() => void signOut()}>{pending ? 'Logging out…' : 'Log out'}</Button></div>
    </Dialog>}
  </div>;
}
