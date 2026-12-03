import { useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Download, FilePenLine, Plus, Printer, Search } from 'lucide-react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Badge, Button, Dialog, PageHeading } from '../components/ui';
import { apiPath, apiRequest } from '../lib/api';
import { dateInIndia, errorText, money } from '../lib/auditProjects';
import { INVOICE_STATUS } from '../lib/invoices';
import type { Invoice, InvoiceStatus, InvoiceSummary } from '../lib/invoices';
import { PAGE_SIZE, pageQuery, useResource } from '../lib/resources';
import { PageControls, ResourceMessage } from './Records';

const FILTERS = ['search', 'start', 'end', 'min_amount', 'max_amount', 'payment_status'] as const;

function InvoiceStatusBadge({ status }: { status: InvoiceStatus }) {
  return <Badge tone={status === 'paid' ? 'green' : status === 'unpaid' ? 'amber' : 'neutral'}>{INVOICE_STATUS[status]}</Badge>;
}

export function InvoicesPage() {
  const [params, setParams] = useSearchParams();
  const [filterError, setFilterError] = useState('');
  const page = Math.max(0, Number.parseInt(params.get('page') ?? '', 10) || 0);
  const filters = new URLSearchParams();
  for (const key of FILTERS) {
    const value = params.get(key);
    if (value) filters.set(key, value);
  }
  const query = filters.toString();
  const { data, error } = useResource<InvoiceSummary[]>(`/invoices${pageQuery(page)}&${query}`);

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const entered = new FormData(event.currentTarget);
    const next = new URLSearchParams();
    for (const key of FILTERS) {
      const value = String(entered.get(key) ?? '').trim();
      if (value) next.set(key, value);
    }
    const start = next.get('start');
    const end = next.get('end');
    if (start && end && end < start) {
      setFilterError('The end date must be on or after the start date.');
      return;
    }
    if (next.has('min_amount') && next.has('max_amount') && Number(next.get('min_amount')) > Number(next.get('max_amount'))) {
      setFilterError('The maximum amount cannot be below the minimum amount.');
      return;
    }
    setFilterError('');
    setParams(next);
  }

  return <>
    <PageHeading eyebrow="FINANCE" title="Invoices" description="Find issued bills, track payments and view invoice revisions."
      action={<Link to="/bills/new" className="button button-primary"><Plus size={16} aria-hidden="true" /> Generate invoice</Link>} />
    <section className="panel live-panel">
      <form className="surveillance-filters invoice-filters" key={query} onSubmit={apply} aria-label="Filter invoices">
        <label className="surveillance-search">Search invoices<span><Search size={16} aria-hidden="true" />
          <input type="search" name="search" maxLength={200} placeholder="Client name or invoice number" defaultValue={filters.get('search') ?? ''} />
        </span></label>
        <label>From date<input type="date" name="start" defaultValue={filters.get('start') ?? ''} /></label>
        <label>To date<input type="date" name="end" defaultValue={filters.get('end') ?? ''} /></label>
        <label>Minimum amount<input type="number" name="min_amount" min="0" step="0.01" defaultValue={filters.get('min_amount') ?? ''} /></label>
        <label>Maximum amount<input type="number" name="max_amount" min="0" step="0.01" defaultValue={filters.get('max_amount') ?? ''} /></label>
        <label>Payment status<select name="payment_status" defaultValue={filters.get('payment_status') ?? ''}>
          <option value="">All statuses</option>{Object.entries(INVOICE_STATUS).map(([key, text]) => <option value={key} key={key}>{text}</option>)}
        </select></label>
        <div className="surveillance-filter-actions"><Button type="submit">Apply filters</Button>
          <Button type="button" variant="ghost" onClick={() => { setFilterError(''); setParams({}); }}>Clear</Button></div>
        {filterError && <p className="form-error" role="alert">{filterError}</p>}
      </form>
      <ResourceMessage data={data} error={error} empty={query ? 'No invoices match these filters.' : 'No invoices have been generated.'} />
      {!!data?.length && <div className="table-scroll" role="region" aria-label="Invoice history" tabIndex={0}>
        <table className="audit-table"><thead><tr>{['Invoice number', 'Client', 'Billing date', 'Due date', 'Amount', 'Status'].map(heading => <th key={heading} scope="col">{heading}</th>)}</tr></thead>
          <tbody>{data.slice(0, PAGE_SIZE).map(invoice => <tr key={invoice.id}>
            <td><Link className="company-link" to={`/bills/${invoice.id}`}>{invoice.invoice_number}</Link></td>
            <td>{invoice.bill_to}</td><td>{invoice.issue_date}</td><td>{invoice.due_date ?? '—'}</td>
            <td>{money(invoice.total, invoice.currency)}</td><td><InvoiceStatusBadge status={invoice.payment_status} /></td>
          </tr>)}</tbody>
        </table>
      </div>}
      {data && <PageControls page={page} hasNext={data.length > PAGE_SIZE} move={index => {
        const next = new URLSearchParams(filters);
        if (index) next.set('page', String(index));
        setParams(next);
      }} />}
    </section>
  </>;
}

