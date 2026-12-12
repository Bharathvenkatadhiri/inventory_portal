import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useMemo, useState } from "react";

import { Card, Empty, ErrorText, Field, Loading, Modal, Notice, PageHeader } from "../../components/ui";
import { day, quantity, rupees } from "../../lib/format";
import { useCan, useWritable } from "../../lib/session";
import { todayIso } from "../purchase/PurchaseLayout";
import { useSalesOrder } from "../sales/SalesLayout";

type Allocation = Schemas["AllocationOut"];
type OpenLine = Schemas["AllocatableLineOut"];

export type Filters = { supplier: string; bill: string; order: string; part: string; from: string; to: string };
const NO_FILTERS: Filters = { supplier: "", bill: "", order: "", part: "", from: "", to: "" };

/** The query for /purchase-allocations from the filters. */
export function allocationQuery(f: Filters) {
  return {
    supplier_id: f.supplier ? Number(f.supplier) : undefined,
    bill_id: f.bill ? Number(f.bill) : undefined,
    sales_order_id: f.order ? Number(f.order) : undefined,
    sales_order_line_id: f.part ? Number(f.part) : undefined,
    date_from: f.from || undefined,
    date_to: f.to || undefined,
  };
}

/** What's left on a bill line once `quantity` is allocated (an edit's own quantity counts as free). */
export function leftAfter(line: Pick<OpenLine, "quantity" | "allocated_quantity">, quantityWanted: number, ownQuantity = 0) {
  return Number(line.quantity) - (Number(line.allocated_quantity) - ownQuantity) - quantityWanted;
}

function useAllocatableLines(includeLineId?: number) {
  return useQuery({
    queryKey: ["allocatable-lines", includeLineId ?? null],
    queryFn: async () => unwrap(await api.GET("/api/v1/purchase-allocations/lines", { params: { query: { include_line_id: includeLineId } } })),
  });
}

function useOpenSalesOrders() {
  return useQuery({
    queryKey: ["sales-orders", "for-allocation"],
    queryFn: async () => unwrap(await api.GET("/api/v1/sales-orders")),
    select: (orders) => orders.filter((o) => !["draft", "cancelled"].includes(o.status)),
  });
}

