export const INVOICE_STATUS = { unpaid: 'Unpaid', paid: 'Paid', superseded: 'Superseded', draft: 'Draft', void: 'Void' } as const;
export type InvoiceStatus = keyof typeof INVOICE_STATUS;
export type InvoiceSummary = {
  id: string; invoice_number: string; bill_to: string; issue_date: string; due_date: string | null; currency: string;
  payment_status: InvoiceStatus; total: string; replacement_id: string | null; replacement_number: string | null;
  revises_invoice_id: string | null; revises_number: string | null;
};
export type InvoiceLine = { line_number: number; description: string; quantity: string; unit_price: string; line_total: string };
export type Invoice = InvoiceSummary & {
  subtotal: string; items: InvoiceLine[]; client_address: string | null; client_tax_id: string | null;
  tax_amount: string; tax_label: string | null; project_id: string | null; project_reference: string | null;
  payment_terms: string | null; correction_reason: string | null; paid_on: string | null; payment_reference: string | null;
};
export type InvoiceFields = {
  bill_to: string; issue_date: string; amount: string; currency: string; client_address: string; client_tax_id: string;
  service_description: string; project_id: string; project_reference: string; tax_label: string; tax_amount: string;
  due_date: string; payment_terms: string;
};
export type ProjectOption = { id: string; name: string; project_code: string };
