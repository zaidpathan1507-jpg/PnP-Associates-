import { useState } from 'react';
import type { FormEvent } from 'react';
import { Download, History, Plus } from 'lucide-react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useSession } from '../auth/Session';
import { Badge, Button, Dialog, PageHeading } from '../components/ui';
import { apiPath, apiRequest } from '../lib/api';
import { canSettle, dateInIndia, errorText, money } from '../lib/auditProjects';
import { BALANCE_LABELS, PAYMENT_METHODS, paidTransaction, paymentMethod } from '../lib/payments';
import type { Balance, BalancePage, Ledger, PaymentTransaction } from '../lib/payments';
import { PAGE_SIZE, pageQuery, useResource } from '../lib/resources';
import { PageControls, ResourceMessage } from './Records';

type Option = { id: string; name: string; login_id?: string | null };
type Options = { people: Option[]; projects: Option[] };
type Action = { kind: 'payable' | 'payment' | 'history' | 'settle'; row: Balance };
type AuditEvent = { action: string; actor: string | null; occurred_at: string; details: {
  reason?: string; previous?: Record<string, string | null>; current?: Record<string, string | null>;
} };
const FILTERS = ['status', 'start', 'end', 'person', 'project'] as const;

function BalanceBadge({ status }: { status: Balance['status'] }) {
  return <Badge tone={status === 'paid' ? 'green' : status === 'partially_paid' ? 'blue' : status === 'unpaid' ? 'amber' : 'neutral'}>
    {BALANCE_LABELS[status ?? 'unconfigured']}
  </Badge>;
}

function BalanceTable({ rows, admin, open }: { rows: Balance[]; admin: boolean; open: (action: Action) => void }) {
  return <div className="table-scroll" role="region" aria-label="Payment balances" tabIndex={0}>
    <table className="payments-table"><thead><tr>
      {['Person name', 'Assessor ID', 'Project name', 'Total payable amount', 'Amount paid', 'Outstanding amount',
        'Payment date', 'Payment status', 'Payment method', 'Transaction reference', 'Actions'].map(label => <th key={label} scope="col">{label}</th>)}
    </tr></thead><tbody>{rows.map(row => <tr key={row.id + row.currency}>
      <td data-label="Person">{admin ? <Link className="company-link" to={`/payments/ledger/${row.person_id}`}>{row.person_name}</Link> : row.person_name}</td>
      <td data-label="Assessor ID">{row.assessor_login_id ?? '—'}</td>
      <td data-label="Project">{admin && row.project_id ? <Link className="company-link" to={`/audit-projects/${row.project_id}`}>{row.project_name}</Link> : row.project_name ?? 'Unassigned'}</td>
      <td data-label="Payable">{money(row.payable, row.currency)}</td><td data-label="Paid">{money(row.paid, row.currency)}</td>
      <td data-label="Outstanding" className={Number(row.outstanding) > 0 ? 'payment-outstanding' : undefined}>{money(row.outstanding, row.currency)}</td>
      <td data-label="Payment date">{row.payment_date ?? '—'}</td><td data-label="Status"><BalanceBadge status={row.status} /></td>
      <td data-label="Method">{paymentMethod(row.payment_method)}</td><td data-label="Reference">{row.reference ?? '—'}</td>
      <td><div className="audit-actions">
        {admin && row.assignment_id && <Button variant="secondary" onClick={() => open({ kind: 'payable', row })}>{row.payable === null ? 'Set payable' : 'Edit payable'}</Button>}
        {admin && row.assignment_id && Number(row.outstanding) > 0 && <Button onClick={() => open({ kind: 'payment', row })}><Plus size={14} aria-hidden="true" /> Payment</Button>}
        {admin && !row.assignment_id && Number(row.outstanding) > 0 && <Button variant="secondary" onClick={() => open({ kind: 'settle', row })}>Mark paid</Button>}
        {(row.payable !== null || !admin) && <Button variant="secondary" onClick={() => open({ kind: 'history', row })}><History size={14} aria-hidden="true" /> History</Button>}
      </div></td>
    </tr>)}</tbody></table>
  </div>;
}

function PaymentMethodField({ initial }: { initial?: string | null }) {
  return <label>Payment method<select required name="payment_method" defaultValue={initial ?? ''}>
    <option value="" disabled>Select a method</option>
    {Object.entries(PAYMENT_METHODS).map(([method, label]) => <option key={method} value={method}>{label}</option>)}
  </select></label>;
}

