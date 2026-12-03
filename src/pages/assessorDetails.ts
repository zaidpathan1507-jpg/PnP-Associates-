import type { User } from '../auth/Session';
import type { Surveillance } from './Records';

export type Balance = { currency: string; amount: string };
export type Assessor = User & { email: string; phone: string | null; active: boolean; registration_pending: boolean };
export type DirectoryEntry = Assessor & { total_zed_ids: number; full_completed: number; nc_count: number; last_activity: string | null; outstanding: Balance[] };
export type HistoryEntry = Surveillance & { project_id: string | null; project_name: string | null; screenshots: string[] };
export type AssignedProject = { id: string; project_code: string; name: string; client_name: string; status: string; assigned_at: string };
export type AssessorPayment = { id: string; reference: string; currency: string; amount: string; date: string; status: string };
export type Profile = { assessor: DirectoryEntry; totals: { total_zed_ids: number; completed_zed_ids: number; full_completed: number; nc_count: number }; locations: string[]; projects: AssignedProject[]; surveillance: HistoryEntry[]; payments: AssessorPayment[] };

const formatDay = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeZone: 'Asia/Kolkata' });
export const formatDate = (value: string | null) => value ? formatDay.format(new Date(value)) : '—';
export const formatMoney = ({ amount, currency }: Balance) => `${currency} ${amount}`;
export const showBalance = (balances: Balance[]) => balances.length ? balances.map(formatMoney).join(' · ') : 'None';
export const statusLabel = (status: string) => status.replaceAll('_', ' ');
