import { useState } from 'react';
import type { FormEvent } from 'react';
import { CalendarDays, Clock, Download, FileSpreadsheet, History, RotateCcw, Sparkles } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { useSession } from '../auth/Session';
import { Button, PageHeading } from '../components/ui';
import { apiResponse } from '../lib/api';
import { dateInIndia, errorText } from '../lib/auditProjects';
import { useResource } from '../lib/resources';
import { ResourceMessage } from './Records';

type ReportOption = {
  id: string; title: string; group: string; date_basis: string;
  location_label: string; status_label: string; statuses: Record<string, string>;
};
type Options = {
  reports: ReportOption[];
  assessors: { id: string; full_name: string; login_id: string }[];
  projects: { id: string; name: string; project_code: string }[];
};
type Filters = { start: string; end: string; assessor: string; location: string; status: string; project: string };
const filterKeys = ['start', 'end', 'assessor', 'location', 'status', 'project'] as const;

function defaultDates(id: string) {
  const today = dateInIndia();
  if (id === 'daily-surveillance') return { start: today, end: today };
  if (id === 'monthly-surveillance') {
    const [year, month] = today.split('-').map(Number);
    const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
    return { start: today.slice(0, 7) + '-01', end: today.slice(0, 7) + '-' + last };
  }
  return { start: '', end: '' };
}

const iso = (d: Date) => d.toISOString().slice(0, 10);
function presetRange(kind: string) {
  const [y, m, d] = dateInIndia().split('-').map(Number);
  const today = new Date(Date.UTC(y, m - 1, d));
  const shift = (n: number) => iso(new Date(today.getTime() - n * 864e5));
  if (kind === 'today') return { start: iso(today), end: iso(today) };
  if (kind === '7') return { start: shift(6), end: iso(today) };
  if (kind === '30') return { start: shift(29), end: iso(today) };
  if (kind === 'month') return { start: iso(new Date(Date.UTC(y, m - 1, 1))), end: iso(new Date(Date.UTC(y, m, 0))) };
  if (kind === 'last') return { start: iso(new Date(Date.UTC(y, m - 2, 1))), end: iso(new Date(Date.UTC(y, m - 1, 0))) };
  if (kind === 'year') { const fy = m >= 4 ? y : y - 1; return { start: `${fy}-04-01`, end: `${fy + 1}-03-31` }; }
  return { start: '', end: '' };
}
const PRESETS = [['today', 'Today'], ['7', 'Last 7 days'], ['30', 'Last 30 days'], ['month', 'This month'], ['last', 'Last month'], ['year', 'This FY'], ['all', 'All time']] as const;
type Recent = { id: string; title: string; at: string; query: string };
const loadRecent = (): Recent[] => { try { return JSON.parse(localStorage.getItem('pp-recent-reports') ?? '[]'); } catch { return []; } };

