export type Balance = {
  id: string; assignment_id: string | null; person_id: string; person_name: string; assessor_login_id: string | null;
  project_id: string | null; project_name: string | null; currency: string; payable: string | null; paid: string;
  outstanding: string | null; payable_on: string | null; payment_date: string | null; payment_method: string | null;
  reference: string | null; status: 'paid' | 'partially_paid' | 'unpaid' | null;
};
export type BalancePage = { rows: Balance[]; total: number };
export type PaymentTransaction = {
  id: string; reference: string; amount: string; date: string; currency: string; status: string;
  payment_method: string | null; project_name: string | null;
};
export type Ledger = BalancePage & { person: { name: string; login_id: string | null };
  totals: Pick<Balance, 'currency' | 'payable' | 'paid' | 'outstanding'>[] };
export const PAYMENT_METHODS = { bank_transfer: 'Bank transfer', upi: 'UPI', cash: 'Cash', cheque: 'Cheque', other: 'Other' } as const;
export function paymentMethod(method: string | null) {
  return method ? PAYMENT_METHODS[method as keyof typeof PAYMENT_METHODS] ?? method : '—';
}
export const BALANCE_LABELS = { paid: 'Paid', partially_paid: 'Partially Paid', unpaid: 'Unpaid', unconfigured: 'Payable not set' } as const;
export const paidTransaction = (status: string) => ['paid', 'settled', 'completed'].includes(status.trim().toLowerCase());