type InvoiceEvent = { action: string; actor: string | null; occurred_at: string; details: {
  reason?: string; reference?: string; previous_status?: InvoiceStatus; new_status?: InvoiceStatus;
} };
const EVENT_LABELS: Record<string, string> = {
  'invoice.created': 'Invoice issued', 'invoice.correction_issued': 'Corrected invoice issued',
  'invoice.superseded': 'Invoice superseded', 'invoice.payment_updated': 'Payment status updated',
};
function InvoiceHistory({ invoiceId, revision }: { invoiceId: string; revision: number }) {
  const { data, error } = useResource<InvoiceEvent[]>(`/invoices/${invoiceId}/history`, revision);
  return <section className="panel invoice-activity">
    <div className="audit-section-heading"><h2>Activity history</h2></div>
    <ResourceMessage data={data} error={error} empty="No stored activity for this invoice." />
    {!!data?.length && <ul className="payment-audit-list">{data.map((item, index) => <li key={index}>
      <strong>{EVENT_LABELS[item.action] ?? item.action}</strong>
      <span>{item.actor ?? 'System'} · {new Date(item.occurred_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} IST</span>
      {item.details.previous_status && item.details.new_status && <p>{INVOICE_STATUS[item.details.previous_status]} → {INVOICE_STATUS[item.details.new_status]}</p>}
      {item.details.reason && <p>{item.details.reason}</p>}
      {item.details.reference && <p>Reference {item.details.reference}</p>}
    </li>)}</ul>}
  </section>;
}

function InvoicePaymentDialog({ invoice, close, saved }: { invoice: Invoice; close: () => void; saved: () => void }) {
  const reverse = invoice.payment_status === 'paid';
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState('');
  const title = reverse ? 'Reverse paid status' : 'Mark invoice paid';
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setFailure('');
    setPending(true);
    try {
      await apiRequest(`/invoices/${invoice.id}/payment`, { method: 'PATCH', body: JSON.stringify(reverse
        ? { status: 'unpaid', reason: String(form.get('reason')).trim() }
        : { status: 'paid', paid_on: form.get('paid_on'), reference: String(form.get('reference') ?? '').trim() || null }) });
      saved();
    } catch (error) { setFailure(errorText(error)); }
    finally { setPending(false); }
  }
  return <Dialog title={title} onClose={() => { if (!pending) close(); }}>
    <form className="account-form" onSubmit={submit}>
      <p>{invoice.invoice_number} · {money(invoice.total, invoice.currency)}</p>
      {reverse ? <label>Reason for reversing<textarea required maxLength={500} name="reason" rows={2} /></label> : <>
        <label>Received on<input name="paid_on" type="date" required min={invoice.issue_date} defaultValue={dateInIndia()} /></label>
        <label>Receipt reference<input name="reference" maxLength={120} /></label>
      </>}
      {failure && <p role="alert" className="form-error">{failure}</p>}
      <div className="dialog-actions"><Button type="button" variant="secondary" onClick={close} disabled={pending}>Cancel</Button>
        <Button type="submit" disabled={pending}>{pending ? 'Saving…' : title}</Button></div>
    </form>
  </Dialog>;
}

