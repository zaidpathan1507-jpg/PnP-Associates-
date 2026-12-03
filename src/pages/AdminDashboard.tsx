import { greeting } from '../lib/greeting';
import { useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Activity, CalendarDays, CircleAlert, ClipboardCheck, FileText, FolderKanban, ImageIcon, ScanLine, UserRoundPlus, UsersRound, Wallet } from 'lucide-react';
import { Button, PageHeading } from '../components/ui';
import { apiPath } from '../lib/api';
import { useResource } from '../lib/resources';
import { useSession } from '../auth/Session';

type DateRange = { start: string; end: string };
type Daily = { day: string; total: number; completed: number };
type Performance = { id: string; name: string; login_id: string; total: number; completed: number; nc: number };
type Amounts = { currency: string; paid: string; outstanding: string };
type Monthly = Amounts & { month: string };
type Upload = { id: string; uploaded_at: string; surveillance_id: string; zed_id: string; company: string | null; assessor: string };
type RecentPayment = { id: string; reference: string; currency: string; amount: string; day: string; status: string; assessor: string };
type DashboardData = DateRange & {
  today: string;
  timezone: string;
  summary: { total_assessors: number; completed_zed_ids: number; today_records: number; full_completed: number; nc_records: number; unclassified: number; active_projects: number };
  daily: Daily[];
  performance: Performance[];
  monthly: Monthly[];
  payment_totals: Amounts[];
  recent_uploads: Upload[];
  recent_payments: RecentPayment[];
};

const count = (value: number) => value.toLocaleString('en-IN');
const indiaToday = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
const dayTime = (value: string) => Date.parse(`${value}T00:00:00Z`);
const dayLabel = (value: string, long = false) => new Intl.DateTimeFormat('en-IN', { month: 'short', day: 'numeric', ...(long ? { year: 'numeric' } : {}), timeZone: 'UTC' }).format(dayTime(value));
const monthLabel = (value: string) => new Intl.DateTimeFormat('en-IN', { month: 'short', year: '2-digit', timeZone: 'UTC' }).format(dayTime(value));
const statusLabel = (value: string) => value.replaceAll('_', ' ');
const recordCount = (value: number) => `${count(value)} ${value === 1 ? 'record' : 'records'}`;

function lastDays(days: number): DateRange {
  const end = indiaToday();
  const start = new Date(dayTime(end) - (days - 1) * 86_400_000).toISOString().slice(0, 10);
  return { start, end };
}

