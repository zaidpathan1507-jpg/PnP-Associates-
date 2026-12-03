import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { FileText } from 'lucide-react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Button, PageHeading } from '../components/ui';
import { apiRequest, apiResponse } from '../lib/api';
import { dateInIndia, errorText } from '../lib/auditProjects';
import { useResource } from '../lib/resources';
import { ResourceMessage } from './Records';
import type { Invoice, InvoiceFields, InvoiceLine, InvoiceSummary, ProjectOption } from '../lib/invoices';

function usePreview(endpoint: string, body: string | null) {
  const [state, setState] = useState<{ endpoint: string; body: string; url?: string; error?: string }>();
  useEffect(() => {
    if (!body) return;
    const controller = new AbortController();
    let fileUrl: string | undefined;
    const timer = window.setTimeout(async () => {
      try {
        const response = await apiResponse(endpoint, { method: 'POST', body, signal: controller.signal });
        const content = await response.blob();
        if (controller.signal.aborted) return;
        fileUrl = URL.createObjectURL(content);
        setState({ endpoint, body, url: fileUrl });
      } catch (error) {
        if (!controller.signal.aborted) setState({ endpoint, body, error: errorText(error) });
      }
    }, 300);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
      if (fileUrl) URL.revokeObjectURL(fileUrl);
    };
  }, [endpoint, body]);
  return state?.endpoint === endpoint && state.body === body ? state : undefined;
}

const optionalFields = ['client_address', 'client_tax_id', 'service_description', 'project_id', 'project_reference', 'tax_label', 'due_date', 'payment_terms'] as const;
type OptionalField = typeof optionalFields[number];

function initialFields(original?: Invoice): InvoiceFields {
  return {
    bill_to: original?.bill_to ?? '', issue_date: original?.issue_date ?? dateInIndia(),
    amount: original?.subtotal ?? '', currency: original?.currency ?? 'INR',
    service_description: original?.items[0]?.description ?? '', client_address: original?.client_address ?? '',
    client_tax_id: original?.client_tax_id ?? '', project_id: original?.project_id ?? '',
    project_reference: original?.project_reference ?? '', tax_label: original?.tax_label ?? '',
    tax_amount: original && Number(original.tax_amount) ? original.tax_amount : '', due_date: original?.due_date ?? '',
    payment_terms: original?.payment_terms ?? '',
  };
}

