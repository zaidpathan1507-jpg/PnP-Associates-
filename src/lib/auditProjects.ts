export const PROJECT_STATUSES = { pending: 'Pending', in_progress: 'In Progress', completed: 'Completed', on_hold: 'On Hold' } as const;
export type ProjectStatus = keyof typeof PROJECT_STATUSES;
export type AuditProject = {
  id: string; project_code: string; name: string; client_name: string; project_type: string;
  description: string | null; location: string | null; start_date: string | null; end_date: string | null;
  status: ProjectStatus | 'cancelled'; payment_rate: string | null; total_amount: string | null; target_units: number | null;
};
export type ProjectPerson = { id: string; full_name: string; login_id?: string };
export type Assignment = { id: string; assessor_id: string | null; worker_id: string | null; login_id: string | null; full_name: string; assigned_at: string; status: string };
export type ProjectOptions = { project_types: string[]; assessors: ProjectPerson[]; workers: ProjectPerson[] };
export type Expense = { currency: string; expenses: string; paid: string; outstanding: string };
export type ProjectDetail = AuditProject & { assignments: Assignment[]; completed_units: number; expense_totals: Expense[] };
export type WorkEntry = { id: string; title: string; date: string; units: number; kind: 'zed' | 'external'; screenshot_id: string | null; has_evidence: boolean; full_name: string };
export type ManagedPayment = { id: string; payee: string; project_id: string | null; project_name: string | null; reference: string; date: string; amount: string; currency: string; status: string };
export const dateInIndia = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
export const projectStatusLabel = (status: AuditProject['status']) => status === 'cancelled' ? 'Cancelled' : PROJECT_STATUSES[status];
export const money = (value: string | null, currency = 'INR') => value === null ? '—' : new Intl.NumberFormat('en-IN', { style: 'currency', currency }).format(Number(value));
export const canSettle = (status: string) => ['unpaid', 'outstanding', 'pending', 'due', 'overdue'].includes(status.trim().toLowerCase());
export const errorText = (error: unknown) => error instanceof Error ? error.message : 'The request could not be completed.';
