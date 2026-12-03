import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight } from 'lucide-react';
import { useSession } from '../auth/Session';
import { Button, PageHeading } from '../components/ui';
import { PAGE_SIZE, useResource } from '../lib/resources';
import { PageControls, ResourceMessage } from './Records';

type Activity = { id: string; action: string; occurred_at: string; actor: string | null; actor_id: string | null; href: string | null; count: number | null; stage: string | null };

const LABELS: Record<string, string> = {
  'surveillance.ocr_confirmed': 'Screenshot uploaded and OCR record confirmed',
  'surveillance.created': 'Surveillance record and screenshot added',
  'surveillance.updated': 'Surveillance record edited',
  'surveillance.status_changed': 'Surveillance completion status changed',
  'surveillance.verification_changed': 'Surveillance verification changed',
  'surveillance.duplicate_screenshot': 'Identical screenshot blocked',
  'surveillance.duplicate_ids': 'Duplicate ZED IDs detected',
  'account.admin_created': 'Administrator account created',
  'account.admin_status_changed': 'Administrator account access changed',
  'account.operator_reset_issued': 'Operator issued a recovery link',
  'account.password_reset': 'Password reset and sessions revoked',
};
const formatTime = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' });
const labelFor = (action: string) => LABELS[action] ?? action.replace(/[._]/g, ' ').replace(/^./, letter => letter.toUpperCase());

export default function WorkspaceHistory({ duplicates = false }: { duplicates?: boolean }) {
  const admin = useSession().user?.role === 'administrator';
  const [kind, setKind] = useState('');
  const [page, setPage] = useState(0);
  const [retry, setRetry] = useState(0);
  const params = new URLSearchParams({ offset: String(page * PAGE_SIZE), limit: String(PAGE_SIZE + 1) });
  if (duplicates && kind) params.set('kind', kind);
  const { data, error } = useResource<Activity[]>(`/workspace/${duplicates ? 'duplicates' : 'activity'}?${params}`, retry);
  return <>
    <PageHeading eyebrow="WORKSPACE" title={duplicates ? 'Duplicate upload log' : 'Recent activity'}
      description={duplicates ? 'Review exact screenshot matches and repeated ZED IDs.' : admin ? 'Review recent changes across the workspace.' : 'Review recent changes to your account and records.'}
      action={admin && <Link className="button button-secondary" to={duplicates ? '/workspace/activity' : '/workspace/duplicates'}>
        {duplicates ? 'Recent activity' : 'Duplicate upload log'}<ArrowUpRight size={16} aria-hidden="true" />
      </Link>} />
    <section className="panel workspace-list">
      {duplicates && <label className="workspace-list-filter">Duplicate type
        <select value={kind} onChange={event => { setKind(event.target.value); setPage(0); }}>
          <option value="">All types</option><option value="screenshot">Identical screenshots</option><option value="ids">Duplicate ZED IDs</option>
        </select>
      </label>}
      <ResourceMessage data={data} error={error} empty={duplicates ? 'No duplicate upload events match this view.' : 'No recent activity.'} />
      {error && <Button variant="secondary" onClick={() => setRetry(value => value + 1)}>Retry</Button>}
      {!!data?.length && <ul className="workspace-timeline">
        {data.slice(0, PAGE_SIZE).map(event => <li key={event.id}>
          <div><strong>{event.href && !duplicates ? <Link to={event.href}>{labelFor(event.action)}</Link> : labelFor(event.action)}</strong>
            <small>{event.actor ? `${event.actor}${event.actor_id ? ` (${event.actor_id})` : ''}` : admin ? 'System' : 'Workspace activity'}
              {event.count !== null ? ` · ${event.count} ${event.count === 1 ? 'match' : 'matches'}` : ''}
              {event.stage ? ` · ${{ preview: 'During OCR review', save: 'During record save', upload: 'During screenshot upload' }[event.stage] ?? event.stage}` : ''}</small></div>
          <time dateTime={event.occurred_at}>{formatTime.format(new Date(event.occurred_at))}</time>
        </li>)}
      </ul>}
      <PageControls page={page} move={setPage} hasNext={(data?.length ?? 0) > PAGE_SIZE} />
    </section>
  </>;
}
