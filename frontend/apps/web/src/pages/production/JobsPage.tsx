import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { Badge, Card, Empty, ErrorText, Field, Loading, Modal, PageHeader } from "../../components/ui";
import { day, quantity, rupees } from "../../lib/format";
import { useHidden } from "../../lib/options";
import { useCan, useWritable } from "../../lib/session";
import { useItems } from "../inventory/InventoryLayout";
import { ReasonModal, todayIso } from "../purchase/PurchaseLayout";

type Job = Schemas["JobOut"];
type Summary = Schemas["JobSummaryOut"];

export const STATUS_TONE: Record<string, "gray" | "amber" | "green" | "red" | "orange" | "navy"> = {
  open: "gray", in_progress: "amber", on_hold: "orange", ready_to_dispatch: "navy", completed: "green", cancelled: "red",
};
/** Project statuses a job can be set to (cancelling has its own action). */
export const JOB_STATUSES = [
  ["open", "Open"], ["in_progress", "In progress"], ["on_hold", "On hold"], ["ready_to_dispatch", "Ready to dispatch"], ["completed", "Completed"],
] as const;
const KINDS = [
  ["vendor", "Vendor work"], ["material", "Material"], ["labour", "Own labour"], ["asset", "Asset / tooling"], ["other", "Other"],
] as const;
const ALL_KINDS = [...KINDS, ["production", "Production"]] as const;

function refresh(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: ["jobs"] });
}

function percent(value: string | number | null | undefined) {
  return value == null ? "—" : `${Number(value).toFixed(1)}%`;
}

function marginTone(value: string | number | null | undefined): "green" | "amber" | "red" | "gray" {
  if (value == null) return "gray";
  const n = Number(value);
  return n < 0 ? "red" : n < 15 ? "amber" : "green";
}

