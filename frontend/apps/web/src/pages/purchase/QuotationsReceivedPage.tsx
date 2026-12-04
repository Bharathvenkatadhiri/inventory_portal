import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useState } from "react";

import { ErrorText, Field, Loading, Modal, Notice, PageHeader } from "../../components/ui";
import { quantity, rupees } from "../../lib/format";
import { useItems, useWarehouses } from "../inventory/InventoryLayout";
import { PdfButton } from "../../components/PdfButton";
import { QuoteList, QuotationView } from "../sales/QuotationsPage";
import { ReasonModal, StatusBadge } from "./PurchaseLayout";

/** Purchase > Quotations received: offers suppliers sent us on MakeSetu. */
export function QuotationsReceivedPage() {
  const list = useQuery({ queryKey: ["quotations-received"], queryFn: async () => unwrap(await api.GET("/api/v1/purchase/quotations-received")) });
  return (
    <div className="space-y-6">
      <PageHeader title="Quotations received" description="Quotations your suppliers sent you on MakeSetu. Accept or decline each one; once you accept, the supplier raises the order." />
      <QuoteList rows={list.data} loading={list.isLoading} error={list.error} partyLabel="Supplier" to="/purchase/quotations-received/$quotationId" />
    </div>
  );
}

export function QuotationReceivedPage() {
  const { quotationId } = useParams({ strict: false }) as { quotationId: string };
  const queryClient = useQueryClient();
  const key = ["quotations-received", quotationId];
  const quote = useQuery({
    queryKey: key,
    queryFn: async () => unwrap(await api.GET("/api/v1/purchase/quotations-received/{quotation_id}", { params: { path: { quotation_id: Number(quotationId) } } })),
  });
  const [declining, setDeclining] = useState(false);
  const [raising, setRaising] = useState(false);
  const respond = async (accepted: boolean, note: string) => {
    const q = unwrap(await api.POST("/api/v1/purchase/quotations-received/{quotation_id}/response", {
      params: { path: { quotation_id: Number(quotationId) } }, body: { accepted, note },
    }));
    queryClient.setQueryData(key, q);
    queryClient.invalidateQueries({ queryKey: ["quotations-received"], exact: true });
  };
  const accept = useMutation({ mutationFn: () => respond(true, "") });
  if (quote.isLoading) return <Loading />;
  if (quote.error || !quote.data) return <ErrorText error={quote.error} />;
  const q = quote.data;
  return (
    <div className="space-y-6">
      <PageHeader
        title={`${q.number} from ${q.seller.name}`}
        description={<span className="flex items-center gap-2"><StatusBadge status={q.status === "expired" ? "declined" : q.status} label={q.status_label} /><Link to="/purchase/quotations-received" className="btn-link">All quotations</Link></span>}
        actions={
          <div className="flex flex-wrap gap-2">
            <PdfButton url={`/api/v1/quotations/${q.id}/pdf`} />
            {q.actions.respond ? <button type="button" className="btn-secondary" onClick={() => setDeclining(true)}>Decline</button> : null}
            {q.actions.respond ? <button type="button" className="btn-secondary" disabled={accept.isPending} onClick={() => accept.mutate()}>Accept</button> : null}
            {q.actions.raise_po ? <button type="button" className="btn-primary" onClick={() => setRaising(true)}>Raise purchase order</button> : null}
          </div>
        }
      />
      {q.purchase_order_id ? (
        <Notice tone="green">You raised <Link to="/purchase/orders/$orderId" params={{ orderId: String(q.purchase_order_id) }} className="btn-link">{q.purchase_order_number}</Link> from this quotation. Issue it and {q.seller.name} gets it to accept.</Notice>
      ) : null}
      {q.expired ? <Notice tone="amber">This quotation's validity ran out on its own date. Ask the supplier for a revised one.</Notice> : null}
      <ErrorText error={accept.error} />
      <QuotationView q={q} seller={false} />
      {raising ? <RaisePo q={q} onClose={() => setRaising(false)} /> : null}
      {declining ? (
        <ReasonModal title="Decline the quotation" label="Why? The supplier sees this (price, delivery…)." button="Decline"
          onClose={() => setDeclining(false)} send={async (reason) => { await respond(false, reason); setDeclining(false); }} />
      ) : null}
    </div>
  );
}

/** Our draft PO from the quotation: their lines at their rates, each mapped to one of our items. */
function RaisePo({ q, onClose }: { q: Schemas["QuotationOut"]; onClose: () => void }) {
  const navigate = useNavigate();
  const items = useItems();
  const warehouses = useWarehouses();
  const stores = (warehouses.data?.warehouses ?? []).filter((w) => w.is_active);
  const mine = (items.data ?? []).filter((i) => i.is_active);
  const guess = (code: string, name: string, hsn: string) =>
    mine.find((i) => i.code === code)?.id ?? mine.find((i) => i.name.toLowerCase() === name.toLowerCase())?.id
      ?? mine.find((i) => hsn && i.hsn_code === hsn)?.id ?? null;
  const [picked, setPicked] = useState<Record<number, number | null>>({});
  const [shipTo, setShipTo] = useState<number | null>(null);
  const choice = (l: Schemas["QuoteLineOut"]) => (l.id in picked ? picked[l.id] : guess(l.item_code, l.item_name, l.hsn_code));
  const store = shipTo ?? stores.find((w) => w.is_default)?.id ?? stores[0]?.id ?? null;
  const raise = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/purchase/quotations-received/{quotation_id}/purchase-order", {
      params: { path: { quotation_id: q.id } },
      body: { ship_to_id: store!, lines: q.lines.map((l) => ({ quotation_line_id: l.id, item_id: choice(l) ?? 0 })) },
    })),
    onSuccess: (made) => navigate({ to: "/purchase/orders/$orderId", params: { orderId: String(made.purchase_order_id) } }),
  });
  const ready = store !== null && q.lines.every((l) => choice(l));
  return (
    <Modal wide title={`Raise a purchase order from ${q.number}`} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!ready || raise.isPending} onClick={() => raise.mutate()}>Draft the PO</button>
      </>
    }>
      <p className="text-sm text-gray-600">At the quoted rates. Choose which of your items each line is; it's saved as a draft for you to check and issue.</p>
      <Field label="Deliver to">
        {(id) => <select id={id} className="field-input" value={store ?? ""} onChange={(e) => setShipTo(Number(e.target.value))}>{stores.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select>}
      </Field>
      <table className="w-full">
        <thead className="border-b border-gray-100"><tr><th scope="col" className="table-head">Their line</th><th scope="col" className="table-head">Your item</th></tr></thead>
        <tbody className="divide-y divide-gray-100">
          {q.lines.map((l) => (
            <tr key={l.id}>
              <td className="table-cell text-sm">{quantity(l.quantity, l.unit)} {l.item_name} <span className="text-gray-500">{l.item_code}{l.hsn_code ? ` · HSN ${l.hsn_code}` : ""}</span><p className="text-xs text-gray-500">{rupees(l.rate)} + {Number(l.gst_rate)}% GST</p></td>
              <td className="table-cell">
                <select className="field-input" aria-label={`Your item for ${l.item_name}`} value={choice(l) ?? ""} onChange={(e) => setPicked({ ...picked, [l.id]: e.target.value ? Number(e.target.value) : null })}>
                  <option value="">Choose</option>
                  {mine.map((i) => <option key={i.id} value={i.id}>{i.code} · {i.name}</option>)}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <ErrorText error={raise.error} />
    </Modal>
  );
}
