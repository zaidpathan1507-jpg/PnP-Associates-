import { useState } from 'react';
import { Link } from 'react-router-dom';
import { PageHeading } from '../components/ui';
import { PAGE_SIZE, pageQuery, useResource } from '../lib/resources';
import { PageControls, ResourceMessage } from './Records';

type Activity = { id: string; actor: string | null; action: string; entity_type: string; entity_id: string; occurred_at: string;
  previous_status: string | null; new_status: string | null };

function RecordTable({ columns, rows }: { columns: string[]; rows: { id: string; cells: React.ReactNode[] }[] }) {
  return <div className="table-scroll"><table>
    <thead><tr>{columns.map(column => <th key={column}>{column}</th>)}</tr></thead>
    <tbody>{rows.map(row => <tr key={row.id}>{row.cells.map((cell, index) => <td key={columns[index]}>{cell}</td>)}</tr>)}</tbody>
  </table></div>;
}

function Directory<T>({ endpoint, title, description, empty, columns, rows }: {
  endpoint: string;
  title: string;
  description: string;
  empty: string;
  columns: string[];
  rows: (data: T) => { id: string; cells: React.ReactNode[] };
}) {
  const [page, setPage] = useState(0);
  const { data, error } = useResource<T[]>(`${endpoint}${pageQuery(page)}`);
  return <>
    <PageHeading eyebrow="ADMINISTRATION" title={title} description={description} />
    <section className="panel live-panel">
      <ResourceMessage data={data} error={error} empty={empty} />
      {!!data?.length && <RecordTable columns={columns} rows={data.slice(0, PAGE_SIZE).map(rows)} />}
      {data && <PageControls page={page} move={setPage} hasNext={data.length > PAGE_SIZE} />}
    </section>
  </>;
}

const statusLabel = (value: string) => value.replaceAll('_', ' ');
const activityLabels: Record<string, string> = {
  'assessor.created': 'Assessor created',
  'assessor.status_changed': 'Assessor status updated',
  'assessor.registration_requested': 'Account requested',
  'assessor.signed_up': 'Assessor signed up',
  'assessor.signup_activated': 'Existing signup activated',
  'assessor.signup_email_conflict': 'Signup has a shared email',
  'assessor.approved': 'Account approved',
  'assessor.rejected': 'Account request rejected',
  'assessor.updated': 'Assessor profile updated',
  'assessor.project_assigned': 'Audit project assigned',
  'assessor.record_project_updated': 'Surveillance project updated',
  'surveillance.created': 'Surveillance record added',
  'surveillance.updated': 'Surveillance details updated',
  'surveillance.status_changed': 'Surveillance status updated',
  'project.created': 'Audit project created',
  'project.status_changed': 'Project status updated',
  'project.assigned': 'Project team updated',
  'project.work_logged': 'Project work logged',
  'project.payment_recorded': 'Project payment recorded',
  'payment.settled': 'Payment marked paid',
  'payment.recorded': 'Payment recorded',
  'payment.corrected': 'Payment corrected',
  'payment.voided': 'Payment voided',
  'payment.payable_updated': 'Payable updated',
  'invoice.created': 'Bill generated',
  'invoice.correction_issued': 'Invoice correction issued',
  'invoice.superseded': 'Invoice superseded',
  'invoice.payment_updated': 'Invoice payment updated',
};

export function ActivityPage() {
  const displayStatus = (status: string | null) => status === 'nc' ? 'NC' : status === 'full' ? 'Full' : status ? statusLabel(status) : '—';
  return <Directory<Activity> endpoint="/activity" title="Activity log" description="Review recorded changes to the workspace."
    empty="No activity has been recorded." columns={['Date and time', 'User', 'Action', 'Record', 'Previous status', 'New status']}
    rows={entry => ({ id: entry.id, cells: [
      new Date(entry.occurred_at).toLocaleString(), entry.actor ?? 'System', activityLabels[entry.action] ?? entry.action,
      entry.entity_type === 'surveillance'
        ? <Link className="company-link" to={`/zed-surveillance/${entry.entity_id}`}>Surveillance record</Link> : entry.entity_type === 'invoice'
          ? <Link className="company-link" to={`/bills/${entry.entity_id}`}>Invoice</Link> : entry.entity_type,
      displayStatus(entry.previous_status), displayStatus(entry.new_status),
    ] })} />;
}