function money(value: string, currency: string) {
  const [whole, fraction = ''] = value.split('.');
  const formatter = new Intl.NumberFormat('en-IN', { style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return formatter.formatToParts(BigInt(whole)).map(part => part.type === 'fraction' ? fraction.padEnd(2, '0').slice(0, 2) : part.value).join('');
}

function ChartPanel({ title, description, children, action }: { title: string; description: string; children: ReactNode; action?: ReactNode }) {
  return <section className="panel admin-chart"><div className="admin-panel-heading"><div><h2>{title}</h2><p>{description}</p></div>{action}</div>{children}</section>;
}

function ChartEmpty({ children }: { children: ReactNode }) {
  return <div className="admin-empty"><Activity size={18} aria-hidden="true" /><p>{children}</p></div>;
}

function ChartAxis({ labels }: { labels: string[] }) {
  return <div className="admin-chart-axis" aria-hidden="true">{labels.map((label, index) => <span key={index}>{label}</span>)}</div>;
}

function DailyChart({ rows }: { rows: Daily[] }) {
  const [selectedDay, setSelectedDay] = useState<string>();
  const step = Math.max(1, Math.ceil(Math.max(0, ...rows.map(row => row.total)) / 4));
  const peak = step * 4;
  const selected = rows.find(row => row.day === selectedDay);
  const interval = Math.max(1, Math.ceil(rows.length / 8));
  return <ChartPanel title="Daily surveillance" description="Records by surveillance date" action={<span className="admin-legend"><i className="key-complete" />Completed <i className="key-rest" />Other</span>}>
    {!rows.some(row => row.total > 0) ? <ChartEmpty>No surveillance activity in this range.</ChartEmpty> : <>
      <div className="admin-chart-axes"><ChartAxis labels={[4, 3, 2, 1, 0].map(level => count(level * step))} /><div className="admin-plot-scroll"><div className="admin-daily-plot" style={{ minWidth: rows.length * 13 }}>
        {rows.map((row, index) => <div key={row.day} className="admin-daily-column">
          <button type="button" className="admin-bar-button" title={`${dayLabel(row.day)}: ${recordCount(row.total)}, ${row.completed} completed`}
            aria-label={`${dayLabel(row.day, true)}: ${recordCount(row.total)}, ${row.completed} completed`} aria-pressed={selected?.day === row.day} onClick={() => setSelectedDay(row.day)}>
            <span className="admin-bar-fill" style={{ height: `${100 * row.total / peak}%` }}><span style={{ height: `${row.total ? 100 * row.completed / row.total : 0}%` }} /></span>
          </button>
          <small>{index % interval === 0 || index === rows.length - 1 ? dayLabel(row.day) : ''}</small>
        </div>)}
      </div></div></div>
      <p className="admin-chart-readout" aria-live="polite">{selected ? `${dayLabel(selected.day, true)} · ${recordCount(selected.total)} · ${count(selected.completed)} completed` : 'Select a day to see its totals.'}</p>
    </>}
  </ChartPanel>;
}

function PerformanceChart({ rows }: { rows: Performance[] }) {
  const [metric, setMetric] = useState<'completed' | 'total' | 'nc'>('completed');
  const ranked = [...rows].sort((a, b) => b[metric] - a[metric] || a.name.localeCompare(b.name));
  const peak = Math.max(1, ...rows.map(row => row[metric]));
  return <ChartPanel title="Assessor performance" description="Top 10 assessors by completed records" action={
    <select className="admin-select" aria-label="Assessor performance metric" value={metric} onChange={event => setMetric(event.target.value as typeof metric)}>
      <option value="completed">Completed</option><option value="total">Total records</option><option value="nc">NC records</option>
    </select>
  }>
    {!rows.length ? <ChartEmpty>No assessor activity in this range.</ChartEmpty> : <ul className="admin-rank-list">{ranked.map(row => <li key={row.id}>
      <div><strong>{row.name}</strong><small>{row.login_id}</small></div><span className="admin-rank-track" aria-hidden="true"><i style={{ width: `${row[metric] * 100 / peak}%` }} /></span><strong className="admin-rank-value">{count(row[metric])}</strong>
    </li>)}</ul>}
  </ChartPanel>;
}

function PaymentChart({ rows, currency }: { rows: Monthly[]; currency: string }) {
  const [selectedMonth, setSelectedMonth] = useState<string>();
  const peak = Math.max(1, ...rows.flatMap(row => [Number(row.paid), Number(row.outstanding)]));
  const selected = rows.find(row => row.month === selectedMonth);
  const compact = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 });
  return <ChartPanel title="Monthly payments" description={`Paid and outstanding amounts in ${currency}`} action={<span className="admin-legend"><i className="key-complete" />Paid <i className="key-rest" />Outstanding</span>}>
    {!rows.some(row => Number(row.paid) || Number(row.outstanding)) ? <ChartEmpty>No paid or outstanding amounts in this range.</ChartEmpty> : <>
      <div className="admin-chart-axes"><ChartAxis labels={[1, 0.75, 0.5, 0.25, 0].map(level => compact.format(level * peak))} /><div className="admin-plot-scroll"><div className="admin-monthly-plot" style={{ minWidth: rows.length * 47 }}>
        {rows.map(row => <div className="admin-daily-column" key={row.month}>
          <button type="button" className="admin-month-button" aria-pressed={selected?.month === row.month} onClick={() => setSelectedMonth(row.month)}
            aria-label={`${monthLabel(row.month)}: ${money(row.paid, currency)} paid, ${money(row.outstanding, currency)} outstanding`}>
            <i className="key-complete" style={{ height: `${Number(row.paid) * 100 / peak}%` }} /><i className="key-rest" style={{ height: `${Number(row.outstanding) * 100 / peak}%` }} />
          </button><small>{monthLabel(row.month)}</small>
        </div>)}
      </div></div></div>
      <p className="admin-chart-readout" aria-live="polite">{selected ? `${monthLabel(selected.month)} · ${money(selected.paid, currency)} paid · ${money(selected.outstanding, currency)} outstanding` : 'Select a month to see its amounts.'}</p>
    </>}
  </ChartPanel>;
}

