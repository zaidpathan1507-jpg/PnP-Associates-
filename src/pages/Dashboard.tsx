import { useState } from 'react';
import { ArrowUpRight, CalendarDays, CircleAlert, CircleCheck, ListChecks, MapPin } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useSession } from '../auth/Session';
import ScreenshotUploadAction from '../components/ScreenshotUploadAction';
import { Badge, Button } from '../components/ui';
import { assessorNavigation } from '../config/assessorNavigation';
import { apiPath } from '../lib/api';
import { formatWorkDate } from '../lib/assessorWorkspace';
import { useResource } from '../lib/resources';
import { greeting } from '../lib/greeting';
import { ResourceMessage } from './Records';
import type { Surveillance } from './Records';

type HistoryRecord = Pick<Surveillance, 'id' | 'zed_id' | 'location' | 'date' | 'status' | 'outcome' | 'original_screenshot_id'>;
type Stats = { total_completed: number; today_completed: number; nc_count: number; full_count: number; locations_covered: number };
type Dashboard = { today: string; stats: Stats; recent_records: HistoryRecord[] };

function WorkHistory({ records, today }: { records: HistoryRecord[]; today: string }) {
  const dates = new Map<string, HistoryRecord[]>();
  for (const record of records) {
    const rows = dates.get(record.date);
    if (rows) rows.push(record);
    else dates.set(record.date, [record]);
  }
  return <div className="assessor-history">
    {[...dates].map(([day, rows]) => <div className="assessor-history-day" key={day}>
      <h3><CalendarDays size={15} aria-hidden="true" /><time dateTime={day}>{day === today ? 'Today' : formatWorkDate(day)}</time></h3>
      <ul>{rows.map(record => <li key={record.id}>
        <div><Link className="company-link" to={`/zed-surveillance/${record.id}`}>{record.zed_id}</Link>
          <span>{record.location || 'Location not recorded'}</span></div>
        <Badge tone={record.outcome === 'full' ? 'green' : record.outcome === 'nc' ? 'amber' : 'neutral'}>
          {record.outcome === 'full' ? 'Full' : record.outcome === 'nc' ? 'NC' : record.status.replaceAll('_', ' ')}
        </Badge>
        {record.original_screenshot_id && <a className="button button-secondary" target="_blank" rel="noopener noreferrer"
          href={apiPath(`/screenshots/${record.original_screenshot_id}`)} aria-label={`Open screenshot for ${record.zed_id}`}>Screenshot</a>}
      </li>)}</ul>
    </div>)}
  </div>;
}

const metrics = [
  { key: 'total_completed', label: 'Completed ZED IDs', icon: ListChecks },
  { key: 'today_completed', label: 'Completed today', icon: CalendarDays },
  { key: 'nc_count', label: 'NC records', icon: CircleAlert },
  { key: 'full_count', label: 'Full records', icon: CircleCheck },
  { key: 'locations_covered', label: 'Locations covered', icon: MapPin },
] as const;

export default function Dashboard() {
  const { user } = useSession();
  const [revision, refresh] = useState(0);
  const { data, error } = useResource<Dashboard>('/assessor/me/dashboard', revision);
  const links = assessorNavigation.filter(item => item.path !== '/assessor/dashboard' && item.path !== '/zed-surveillance/upload');

  return <div className="assessor-dashboard">
    <header className="assessor-welcome">
      <div className="assessor-welcome-copy">
        <p className="assessor-kicker">{greeting()} 👋</p>
        <h1>{user?.full_name}</h1>
        <p className="assessor-code">Assessor ID <strong>{user?.login_id}</strong></p>
      </div>
      <ScreenshotUploadAction />
    </header>

    <section aria-label="My surveillance statistics">
      <div className="assessor-section-heading"><h2>My work at a glance</h2>{data && <time dateTime={data.today}>{formatWorkDate(data.today)} · IST</time>}</div>
      {error && <div className="assessor-error"><p role="alert">{error}</p><Button variant="secondary" onClick={() => refresh(value => value + 1)}>Retry</Button></div>}
      {!data && !error && <p role="status" className="sr-only">Loading your activity…</p>}
      <dl className="assessor-metrics">{metrics.map(({ key, label, icon: Icon }) => <div key={key} className={'panel assessor-metric assessor-metric-' + key}>
        <Icon size={18} aria-hidden="true" /><dt>{label}</dt><dd>{data ? data.stats[key].toLocaleString('en-IN') : <span className="skeleton-line" aria-hidden="true" />}</dd>
      </div>)}</dl>
    </section>

    <div className="assessor-dashboard-columns">
      <section className="panel assessor-history-panel">
        <div className="assessor-section-heading"><h2>Recent work</h2>
          <Link className="company-link" to="/zed-surveillance">All records <ArrowUpRight size={15} aria-hidden="true" /></Link></div>
        <ResourceMessage data={data?.recent_records} error={error} empty="Your surveillance records will appear here after you save an upload." />
        {!!data?.recent_records.length && <WorkHistory records={data.recent_records} today={data.today} />}
      </section>
      <nav className="panel assessor-links" aria-label="Assessor tools">
        <div className="assessor-section-heading"><h2>My workspace</h2></div>
        {links.map(({ path, label, icon: Icon }) => <Link to={path} key={path}>
          <span className="assessor-nav-icon"><Icon size={18} aria-hidden="true" /></span>
          <span>{label}</span><ArrowUpRight size={15} aria-hidden="true" />
        </Link>)}
      </nav>
    </div>
  </div>;
}