/** Production > Jobs: customer orders as jobs, what they cost and the margin. */
export function JobsPage() {
  const can = useCan();
  const writable = useWritable();
  const manage = can("job.manage") && writable;
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<number | "new" | null>(null);
  const [fromOrder, setFromOrder] = useState(false);
  const jobs = useQuery({
    queryKey: ["jobs", status],
    queryFn: async () => unwrap(await api.GET("/api/v1/jobs", { params: { query: status ? { status } : {} } })),
  });
  const rows = jobs.data ?? [];
  const live = rows.filter((j) => j.status !== "cancelled");
  const totals = live.reduce((t, j) => ({ value: t.value + Number(j.value), cost: t.cost + Number(j.cost) }), { value: 0, cost: 0 });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Jobs"
        description="A customer's order as a job: what it's worth, what it has cost so far (vendors' work, material, your own labour, tooling, and bills against purchase orders raised for the job) and the margin. All before GST."
        actions={
          <div className="flex gap-2">
            <select className="field-input" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All jobs</option>
              {JOB_STATUSES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              <option value="cancelled">Cancelled</option>
            </select>
            <Link to="/production/job-report" className="btn-secondary">Profitability</Link>
            {manage ? <button type="button" className="btn-secondary" onClick={() => setFromOrder(true)}>From a sales order</button> : null}
            {manage ? <button type="button" className="btn-primary" onClick={() => setOpen("new")}>New job</button> : null}
          </div>
        }
      />
      {jobs.isLoading ? <Loading /> : jobs.error ? <ErrorText error={jobs.error} /> : rows.length === 0 ? (
        <Empty title="No jobs yet">Add a customer's order as a job, or import them from mfportal (python manage.py import_mfportal).</Empty>
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[820px]">
            <thead className="border-b border-gray-100">
              <tr>
                <th scope="col" className="table-head">Job</th>
                <th scope="col" className="table-head">Customer</th>
                <th scope="col" className="table-head">Due</th>
                <th scope="col" className="table-head text-right">Value</th>
                <th scope="col" className="table-head text-right">Cost so far</th>
                <th scope="col" className="table-head text-right">Margin</th>
                <th scope="col" className="table-head">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {rows.map((j: Summary) => (
                <tr key={j.id}>
                  <td className="table-cell text-sm">
                    <button type="button" className="font-semibold text-navy-900 hover:underline" onClick={() => setOpen(j.id)}>{j.number}</button>
                    <span className="block text-xs text-gray-500">{j.title}</span>
                  </td>
                  <td className="table-cell text-sm">{j.customer || "—"}{j.customer_po_number ? <span className="block text-xs text-gray-500">PO {j.customer_po_number}</span> : null}</td>
                  <td className="table-cell text-sm">{j.due_date ? day(j.due_date) : "—"}</td>
                  <td className="table-cell text-right text-sm">{rupees(j.value)}</td>
                  <td className="table-cell text-right text-sm">{rupees(j.cost)}</td>
                  <td className="table-cell text-right text-sm">{rupees(j.margin)} <Badge tone={marginTone(j.margin_percent)}>{percent(j.margin_percent)}</Badge></td>
                  <td className="table-cell"><Badge tone={STATUS_TONE[j.status] ?? "gray"}>{j.status_label}</Badge></td>
                </tr>
              ))}
            </tbody>
            <tfoot className="border-t border-gray-200 text-sm font-semibold">
              <tr>
                <td className="table-cell" colSpan={3}>Total ({live.length} not cancelled)</td>
                <td className="table-cell text-right">{rupees(totals.value)}</td>
                <td className="table-cell text-right">{rupees(totals.cost)}</td>
                <td className="table-cell text-right">{rupees(totals.value - totals.cost)}</td>
                <td className="table-cell" />
              </tr>
            </tfoot>
          </table>
        </Card>
      )}
      {fromOrder ? <SalesOrderPicker title="Job from a sales order" button="Make the job" onClose={() => setFromOrder(false)}
        send={async (salesOrderId) => {
          const job = unwrap(await api.POST("/api/v1/jobs/from-sales-order", { body: { sales_order_id: salesOrderId } }));
          setFromOrder(false); setOpen(job.id);
        }} /> : null}
      {open === "new" ? <JobForm job={null} onClose={() => setOpen(null)} onSaved={(j) => setOpen(j.id)} /> : null}
      {typeof open === "number" ? <JobModal jobId={open} manage={manage} onClose={() => setOpen(null)} /> : null}
    </div>
  );
}

type Line = { key: number; id?: number; item_id: number | null; description: string; quantity: string; unit_price: string; fulfilled_quantity: string; material_kg: string };
let nextKey = 1;
const blank = (): Line => ({ key: nextKey++, item_id: null, description: "", quantity: "", unit_price: "", fulfilled_quantity: "", material_kg: "" });

