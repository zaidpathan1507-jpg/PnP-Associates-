import { useState } from 'react';
import { FileImage, FolderKanban, Upload } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useSession } from '../auth/Session';
import { Badge, PageHeading } from '../components/ui';
import { apiPath } from '../lib/api';
import { projectStatusLabel } from '../lib/auditProjects';
import type { AuditProject } from '../lib/auditProjects';
import { formatAssignmentDate, formatWorkDate } from '../lib/assessorWorkspace';
import { useResource } from '../lib/resources';
import { formatUploadTime } from '../lib/zedDuplicates';
import { PageControls, ResourceMessage } from './Records';

const GALLERY_PAGE_SIZE = 12;
const PROJECT_PAGE_SIZE = 12;
type Screenshot = { id: string; uploaded_at: string | null; surveillance_date: string; records: { id: string; zed_id: string }[] };
type MyProject = Pick<AuditProject, 'id' | 'project_code' | 'name' | 'project_type' | 'client_name' | 'description' | 'location' | 'start_date' | 'end_date' | 'status'>
  & { assigned_at: string; assignment_status: string; completed_units: number };
type Profile = { full_name: string; login_id: string; email: string; phone: string | null; created_at: string | null };

function ScreenshotCard({ item }: { item: Screenshot }) {
  const [previewFailed, setPreviewFailed] = useState(false);
  const original = apiPath(`/screenshots/${item.id}`);
  const first = item.records[0]?.zed_id;
  return <article className="panel assessor-screenshot">
    <a className="assessor-thumb" href={original} target="_blank" rel="noopener noreferrer" aria-label={first ? `Open screenshot for ${first}` : 'Open original screenshot'}>
      {previewFailed ? <FileImage size={32} aria-hidden="true" />
        : <img src={original + '/thumbnail'} alt="" loading="lazy" decoding="async" width={420} height={300} onError={() => setPreviewFailed(true)} />}
    </a>
    <div className="assessor-screenshot-body">
      <p>{item.uploaded_at ? formatUploadTime(item.uploaded_at) : 'Record date · ' + formatWorkDate(item.surveillance_date)}</p>
      <div className="assessor-record-links">{item.records.slice(0, 3).map(record =>
        <Link className="company-link" key={record.id} to={`/zed-surveillance/${record.id}`}>{record.zed_id}</Link>)}</div>
      {item.records.length > 3 && <details className="assessor-more-records"><summary>{item.records.length - 3} more linked records</summary>
        <div className="assessor-record-links">{item.records.slice(3).map(record =>
          <Link className="company-link" key={record.id} to={`/zed-surveillance/${record.id}`}>{record.zed_id}</Link>)}</div>
      </details>}
      <a className="button button-secondary" href={original} target="_blank" rel="noopener noreferrer">Open screenshot</a>
    </div>
  </article>;
}

export function MyScreenshotsPage() {
  const [page, setPage] = useState(0);
  const { data, error } = useResource<Screenshot[]>(`/assessor/me/screenshots?offset=${page * GALLERY_PAGE_SIZE}&limit=${GALLERY_PAGE_SIZE + 1}`);
  return <>
    <PageHeading eyebrow="ASSESSOR WORKSPACE" title="My Screenshots" description="Open original screenshots and the ZED records saved with them."
      action={<Link to="/zed-surveillance/upload" className="button button-primary assessor-touch"><Upload size={17} aria-hidden="true" /> Upload screenshot</Link>} />
    <ResourceMessage data={data} error={error} empty="Your saved screenshots will appear here." />
    {!!data?.length && <div className="assessor-gallery">{data.slice(0, GALLERY_PAGE_SIZE).map(item => <ScreenshotCard key={item.id} item={item} />)}</div>}
    {data && <PageControls page={page} move={setPage} hasNext={data.length > GALLERY_PAGE_SIZE} />}
  </>;
}

export function MyProjectsPage() {
  const [page, setPage] = useState(0);
  const { data, error } = useResource<MyProject[]>(`/assessor/me/projects?offset=${page * PROJECT_PAGE_SIZE}&limit=${PROJECT_PAGE_SIZE + 1}`);
  return <>
    <PageHeading eyebrow="ASSESSOR WORKSPACE" title="Assigned Projects" description="Review your assignments, deadlines and completed work." />
    <ResourceMessage data={data} error={error} empty="No projects have been assigned to you yet." />
    {!!data?.length && <div className="assessor-projects">
      {data.slice(0, PROJECT_PAGE_SIZE).map(project => <article className="panel assessor-project" key={project.id}>
        <header><FolderKanban size={19} aria-hidden="true" /><span>{project.project_code}</span>
          <Badge tone={project.status === 'completed' ? 'green' : project.status === 'on_hold' ? 'amber' : 'neutral'}>{projectStatusLabel(project.status)}</Badge></header>
        <h2>{project.name}</h2>
        <p>{project.client_name} · {project.project_type}</p>
        {project.description && <p className="assessor-project-description">{project.description}</p>}
        <dl>
          <div><dt>Assigned on</dt><dd>{formatAssignmentDate(project.assigned_at)}</dd></div>
          <div><dt>Deadline</dt><dd>{project.end_date ? formatWorkDate(project.end_date) : '—'}</dd></div>
          {project.start_date && <div><dt>Start date</dt><dd>{formatWorkDate(project.start_date)}</dd></div>}
          {project.location && <div><dt>Location</dt><dd>{project.location}</dd></div>}
          <div><dt>My assignment</dt><dd className="assessor-project-status">{project.assignment_status.replaceAll('_', ' ')}</dd></div>
          <div><dt>My completed units</dt><dd>{project.completed_units.toLocaleString('en-IN')}</dd></div>
        </dl>
      </article>)}
    </div>}
    {data && <PageControls page={page} move={setPage} hasNext={data.length > PROJECT_PAGE_SIZE} />}
  </>;
}

export function MyAssessorProfilePage() {
  const { user } = useSession();
  const { data, error } = useResource<Profile>('/assessor/me/profile');
  const name = data?.full_name ?? user?.full_name;
  const loginId = data?.login_id ?? user?.login_id;
  return <>
    <PageHeading eyebrow="ASSESSOR WORKSPACE" title="My Profile" description="Your assessor account and contact details." />
    <section className="panel assessor-profile-card">
      <div className="assessor-profile-identity">
        <span className="avatar avatar-admin" aria-hidden="true">{name?.trim().split(/\s+/).slice(0, 2).map(word => word[0]).join('').toUpperCase()}</span>
        <div><h2>{name}</h2><p>Assessor ID {loginId}</p></div>
      </div>
      <ResourceMessage data={data} error={error} empty="Profile unavailable." />
      {data && <dl>
        <div><dt>Email</dt><dd>{data.email}</dd></div>
        <div><dt>Phone</dt><dd>{data.phone ?? 'Not provided'}</dd></div>
        {data.created_at && <div><dt>Account created</dt><dd>{formatUploadTime(data.created_at)}</dd></div>}
      </dl>}
    </section>
  </>;
}