/** Purchase allocation: direct material on suppliers' bills, traced to the sales order parts it was bought for. */
export function AllocationsPage() {
  const search = useSearch({ strict: false }) as { line?: number; sales_order?: number };
  const navigate = useNavigate();
  const can = useCan();
  const writable = useWritable();
  const manage = writable && can("purchase_bill.create");
  const [filters, setFilters] = useState<Filters>({ ...NO_FILTERS, order: search.sales_order ? String(search.sales_order) : "" });
  const [editing, setEditing] = useState<Allocation | "new" | null>(search.line ? "new" : null);
  const set = (patch: Partial<Filters>) => setFilters((f) => ({ ...f, ...patch }));

  const rows = useQuery({
    queryKey: ["purchase-allocations", filters],
    queryFn: async () => unwrap(await api.GET("/api/v1/purchase-allocations", { params: { query: allocationQuery(filters) } })),
  });
  const all = useQuery({
    queryKey: ["purchase-allocations", NO_FILTERS],
    queryFn: async () => unwrap(await api.GET("/api/v1/purchase-allocations", { params: { query: {} } })),
  });
  const open = useAllocatableLines();
  const orders = useOpenSalesOrders();
  const order = useSalesOrder(filters.order || "0", !!filters.order);

  // Filter choices come from what's allocated and what's left to allocate.
  const suppliers = useMemo(() => {
    const seen = new Map<number, string>();
    for (const r of [...(all.data ?? []), ...(open.data ?? [])]) seen.set(r.supplier.id, r.supplier.name);
    return [...seen].sort((a, b) => a[1].localeCompare(b[1]));
  }, [all.data, open.data]);
  const bills = useMemo(() => {
    const seen = new Map<number, string>();
    for (const r of [...(all.data ?? []), ...(open.data ?? [])]) {
      if (!filters.supplier || r.supplier.id === Number(filters.supplier)) seen.set(r.bill_id, `${r.bill_number} · ${r.supplier_invoice_number}`);
    }
    return [...seen];
  }, [all.data, open.data, filters.supplier]);

  const list = rows.data ?? [];
  const totalQuantity = list.reduce((s, r) => s + Number(r.quantity), 0);
  const totalValue = list.reduce((s, r) => s + Number(r.value), 0);
  const close = () => {
    setEditing(null);
    if (search.line) navigate({ to: "/purchase-allocation", search: {} });
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Purchase allocation"
        description="Direct material on suppliers' bills, traced to the sales order parts it was bought for. A bill line can be split across parts; together they can't exceed its quantity."
        actions={manage ? <button type="button" className="btn-primary" onClick={() => setEditing("new")}>Allocate material</button> : null} />

      {(open.data ?? []).length ? (
        <Notice tone="amber">
          {open.data!.length} bill line{open.data!.length === 1 ? " has" : "s have"} material left to allocate:{" "}
          {open.data!.slice(0, 3).map((l) => `${l.item_name} ${quantity(l.unallocated_quantity, l.unit)} on ${l.bill_number}`).join("; ")}
          {open.data!.length > 3 ? "…" : "."}
        </Notice>
      ) : null}

      <div className="flex flex-wrap items-end gap-3">
        <Field label="Supplier">
          {(id) => (
            <select id={id} className="field-input" value={filters.supplier} onChange={(e) => set({ supplier: e.target.value, bill: "" })}>
              <option value="">All suppliers</option>
              {suppliers.map(([sid, name]) => <option key={sid} value={sid}>{name}</option>)}
            </select>
          )}
        </Field>
        <Field label="Bill">
          {(id) => (
            <select id={id} className="field-input" value={filters.bill} onChange={(e) => set({ bill: e.target.value })}>
              <option value="">All bills</option>
              {bills.map(([bid, label]) => <option key={bid} value={bid}>{label}</option>)}
            </select>
          )}
        </Field>
        <Field label="Sales order">
          {(id) => (
            <select id={id} className="field-input" value={filters.order} onChange={(e) => set({ order: e.target.value, part: "" })}>
              <option value="">All sales orders</option>
              {(orders.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.number}{o.customer_po_number ? ` · ${o.customer_po_number}` : ""}</option>)}
            </select>
          )}
        </Field>
        <Field label="SO part">
          {(id) => (
            <select id={id} className="field-input" value={filters.part} disabled={!filters.order} onChange={(e) => set({ part: e.target.value })}>
              <option value="">{filters.order ? "All parts" : "Choose a sales order"}</option>
              {(order.data?.lines ?? []).map((l) => <option key={l.id} value={l.id}>{l.item_code} · {l.item_name}</option>)}
            </select>
          )}
        </Field>
        <Field label="From">{(id) => <input id={id} type="date" className="field-input" value={filters.from} onChange={(e) => set({ from: e.target.value })} />}</Field>
        <Field label="To">{(id) => <input id={id} type="date" className="field-input" value={filters.to} onChange={(e) => set({ to: e.target.value })} />}</Field>
        <button type="button" className="btn-secondary" onClick={() => setFilters(NO_FILTERS)}>Clear</button>
      </div>

      <Card className="overflow-x-auto p-0">
        {rows.isLoading ? <Loading /> : rows.error ? <div className="p-5"><ErrorText error={rows.error} /></div> : list.length === 0 ? (
          <div className="p-5"><Empty title={Object.values(filters).some(Boolean) ? "No allocations match" : "Nothing allocated yet"}>
            Post a bill with Direct lines, then allocate its material to sales order parts.
          </Empty></div>
        ) : (
          <table className="w-full min-w-[1000px]">
            <thead className="border-b border-gray-100">
              <tr>
                <th scope="col" className="table-head">Date</th>
                <th scope="col" className="table-head">Bill · supplier</th>
                <th scope="col" className="table-head">Item</th>
                <th scope="col" className="table-head">Sales order</th>
                <th scope="col" className="table-head">SO part</th>
                <th scope="col" className="table-head text-right">Quantity</th>
                <th scope="col" className="table-head text-right">Value</th>
                <th scope="col" className="table-head"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {list.map((r) => (
                <tr key={r.id}>
                  <td className="table-cell text-sm">{day(r.allocated_on)}</td>
                  <td className="table-cell text-sm">
                    <Link to="/purchase/bills" search={{ bill: r.bill_id }} className="font-semibold text-navy-900 hover:underline">{r.bill_number}</Link>
                    <p className="text-xs text-gray-500">{r.supplier.name} · {r.supplier_invoice_number}</p>
                  </td>
                  <td className="table-cell text-sm">{r.item_name}<p className="text-xs text-gray-500">{r.item_code} · {rupees(r.rate)}/{r.unit}</p></td>
                  <td className="table-cell text-sm">
                    <Link to="/sales/orders/$orderId" params={{ orderId: String(r.sales_order_id) }} className="font-semibold text-navy-900 hover:underline">{r.sales_order_number}</Link>
                    <p className="text-xs text-gray-500">{r.customer}{r.customer_po_number ? ` · ${r.customer_po_number}` : ""}</p>
                  </td>
                  <td className="table-cell text-sm">{r.part_name}<p className="text-xs text-gray-500">{r.part_code}</p></td>
                  <td className="table-cell text-right text-sm">{quantity(r.quantity, r.unit)}</td>
                  <td className="table-cell text-right text-sm">{rupees(r.value)}</td>
                  <td className="table-cell text-right text-sm">
                    {manage ? <button type="button" className="btn-link" onClick={() => setEditing(r)}>Edit</button> : null}
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot className="border-t border-gray-200">
              <tr>
                <th scope="row" colSpan={5} className="table-cell text-left text-sm">Total ({list.length})</th>
                <td className="table-cell text-right text-sm font-semibold">{quantity(totalQuantity)}</td>
                <td className="table-cell text-right text-sm font-semibold">{rupees(totalValue)}</td>
                <td />
              </tr>
            </tfoot>
          </table>
        )}
      </Card>

      {editing ? <AllocationForm allocation={editing === "new" ? null : editing} lineId={search.line} onClose={close} /> : null}
    </div>
  );
}

function AllocationForm({ allocation, lineId, onClose }: { allocation: Allocation | null; lineId?: number; onClose: () => void }) {
  const queryClient = useQueryClient();
  const lines = useAllocatableLines(allocation?.bill_line_id ?? lineId);
  const orders = useOpenSalesOrders();
  const [billLineId, setBillLineId] = useState<number | null>(allocation?.bill_line_id ?? lineId ?? null);
  const [orderId, setOrderId] = useState<number | null>(allocation?.sales_order_id ?? null);
  const [partId, setPartId] = useState<number | null>(allocation?.sales_order_line_id ?? null);
  const [qty, setQty] = useState(allocation ? String(Number(allocation.quantity)) : "");
  const [date, setDate] = useState(allocation?.allocated_on ?? todayIso());
  const order = useSalesOrder(orderId ?? 0, orderId !== null);

  const line = (lines.data ?? []).find((l) => l.id === billLineId);
  const own = allocation && allocation.bill_line_id === billLineId ? Number(allocation.quantity) : 0;
  const wanted = Number(qty) || 0;
  const left = line ? leftAfter(line, wanted, own) : 0;
  const value = line ? wanted * Number(line.rate) : 0;
  const ready = !!line && orderId !== null && partId !== null && wanted > 0 && left >= 0;

  const refresh = () => {
    for (const key of ["purchase-allocations", "allocatable-lines", "purchase-bills", "sales-order"]) queryClient.invalidateQueries({ queryKey: [key] });
  };
  const save = useMutation({
    mutationFn: async () => {
      const body = { bill_line_id: billLineId!, sales_order_id: orderId!, sales_order_line_id: partId!, quantity: qty, allocated_on: date, notes: "" };
      return allocation
        ? unwrap(await api.PUT("/api/v1/purchase-allocations/{allocation_id}", { params: { path: { allocation_id: allocation.id } }, body }))
        : unwrap(await api.POST("/api/v1/purchase-allocations", { body }));
    },
    onSuccess: () => { refresh(); onClose(); },
  });
  const remove = useMutation({
    mutationFn: async () => unwrap(await api.DELETE("/api/v1/purchase-allocations/{allocation_id}", { params: { path: { allocation_id: allocation!.id } } })),
    onSuccess: () => { refresh(); onClose(); },
  });

  return (
    <Modal wide title={allocation ? "Change allocation" : "Allocate material"} onClose={onClose} footer={
      <>
        {allocation ? <button type="button" className="btn-danger mr-auto" disabled={remove.isPending}
          onClick={() => { if (window.confirm("Remove this allocation? Its quantity goes back to the bill line.")) remove.mutate(); }}>Remove</button> : null}
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!ready || save.isPending} onClick={() => save.mutate()}>{allocation ? "Save" : "Allocate"}</button>
      </>
    }>
      {lines.isLoading || orders.isLoading ? <Loading /> : (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <Field label="Bill line" hint="Direct lines on posted bills with material left to allocate.">
              {(id) => (
                <select id={id} className="field-input" value={billLineId ?? ""} onChange={(e) => setBillLineId(e.target.value ? Number(e.target.value) : null)}>
                  <option value="">Choose a bill line</option>
                  {(lines.data ?? []).map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.bill_number} · {l.supplier.name} · {l.item_name} · {quantity(l.unallocated_quantity, l.unit)} left of {quantity(l.quantity)} @ {rupees(l.rate)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            {(lines.data ?? []).length === 0 ? <p className="mt-1 text-sm text-gray-500">No Direct bill lines have material left to allocate.</p> : null}
          </div>
          <Field label="Allocated item" hint="From the bill line.">
            {(id) => <input id={id} className="field-input bg-gray-50" readOnly value={line ? `${line.item_code} · ${line.item_name}` : ""} />}
          </Field>
          <Field label="Date">{(id) => <input id={id} type="date" className="field-input" value={date} max={todayIso()} onChange={(e) => setDate(e.target.value)} />}</Field>
          <Field label="Sales order">
            {(id) => (
              <select id={id} className="field-input" value={orderId ?? ""} onChange={(e) => { setOrderId(e.target.value ? Number(e.target.value) : null); setPartId(null); }}>
                <option value="">Choose a sales order</option>
                {(orders.data ?? []).map((o) => <option key={o.id} value={o.id}>{o.number} · {o.customer.name}{o.customer_po_number ? ` · ${o.customer_po_number}` : ""}</option>)}
              </select>
            )}
          </Field>
          <Field label="SO part">
            {(id) => (
              <select id={id} className="field-input" value={partId ?? ""} disabled={orderId === null} onChange={(e) => setPartId(e.target.value ? Number(e.target.value) : null)}>
                <option value="">{orderId === null ? "Choose a sales order first" : "Choose a part"}</option>
                {(order.data?.lines ?? []).map((l) => <option key={l.id} value={l.id}>{l.item_code} · {l.item_name} ({quantity(l.quantity, l.unit)})</option>)}
              </select>
            )}
          </Field>
          <Field label={`Quantity${line ? ` (${line.unit})` : ""}`}>
            {(id) => <input id={id} className="field-input" inputMode="decimal" value={qty} onChange={(e) => setQty(e.target.value)} aria-invalid={left < 0 || undefined} />}
          </Field>
          <Field label="Value" hint="Quantity × the bill line's rate.">
            {(id) => <input id={id} className="field-input bg-gray-50" readOnly value={line ? rupees(value) : ""} />}
          </Field>
          {line ? (
            <div className="sm:col-span-2">
              {left < 0
                ? <Notice tone="red">Only {quantity(leftAfter(line, 0, own), line.unit)} of {line.item_name} on {line.bill_number} is left to allocate.</Notice>
                : <p className="text-sm text-gray-600">After this, {quantity(left, line.unit)} of {quantity(line.quantity, line.unit)} stays to allocate.</p>}
            </div>
          ) : null}
        </div>
      )}
      <ErrorText error={save.error ?? remove.error} />
    </Modal>
  );
}