function JobForm({ job, onClose, onSaved }: { job: Job | null; onClose: () => void; onSaved: (job: Job) => void }) {
  const queryClient = useQueryClient();
  const customers = useQuery({ queryKey: ["sales-customers"], retry: false, queryFn: async () => unwrap(await api.GET("/api/v1/sales/customers")) });
  const items = useItems();
  const [form, setForm] = useState({
    title: job?.title ?? "", customer_id: job?.customer_id ? String(job.customer_id) : "", customer_po_number: job?.customer_po_number ?? "",
    order_date: job?.order_date ?? todayIso(), due_date: job?.due_date ?? "", status: job?.status ?? "open", notes: job?.notes ?? "",
  });
  const [lines, setLines] = useState<Line[]>(job?.lines.length ? job.lines.map((l) => ({
    key: nextKey++, id: l.id, item_id: l.item_id ?? null, description: l.description, quantity: String(Number(l.quantity)), unit_price: String(Number(l.unit_price)),
    fulfilled_quantity: Number(l.fulfilled_quantity) ? String(Number(l.fulfilled_quantity)) : "", material_kg: l.material_kg != null ? String(Number(l.material_kg)) : "",
  })) : [blank()]);
  const set = (f: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [f]: e.target.value });
  const setLine = (key: number, patch: Partial<Line>) => setLines(lines.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  const save = useMutation({
    mutationFn: async () => {
      const body = {
        ...form, customer_id: form.customer_id ? Number(form.customer_id) : null, due_date: form.due_date || null,
        lines: lines.filter((l) => l.item_id || l.description.trim()).map((l) => ({
          id: l.id ?? null, item_id: l.item_id, description: l.description, quantity: l.quantity || "0", unit_price: l.unit_price || "0",
          fulfilled_quantity: l.fulfilled_quantity || "0", material_kg: l.material_kg || null,
        })),
      };
      return job ? unwrap(await api.PUT("/api/v1/jobs/{job_id}", { params: { path: { job_id: job.id } }, body }))
        : unwrap(await api.POST("/api/v1/jobs", { body }));
    },
    onSuccess: (saved) => { refresh(queryClient); onSaved(saved); },
  });
  const active = (items.data ?? []).filter((i) => i.is_active);
  return (
    <Modal wide title={job ? `Edit ${job.number}` : "New job"} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!form.title.trim() || save.isPending} onClick={() => save.mutate()}>Save</button>
      </>
    }>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Title">{(id) => <input id={id} className="field-input" maxLength={200} placeholder="e.g. Gear shafts for Tejas" value={form.title} onChange={set("title")} />}</Field>
        <Field label="Customer">
          {(id) => (
            <select id={id} className="field-input" value={form.customer_id} onChange={set("customer_id")}>
              <option value="">Not set</option>
              {(customers.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          )}
        </Field>
        <Field label="Customer's PO number">{(id) => <input id={id} className="field-input" maxLength={80} value={form.customer_po_number} onChange={set("customer_po_number")} />}</Field>
        <Field label="Order date">{(id) => <input id={id} type="date" className="field-input" value={form.order_date} onChange={set("order_date")} />}</Field>
        <Field label="Due">{(id) => <input id={id} type="date" className="field-input" value={form.due_date} onChange={set("due_date")} />}</Field>
        {job ? (
          <Field label="Status">
            {(id) => (
              <select id={id} className="field-input" value={form.status} onChange={set("status")}>
                {JOB_STATUSES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            )}
          </Field>
        ) : null}
      </div>
      <fieldset>
        <legend className="text-sm font-semibold text-gray-700">Parts ordered</legend>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px]">
            <thead>
              <tr>
                <th scope="col" className="table-head">Part</th>
                <th scope="col" className="table-head w-24">Qty</th>
                <th scope="col" className="table-head w-28">Price (₹)</th>
                <th scope="col" className="table-head w-24">Delivered</th>
                <th scope="col" className="table-head w-24">Material kg</th>
                <th scope="col" className="table-head w-8"><span className="sr-only">Remove</span></th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l, i) => (
                <tr key={l.key}>
                  <td className="table-cell">
                    <select className="field-input" aria-label={`Item, line ${i + 1}`} value={l.item_id ?? ""} onChange={(e) => {
                      const item = active.find((x) => x.id === Number(e.target.value));
                      setLine(l.key, { item_id: item?.id ?? null, description: l.description || item?.name || "", unit_price: l.unit_price || (item?.sale_price != null ? String(Number(item.sale_price)) : "") });
                    }}>
                      <option value="">No item (describe it)</option>
                      {active.map((it) => <option key={it.id} value={it.id}>{it.code} · {it.name}</option>)}
                    </select>
                    <input className="field-input mt-1 text-xs" aria-label={`Description, line ${i + 1}`} placeholder="Description" maxLength={255} value={l.description} onChange={(e) => setLine(l.key, { description: e.target.value })} />
                  </td>
                  <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Quantity, line ${i + 1}`} value={l.quantity} onChange={(e) => setLine(l.key, { quantity: e.target.value })} /></td>
                  <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Price, line ${i + 1}`} value={l.unit_price} onChange={(e) => setLine(l.key, { unit_price: e.target.value })} /></td>
                  <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Delivered, line ${i + 1}`} value={l.fulfilled_quantity} onChange={(e) => setLine(l.key, { fulfilled_quantity: e.target.value })} /></td>
                  <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Material kg, line ${i + 1}`} value={l.material_kg} onChange={(e) => setLine(l.key, { material_kg: e.target.value })} /></td>
                  <td className="table-cell">{lines.length > 1 ? <button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Remove line ${i + 1}`} onClick={() => setLines(lines.filter((x) => x.key !== l.key))}>✕</button> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button type="button" className="btn-link mt-1" onClick={() => setLines([...lines, blank()])}>+ Add a part</button>
      </fieldset>
      <Field label="Notes">{(id) => <textarea id={id} className="field-input" rows={2} value={form.notes} onChange={set("notes")} />}</Field>
      <ErrorText error={save.error} />
    </Modal>
  );
}

export function JobModal({ jobId, manage, onClose }: { jobId: number; manage: boolean; onClose: () => void }) {
  const hidden = useHidden();
  const queryClient = useQueryClient();
  const job = useQuery({ queryKey: ["jobs", "one", jobId], queryFn: async () => unwrap(await api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId } } })) });
  const [editing, setEditing] = useState(false);
  const [costing, setCosting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [linking, setLinking] = useState(false);
  const unlink = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/jobs/{job_id}/sales-order", { params: { path: { job_id: jobId } }, body: { sales_order_id: null } })),
    onSuccess: () => refresh(queryClient),
  });
  const remove = useMutation({
    mutationFn: async (costId: number) => unwrap(await api.DELETE("/api/v1/jobs/{job_id}/costs/{cost_id}", { params: { path: { job_id: jobId, cost_id: costId } } })),
    onSuccess: () => refresh(queryClient),
  });
  const j = job.data;
  const live = manage && j && j.status !== "cancelled";
  return (
    <Modal wide title={j ? `${j.number} · ${j.title}` : "Job"} onClose={onClose} footer={
      <>
        {live ? <button type="button" className="btn-secondary mr-auto" onClick={() => setCancelling(true)}>Cancel job</button> : null}
        <button type="button" className="btn-secondary" onClick={onClose}>Close</button>
        {live ? <button type="button" className="btn-secondary" onClick={() => setEditing(true)}>Edit</button> : null}
        {live ? <button type="button" className="btn-primary" onClick={() => setCosting(true)}>Add a cost</button> : null}
      </>
    }>
      {job.isLoading ? <Loading /> : job.error ? <ErrorText error={job.error} /> : j ? (
        <div className="space-y-4">
          <p className="text-sm text-gray-600">
            <Badge tone={STATUS_TONE[j.status] ?? "gray"}>{j.status_label}</Badge>{" "}
            {j.customer ? `${j.customer} · ` : ""}{j.customer_po_number ? `their PO ${j.customer_po_number} · ` : ""}ordered {day(j.order_date)}{j.due_date ? ` · due ${day(j.due_date)}` : ""}
            {j.sales_order_number ? ` · sales order ${j.sales_order_number}` : ""}{j.source ? ` · ${j.source}` : ""}
            {live ? (j.sales_order_id
              ? <> <button type="button" className="btn-link" disabled={unlink.isPending} onClick={() => unlink.mutate()}>Unlink the sales order</button></>
              : <> <button type="button" className="btn-link" onClick={() => setLinking(true)}>Link a sales order</button></>) : null}
          </p>
          <ErrorText error={unlink.error} />
          <dl className="grid gap-3 sm:grid-cols-4">
            {[["Value", rupees(j.value)], ["Cost so far", rupees(j.cost)], ["Margin", `${rupees(j.margin)} (${percent(j.margin_percent)})`],
              [j.sales_order_id ? "Invoiced" : "Delivered", rupees(j.sales_order_id ? j.invoiced : j.delivered_value)]].map(([label, value]) => (
              <div key={label} className="rounded-lg border border-gray-100 p-3">
                <dt className="text-xs text-gray-500">{label}</dt><dd className="text-lg font-semibold">{value}</dd>
              </div>
            ))}
          </dl>
          <p className="text-xs text-gray-500">
            {ALL_KINDS.filter(([k]) => Number(j.costs_by_kind[k])).map(([k, label]) => `${label} ${rupees(j.costs_by_kind[k])}`).join(" · ") || "No costs yet"}
            {Number(j.production_hours) ? ` · ${Number(j.production_hours)} production hours` : ""}
          </p>

          <section>
            <h3 className="text-sm font-semibold text-gray-700">Parts</h3>
            {j.lines.length === 0 ? <p className="text-sm text-gray-500">None yet.</p> : (
              <ul className="divide-y divide-gray-100 text-sm">
                {j.lines.map((l) => (
                  <li key={l.id} className="flex justify-between gap-2 py-1">
                    <span>{l.item_code ? <span className="font-semibold">{l.item_code} </span> : null}{l.description}
                      <span className="block text-xs text-gray-500">{quantity(l.quantity)} × {rupees(l.unit_price)}{Number(l.fulfilled_quantity) ? ` · ${quantity(l.fulfilled_quantity)} delivered` : ""}{l.material_kg != null ? ` · ${quantity(l.material_kg, "kg")} material` : ""}</span>
                    </span>
                    <span>{rupees(l.value)}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {j.work_orders.length ? (
            <section>
              <h3 className="text-sm font-semibold text-gray-700">Production</h3>
              <ul className="divide-y divide-gray-100 text-sm">
                {j.work_orders.map((w) => (
                  <li key={w.id} className="flex justify-between gap-2 py-1">
                    <span><span className="font-semibold">{w.number}</span> · {w.item_name} <Badge tone="gray">{w.status_label}</Badge>
                      {w.counted ? null : <> <Badge tone="navy">Sub-assembly: counted in the order that uses it</Badge></>}
                      <span className="block text-xs text-gray-500">{quantity(w.good)} of {quantity(w.quantity)} made{Number(w.rejected) ? ` · ${quantity(w.rejected)} rejected` : ""}</span>
                    </span>
                    <span>{rupees(w.cost)}</span>
                  </li>
                ))}
              </ul>
              <p className="text-xs text-gray-500">
                Material {rupees(j.production.material)} · labour {rupees(j.production.labour)} · machine {rupees(j.production.machine)} · overheads {rupees(j.production.overhead)}
                {Number(j.production.scrap) ? ` · less scrap ${rupees(j.production.scrap)}` : ""}
              </p>
            </section>
          ) : null}

          <section>
            <h3 className="text-sm font-semibold text-gray-700">Costs</h3>
            {j.costs.length === 0 && j.bills.length === 0 ? <p className="text-sm text-gray-500">Nothing charged to this job yet. Add costs here, or raise purchase orders for the job: their bills count when posted.</p> : (
              <ul className="divide-y divide-gray-100 text-sm">
                {j.costs.map((c) => (
                  <li key={c.id} className="flex justify-between gap-2 py-1">
                    <span><Badge tone="navy">{c.kind_label}</Badge> {c.description || c.vendor || "—"}
                      <span className="block text-xs text-gray-500">
                        {day(c.cost_date)}{c.vendor ? ` · ${c.vendor}` : ""}{c.reference ? ` · inv ${c.reference}` : ""}
                        {Number(c.gst_amount) ? ` · GST ${rupees(c.gst_amount)}` : ""}{c.production_hours != null ? ` · ${Number(c.production_hours)} h` : ""}
                        {c.weight_kg != null ? ` · ${quantity(c.weight_kg, "kg")}` : ""}{c.source ? ` · ${c.source}` : ""}
                      </span>
                    </span>
                    <span className="flex items-start gap-2">{rupees(c.amount)}
                      {live ? <button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Remove cost ${c.description}`} disabled={remove.isPending} onClick={() => remove.mutate(c.id)}>✕</button> : null}
                    </span>
                  </li>
                ))}
                {j.bills.map((b) => (
                  <li key={`bill-${b.bill_id}`} className="flex justify-between gap-2 py-1">
                    <span><Badge tone="green">Bill</Badge> {b.number} · {b.supplier}
                      <span className="block text-xs text-gray-500">{day(b.invoice_date)} · their invoice {b.supplier_invoice_number} · against {b.purchase_order}
                        {Number(b.into_stock) ? ` · ${rupees(b.into_stock)} of stock items costed in production instead` : ""}</span>
                    </span>
                    <span>{rupees(b.amount)}</span>
                  </li>
                ))}
              </ul>
            )}
            <ErrorText error={remove.error} />
          </section>
          {j.notes ? <p className="whitespace-pre-line text-sm text-gray-600">{j.notes}</p> : null}
          {hidden.option("production.work_orders")
            ? <p className="text-xs text-gray-500">Charge purchase orders to this job by picking it on them (<Link to="/purchase/orders/new" className="btn-link">new purchase order</Link>).</p>
            : <p className="text-xs text-gray-500">Charge purchase orders and work orders to this job by picking it on them (<Link to="/purchase/orders/new" className="btn-link">new purchase order</Link>, <Link to="/production/work-orders" className="btn-link">work orders</Link>).</p>}
        </div>
      ) : null}
      {editing && j ? <JobForm job={j} onClose={() => setEditing(false)} onSaved={() => setEditing(false)} /> : null}
      {costing && j ? <CostForm job={j} onClose={() => setCosting(false)} /> : null}
      {linking ? <SalesOrderPicker title="Link a sales order" button="Link" onClose={() => setLinking(false)}
        send={async (salesOrderId) => {
          unwrap(await api.POST("/api/v1/jobs/{job_id}/sales-order", { params: { path: { job_id: jobId } }, body: { sales_order_id: salesOrderId } }));
          refresh(queryClient); setLinking(false);
        }} /> : null}
      {cancelling ? (
        <ReasonModal title="Cancel this job" label="Why? E.g. the customer withdrew the order." button="Cancel job" onClose={() => setCancelling(false)}
          send={async (reason) => { unwrap(await api.POST("/api/v1/jobs/{job_id}/cancel", { params: { path: { job_id: jobId } }, body: { reason } })); refresh(queryClient); setCancelling(false); }} />
      ) : null}
    </Modal>
  );
}