export function InvoicePage() {
  const { invoiceId } = useParams();
  const [revision, setRevision] = useState(0);
  const [payment, setPayment] = useState(false);
  const [notice, setNotice] = useState('');
  const [canPrint, setCanPrint] = useState(false);
  const printFrame = useRef<HTMLIFrameElement>(null);
  const endpoint = `/invoices/${encodeURIComponent(invoiceId ?? '')}`;
  const { data: invoice, error } = useResource<Invoice>(endpoint, revision);
  const documentPath = apiPath(endpoint + '/document.pdf');

  function print() {
    try {
      const frame = printFrame.current?.contentWindow;
      if (!frame || !canPrint) throw new Error('PDF has not loaded.');
      frame.focus();
      frame.print();
    } catch {
      window.open(documentPath, '_blank', 'noopener,noreferrer');
    }
  }

  return <>
    <PageHeading eyebrow="INVOICES" title={invoice?.invoice_number ?? 'Invoice'} description={invoice?.bill_to ?? ''}
      action={<div className="audit-actions"><Link className="button button-secondary" to="/bills">Back to invoices</Link>
        {invoice && <><Button variant="secondary" onClick={print}><Printer size={16} aria-hidden="true" /> Print</Button>
          <a className="button button-primary" href={documentPath + '?download=true'}><Download size={16} aria-hidden="true" /> Download PDF</a></>}
      </div>} />
    {notice && <p className="account-notice" role="status">{notice}</p>}
    <ResourceMessage data={invoice} error={error} empty="Invoice unavailable." />
    {invoice && <div className="audit-project-layout">
      <section className="panel invoice-summary">
        <div className="audit-section-heading">
          <div><h2>Invoice details</h2><InvoiceStatusBadge status={invoice.payment_status} /></div>
          <div className="audit-actions">
            {invoice.payment_status === 'unpaid' && <Link className="button button-secondary" to={`/bills/${invoice.id}/correct`}><FilePenLine size={16} aria-hidden="true" /> Issue correction</Link>}
            {invoice.payment_status === 'unpaid' || invoice.payment_status === 'paid'
              ? <Button variant="secondary" onClick={() => setPayment(true)}>{invoice.payment_status === 'paid' ? 'Reverse paid status' : 'Mark paid'}</Button> : null}
          </div>
        </div>
        <dl className="audit-overview audit-inset">
          <div><dt>Total</dt><dd>{money(invoice.total, invoice.currency)}</dd></div>
          <div><dt>Billing date</dt><dd>{invoice.issue_date}</dd></div>
          <div><dt>Due date</dt><dd>{invoice.due_date ?? '—'}</dd></div>
          {invoice.paid_on && <div><dt>Received on</dt><dd>{invoice.paid_on}</dd></div>}
          {invoice.payment_reference && <div><dt>Receipt reference</dt><dd>{invoice.payment_reference}</dd></div>}
        </dl>
        {(invoice.revises_invoice_id || invoice.replacement_id) && <div className="invoice-revisions audit-inset">
          {invoice.revises_invoice_id && <p>Replaces <Link className="company-link" to={`/bills/${invoice.revises_invoice_id}`}>{invoice.revises_number}</Link></p>}
          {invoice.replacement_id && <p>Superseded by <Link className="company-link" to={`/bills/${invoice.replacement_id}`}>{invoice.replacement_number}</Link></p>}
          {invoice.correction_reason && <p>Correction reason · {invoice.correction_reason}</p>}
        </div>}
      </section>
      <section className="panel invoice-preview invoice-issued">
        <div className="audit-section-heading"><h2>Issued document</h2>
          <a className="company-link" href={documentPath} target="_blank" rel="noopener noreferrer">Open PDF in new tab</a></div>
        <iframe key={invoice.id} ref={printFrame} title={`PDF for ${invoice.invoice_number}`} src={documentPath + '#view=FitH'} onLoad={() => setCanPrint(true)} />
      </section>
      <InvoiceHistory invoiceId={invoice.id} revision={revision} />
      {payment && <InvoicePaymentDialog invoice={invoice} close={() => setPayment(false)} saved={() => {
        setPayment(false); setNotice('Invoice payment status updated.'); setRevision(previous => previous + 1);
      }} />}
    </div>}
  </>;
}