function ReportForm({ options, initial, admin }: { options: Options; initial: URLSearchParams; admin: boolean }) {
  const selected = options.reports.find(report => report.id === initial.get('type')) ?? options.reports[0];
  const [reportId, setReportId] = useState(selected.id);
  const [filters, setFilters] = useState<Filters>(() => ({
    ...defaultDates(selected.id), assessor: '', location: '', status: '', project: '',
    ...Object.fromEntries(filterKeys.filter(key => initial.has(key)).map(key => [key, initial.get(key)])),
  }));
  const [working, setWorking] = useState(false);
  const [failure, setFailure] = useState('');
  const [notice, setNotice] = useState('');
  const [recent, setRecent] = useState<Recent[]>(loadRecent);
  const report = options.reports.find(item => item.id === reportId) ?? selected;
  const groups = [...new Set(options.reports.map(item => item.group))];

  function change<K extends keyof Filters>(key: K, value: Filters[K]) {
    setFilters(current => ({ ...current, [key]: value }));
    setFailure('');
    setNotice('');
  }

  function setReport(id: string) {
    const next = options.reports.find(item => item.id === id);
    if (!next) return;
    setReportId(id);
    setFilters(current => {
      const oldDates = defaultDates(reportId);
      const changedDate = current.start !== oldDates.start || current.end !== oldDates.end;
      const dates = changedDate ? { start: current.start, end: current.end } : defaultDates(id);
      return { ...current, ...dates, status: '', location: next.location_label === report.location_label ? current.location : '' };
    });
    setFailure('');
    setNotice('');
  }

  function reset() {
    setFilters({ ...defaultDates(reportId), assessor: '', location: '', status: '', project: '' });
    setFailure('');
    setNotice('');
  }

  async function download(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFailure('');
    setNotice('');
    if (filters.start && filters.end && filters.end < filters.start) {
      setFailure('The end date must be on or after the start date.');
      return;
    }
    const params = new URLSearchParams();
    for (const key of filterKeys) {
      const value = filters[key].trim();
      if (value && (key !== 'assessor' || admin)) params.set(key, value);
    }
    setWorking(true);
    try {
      const response = await apiResponse(`/reports/${reportId}.xlsx?${params}`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ?? `${reportId}.xlsx`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 15_000);
      setNotice('Excel report download started.');
      const entry = { id: reportId, title: report.title, at: new Date().toISOString(), query: params.toString() };
      const next = [entry, ...recent.filter(item => !(item.id === entry.id && item.query === entry.query))].slice(0, 5);
      setRecent(next);
      localStorage.setItem('pp-recent-reports', JSON.stringify(next));
    } catch (cause) {
      setFailure(errorText(cause));
    } finally { setWorking(false); }
  }

  function rerun(item: Recent) {
    const q = new URLSearchParams(item.query);
    setReportId(item.id);
    setFilters({ start: q.get('start') ?? '', end: q.get('end') ?? '', assessor: q.get('assessor') ?? '', location: q.get('location') ?? '', status: q.get('status') ?? '', project: q.get('project') ?? '' });
    setFailure(''); setNotice('Filters restored. Press Download Excel to run it again.');
  }
  const individual = reportId === 'individual-assessor';
  const chips = [
    filters.start || filters.end ? `${filters.start || 'Start'} → ${filters.end || 'Today'}` : 'All dates',
    filters.project ? options.projects.find(p => p.id === filters.project)?.name ?? 'Project' : 'All projects',
    filters.location ? `${report.location_label}: ${filters.location}` : '',
    filters.status ? report.statuses[filters.status] ?? filters.status : '',
    admin && filters.assessor ? options.assessors.find(a => a.id === filters.assessor)?.full_name ?? '' : '',
  ].filter(Boolean);
  return <div className="reports-layout">
    <div className="report-cards" role="radiogroup" aria-label="Choose a report">
      {options.reports.map(item => <button type="button" role="radio" aria-checked={item.id === reportId} key={item.id} className={`report-card${item.id === reportId ? ' report-card-on' : ''}`} onClick={() => setReport(item.id)}>
        <FileSpreadsheet size={18} aria-hidden="true" /><span><b>{item.title}</b><small>{item.group}</small></span>
      </button>)}
    </div>
    <div className="reports-main">
    <section className="panel reports-panel">
    <form className="account-form reports-form" onSubmit={download} aria-label="Generate report">
      <label>Report type<select value={reportId} onChange={event => setReport(event.target.value)}>
        {groups.map(group => <optgroup label={group} key={group}>
          {options.reports.filter(item => item.group === group).map(item => <option value={item.id} key={item.id}>{item.title}</option>)}
        </optgroup>)}
      </select></label>
      <div className="preset-row" aria-label="Date presets"><CalendarDays size={15} aria-hidden="true" />
        {PRESETS.map(([key, label]) => { const r = presetRange(key); return <button type="button" key={key} className={`preset-chip${filters.start === r.start && filters.end === r.end ? ' preset-on' : ''}`} onClick={() => { setFilters(c => ({ ...c, ...r })); setFailure(''); setNotice(''); }}>{label}</button>; })}
      </div>
      <div className="form-grid">
        <label>From date<input type="date" value={filters.start} onChange={event => change('start', event.target.value)} /></label>
        <label>To date<input type="date" min={filters.start || undefined} value={filters.end} onChange={event => change('end', event.target.value)} /></label>
        {admin && <label>Assessor<select required={individual} value={filters.assessor} onChange={event => change('assessor', event.target.value)}>
          <option value="">{individual ? 'Choose an assessor' : 'All assessors and workers, where applicable'}</option>
          {options.assessors.map(person => <option key={person.id} value={person.id}>{person.full_name} ({person.login_id})</option>)}
        </select></label>}
        <label>Project<select value={filters.project} onChange={event => change('project', event.target.value)}>
          <option value="">All projects</option>
          {options.projects.map(project => <option key={project.id} value={project.id}>{project.name} ({project.project_code})</option>)}
        </select></label>
        <label>{report.location_label}<input maxLength={300} value={filters.location} placeholder="Any location" onChange={event => change('location', event.target.value)} /></label>
        <label>{report.status_label}<select value={filters.status} onChange={event => change('status', event.target.value)}>
          <option value="">All applicable statuses</option>
          {Object.entries(report.statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
      </div>
      <p className="reports-note"><span>Date filter</span> {report.date_basis}
        {reportId === 'payment-history' && '. Balance totals reflect all payments against the matching assignments.'}</p>
      {failure && <p className="form-error" role="alert">{failure}</p>}
      {notice && <p className="account-notice" role="status">{notice}</p>}
      <div className="dialog-actions">
        <Button type="button" variant="secondary" onClick={reset} disabled={working}>Reset filters</Button>
        <Button type="submit" disabled={working}><Download size={16} aria-hidden="true" />{working ? 'Generating…' : 'Download Excel'}</Button>
      </div>
    </form>
  </section>
    </div>
    <aside className="reports-side">
      <div className="panel report-summary"><h2><Sparkles size={15} aria-hidden="true" /> Report preview</h2>
        <strong>{report.title}</strong><p>{report.group} · dates use {report.date_basis.toLowerCase()}</p>
        <div className="chip-row">{chips.map(chip => <span className="filter-chip" key={chip}>{chip}</span>)}</div>
        <p className="summary-foot">Workbook includes a summary sheet and a detail sheet with serial numbers.</p>
      </div>
      <div className="panel report-recent"><h2><History size={15} aria-hidden="true" /> Recent exports</h2>
        {recent.length === 0 ? <p className="summary-foot">Reports you download appear here so you can re-run them in one click.</p> :
          <ul>{recent.map(item => <li key={item.at}><button type="button" onClick={() => rerun(item)}><RotateCcw size={14} aria-hidden="true" /><span><b>{item.title}</b><small><Clock size={11} aria-hidden="true" /> {new Date(item.at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</small></span></button></li>)}</ul>}
      </div>
    </aside>
  </div>;
}

export default function ReportsPage() {
  const { user } = useSession();
  const admin = user?.role === 'administrator';
  const [params] = useSearchParams();
  const [revision, setRevision] = useState(0);
  const { data, error } = useResource<Options>('/reports/options', revision);
  return <>
    <PageHeading eyebrow="WORKSPACE" title={admin ? 'Reports' : 'My reports'}
      description={admin ? 'Export surveillance, audit, payment and invoice records to Excel.' : 'Export your surveillance and payment records to Excel.'}
      action={admin && <Link to="/reports/activity" className="button button-secondary">Activity log</Link>} />
    <ResourceMessage data={data} error={error} empty="No reports available." />
    {error && <Button variant="secondary" onClick={() => setRevision(value => value + 1)}>Retry</Button>}
    {!!data?.reports.length && <ReportForm key={params.toString()} options={data} initial={params} admin={admin} />}
  </>;
}