function PaymentEditor({ action, close, saved }: { action: Action; close: () => void; saved: (message: string) => void }) {
  const { kind, row } = action;
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState('');
  const title = kind === 'payable' ? 'Set total payable' : kind === 'settle' ? 'Mark payment paid' : 'Record payment';
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setFailure('');
    setPending(true);
    const prefix = `/payments/assignments/${row.assignment_id}`;
    try {
      if (kind === 'settle') {
        await apiRequest(`/payments/${row.id}/settle`, { method: 'PATCH' });
      } else {
        const values = Object.fromEntries(form);
        const endpoint = kind === 'payable' ? 'payable' : 'transactions';
        if (kind === 'payable' && !values.reason) delete values.reason;
        await apiRequest(`${prefix}/${endpoint}`, { method: kind === 'payable' ? 'PUT' : 'POST',
          body: JSON.stringify({ ...values, currency: row.currency }) });
      }
      saved(kind === 'payable' ? 'Payable updated.' : 'Payment recorded.');
    } catch (cause) { setFailure(errorText(cause)); }
    finally { setPending(false); }
  }
  return <Dialog title={title} onClose={() => { if (!pending) close(); }}>
    <form className="account-form" onSubmit={submit}>
      <p className="payment-dialog-context">{row.person_name} · {row.project_name ?? 'Unassigned'} · {row.currency}</p>
      {kind === 'settle' ? <p>Record {money(row.outstanding, row.currency)} as paid today.</p> : <>
        <div className="form-grid">
          <label>{kind === 'payable' ? 'Total payable amount' : 'Payment amount'}<input required name={kind === 'payable' ? 'total_amount' : 'amount'}
            type="number" step="0.01" min={kind === 'payable' ? row.paid : '0.01'}
            max={kind === 'payable' ? '999999999999.99' : row.outstanding ?? undefined}
            defaultValue={kind === 'payable' ? row.payable ?? '' : ''} /></label>
          <label>{kind === 'payable' ? 'Payable date' : 'Payment date'}<input required name={kind === 'payable' ? 'payable_on' : 'date'}
            type="date" defaultValue={kind === 'payable' ? row.payable_on ?? dateInIndia() : dateInIndia()} /></label>
        </div>
        {kind === 'payable' ? row.payable !== null && <label>Reason for change<input required name="reason" maxLength={120} /></label> : <>
          <p className="payment-dialog-context">Outstanding {money(row.outstanding, row.currency)}</p>
          <PaymentMethodField /><label>Transaction reference<input required name="reference" maxLength={120} /></label>
        </>}
      </>}
      {failure && <p role="alert" className="form-error">{failure}</p>}
      <div className="dialog-actions"><Button variant="secondary" type="button" onClick={close} disabled={pending}>Cancel</Button>
        <Button type="submit" disabled={pending}>{pending ? 'Saving…' : title}</Button>
      </div>
    </form>
  </Dialog>;
}

