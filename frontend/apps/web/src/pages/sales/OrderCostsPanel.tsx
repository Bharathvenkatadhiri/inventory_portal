import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useInChannels } from "../../components/CustomerPoFields";
import { PdfButton } from "../../components/PdfButton";
import { Badge, Card, ErrorText, Field, Loading, Modal } from "../../components/ui";
import { day, rupees } from "../../lib/format";
import { useCan } from "../../lib/session";
import { useItems } from "../inventory/InventoryLayout";
import { SendForm } from "../production/JobWorkPage";
import { StatusBadge, todayIso } from "../purchase/PurchaseLayout";

type Job = Schemas["JobOut"];
type Cost = Schemas["JobCostOut"];

const VENDOR_KINDS = [
  ["vendor", "Vendor work"],
  ["material", "Material"],
  ["labour", "Own labour"],
  ["other", "Other expense"],
] as const;

export const jobKey = (jobId: number) => ["job", jobId];

/** The order's job in full (costs, bills, challans): for people who can manage jobs. */
export function useOrderJob(jobId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: jobKey(jobId ?? 0),
    enabled: enabled && jobId !== null,
    queryFn: async () => unwrap(await api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId! } } })),
  });
}

/** The four expense totals on the sales order, as Salesforce shows them on the Purchase Order. They add up to the job's cost. */
export function ExpenseTotals({ costs }: { costs: Record<string, string> }) {
  const n = (k: string) => Number(costs[k] ?? 0);
  const tiles = [
    ["Vendor expenses", n("vendor"), "Vendor invoices, and bills against purchase orders for the order"],
    ["Material", n("material"), "Material charged to the order"],
    ["Assets and tooling", n("asset"), "Tools and assets used on the order"],
    ["Other expenses", n("labour") + n("other") + n("production"), "Own labour, production and other expenses"],
  ] as const;
  return (
    <div className="mt-4 grid gap-3 border-t border-gray-100 pt-4 sm:grid-cols-4">
      {tiles.map(([label, value, hint]) => (
        <div key={label} className="rounded-lg bg-gray-50 px-3 py-2" title={hint}>
          <p className="text-xs text-gray-500">{label}</p>
          <p className="text-sm font-semibold text-navy-900">{rupees(value)}</p>
        </div>
      ))}
    </div>
  );
}

function useJobChanged(job: Job, onChanged: () => void) {
  const queryClient = useQueryClient();
  return (data?: Job) => {
    if (data) queryClient.setQueryData(jobKey(job.id), data);
    else queryClient.invalidateQueries({ queryKey: jobKey(job.id) });
    queryClient.invalidateQueries({ queryKey: ["jobs"] });
    onChanged();
  };
}

