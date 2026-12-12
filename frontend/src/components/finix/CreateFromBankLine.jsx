// Create the sales invoice (money in) or purchase bill (money out) that a bank line belongs to, using the SAME
// full forms as the Sales and Purchase pages. When the document is saved, onCreated(kind, doc) lets the caller
// match the bank line to it, so the money is posted once and nothing is counted twice.
import React, { Suspense, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { format } from 'date-fns';
import api from '@/lib/api';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import PurchaseInvoiceForm from '@/components/purchase/InvoiceForm.jsx';
import { liveIssues, num, errorMessage } from '@/lib/purchase';
import { fetchPurchaseMasters } from '@/lib/companies';

const SalesInvoiceForm = React.lazy(() => import('@/pages/Invoicing.jsx').then((m) => ({ default: m.InvoiceForm })));

const isoDate = (d) => { try { return d ? format(new Date(d), 'yyyy-MM-dd') : format(new Date(), 'yyyy-MM-dd'); } catch { return format(new Date(), 'yyyy-MM-dd'); } };

export default function CreateFromBankLine({ txn, companyId, companies = [], isDark = false, onClose, onCreated }) {
  const open = !!txn;
  const isCredit = Number(txn?.credit || 0) > 0;
  const amount = Number(isCredit ? txn?.credit : txn?.debit) || 0;
  const [clients, setClients] = useState([]);
  const [leads, setLeads] = useState([]);
  const [masters, setMasters] = useState({ companies: [], clients: [] });

  useEffect(() => {
    if (!open) return;
    if (isCredit) {
      api.get('/clients', { params: { page: 1, page_size: 100 } }).then((r) => setClients(r.data || [])).catch(() => {});
      api.get('/leads').then((r) => setLeads(r.data || [])).catch(() => {});
    } else {
      fetchPurchaseMasters().then((m) => setMasters({ companies: m.companies || [], clients: m.clients || [] })).catch(() => {});
    }
  }, [open, isCredit]);

  // Sales prefill: one line for the bank amount with no GST added on top, so the invoice total equals the bank line.
  // Raise the GST rate on the line if the amount received already includes it.
  const salesPrefill = useMemo(() => (txn && isCredit ? {
    company_id: companyId || '',
    invoice_date: isoDate(txn.date),
    status: 'sent',
    gst_rate: 0,
    notes: `Bank receipt: ${txn.description || ''}`.trim(),
    items: [{ description: '', hsn_sac: '', quantity: 1, unit: 'service', unit_price: amount, discount_pct: 0, gst_rate: 0,
      taxable_value: 0, cgst_rate: 0, sgst_rate: 0, igst_rate: 0, cgst_amount: 0, sgst_amount: 0, igst_amount: 0, total_amount: 0, item_details: '' }],
  } : null), [txn?.id, isCredit, companyId, amount]); // eslint-disable-line react-hooks/exhaustive-deps

  const matchSale = async (doc) => {
    await onCreated?.('sale', doc);
  };

  if (!open) return null;

  if (isCredit) {
    return (
      <Suspense fallback={null}>
        <SalesInvoiceForm open onClose={onClose} editingInv={null} companies={companies} clients={clients} leads={leads}
          prefill={salesPrefill} onSaved={matchSale} onSuccess={() => {}} isDark={isDark} />
      </Suspense>
    );
  }
  return <BillDialog txn={txn} amount={amount} companyId={companyId} masters={masters} isDark={isDark} onClose={onClose} onCreated={onCreated} />;
}

function BillDialog({ txn, amount, companyId, masters, isDark, onClose, onCreated }) {
  const [form, setForm] = useState({
    company_id: companyId || '', client_id: '', supplier_name: '', supplier_gstin: '', buyer_name: '', buyer_gstin: '',
    invoice_no: '', invoice_date: isoDate(txn.date), due_date: '', taxable_amount: String(amount), cgst_amount: '', sgst_amount: '',
    igst_amount: '', cess_amount: '', total_gst: '', round_off: '', grand_total: String(amount),
  });
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const issues = useMemo(() => liveIssues(form), [form]);
  const hasMismatch = issues.some((i) => i.code === 'mismatch');
  const blockers = issues.filter((i) => i.severity === 'error' && i.code !== 'mismatch');

  const save = async () => {
    setBusy(true);
    try {
      const body = { ...form, client_id: form.client_id || null, client_name: form.supplier_name,
        taxable_amount: num(form.taxable_amount), total_gst: num(form.total_gst) || (num(form.cgst_amount) + num(form.sgst_amount) + num(form.igst_amount) + num(form.cess_amount)),
        grand_total: num(form.grand_total), cgst_amount: num(form.cgst_amount), sgst_amount: num(form.sgst_amount),
        igst_amount: num(form.igst_amount), cess_amount: num(form.cess_amount), round_off: num(form.round_off),
        raw_text_excerpt: `Created from bank line: ${txn.description || ''}`.slice(0, 200) };
      const { data } = await api.post('/purchase-invoices', body);
      toast.success('Purchase bill created');
      try { await onCreated?.('purchase', data?.purchase_invoice); } finally { onClose?.(); }
    } catch (err) {
      toast.error(errorMessage(err, 'Could not create the bill'));
    } finally { setBusy(false); }
  };

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose?.(); }}>
      <DialogContent className={`sm:max-w-3xl max-h-[92vh] overflow-y-auto rounded-none p-0 ${isDark ? 'bg-slate-900 text-slate-100' : 'bg-white text-slate-900'}`}>
        <DialogHeader className="px-5 py-4 text-white bg-gradient-to-r from-[#0d3b66] to-[#2a75b3]">
          <DialogTitle className="text-white">Create purchase bill</DialogTitle>
          <DialogDescription className="text-blue-100">For the payment of ₹{amount.toLocaleString('en-IN')} on {txn.date}. Saving also matches this bank line to the bill.</DialogDescription>
        </DialogHeader>
        <div className="px-5 pb-5 space-y-3">
          <PurchaseInvoiceForm form={form} onChange={(patch) => setForm((f) => ({ ...f, ...patch }))} companies={masters.companies}
            clients={masters.clients} issues={issues} showCurrency={false} isDark={isDark}
            onSwapParties={() => setForm((f) => ({ ...f, supplier_name: f.buyer_name, supplier_gstin: f.buyer_gstin, buyer_name: f.supplier_name, buyer_gstin: f.supplier_gstin }))} />
          {hasMismatch && (
            <label className="inline-flex items-center gap-2 text-xs text-amber-700">
              <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> I checked the document — the bill really adds up differently
            </label>
          )}
          {Math.abs(num(form.grand_total) - amount) > 0.01 && (
            <p className="text-xs text-amber-700" data-testid="bill-amount-differs">Bill total differs from the bank payment (₹{amount.toLocaleString('en-IN')}); the rest stays outstanding on the bill.</p>
          )}
          <div className="flex justify-end gap-2 pt-3 border-t">
            <Button variant="outline" className="rounded-none" onClick={onClose}>Cancel</Button>
            <Button className="rounded-none text-white bg-[#0d3b66]" disabled={busy || blockers.length > 0 || (hasMismatch && !ack)} onClick={save} data-testid="bill-create-and-match">
              {busy ? 'Saving…' : '✓ Create and match'}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