function CorrectionEditor({ transaction, close, saved }: { transaction: PaymentTransaction; close: () => void; saved: (message: string) => void }) {
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState('');
  const [voiding, setVoiding] = useState(false);
  const settlement = canSettle(transaction.status);
  const before = { amount: transaction.amount, date: transaction.date, reference: transaction.reference, payment_method: transaction.payment_method };
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    const endpoint = `/payments/transactions/${transaction.id}`;
    setPending(true);
    setFailure('');
    try {
      if (settlement && !voiding) {
        await apiRequest(`/payments/${transaction.id}/settle`, { method: 'PATCH' });
      } else {
        await apiRequest(voiding ? endpoint + '/void' : endpoint, {
          method: voiding ? 'POST' : 'PATCH', body: JSON.stringify(voiding ? { reason: fields.reason } : { ...fields, expected: before }),
        });
      }
      saved(voiding ? 'Transaction voided.' : settlement ? 'Payment marked paid.' : 'Transaction corrected.');
    } catch (cause) { setFailure(errorText(cause)); }
    finally { setPending(false); }
  }
  return <Dialog title={voiding ? 'Void transaction' : settlement ? 'Mark payment paid' : 'Correct transaction'} onClose={() => { if (!pending) close(); }}>
    <form className="account-form" onSubmit={submit}>
      <p className="payment-dialog-context">{transaction.reference} · {money(transaction.amount, transaction.currency)}</p>
      {voiding ? <p>This voids the payment entry and records the reason in its history.</p> : settlement
        ? <p>Record this payment as paid today.</p> : <>
        <div className="form-grid">
          <label>Amount ({transaction.currency})<input required name="amount" type="number" step="0.01" min="0.01" max="999999999999.99" defaultValue={transaction.amount} /></label>
          <label>Payment date<input required name="date" type="date" defaultValue={transaction.date} /></label>
        </div>
        <PaymentMethodField initial={transaction.payment_method} />
        <label>Transaction reference<input required name="reference" defaultValue={transaction.reference} maxLength={120} /></label>
      </>}
      {(!settlement || voiding) && <label>Reason<input required name="reason" maxLength={120} /></label>}
      {failure && <p role="alert" className="form-error">{failure}</p>}
      <div className="dialog-actions">
        {!voiding && <Button type="button" variant="ghost" disabled={pending} onClick={() => setVoiding(true)}>Void transaction</Button>}
        <Button type="button" variant="secondary" disabled={pending} onClick={voiding ? () => setVoiding(false) : close}>{voiding ? 'Back' : 'Cancel'}</Button>
        <Button type="submit" disabled={pending}>{pending ? 'Saving…' : voiding ? 'Confirm void' : settlement ? 'Mark paid' : 'Save correction'}</Button>
      </div>
    </form>
  </Dialog>;
}

