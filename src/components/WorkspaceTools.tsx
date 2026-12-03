import { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, Bell, History, Search } from 'lucide-react';
import { Link, useLocation } from 'react-router-dom';
import { Button, Dialog } from './ui';
import { apiRequest } from '../lib/api';
import { useResource } from '../lib/resources';

type SearchResult = { id: string; kind: string; title: string; detail: string | null; href: string };
type Notice = { kind: string; count: number; title: string; href: string; amount?: string; currency?: string };

function SearchDialog({ pages, close }: { pages: readonly { label: string; path: string }[]; close: () => void }) {
  const [query, setQuery] = useState('');
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState<{ term: string; retry: number; rows?: SearchResult[]; error?: string }>();
  const input = useRef<HTMLInputElement>(null);
  const term = query.trim();
  const response = result?.term === term && result.retry === retry ? result : undefined;
  const matches = pages.filter(page => page.label.toLowerCase().includes(term.toLowerCase())).slice(0, 6);
  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => {
    if (term.length < 2) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      apiRequest<SearchResult[]>(`/workspace/search?${new URLSearchParams({ q: term })}`, { signal: controller.signal })
        .then(rows => { if (!controller.signal.aborted) setResult({ term, retry, rows }); })
        .catch(error => {
          if (!controller.signal.aborted) setResult({ term, retry, error: error instanceof Error ? error.message : 'Search is unavailable.' });
        });
    }, 300);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [term, retry]);

  return <Dialog title="Search workspace" onClose={close}>
    <div className="account-form"><label>Search pages and records
      <input ref={input} type="search" value={query} maxLength={120} autoComplete="off"
        placeholder="ZED ID, location, project or reference" onChange={event => setQuery(event.target.value)} />
    </label></div>
    <div className="workspace-results">
      {matches.length > 0 && <><h3>Pages</h3><ul>{matches.map(page => <li key={page.path}>
        <Link to={page.path} onClick={close}><strong>{page.label}</strong><ArrowUpRight size={16} aria-hidden="true" /></Link>
      </li>)}</ul></>}
      {term.length < 2 && <p className="resource-message">Enter at least two characters to search records.</p>}
      {term.length >= 2 && <><h3>Records</h3>
        {!response && <p className="resource-message" role="status">Searching…</p>}
        {response?.error && <><p className="resource-message form-error" role="alert">{response.error}</p>
          <Button variant="secondary" onClick={() => setRetry(value => value + 1)}>Retry</Button></>}
        {response?.rows?.length === 0 && <p className="resource-message">No matching records.</p>}
        {response?.rows && <ul>{response.rows.map(row => {
          const content = <><span><strong>{row.title}</strong><small>{row.kind}{row.detail ? ` · ${row.detail}` : ''}</small></span><ArrowUpRight size={16} aria-hidden="true" /></>;
          return <li key={row.kind + row.id}>{row.kind === 'Screenshot'
            ? <a href={row.href} target="_blank" rel="noreferrer" onClick={close}>{content}</a>
            : <Link to={row.href} onClick={close}>{content}</Link>}</li>;
        })}</ul>}
      </>}
    </div>
  </Dialog>;
}

export default function WorkspaceTools({ pages }: { pages: readonly { label: string; path: string }[] }) {
  const [open, setOpen] = useState<'search' | 'notifications'>();
  const [revision, setRevision] = useState(0);
  const { key } = useLocation();
  const refresh = () => setRevision(value => value + 1);
  const { data, error } = useResource<Notice[]>('/workspace/notifications', revision);
  const count = data?.reduce((total, notice) => total + notice.count, 0) ?? 0;
  useEffect(() => {
    setOpen(undefined);
    setRevision(value => value + 1);
  }, [key]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setOpen('search');
      }
    };
    const timer = window.setInterval(() => { if (document.visibilityState === 'visible') refresh(); }, 90_000);
    window.addEventListener('keydown', onKey);
    window.addEventListener('pp-workspace-refresh', refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('pp-workspace-refresh', refresh);
    };
  }, []);
  return <>
    <button className="icon-button workspace-search-trigger" aria-label="Search workspace" aria-keyshortcuts="Control+K Meta+K"
      onClick={() => setOpen('search')}><Search size={18} aria-hidden="true" /><span>Search workspace</span><kbd>Ctrl K</kbd></button>
    <button className="icon-button workspace-bell" aria-label={count ? `Notifications, ${count} items` : 'Notifications'}
      onClick={() => { refresh(); setOpen('notifications'); }}><Bell size={19} aria-hidden="true" />
      {count > 0 && <span className="workspace-count" aria-hidden="true">{count > 99 ? '99+' : count}</span>}
    </button>
    {open === 'search' && <SearchDialog pages={pages} close={() => setOpen(undefined)} />}
    {open === 'notifications' && <Dialog title="Notifications" onClose={() => setOpen(undefined)}>
      {!data && !error && <p className="resource-message" role="status">Loading notifications…</p>}
      {error && <><p className="form-error" role="alert">{error}</p><Button variant="secondary" onClick={refresh}>Retry</Button></>}
      {data?.length === 0 && <p className="resource-message">No pending verification or outstanding payments.</p>}
      <div className="workspace-results"><ul>{data?.map(notice => <li key={notice.kind + (notice.currency ?? '')}>
        <Link to={notice.href} onClick={() => setOpen(undefined)}>
          <span><strong>{notice.title}</strong><small>{notice.count} {notice.kind === 'verification' ? 'records' : 'balances'}
            {notice.amount && notice.currency ? ` · ${new Intl.NumberFormat('en-IN', { style: 'currency', currency: notice.currency }).format(Number(notice.amount))}` : ''}</small></span>
          <ArrowUpRight size={16} aria-hidden="true" />
        </Link>
      </li>)}</ul></div>
      <div className="dialog-actions"><Link to="/workspace/activity" className="button button-secondary" onClick={() => setOpen(undefined)}>
        <History size={16} aria-hidden="true" /> Recent activity
      </Link></div>
    </Dialog>}
  </>;
}