function InvoiceEditor({ original }: { original?: Invoice }) {
  const [values, setValues] = useState(() => initialFields(original));
  const [lines, setLines] = useState<InvoiceLine[]>(() => original && (original.items.length > 1 ||
    original.items.length === 1 && Number(original.items[0].quantity) !== 1) ? original.items : []);
  const [reason, setReason] = useState('');
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState('');
  const { data: projects, error: projectError } = useResource<ProjectOption[]>('/projects?limit=100');
  const submission = useRef<{ body: string; id: string } | undefined>(undefined);
  const navigate = useNavigate();
  const validLineItems = lines.length > 0 && lines.every(line => line.description.trim() && Number(line.quantity) > 0 &&
    line.unit_price !== '' && Number(line.unit_price) >= 0) && lines.some(line => Number(line.unit_price) > 0);
  const valid = !!values.bill_to.trim() && !!values.issue_date && (lines.length ? validLineItems : Number(values.amount) > 0)
    && (!values.due_date || values.due_date >= values.issue_date) && (!Number(values.tax_amount) || !!values.tax_label.trim());
  const fields = {
    ...values, ...Object.fromEntries(optionalFields.map(field => [field, values[field].trim() || null])),
    amount: lines.length ? null : values.amount,
    items: lines.length ? lines.map(({ description, quantity, unit_price }) => ({ description, quantity, unit_price })) : null,
    tax_amount: values.tax_amount || '0',
  };
  const preview = usePreview('/invoices/preview.pdf' + (original ? '?revises=' + original.id : ''), valid ? JSON.stringify(fields) : null);

  function change(key: keyof InvoiceFields, value: string) {
    setValues(current => ({ ...current, [key]: value }));
    setFailure('');
  }

  function changeLine(index: number, field: keyof Pick<InvoiceLine, 'description' | 'quantity' | 'unit_price'>, value: string) {
    setLines(current => current.map((line, i) => i === index ? { ...line, [field]: value } : line));
    setFailure('');
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!valid || pending || (original && !reason.trim())) return;
    setFailure('');
    setPending(true);
    const payload = original ? { ...fields, reason: reason.trim() } : fields;
    const body = JSON.stringify(payload);
    try {
      if (submission.current?.body !== body) submission.current = { body, id: crypto.randomUUID() };
      const invoice = await apiRequest<InvoiceSummary>(original ? `/invoices/${original.id}/corrections` : '/invoices', {
        method: 'POST', body: JSON.stringify({ ...payload, request_id: submission.current.id }),
      });
      navigate(`/bills/${invoice.id}`, { replace: true });
    } catch (error) {
      setFailure(errorText(error));
    } finally { setPending(false); }
  }

  const title = original ? 'Issue corrected invoice' : 'Generate invoice';
  const optionalText = (label: string, name: OptionalField, maxLength: number) =>
    <label>{label}<input value={values[name]} maxLength={maxLength} onChange={event => change(name, event.target.value)} /></label>;
  return <>
    <PageHeading eyebrow="BILL GENERATION" title={title}
      description={original ? `The new invoice will replace ${original.invoice_number} in the active register. The original stays in history.` : 'Enter the client, billing date and amount. The invoice number is assigned when you issue it.'}
      action={<Link className="button button-secondary" to={original ? `/bills/${original.id}` : '/bills'}>Cancel</Link>} />
    <div className="invoice-editor">
      <section className="panel invoice-entry"><form className="account-form audit-form" onSubmit={submit}>
        <label>Client or company name<input required autoComplete="organization" maxLength={200} value={values.bill_to} onChange={event => change('bill_to', event.target.value)} /></label>
        <div className="form-grid">
          <label>Billing date<input required type="date" value={values.issue_date} onChange={event => change('issue_date', event.target.value)} /></label>
          {!lines.length && <label>Amount ({values.currency})<input required type="number" min="0.01" max="999999999999.99" step="0.01" value={values.amount}
            onChange={event => change('amount', event.target.value)} /></label>}
        </div>
        {!!lines.length && <fieldset className="invoice-lines"><legend>Invoice items</legend>
          {lines.map((line, index) => <div className="invoice-line-fields" key={line.line_number}>
            <label>Description<input required maxLength={300} value={line.description} onChange={event => changeLine(index, 'description', event.target.value)} /></label>
            <label>Qty<input required type="number" min="0.001" max="999999999.999" step="0.001" value={line.quantity} onChange={event => changeLine(index, 'quantity', event.target.value)} /></label>
            <label>Unit price<input required type="number" min="0" max="999999999999.99" step="0.01" value={line.unit_price} onChange={event => changeLine(index, 'unit_price', event.target.value)} /></label>
          </div>)}
        </fieldset>}
        <details className="invoice-optional">
          <summary>Optional billing details</summary>
          <div className="form-grid">
            {!lines.length && <div className="audit-span">{optionalText('Service description', 'service_description', 300)}</div>}
            <label className="audit-span">Client address<textarea rows={2} maxLength={1000} value={values.client_address} onChange={event => change('client_address', event.target.value)} /></label>
            {optionalText('Client tax ID', 'client_tax_id', 100)}
            <label>Linked project<select value={values.project_id} onChange={event => change('project_id', event.target.value)}>
              <option value="">No linked project</option>
              {values.project_id && !projects?.some(item => item.id === values.project_id) && <option value={values.project_id}>Current project</option>}
              {projects?.map(project => <option key={project.id} value={project.id}>{project.name} ({project.project_code})</option>)}
            </select></label>
            {projectError && <p className="form-error audit-span" role="alert">{projectError}</p>}
            {optionalText('Project reference on invoice', 'project_reference', 250)}
            <label>Due date<input type="date" min={values.issue_date || undefined} value={values.due_date} onChange={event => change('due_date', event.target.value)} /></label>
            {optionalText('Tax description', 'tax_label', 100)}
            <label>Tax amount ({values.currency})<input type="number" min="0" max="999999999999.99" step="0.01" value={values.tax_amount}
              onChange={event => change('tax_amount', event.target.value)} /></label>
            <label className="audit-span">Payment terms<textarea rows={2} maxLength={1500} value={values.payment_terms} onChange={event => change('payment_terms', event.target.value)} /></label>
          </div>
        </details>
        {original && <label>Correction reason<textarea required rows={2} maxLength={500} value={reason} onChange={event => setReason(event.target.value)} /></label>}
        {values.due_date && values.issue_date && values.due_date < values.issue_date && <p className="form-error" role="alert">The due date cannot precede the billing date.</p>}
        {Number(values.tax_amount) > 0 && !values.tax_label.trim() && <p className="form-error" role="alert">Enter a tax description for the tax amount.</p>}
        {failure && <p className="form-error" role="alert">{failure}</p>}
        <div className="dialog-actions"><Button type="submit" disabled={pending || !valid || !!original && !reason.trim()}>{pending ? 'Issuing…' : title}</Button></div>
      </form></section>
      <section className="panel invoice-preview" aria-label="Live invoice preview">
        <div className="audit-section-heading"><h2>Live preview</h2>
          {preview?.url && <a className="company-link" href={preview.url} target="_blank" rel="noopener noreferrer">Open PDF preview</a>}</div>
        {valid && preview?.url ? <iframe title="Invoice PDF preview" src={preview.url + '#toolbar=0&view=FitH'} />
          : <div className="invoice-preview-empty"><FileText size={24} aria-hidden="true" />
            <p role={preview?.error ? 'alert' : 'status'}>{valid ? preview?.error ?? 'Updating preview…' : 'Complete the required billing fields to see the PDF.'}</p></div>}
      </section>
    </div>
  </>;
}

export function InvoiceCreate() {
  return <InvoiceEditor />;
}

export function InvoiceCorrect() {
  const { invoiceId } = useParams();
  const { data, error } = useResource<Invoice>(`/invoices/${encodeURIComponent(invoiceId ?? '')}`);
  if (!data) return <ResourceMessage data={data} error={error} empty="Invoice unavailable." />;
  if (data.payment_status !== 'unpaid') return <section className="panel">
    <p className="resource-message">Only current unpaid invoices can be corrected.</p>
    <Link className="button button-secondary invoice-details-inset" to={`/bills/${data.id}`}>Back to invoice</Link>
  </section>;
  return <InvoiceEditor key={data.id} original={data} />;
}