function AuditHistory({ id, title, close }: { id: string; title: string; close: () => void }) {
  const { data, error } = useResource<AuditEvent[]>(`/payments/transactions/${id}/audit`);
  const details = (entry?: Record<string, string | null>) => entry &&
    [entry.amount, entry.date, entry.reference, entry.payment_method ? paymentMethod(entry.payment_method) : null, entry.status].filter(Boolean).join(' · ');
  return <Dialog title={title} onClose={close}>
    <ResourceMessage data={data} error={error} empty="No audit entries found." />
    {!!data?.length && <ul className="payment-audit-list">{data.map((event, index) => <li key={index}>
      <strong>{event.action.replace('payment.', '').replaceAll('_', ' ')}</strong>
      <span>{event.actor ?? 'System'} · {new Date(event.occurred_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} IST</span>
      {event.details.reason && <p>{event.details.reason}</p>}
      {event.details.previous && <p>Previous · {details(event.details.previous)}</p>}
      {event.details.current && <p>Recorded · {details(event.details.current)}</p>}
    </li>)}</ul>}
  </Dialog>;
}

type HistoryProps = {
  person: string; row?: Balance; admin: boolean; revision: number;
  correct: (item: PaymentTransaction) => void; audit: (id: string) => void;
};
function Transactions({ person, row, admin, revision, correct, audit }: HistoryProps) {
  const [page, setPage] = useState(0);
  const details = row?.assignment_id ? '&assignment=' + row.assignment_id + '&currency=' + row.currency : row ? '&payment=' + row.id : '';
  const { data, error } = useResource<PaymentTransaction[]>(`/payments/transactions${pageQuery(page)}&person=${person}${details}`, revision);
  return <>
    <ResourceMessage data={data} error={error} empty="No transactions recorded." />
    {!!data?.length && <div className="table-scroll"><table className="audit-table assessor-transaction-table">
      <thead><tr>{['Project', 'Date', 'Amount', 'Status', 'Method', 'Reference', ...(admin ? ['Actions'] : [])].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
      <tbody>{data.slice(0, PAGE_SIZE).map(item => <tr key={item.id}>
        <td data-label="Project">{item.project_name ?? 'Unassigned'}</td><td data-label="Date">{item.date}</td><td data-label="Amount">{money(item.amount, item.currency)}</td>
        <td data-label="Status" className="audit-display-status">{item.status}</td><td data-label="Method">{paymentMethod(item.payment_method)}</td><td data-label="Reference">{item.reference}</td>
        {admin && <td><div className="audit-actions">
          {(paidTransaction(item.status) || canSettle(item.status)) && <Button variant="secondary" onClick={() => correct(item)}>{canSettle(item.status) ? 'Settle or void' : 'Correct'}</Button>}
          <Button variant="ghost" onClick={() => audit(item.id)}>Audit trail</Button>
        </div></td>}
      </tr>)}</tbody></table></div>}
    {data && <PageControls page={page} move={setPage} hasNext={data.length > PAGE_SIZE} />}
  </>;
}
function usePaymentActions() {
  const [action, setAction] = useState<Action>();
  const [correction, setCorrection] = useState<PaymentTransaction>();
  const [audit, setAudit] = useState<{ id: string; payable?: boolean }>();
  const [revision, setRevision] = useState(0);
  const [notice, setNotice] = useState('');
  function saved(text: string, keepHistory = false) {
    setRevision(value => value + 1);
    setNotice(text);
    setCorrection(undefined);
    if (!keepHistory) setAction(undefined);
  }
  return { action, setAction, correction, setCorrection, audit, setAudit, revision, notice, saved };
}

function PaymentDialogs({ controls, admin }: { controls: ReturnType<typeof usePaymentActions>; admin: boolean }) {
  const { action, setAction, correction, setCorrection, audit, setAudit, revision, saved, notice } = controls;
  if (correction) return <CorrectionEditor transaction={correction} close={() => setCorrection(undefined)} saved={text => saved(text, true)} />;
  if (audit) return <AuditHistory id={audit.id} title={audit.payable ? 'Payable audit trail' : 'Transaction audit trail'} close={() => setAudit(undefined)} />;
  if (!action) return null;
  if (action.kind === 'history') return <Dialog title={`Transaction history · ${action.row.person_name}`} onClose={() => setAction(undefined)}>
    <div className="payment-history-dialog">
      {notice && <p className="account-notice audit-inset" role="status">{notice}</p>}
      {admin && action.row.assignment_id && <div className="audit-inset"><Button variant="ghost" onClick={() => setAudit({ id: action.row.assignment_id!, payable: true })}>Payable audit trail</Button></div>}
      <Transactions person={action.row.person_id} row={action.row} admin={admin} revision={revision} correct={setCorrection} audit={id => setAudit({ id })} />
    </div>
  </Dialog>;
  return <PaymentEditor action={action} close={() => setAction(undefined)} saved={saved} />;
}

function BalancePages({ total, page, move }: { total: number; page: number; move: (page: number) => void }) {
  return <PageControls page={page} move={move} hasNext={(page + 1) * PAGE_SIZE < total} />;
}

export default function PaymentManagement() {
  const [params, setParams] = useSearchParams();
  const controls = usePaymentActions();
  const [filterError, setFilterError] = useState('');
  const page = Math.max(0, Number.parseInt(params.get('page') ?? '', 10) || 0);
  const filters = new URLSearchParams();
  for (const key of FILTERS) {
    const value = params.get(key);
    if (value) filters.set(key, value);
  }
  const selected = filters.toString();
  const { data, error } = useResource<BalancePage>(`/payments/balances?offset=${page * PAGE_SIZE}&limit=${PAGE_SIZE}&${selected}`, controls.revision);
  const { data: options, error: optionsError } = useResource<Options>('/payments/balance-options', controls.revision);
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const next = new URLSearchParams();
    FILTERS.forEach(key => { const value = String(form.get(key) ?? ''); if (value) next.set(key, value); });
    if (next.get('start') && next.get('end') && next.get('start')! > next.get('end')!) {
      setFilterError('The end date must be on or after the start date.');
      return;
    }
    setFilterError('');
    setParams(next);
  }

  return <>
    <PageHeading eyebrow="FINANCE" title="Payment Management" description="Set payables, record partial payments, and track outstanding balances."
      action={<a className="button button-primary" href={apiPath('/payments/report.xlsx?' + selected)}><Download size={16} aria-hidden="true" /> Download Excel</a>} />
    <section className="panel live-panel">
      <form className="surveillance-filters payment-filters" key={selected} onSubmit={apply}>
        <label>Person<select name="person" defaultValue={filters.get('person') ?? ''}>
          <option value="">All assessors and workers</option>
          {filters.get('person') && !options?.people.some(person => person.id === filters.get('person')) && <option value={filters.get('person')!}>Selected person</option>}
          {options?.people.map(person => <option key={person.id} value={person.id}>{person.name}{person.login_id ? ` (${person.login_id})` : ' (Worker)'}</option>)}
        </select></label>
        <label>Project<select name="project" defaultValue={filters.get('project') ?? ''}>
          <option value="">All projects</option>
          {filters.get('project') && !options?.projects.some(project => project.id === filters.get('project')) && <option value={filters.get('project')!}>Selected project</option>}
          {options?.projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select></label>
        <label>Status<select name="status" defaultValue={filters.get('status') ?? ''}>
          <option value="">All statuses</option><option value="outstanding">Outstanding</option>
          {Object.entries(BALANCE_LABELS).map(([status, label]) => <option key={status} value={status}>{label}</option>)}
        </select></label>
        <label>From date<input type="date" name="start" defaultValue={filters.get('start') ?? ''} /></label>
        <label>To date<input type="date" name="end" defaultValue={filters.get('end') ?? ''} /></label>
        <div className="surveillance-filter-actions"><Button type="submit">Apply filters</Button>
          <Button type="button" variant="ghost" onClick={() => { setFilterError(''); setParams({}); }}>Clear</Button></div>
        {(filterError || optionsError) && <p role="alert" className="form-error">{filterError || optionsError}</p>}
      </form>
      {controls.notice && <p className="surveillance-message" role="status">{controls.notice}</p>}
      <ResourceMessage data={data?.rows} error={error} empty="No balances match this view." />
      {!!data?.rows.length && <BalanceTable admin rows={data.rows} open={controls.setAction} />}
      {data && <BalancePages total={data.total} page={page} move={number => {
        const next = new URLSearchParams(filters);
        if (number) next.set('page', String(number));
        setParams(next);
      }} />}
    </section>
    <PaymentDialogs controls={controls} admin />
  </>;
}

export function PersonPaymentLedger() {
  const { personId } = useParams();
  const { user } = useSession();
  const admin = user?.role === 'administrator';
  const person = personId ?? user?.id ?? '';
  const [page, setPage] = useState(0);
  const controls = usePaymentActions();
  const { data: ledger, error } = useResource<Ledger>(`/payments/ledger/${encodeURIComponent(person)}?offset=${page * PAGE_SIZE}&limit=${PAGE_SIZE}`, controls.revision);

  return <>
    <PageHeading eyebrow="FINANCE" title={admin ? ledger?.person.name ?? 'Payment ledger' : 'My payments'}
      description={ledger?.person.login_id ? `Assessor ID ${ledger.person.login_id}` : 'Project earnings, payments and outstanding balances.'}
      action={admin ? <div className="audit-actions"><Link className="button button-secondary" to="/payments">Back to payments</Link>
        {ledger && <a className="button button-primary" href={apiPath('/payments/report.xlsx?person=' + person)}><Download size={16} aria-hidden="true" /> Download Excel</a>}</div> : undefined} />
    {controls.notice && <p className="account-notice" role="status">{controls.notice}</p>}
    {(!ledger || error) && <section className="panel"><ResourceMessage data={ledger} error={error} empty="No payments recorded." /></section>}
    {ledger && <div className="audit-project-layout">
      {!!ledger.totals.length && <section className="panel audit-section">
        <div className="audit-section-heading"><h2>Ledger totals</h2></div>
        <div className="audit-expenses">{ledger.totals.map(entry => <dl key={entry.currency}>
          <div><dt>Total earnings ({entry.currency})</dt><dd>{money(entry.payable, entry.currency)}</dd></div>
          <div><dt>Total payments received</dt><dd>{money(entry.paid, entry.currency)}</dd></div>
          <div><dt>Remaining outstanding</dt><dd>{money(entry.outstanding, entry.currency)}</dd></div>
        </dl>)}</div>
      </section>}
      <section className="panel live-panel">
        <div className="audit-section-heading"><h2>Project balances</h2></div>
        <ResourceMessage data={ledger.rows} empty="No project balances yet." />
        {!!ledger.rows.length && <BalanceTable admin={admin} rows={ledger.rows} open={controls.setAction} />}
        <BalancePages total={ledger.total} page={page} move={setPage} />
      </section>
      <section className="panel live-panel">
        <div className="audit-section-heading"><h2>Payment transactions</h2></div>
        <Transactions key={person} person={person} admin={admin} revision={controls.revision} correct={controls.setCorrection} audit={id => controls.setAudit({ id })} />
      </section>
    </div>}
    <PaymentDialogs controls={controls} admin={admin} />
  </>;
}

