import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { Fragment, useEffect, useState } from "react";

import { PartLookup } from "../../components/PartLookup";
import { Card, Empty, ErrorText, Field, Loading, Notice, PageHeader } from "../../components/ui";
import { quantity, rupees } from "../../lib/format";
import { useInventoryOptions, useItems } from "../inventory/InventoryLayout";
import { todayIso, useOrder } from "./PurchaseLayout";

type Bill = Schemas["BillOut"];
type LineType = "direct" | "overhead" | "asset";

export const LINE_TYPES: { value: LineType; label: string; hint: string }[] = [
  { value: "direct", label: "Direct", hint: "Material for your sales orders: pick its Part master item; allocate it under Purchase allocation." },
  { value: "overhead", label: "Overhead", hint: "Freight, power, consumables and the like. Kept for overhead allocation later." },
  { value: "asset", label: "Asset", hint: "Machines, tools and equipment. Kept for the asset register later." },
];

export type BillLine = {
  key: number;
  order_line_id: number | null;
  line_type: LineType | "";
  item_id: number | null;
  description: string;
  unit: string;
  quantity: string;
  rate: string;
  gst_rate: string;
  // From the order: what can still be billed, shown as a guide.
  open: number | null;
};

let nextKey = 1;
export const blankBillLine = (): BillLine => ({
  key: nextKey++, order_line_id: null, line_type: "direct", item_id: null, description: "", unit: "NOS", quantity: "", rate: "", gst_rate: "18", open: null,
});

/** Why a bill line can't be saved yet, or null when it's fine. */
export function billLineProblem(l: BillLine): string | null {
  if (!l.line_type) return "Choose the line type.";
  if (l.line_type === "direct" && l.item_id === null) return "A Direct line needs a Part master item.";
  if (l.item_id === null && !l.description.trim()) return "Describe what was bought.";
  if (!(Number(l.quantity) > 0)) return "Enter the quantity.";
  if (l.rate.trim() === "" || Number.isNaN(Number(l.rate))) return "Enter the rate.";
  if (l.gst_rate.trim() === "") return "Enter the GST rate.";
  return null;
}

/** Lines pre-filled from a purchase order: what's still to bill on each, at the order's rate. */
export function linesFromOrder(order: Schemas["OrderOut"]): BillLine[] {
  return order.lines.filter((l) => Number(l.billable_quantity) > 0).map((l) => ({
    key: nextKey++, order_line_id: l.id, line_type: "direct", item_id: l.item_id ?? null,
    description: l.item_id ? l.description : l.item_name, unit: l.unit, quantity: String(Number(l.billable_quantity)),
    rate: String(Number(l.rate)), gst_rate: String(Number(l.gst_rate)), open: Number(l.billable_quantity),
  }));
}

/** New bill (/purchase/bills/new, ?order=ID pre-fills from a purchase order) or a draft (/purchase/bills/:id/edit). */
export function BillEditor() {
  const { billId } = useParams({ strict: false }) as { billId?: string };
  const bill = useQuery({
    queryKey: ["purchase-bill", billId], enabled: !!billId,
    queryFn: async () => unwrap(await api.GET("/api/v1/purchase-bills/{bill_id}", { params: { path: { bill_id: Number(billId) } } })),
  });
  if (billId && bill.isLoading) return <Loading />;
  if (billId && bill.error) return <ErrorText error={bill.error} />;
  if (billId && bill.data && !bill.data.actions.edit) {
    return <Empty title="This bill can't be changed">Only a draft can be edited. <Link to="/purchase/bills" search={{ bill: Number(billId) }} className="btn-link">Back to the bill</Link></Empty>;
  }
  return <BillForm bill={billId ? bill.data ?? null : null} />;
}