/** Vendor invoice transactions: vendors' invoices charged to the order (job costs only), and bills against its purchase orders. */
export function VendorInvoicesCard({ job, manage, onChanged }: { job: Job; manage: boolean; onChanged: () => void }) {
  const [editing, setEditing] = useState<Cost | "new" | null>(null);
  const changed = useJobChanged(job, onChanged);
  const costs = job.costs.filter((c) => c.kind !== "asset");
  const remove = useMutation({
    mutationFn: async (c: Cost) => unwrap(await api.DELETE("/api/v1/jobs/{job_id}/costs/{cost_id}", { params: { path: { job_id: job.id, cost_id: c.id } } })),
    onSuccess: changed,
  });
  const part = (id: number | null | undefined) => job.lines.find((l) => l.id === id);
  return (
    <Card
      title="Vendor invoice transactions"
      description="Vendors' invoices and other expenses charged to this order. They count as the order's cost; payables, TDS and MSME still come from Purchase → Bills."
      actions={manage ? <button type="button" className="btn-secondary py-1" onClick={() => setEditing("new")}>Add vendor invoice</button> : null}
    >
      {costs.length === 0 && job.bills.length === 0 ? <p className="text-sm text-gray-500">Nothing charged yet.</p> : (
        <ul className="divide-y divide-gray-100">
          {costs.map((c) => {
            const p = part(c.line_id);
            return (
              <li key={c.id} className="flex items-start justify-between gap-3 py-2 text-sm">
                <div>
                  <p className="font-semibold text-navy-900">
                    {c.vendor || c.description || c.kind_label}{c.reference ? ` · ${c.reference}` : ""} <Badge>{c.kind_label}</Badge>
                  </p>
                  <p className="text-xs text-gray-500">
                    {[day(c.cost_date), p ? `for ${p.item_code || p.description}` : "", c.vendor ? c.description : "",
                      c.received_via ? `via ${c.received_via}${c.received_from ? ` (${c.received_from})` : ""}` : "",
                      c.production_hours != null ? `${Number(c.production_hours)} h${c.non_production_hours ? ` + ${Number(c.non_production_hours)} h non-production` : ""}` : ""]
                      .filter(Boolean).join(" · ")}
                  </p>
                  {c.operations.length ? (
                    <p className="text-xs text-gray-600">{c.operations.map((o) => `${o.process}${o.quantity != null ? ` ×${Number(o.quantity)}` : ""} ${Number(o.production_hours)} h`).join(" · ")}</p>
                  ) : null}
                  {c.document_url ? <PdfButton url={c.document_url} label={c.document_name} className="btn-link text-xs" /> : null}
                </div>
                <div className="flex items-center gap-3 whitespace-nowrap">
                  {rupees(c.amount)}
                  {manage ? <button type="button" className="btn-link" onClick={() => setEditing(c)}>Edit</button> : null}
                  {manage ? <button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Delete ${c.reference || c.description}`}
                    onClick={() => window.confirm("Delete this cost?") && remove.mutate(c)}>✕</button> : null}
                </div>
              </li>
            );
          })}
          {job.bills.map((b) => (
            <li key={`bill-${b.bill_id}`} className="flex items-start justify-between gap-3 py-2 text-sm">
              <div>
                <p className="font-semibold text-navy-900">{b.supplier} · {b.supplier_invoice_number} <Badge tone="navy">Bill on {b.purchase_order}</Badge></p>
                <p className="text-xs text-gray-500">{day(b.invoice_date)} · {b.number}{Number(b.into_stock) ? ` · ${rupees(b.into_stock)} went into stock` : ""}</p>
              </div>
              <span className="whitespace-nowrap">{rupees(b.amount)}</span>
            </li>
          ))}
        </ul>
      )}
      <ErrorText error={remove.error} />
      {editing ? <VendorInvoiceModal job={job} cost={editing === "new" ? null : editing} onClose={() => setEditing(null)}
        onSaved={(data) => { changed(data); setEditing(null); }} /> : null}
    </Card>
  );
}

type OperationRow = { key: number; process_id: number | null; quantity: string; production_hours: string; non_production_hours: string };
let nextKey = 1;

function VendorInvoiceModal({ job, cost, onClose, onSaved }: { job: Job; cost: Cost | null; onClose: () => void; onSaved: (j: Job) => void }) {
  const suppliers = useQuery({ queryKey: ["purchase-suppliers"], queryFn: async () => unwrap(await api.GET("/api/v1/purchase/suppliers")) });
  const processes = useQuery({ queryKey: ["processes", "active"], queryFn: async () => unwrap(await api.GET("/api/v1/processes", { params: { query: { active: true } } })) });
  const channels = useInChannels();
  const [kind, setKind] = useState(cost?.kind ?? "vendor");
  const [vendorId, setVendorId] = useState<number | null>(null);
  const [reference, setReference] = useState(cost?.reference ?? "");
  const [date, setDate] = useState(cost?.cost_date ?? todayIso());
  const [lineId, setLineId] = useState<number | null>(cost?.line_id ?? null);
  const [description, setDescription] = useState(cost?.description ?? "");
  const [amount, setAmount] = useState(cost ? String(Number(cost.amount)) : "");
  const [gst, setGst] = useState(cost ? String(Number(cost.gst_amount)) : "");
  const [viaId, setViaId] = useState<number | null>(cost?.received_via_id ?? null);
  const [from, setFrom] = useState(cost?.received_from ?? "");
  const [hours, setHours] = useState(cost?.production_hours != null ? String(Number(cost.production_hours)) : "");
  const [file, setFile] = useState<File | null>(null);
  const [ops, setOps] = useState<OperationRow[]>((cost?.operations ?? []).map((o) => ({
    key: nextKey++, process_id: o.process_id, quantity: o.quantity != null ? String(Number(o.quantity)) : "",
    production_hours: String(Number(o.production_hours)), non_production_hours: String(Number(o.non_production_hours)),
  })));
  // The supplier list has ids; the cost only has the vendor's name.
  const vendor = vendorId ?? (suppliers.data ?? []).find((s) => s.name === cost?.vendor)?.id ?? null;
  const setOp = (key: number, patch: Partial<OperationRow>) => setOps(ops.map((o) => (o.key === key ? { ...o, ...patch } : o)));
  const save = useMutation({
    mutationFn: async () => {
      const body = {
        kind, amount, cost_date: date, vendor_id: vendor, line_id: lineId, description, reference, gst_amount: gst || "0",
        production_hours: ops.length || hours === "" ? null : hours, non_production_hours: null, weight_kg: null,
        item_id: null, returnable: false, received_via_id: viaId, received_from: from,
        operations: ops.filter((o) => o.process_id !== null).map((o) => ({
          process_id: o.process_id!, quantity: o.quantity === "" ? null : o.quantity,
          production_hours: o.production_hours || "0", non_production_hours: o.non_production_hours || "0",
        })),
      };
      const before = new Set(job.costs.map((c) => c.id));
      let saved = cost
        ? unwrap(await api.PUT("/api/v1/jobs/{job_id}/costs/{cost_id}", { params: { path: { job_id: job.id, cost_id: cost.id } }, body }))
        : unwrap(await api.POST("/api/v1/jobs/{job_id}/costs", { params: { path: { job_id: job.id } }, body }));
      const id = cost?.id ?? saved.costs.find((c) => !before.has(c.id))?.id;
      if (file && id) {
        const form = new FormData();
        form.append("file", file);
        saved = unwrap(await api.POST("/api/v1/jobs/{job_id}/costs/{cost_id}/document", {
          params: { path: { job_id: job.id, cost_id: id } }, body: form as unknown as { file: string }, bodySerializer: (b) => b as unknown as FormData,
        }));
      }
      return saved;
    },
    onSuccess: onSaved,
  });
  const via = (channels.data ?? []).find((c) => c.id === viaId);
  return (
    <Modal wide title={cost ? "Edit vendor invoice" : "Add vendor invoice"} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!(Number(amount) > 0) || save.isPending} onClick={() => save.mutate()}>Save</button>
      </>
    }>
      {suppliers.isLoading ? <Loading /> : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Kind">
              {(id) => (
                <select id={id} className="field-input" value={kind} onChange={(e) => setKind(e.target.value)}>
                  {VENDOR_KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              )}
            </Field>
            <Field label="Vendor">
              {(id) => (
                <select id={id} className="field-input" value={vendor ?? ""} onChange={(e) => setVendorId(e.target.value ? Number(e.target.value) : null)}>
                  <option value="">None</option>
                  {(suppliers.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              )}
            </Field>
            <Field label="Their invoice number">{(id) => <input id={id} className="field-input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />}</Field>
            <Field label="Invoice date">{(id) => <input id={id} type="date" className="field-input" value={date} onChange={(e) => setDate(e.target.value)} />}</Field>
            <Field label="For part">
              {(id) => (
                <select id={id} className="field-input" value={lineId ?? ""} onChange={(e) => setLineId(e.target.value ? Number(e.target.value) : null)}>
                  <option value="">The whole order</option>
                  {job.lines.map((l) => <option key={l.id} value={l.id}>{l.item_code ? `${l.item_code} · ` : ""}{l.description}</option>)}
                </select>
              )}
            </Field>
            <Field label="What for">{(id) => <input id={id} className="field-input" maxLength={255} value={description} onChange={(e) => setDescription(e.target.value)} />}</Field>
            <Field label="Amount before GST (₹)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
            <Field label="GST (₹)" hint="Kept for reference: input GST isn't a cost.">{(id) => <input id={id} className="field-input" inputMode="decimal" value={gst} onChange={(e) => setGst(e.target.value)} />}</Field>
            <Field label="Received via">
              {(id) => (
                <select id={id} className="field-input" value={viaId ?? ""} onChange={(e) => setViaId(e.target.value ? Number(e.target.value) : null)}>
                  <option value="">Not recorded</option>
                  {(channels.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              )}
            </Field>
            {via && via.asks_for !== "partner" ? (
              <Field label={via.asks_for === "email" ? "Their email" : via.asks_for === "phone" ? "Phone and caller" : "From"}>
                {(id) => <input id={id} className="field-input" maxLength={200} value={from} onChange={(e) => setFrom(e.target.value)} />}
              </Field>
            ) : null}
            <Field label="Invoice file" hint={cost?.document_name ? `Attached: ${cost.document_name}. Choose a file to replace it.` : "PDF or scan (optional)."}>
              {(id) => <input id={id} type="file" className="field-input" accept=".pdf,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
            </Field>
            {ops.length === 0 ? (
              <Field label="Production hours (optional)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={hours} onChange={(e) => setHours(e.target.value)} />}</Field>
            ) : null}
          </div>

          <div>
            <p className="field-label">Operations</p>
            {ops.length === 0 ? <p className="text-xs text-gray-500">Add the operations done (turning, grinding…) to keep their hours. Their hours become the invoice's.</p> : (
              <table className="w-full">
                <thead><tr>
                  <th scope="col" className="table-head">Process</th><th scope="col" className="table-head w-24">Quantity</th>
                  <th scope="col" className="table-head w-28">Production h</th><th scope="col" className="table-head w-32">Non-production h</th>
                  <th scope="col" className="table-head w-8"><span className="sr-only">Remove</span></th>
                </tr></thead>
                <tbody>
                  {ops.map((o, i) => (
                    <tr key={o.key}>
                      <td className="table-cell">
                        <select className="field-input" aria-label={`Process, operation ${i + 1}`} value={o.process_id ?? ""} onChange={(e) => setOp(o.key, { process_id: e.target.value ? Number(e.target.value) : null })}>
                          <option value="">Choose</option>
                          {(processes.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                        </select>
                      </td>
                      <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Quantity, operation ${i + 1}`} value={o.quantity} onChange={(e) => setOp(o.key, { quantity: e.target.value })} /></td>
                      <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Production hours, operation ${i + 1}`} value={o.production_hours} onChange={(e) => setOp(o.key, { production_hours: e.target.value })} /></td>
                      <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Non-production hours, operation ${i + 1}`} value={o.non_production_hours} onChange={(e) => setOp(o.key, { non_production_hours: e.target.value })} /></td>
                      <td className="table-cell"><button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Remove operation ${i + 1}`} onClick={() => setOps(ops.filter((x) => x.key !== o.key))}>✕</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {(processes.data ?? []).length ? (
              <button type="button" className="btn-link mt-2" onClick={() => setOps([...ops, { key: nextKey++, process_id: null, quantity: "", production_hours: "", non_production_hours: "" }])}>+ Add an operation</button>
            ) : <p className="mt-1 text-xs text-gray-500">Add your processes under Settings → Names and sources first.</p>}
          </div>
        </div>
      )}
      <ErrorText error={save.error} />
    </Modal>
  );
}

/** Asset utilization: tools and assets used on the order, and what they're charged at. */
export function AssetUtilizationCard({ job, manage, onChanged }: { job: Job; manage: boolean; onChanged: () => void }) {
  const [adding, setAdding] = useState(false);
  const changed = useJobChanged(job, onChanged);
  const assets = job.costs.filter((c) => c.kind === "asset");
  const remove = useMutation({
    mutationFn: async (c: Cost) => unwrap(await api.DELETE("/api/v1/jobs/{job_id}/costs/{cost_id}", { params: { path: { job_id: job.id, cost_id: c.id } } })),
    onSuccess: changed,
  });
  return (
    <Card title="Asset utilization" description="Tools, fixtures and machines used on this order, and their charge."
      actions={manage ? <button type="button" className="btn-secondary py-1" onClick={() => setAdding(true)}>Add asset use</button> : null}>
      {assets.length === 0 ? <p className="text-sm text-gray-500">No assets charged yet.</p> : (
        <ul className="divide-y divide-gray-100">
          {assets.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-3 py-2 text-sm">
              <div>
                <p className="font-semibold text-navy-900">{c.item || c.description} {c.returnable ? <Badge tone="navy">Returnable</Badge> : null}</p>
                <p className="text-xs text-gray-500">{day(c.cost_date)}{c.item && c.description && !c.item.endsWith(c.description) ? ` · ${c.description}` : ""}</p>
              </div>
              <div className="flex items-center gap-3">
                {rupees(c.amount)}
                {manage ? <button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Delete ${c.item || c.description}`}
                  onClick={() => window.confirm("Delete this asset use?") && remove.mutate(c)}>✕</button> : null}
              </div>
            </li>
          ))}
        </ul>
      )}
      <ErrorText error={remove.error} />
      {adding ? <AssetModal job={job} onClose={() => setAdding(false)} onSaved={(data) => { changed(data); setAdding(false); }} /> : null}
    </Card>
  );
}