function CostForm({ job, onClose }: { job: Job; onClose: () => void }) {
  const queryClient = useQueryClient();
  const suppliers = useQuery({ queryKey: ["purchase-suppliers"], retry: false, queryFn: async () => unwrap(await api.GET("/api/v1/purchase/suppliers")) });
  const [form, setForm] = useState({ kind: "vendor", amount: "", gst_amount: "", cost_date: todayIso(), vendor_id: "", line_id: "", description: "", reference: "", production_hours: "", non_production_hours: "", weight_kg: "" });
  const set = (f: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [f]: e.target.value });
  const save = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/jobs/{job_id}/costs", { params: { path: { job_id: job.id } }, body: {
      kind: form.kind, amount: form.amount, gst_amount: form.gst_amount || "0", cost_date: form.cost_date || null,
      vendor_id: form.vendor_id ? Number(form.vendor_id) : null, line_id: form.line_id ? Number(form.line_id) : null,
      description: form.description, reference: form.reference, production_hours: form.production_hours || null,
      non_production_hours: form.non_production_hours || null, weight_kg: form.weight_kg || null,
      returnable: false, received_from: "",
    } })),
    onSuccess: () => { refresh(queryClient); onClose(); },
  });
  return (
    <Modal title={`Add a cost to ${job.number}`} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!Number(form.amount) || save.isPending} onClick={() => save.mutate()}>Add</button>
      </>
    }>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Kind">{(id) => <select id={id} className="field-input" value={form.kind} onChange={set("kind")}>{KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select>}</Field>
        <Field label="Date">{(id) => <input id={id} type="date" className="field-input" value={form.cost_date} onChange={set("cost_date")} />}</Field>
        <Field label="Amount before GST (₹)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={form.amount} onChange={set("amount")} />}</Field>
        <Field label="GST (₹)" hint="For reference; input GST is credit, not cost.">{(id) => <input id={id} className="field-input" inputMode="decimal" value={form.gst_amount} onChange={set("gst_amount")} />}</Field>
        <Field label="Supplier">
          {(id) => (
            <select id={id} className="field-input" value={form.vendor_id} onChange={set("vendor_id")}>
              <option value="">None</option>
              {(suppliers.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          )}
        </Field>
        <Field label="Their invoice number">{(id) => <input id={id} className="field-input" maxLength={80} value={form.reference} onChange={set("reference")} />}</Field>
        <Field label="For part">
          {(id) => (
            <select id={id} className="field-input" value={form.line_id} onChange={set("line_id")}>
              <option value="">The whole job</option>
              {job.lines.map((l) => <option key={l.id} value={l.id}>{l.item_code ? `${l.item_code} · ` : ""}{l.description}</option>)}
            </select>
          )}
        </Field>
        <Field label="Description">{(id) => <input id={id} className="field-input" maxLength={255} placeholder="e.g. CNC turning, EN8 bar" value={form.description} onChange={set("description")} />}</Field>
        <Field label="Production hours">{(id) => <input id={id} className="field-input" inputMode="decimal" value={form.production_hours} onChange={set("production_hours")} />}</Field>
        <Field label="Weight (kg)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={form.weight_kg} onChange={set("weight_kg")} />}</Field>
      </div>
      <ErrorText error={save.error} />
    </Modal>
  );
}

