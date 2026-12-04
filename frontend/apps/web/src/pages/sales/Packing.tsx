import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorText, Field, Loading, Modal } from "../../components/ui";

export type PackageRow = { key: number; number: string; kind: string; order_line_id: number | null; quantity: string; net_kg: string; gross_kg: string };
type Item = { order_line_id: number; name: string; unit: string };
let nextKey = 1;

const KINDS = [["box", "Box"], ["pallet", "Pallet"], ["crate", "Crate"], ["bag", "Bag"]] as const;

export const blankPackage = (number: number, orderLineId: number | null = null): PackageRow =>
  ({ key: nextKey++, number: String(number), kind: "box", order_line_id: orderLineId, quantity: "", net_kg: "", gross_kg: "" });

/** The request body for packages. */
export function packagesBody(rows: PackageRow[]) {
  return rows.map((p) => ({
    number: p.number.trim() === "" ? null : Number(p.number), kind: p.kind, order_line_id: p.order_line_id,
    quantity: p.quantity.trim() === "" ? null : p.quantity, net_kg: p.net_kg.trim() === "" ? null : p.net_kg,
    gross_kg: p.gross_kg.trim() === "" ? null : p.gross_kg,
  }));
}

const n = (v: string) => Number(v) || 0;

/** Box / pallet details: one row per package (or per item in a mixed package, under the same number). */
export function PackingEditor({ rows, onChange, items }: { rows: PackageRow[]; onChange: (rows: PackageRow[]) => void; items: Item[] }) {
  const set = (key: number, patch: Partial<PackageRow>) => onChange(rows.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const count = new Set(rows.map((r) => r.number)).size;
  const net = rows.reduce((s, r) => s + n(r.net_kg), 0);
  const gross = rows.reduce((s, r) => s + n(r.gross_kg), 0);
  const nextNumber = rows.reduce((m, r) => Math.max(m, n(r.number)), 0) + 1;
  return (
    <div>
      <p className="field-label">Box / pallet details (optional)</p>
      {rows.length === 0 ? <p className="text-xs text-gray-500">List the boxes or pallets, what's in each and their weights. They print on the challan as a packing list.</p> : (
        <table className="w-full">
          <thead><tr>
            <th scope="col" className="table-head w-16">No.</th><th scope="col" className="table-head w-24">Kind</th>
            <th scope="col" className="table-head">Contents</th><th scope="col" className="table-head w-24">Qty</th>
            <th scope="col" className="table-head w-24">Net kg</th><th scope="col" className="table-head w-24">Gross kg</th>
            <th scope="col" className="table-head w-8"><span className="sr-only">Remove</span></th>
          </tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={r.key}>
                <td className="table-cell"><input className="field-input" inputMode="numeric" aria-label={`Package number, row ${i + 1}`} value={r.number} onChange={(e) => set(r.key, { number: e.target.value.replace(/\D/g, "") })} /></td>
                <td className="table-cell">
                  <select className="field-input" aria-label={`Kind, row ${i + 1}`} value={r.kind} onChange={(e) => set(r.key, { kind: e.target.value })}>
                    {KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                  </select>
                </td>
                <td className="table-cell">
                  <select className="field-input" aria-label={`Contents, row ${i + 1}`} value={r.order_line_id ?? ""} onChange={(e) => set(r.key, { order_line_id: e.target.value ? Number(e.target.value) : null })}>
                    <option value="">Not said</option>
                    {items.map((it) => <option key={it.order_line_id} value={it.order_line_id}>{it.name}</option>)}
                  </select>
                </td>
                <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Quantity, row ${i + 1}`} value={r.quantity} onChange={(e) => set(r.key, { quantity: e.target.value })} /></td>
                <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Net kg, row ${i + 1}`} value={r.net_kg} onChange={(e) => set(r.key, { net_kg: e.target.value })} /></td>
                <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Gross kg, row ${i + 1}`} value={r.gross_kg} onChange={(e) => set(r.key, { gross_kg: e.target.value })} /></td>
                <td className="table-cell"><button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Remove row ${i + 1}`} onClick={() => onChange(rows.filter((x) => x.key !== r.key))}>✕</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <button type="button" className="btn-link" onClick={() => onChange([...rows, blankPackage(nextNumber, items.length === 1 ? items[0].order_line_id : null)])}>+ Add a package</button>
        {rows.length ? <p className="text-xs text-gray-500">{count} package{count === 1 ? "" : "s"}{net ? ` · net ${net} kg` : ""}{gross ? ` · gross ${gross} kg` : ""}</p> : null}
      </div>
    </div>
  );
}

/** Box / pallet details and freight on a dispatch already posted. */
export function PackingModal({ dispatchId, onClose, onSaved }: { dispatchId: number; onClose: () => void; onSaved: () => void }) {
  const dispatch = useQuery({
    queryKey: ["dispatch", dispatchId],
    queryFn: async () => unwrap(await api.GET("/api/v1/dispatches/{dispatch_id}", { params: { path: { dispatch_id: dispatchId } } })),
  });
  if (dispatch.isLoading || !dispatch.data) {
    return <Modal title="Packing and freight" onClose={onClose}>{dispatch.error ? <ErrorText error={dispatch.error} /> : <Loading />}</Modal>;
  }
  return <PackingForm dispatch={dispatch.data} onClose={onClose} onSaved={onSaved} />;
}

function PackingForm({ dispatch: d, onClose, onSaved }: { dispatch: Schemas["DispatchOut"]; onClose: () => void; onSaved: () => void }) {
  const [freight, setFreight] = useState(Number(d.freight_amount) ? String(Number(d.freight_amount)) : "");
  const [rows, setRows] = useState<PackageRow[]>(d.packages.map((p) => ({
    key: nextKey++, number: String(p.number), kind: p.kind, order_line_id: p.order_line_id ?? null,
    quantity: p.quantity != null ? String(Number(p.quantity)) : "", net_kg: p.net_kg != null ? String(Number(p.net_kg)) : "",
    gross_kg: p.gross_kg != null ? String(Number(p.gross_kg)) : "",
  })));
  const save = useMutation({
    mutationFn: async () => unwrap(await api.PUT("/api/v1/dispatches/{dispatch_id}/packing", {
      params: { path: { dispatch_id: d.id } }, body: { freight_amount: freight || "0", packages: packagesBody(rows) },
    })),
    onSuccess: onSaved,
  });
  return (
    <Modal wide title={`Packing and freight · ${d.number}`} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={save.isPending} onClick={() => save.mutate()}>Save</button>
      </>
    }>
      <div className="space-y-4">
        <div className="max-w-xs">
          <Field label="Freight paid (₹, before GST)" hint="An expense on the order; not charged to the customer.">
            {(id) => <input id={id} className="field-input" inputMode="decimal" value={freight} onChange={(e) => setFreight(e.target.value)} />}
          </Field>
        </div>
        <PackingEditor rows={rows} onChange={setRows} items={d.lines.map((l) => ({ order_line_id: l.order_line_id, name: `${l.item_name} (${Number(l.quantity)} ${l.unit} sent)`, unit: l.unit }))} />
      </div>
      <ErrorText error={save.error} />
    </Modal>
  );
}