function AssetModal({ job, onClose, onSaved }: { job: Job; onClose: () => void; onSaved: (j: Job) => void }) {
  const items = useItems();
  const tools = (items.data ?? []).filter((i) => i.is_active && (i.kind === "asset" || i.kind === "tool"));
  const [itemId, setItemId] = useState<number | null>(null);
  const [description, setDescription] = useState("");
  const [date, setDate] = useState(todayIso());
  const [amount, setAmount] = useState("");
  const [returnable, setReturnable] = useState(true);
  const save = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/jobs/{job_id}/costs", {
      params: { path: { job_id: job.id } },
      body: { kind: "asset", amount, cost_date: date, item_id: itemId, description, returnable, gst_amount: "0", reference: "", received_from: "" },
    })),
    onSuccess: onSaved,
  });
  return (
    <Modal title="Add asset use" onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!(Number(amount) > 0) || (!itemId && !description.trim()) || save.isPending} onClick={() => save.mutate()}>Save</button>
      </>
    }>
      {items.isLoading ? <Loading /> : (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Tool or asset" hint="From Inventory → Items, type Asset or Tool.">
            {(id) => (
              <select id={id} className="field-input" value={itemId ?? ""} onChange={(e) => setItemId(e.target.value ? Number(e.target.value) : null)}>
                <option value="">Not in Items (describe it)</option>
                {tools.map((i) => <option key={i.id} value={i.id}>{i.code} · {i.name}</option>)}
              </select>
            )}
          </Field>
          <Field label="Description">{(id) => <input id={id} className="field-input" maxLength={255} value={description} onChange={(e) => setDescription(e.target.value)} />}</Field>
          <Field label="Date">{(id) => <input id={id} type="date" className="field-input" value={date} onChange={(e) => setDate(e.target.value)} />}</Field>
          <Field label="Charge to the order (₹)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
          <label className="flex items-center gap-2 text-sm text-gray-700 sm:col-span-2">
            <input type="checkbox" checked={returnable} onChange={(e) => setReturnable(e.target.checked)} /> Returnable (comes back after the order)
          </label>
        </div>
      )}
      <ErrorText error={save.error} />
    </Modal>
  );
}