function Outcomes({ summary }: { summary: DashboardData['summary'] }) {
  const classified = summary.full_completed + summary.nc_records;
  return <ChartPanel title="NC versus Full" description="Surveillance records with a recorded outcome">
    {!classified ? <ChartEmpty>No Full or NC outcomes in this range.</ChartEmpty> : <div className="admin-outcomes">
      <div className="admin-outcome-track" aria-hidden="true"><i className="key-complete" style={{ width: `${100 * summary.full_completed / classified}%` }} /><i className="key-nc" style={{ width: `${100 * summary.nc_records / classified}%` }} /></div>
      <div className="admin-outcome-stat"><span><i className="key-complete" />Full completed</span><strong>{count(summary.full_completed)}</strong></div>
      <div className="admin-outcome-stat"><span><i className="key-nc" />NC records</span><strong>{count(summary.nc_records)}</strong></div>
    </div>}
    {summary.unclassified > 0 && <p className="admin-chart-readout">{count(summary.unclassified)} records have no outcome yet.</p>}
  </ChartPanel>;
}

function RecentActivity({ data }: { data: DashboardData }) {
  return <div className="admin-chart-grid admin-recent">
    <ChartPanel title="Recent screenshot uploads" description="Latest uploads in the selected range" action={<Link to="/zed-surveillance">View records</Link>}>
      {!data.recent_uploads.length ? <ChartEmpty>No screenshots uploaded in this range.</ChartEmpty> : <ul className="admin-upload-list">
        {data.recent_uploads.map(upload => <li key={upload.id}><Link to={`/zed-surveillance/${upload.surveillance_id}`}>
          <span className="admin-upload-image"><ImageIcon aria-hidden="true" size={18} /><img loading="lazy" src={apiPath(`/screenshots/${upload.id}`)} alt="" onError={event => { event.currentTarget.hidden = true; }} /></span>
          <span><strong>{upload.zed_id}</strong><small>{upload.company} · {upload.assessor}</small></span>
          <time dateTime={upload.uploaded_at}>{new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: data.timezone }).format(new Date(upload.uploaded_at))}</time>
        </Link></li>)}
      </ul>}
    </ChartPanel>
    <ChartPanel title="Recent payments" description="Latest payment entries in the selected range" action={<Link to="/payments">View payments</Link>}>
      {!data.recent_payments.length ? <ChartEmpty>No payment entries in this range.</ChartEmpty> : <div className="table-scroll"><table className="admin-payment-table">
        <thead><tr><th>Reference</th><th>Date</th><th>Status</th><th>Amount</th></tr></thead>
        <tbody>{data.recent_payments.map(row => <tr key={row.id}><td><strong>{row.reference}</strong><small>{row.assessor}</small></td><td>{dayLabel(row.day)}</td><td>{statusLabel(row.status)}</td><td>{money(row.amount, row.currency)}</td></tr>)}</tbody>
      </table></div>}
    </ChartPanel>
  </div>;
}