function BillForm({ bill }: { bill: Bill | null }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const search = useSearch({ strict: false }) as { order?: number };
  const suppliers = useQuery({ queryKey: ["purchase-suppliers"], queryFn: async () => unwrap(await api.GET("/api/v1/purchase/suppliers")) });
  const items = useItems();
  const options = useInventoryOptions();
  const activeItems = (items.data ?? []).filter((i) => i.is_active || bill?.lines.some((l) => l.item_id === i.id));

  const [orderId, setOrderId] = useState<number | null>(bill ? bill.order_id ?? null : search.order ?? null);
  const [supplierId, setSupplierId] = useState<number | null>(bill?.supplier.id ?? null);
  const [number, setNumber] = useState(bill?.supplier_invoice_number ?? "");
  const [date, setDate] = useState(bill?.invoice_date ?? todayIso());
  const [notes, setNotes] = useState(bill?.notes ?? "");
  const [lines, setLines] = useState<BillLine[]>(bill ? bill.lines.map((l) => ({
    key: nextKey++, order_line_id: l.order_line_id ?? null, line_type: l.line_type as LineType, item_id: l.item_id ?? null,
    description: l.description, unit: l.unit, quantity: String(Number(l.quantity)), rate: String(Number(l.rate)),
    gst_rate: String(Number(l.gst_rate)), open: null,
  })) : [blankBillLine()]);
  const [prefilledFrom, setPrefilledFrom] = useState<number | null>(bill?.order_id ?? null);

  // Issued orders of the chosen supplier with something still to bill.
  const orders = useQuery({
    queryKey: ["purchase-orders", "billable", supplierId],
    enabled: supplierId !== null,
    queryFn: async () => unwrap(await api.GET("/api/v1/purchase-orders", { params: { query: { status: "" } } })),
  });
  const billableOrders = (orders.data ?? []).filter((o) => o.supplier.id === supplierId
    && ["issued", "partially_received", "received", "partially_billed", "closed"].includes(o.status));
  const order = useOrder(orderId ?? 0, orderId !== null);

  // Choosing a purchase order sets the supplier and pre-fills its open lines (still editable).
  useEffect(() => {
    if (!order.data || prefilledFrom === order.data.id) return;
    setSupplierId(order.data.supplier.id);
    setLines(linesFromOrder(order.data).length ? linesFromOrder(order.data) : [blankBillLine()]);
    setPrefilledFrom(order.data.id);
  }, [order.data, prefilledFrom]);

  const setLine = (key: number, patch: Partial<BillLine>) => setLines((all) => all.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  const pickItem = (key: number, itemId: number | null) => {
    const item = activeItems.find((i) => i.id === itemId);
    const line = lines.find((l) => l.key === key);
    setLine(key, {
      item_id: itemId, unit: item?.unit ?? line?.unit ?? "NOS",
      ...(line?.order_line_id ? {} : {
        rate: line?.rate || (item?.purchase_price != null ? String(Number(item.purchase_price)) : ""),
        gst_rate: item ? String(Number(item.gst_rate)) : line?.gst_rate ?? "",
      }),
    });
  };
  const taxable = lines.reduce((sum, l) => sum + (Number(l.quantity) || 0) * (Number(l.rate) || 0), 0);
  const tax = lines.reduce((sum, l) => sum + ((Number(l.quantity) || 0) * (Number(l.rate) || 0) * (Number(l.gst_rate) || 0)) / 100, 0);
  const problems = lines.map(billLineProblem);

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        order_id: orderId, supplier_id: supplierId, supplier_invoice_number: number, invoice_date: date, notes,
        lines: lines.map((l) => ({
          order_line_id: l.order_line_id, line_type: l.line_type, item_id: l.item_id, description: l.description,
          unit: l.unit, quantity: l.quantity, rate: l.rate, gst_rate: l.gst_rate,
        })),
      };
      return bill
        ? unwrap(await api.PUT("/api/v1/purchase-bills/{bill_id}", { params: { path: { bill_id: bill.id } }, body }))
        : unwrap(await api.POST("/api/v1/purchase-bills", { body }));
    },
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: ["purchase-bills"] });
      queryClient.invalidateQueries({ queryKey: ["purchase-order"] });
      navigate({ to: "/purchase/bills", search: { bill: saved.id } });
    },
  });

  if (suppliers.isLoading || items.isLoading || options.isLoading) return <Loading />;
  if ((suppliers.data ?? []).length === 0) {
    return <Empty title="No suppliers yet">Add a supplier under Partners first. <Link to="/partners" className="btn-link">Go to Partners</Link></Empty>;
  }
  const units = options.data?.units ?? [];
  const ready = supplierId !== null && number.trim() !== "" && date !== "" && lines.length > 0 && problems.every((p) => p === null);

  return (
    <div className="space-y-6">
      <PageHeader title={bill ? `Edit ${bill.number}` : "Enter a bill"}
        description="The supplier's invoice, entered by hand. Link a purchase order to pre-fill its lines, or enter the lines yourself. Saved as a draft; post it from the bill." />
      <Card>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Supplier">
            {(id) => (
              <select id={id} className="field-input" value={supplierId ?? ""} disabled={orderId !== null} onChange={(e) => setSupplierId(e.target.value ? Number(e.target.value) : null)}>
                <option value="">Choose a supplier</option>
                {(suppliers.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}{s.gstin ? ` · ${s.gstin}` : ""}</option>)}
              </select>
            )}
          </Field>
          <Field label="Purchase order (optional)" hint="Pre-fills the lines it still has to bill.">
            {(id) => (
              <select id={id} className="field-input" value={orderId ?? ""} disabled={supplierId === null && orderId === null}
                onChange={(e) => {
                  const next = e.target.value ? Number(e.target.value) : null;
                  setOrderId(next);
                  if (next === null) { setPrefilledFrom(null); setLines([blankBillLine()]); }
                }}>
                <option value="">No purchase order</option>
                {orderId !== null && !billableOrders.some((o) => o.id === orderId) && order.data
                  ? <option value={orderId}>{order.data.number}</option> : null}
                {billableOrders.map((o) => <option key={o.id} value={o.id}>{o.number} · {rupees(o.total)}</option>)}
              </select>
            )}
          </Field>
          <div />
          <Field label="Bill number" hint="The number on the supplier's invoice.">
            {(id) => <input id={id} className="field-input" value={number} maxLength={30} onChange={(e) => setNumber(e.target.value)} />}
          </Field>
          <Field label="Bill date">{(id) => <input id={id} type="date" className="field-input" value={date} max={todayIso()} onChange={(e) => setDate(e.target.value)} />}</Field>
        </div>
      </Card>

      <Card title="Lines" description="Every line has a type. Direct lines are material for your sales orders and need a Part master item; Overhead and Asset lines just record what they are." className="overflow-visible">
        <table className="w-full min-w-[1040px]">
          <thead className="border-b border-gray-100">
            <tr>
              <th scope="col" className="table-head w-36">Line type</th>
              <th scope="col" className="table-head">Item</th>
              <th scope="col" className="table-head w-28">Quantity</th>
              <th scope="col" className="table-head w-24">Unit</th>
              <th scope="col" className="table-head w-28">Rate (₹)</th>
              <th scope="col" className="table-head w-20">GST %</th>
              <th scope="col" className="table-head w-32 text-right">Amount</th>
              <th scope="col" className="table-head w-10"><span className="sr-only">Remove</span></th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l, index) => {
              const problem = problems[index];
              const touched = l.quantity !== "" || l.item_id !== null || l.description !== "";
              return (
                <Fragment key={l.key}>
                  <tr className="border-t border-gray-100">
                    <td className="table-cell align-top">
                      <select className="field-input" aria-label={`Line type, line ${index + 1}`} value={l.line_type}
                        onChange={(e) => setLine(l.key, { line_type: e.target.value as LineType })}>
                        <option value="">Choose…</option>
                        {LINE_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                      </select>
                    </td>
                    <td className="table-cell align-top">
                      <PartLookup items={activeItems} value={l.item_id} label={`Item, line ${index + 1}`}
                        placeholder={l.line_type === "direct" ? "Search Part master (required)" : "Search Part master (optional)"}
                        invalid={touched && l.line_type === "direct" && l.item_id === null}
                        onChange={(itemId) => pickItem(l.key, itemId)} />
                      <input className="field-input mt-1 text-xs" aria-label={`Description, line ${index + 1}`}
                        placeholder={l.item_id === null ? "What was bought (e.g. Freight to Chennai)" : "Note (optional)"}
                        value={l.description} maxLength={200} onChange={(e) => setLine(l.key, { description: e.target.value })} />
                    </td>
                    <td className="table-cell align-top">
                      <input className="field-input" inputMode="decimal" aria-label={`Quantity, line ${index + 1}`} value={l.quantity} onChange={(e) => setLine(l.key, { quantity: e.target.value })} />
                      {l.open !== null ? <p className="mt-1 text-xs text-gray-500">{quantity(l.open)} to bill</p> : null}
                    </td>
                    <td className="table-cell align-top">
                      {l.item_id !== null || l.order_line_id !== null ? <span className="text-sm">{l.unit}</span> : (
                        <select className="field-input" aria-label={`Unit, line ${index + 1}`} value={l.unit} onChange={(e) => setLine(l.key, { unit: e.target.value })}>
                          {units.map((u) => <option key={u.value} value={u.value}>{u.value}</option>)}
                        </select>
                      )}
                    </td>
                    <td className="table-cell align-top"><input className="field-input" inputMode="decimal" aria-label={`Rate, line ${index + 1}`} value={l.rate} onChange={(e) => setLine(l.key, { rate: e.target.value })} /></td>
                    <td className="table-cell align-top"><input className="field-input" inputMode="decimal" aria-label={`GST rate, line ${index + 1}`} value={l.gst_rate} onChange={(e) => setLine(l.key, { gst_rate: e.target.value })} /></td>
                    <td className="table-cell text-right align-top text-sm">{rupees((Number(l.quantity) || 0) * (Number(l.rate) || 0))}</td>
                    <td className="table-cell align-top">
                      {lines.length > 1 ? <button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Remove line ${index + 1}`} onClick={() => setLines(lines.filter((x) => x.key !== l.key))}>✕</button> : null}
                    </td>
                  </tr>
                  {touched && problem ? (
                    <tr><td colSpan={8} className="px-4 pb-2 text-xs text-red-700">Line {index + 1}: {problem}</td></tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
        <button type="button" className="btn-link mt-3" onClick={() => setLines([...lines, blankBillLine()])}>+ Add a line</button>
        <dl className="ml-auto mt-4 w-full max-w-xs space-y-1 text-sm">
          <div className="flex justify-between"><dt className="text-gray-500">Taxable value</dt><dd>{rupees(taxable)}</dd></div>
          <div className="flex justify-between"><dt className="text-gray-500">GST</dt><dd>{rupees(tax)}</dd></div>
          <div className="flex justify-between border-t border-gray-200 pt-1 font-semibold"><dt>Total (before rounding)</dt><dd>{rupees(taxable + tax)}</dd></div>
        </dl>
      </Card>

      <Card>
        <Field label="Notes">{(id) => <textarea id={id} className="field-input" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />}</Field>
      </Card>

      {lines.some((l) => l.line_type === "direct") ? (
        <Notice>After the bill is posted, allocate its Direct lines to sales order parts under Purchase allocation.</Notice>
      ) : null}
      <ErrorText error={save.error} />
      <div className="flex justify-end gap-3">
        <Link to="/purchase/bills" search={bill ? { bill: bill.id } : {}} className="btn-secondary">Cancel</Link>
        <button type="button" className="btn-primary" disabled={!ready || save.isPending} onClick={() => save.mutate()}>Save draft</button>
      </div>
    </div>
  );
}