/** Delivery challans: material sent to job workers for this order. */
export function DeliveryChallansCard({ job, onChanged }: { job: Job; onChanged: () => void }) {
  const can = useCan();
  const [sending, setSending] = useState(false);
  const changed = useJobChanged(job, onChanged);
  const canSend = can("job_work.manage");
  return (
    <Card title="Delivery challans" description="Material sent to job workers for this order (Production → Job work)."
      actions={canSend ? <button type="button" className="btn-secondary py-1" onClick={() => setSending(true)}>Send material</button> : null}>
      {job.challans.length === 0 ? <p className="text-sm text-gray-500">No challans for this order.</p> : (
        <ul className="divide-y divide-gray-100">
          {job.challans.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-3 py-2 text-sm">
              <div>
                <p className="font-semibold text-navy-900">{c.number} · {c.job_worker}</p>
                <p className="text-xs text-gray-500">{day(c.challan_date)} · {c.process} · goods {rupees(c.value)}</p>
              </div>
              <span className="flex items-center gap-3">
                <StatusBadge status={c.status === "open" ? "issued" : c.status === "partly" ? "partially_received" : c.status === "closed" ? "received" : c.status} label={c.status_label} />
                {canSend ? <PdfButton url={`/api/v1/job-work/${c.id}/pdf`} label="Challan" className="btn-link" /> : null}
              </span>
            </li>
          ))}
        </ul>
      )}
      {sending ? <SendForm jobId={job.id} onClose={() => setSending(false)} onSent={() => changed()} /> : null}
    </Card>
  );
}