export default function AdminDashboard() {
  const { user } = useSession();
  const [range, setRange] = useState(() => lastDays(30));
  const [draft, setDraft] = useState(range);
  const [filterError, setFilterError] = useState('');
  const [revision, setRevision] = useState(0);
  const [preferredCurrency, setPreferredCurrency] = useState('INR');
  const { data, error } = useResource<DashboardData>(`/dashboard?${new URLSearchParams(range)}`, revision);
  const currencies = data?.payment_totals.map(row => row.currency) ?? [];
  const currency = currencies.includes(preferredCurrency) ? preferredCurrency : currencies[0] ?? 'INR';
  const amounts = data?.payment_totals.find(row => row.currency === currency);
  const s = data?.summary;
  const todayInRange = data && data.today >= data.start && data.today <= data.end;
  const cards = [
    { label: 'Total assessors', value: s && count(s.total_assessors), detail: 'Profiles by range end', icon: UsersRound },
    { label: 'Total completed ZED IDs', value: s && count(s.completed_zed_ids), detail: 'In selected range', icon: ScanLine },
    { label: 'Today’s surveillance records', value: s && (todayInRange ? count(s.today_records) : '—'), detail: data && !todayInRange ? 'Today is outside the range' : 'India Standard Time', icon: CalendarDays },
    { label: 'Full completed records', value: s && count(s.full_completed), detail: 'Completed with Full outcome', icon: ClipboardCheck },
    { label: 'NC records', value: s && count(s.nc_records), detail: 'Non-conformity outcome', icon: CircleAlert },
    { label: 'Active audit projects', value: s && count(s.active_projects), detail: 'Active and overlapping range', icon: FolderKanban },
    { label: 'Total payments made', value: s && money(amounts?.paid ?? '0', currency), detail: `${currency} · in selected range`, icon: Wallet },
    { label: 'Total outstanding payments', value: s && money(amounts?.outstanding ?? '0', currency), detail: `${currency} · in selected range`, icon: FileText },
  ];

  function choose(days: number) {
    const newRange = lastDays(days);
    setDraft(newRange);
    setRange(newRange);
    setFilterError('');
  }

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const submitted = { start: String(fields.get('start') ?? ''), end: String(fields.get('end') ?? '') };
    const difference = (dayTime(submitted.end) - dayTime(submitted.start)) / 86_400_000;
    if (!Number.isFinite(difference) || difference < 0 || difference >= 366) {
      setFilterError('Choose a valid date range of up to 366 days.');
      return;
    }
    setFilterError('');
    setDraft(submitted);
    setRange(submitted);
  }

  return <div className="admin-dashboard">
    <PageHeading eyebrow="ADMINISTRATION" title={`${greeting()}, ${user?.full_name.split(/\s+/)[0] ?? 'there'}`} description="Track surveillance work, audit projects and payments." />
    <nav className="admin-quick-actions" aria-label="Quick actions">
      <Link to="/assessors?new=1"><UserRoundPlus size={17} />Add assessor</Link>
      <Link to="/audit-projects/new"><FolderKanban size={17} />Create project</Link>
      <Link to="/bills/new"><FileText size={17} />Generate bill</Link>
    </nav>
    <section className="panel admin-filters" aria-label="Dashboard filters">
      <form onSubmit={apply}>
        <div className="admin-presets" aria-label="Date presets">{[7, 30, 90].map(days => { const preset = lastDays(days); return <button type="button" key={days} aria-pressed={preset.start === range.start && preset.end === range.end} onClick={() => choose(days)}>{days} days</button>; })}</div>
        <div className="admin-date-fields">
          <label>From<input type="date" name="start" required value={draft.start} onChange={event => setDraft({ ...draft, start: event.target.value })} /></label>
          <label>To<input type="date" name="end" required value={draft.end} onChange={event => setDraft({ ...draft, end: event.target.value })} /></label>
          <Button type="submit">Apply</Button>
        </div>
      </form>
      {currencies.length > 1 && <label className="admin-currency">Payment currency<select className="admin-select" value={currency} onChange={event => setPreferredCurrency(event.target.value)}>{currencies.map(code => <option key={code}>{code}</option>)}</select></label>}
      {filterError && <p className="form-error" role="alert">{filterError}</p>}
    </section>
    <p className="admin-range-caption">{dayLabel(range.start, true)} to {dayLabel(range.end, true)} · IST</p>
    {error ? <div className="panel admin-dashboard-error" role="alert"><CircleAlert size={24} /><h2>Dashboard data is unavailable</h2><p>{error}</p><Button onClick={() => setRevision(value => value + 1)}>Try again</Button></div> : <>
      <section className="admin-metrics" aria-label="Dashboard totals" aria-busy={!data}>
        {cards.map(({ label, value, detail, icon: Icon }) => <div className="panel admin-metric" key={label}>
          <span className="admin-metric-icon" aria-hidden="true"><Icon size={18} /></span><h2>{label}</h2>
          {value !== undefined ? <strong>{value}</strong> : <span className="admin-skeleton admin-metric-placeholder" aria-hidden="true" />}
          <p>{detail}</p>
        </div>)}
      </section>
      {!data ? <div className="panel admin-loading" role="status"><span className="admin-skeleton" aria-hidden="true" />Loading dashboard data…</div> : <>
        <div className="admin-chart-grid">
          <DailyChart rows={data.daily} />
          <Outcomes summary={data.summary} />
          <PerformanceChart rows={data.performance} />
          <PaymentChart rows={data.monthly.filter(row => row.currency === currency)} currency={currency} />
        </div>
        <RecentActivity data={data} />
      </>}
    </>}
  </div>;
}