const CONFIRMED = ["confirmed", "partially_dispatched", "dispatched", "closed"];

function SalesOrderPicker({ title, button, onClose, send }: { title: string; button: string; onClose: () => void; send: (salesOrderId: number) => Promise<void> }) {
  const orders = useQuery({ queryKey: ["sales-orders", "for-job"], retry: false, queryFn: async () => unwrap(await api.GET("/api/v1/sales-orders")) });
  const [chosen, setChosen] = useState<number | null>(null);
  const go = useMutation({ mutationFn: async () => send(chosen!) });
  // Orders that already have a job can't take another.
  const jobs = useQuery({ queryKey: ["jobs", "all"], queryFn: async () => unwrap(await api.GET("/api/v1/jobs")) });
  const taken = new Set((jobs.data ?? []).map((j) => j.sales_order_id).filter((id): id is number => id != null));
  const list = (orders.data ?? []).filter((o) => CONFIRMED.includes(o.status) && !taken.has(o.id));
  return (
    <Modal title={title} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!chosen || go.isPending} onClick={() => go.mutate()}>{button}</button>
      </>
    }>
      {orders.isLoading ? <Loading /> : orders.error ? <ErrorText error={orders.error} /> : list.length === 0 ? (
        <p className="text-sm text-gray-500">No confirmed sales orders.</p>
      ) : (
        <Field label="Sales order">
          {(id) => (
            <select id={id} className="field-input" value={chosen ?? ""} onChange={(e) => setChosen(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Choose</option>
              {list.map((o) => <option key={o.id} value={o.id}>{o.number} · {o.customer.name} · {rupees(o.taxable_value)}</option>)}
            </select>
          )}
        </Field>
      )}
      <p className="text-xs text-gray-500">The job takes its customer and PO number, and its lines if it has none yet. Dispatches and invoices on the order show on the job.</p>
      <ErrorText error={go.error} />
    </Modal>
  );
}
