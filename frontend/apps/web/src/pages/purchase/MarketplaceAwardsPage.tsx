import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { Badge, Card, Empty, ErrorText, Field, Loading, Modal, PageHeader } from "../../components/ui";
import { rupees } from "../../lib/format";
import { useItems, useWarehouses } from "../inventory/InventoryLayout";

type Award = Schemas["MarketplaceAwardOut"];

/** Purchase > Marketplace: quotes we awarded on the MakeSetu marketplace, into ERP purchase orders. */
export function MarketplaceAwardsPage() {
  const awards = useQuery({ queryKey: ["marketplace-awards"], queryFn: async () => unwrap(await api.GET("/api/v1/purchase/marketplace-awards")) });
  const [raising, setRaising] = useState<Award | null>(null);
  return (
    <div className="space-y-6">
      <PageHeader
        title="Marketplace awards"
        description="Quotes your team awarded on the MakeSetu marketplace. Raise each as a purchase order here: the parts become your items at the quoted price, the supplier joins your partners, and they accept it under Orders received like any other PO."
      />
      {awards.isLoading ? <Loading /> : awards.error ? <ErrorText error={awards.error} /> : (awards.data ?? []).length === 0 ? (
        <Empty title="No marketplace awards yet" />
      ) : (
        <div className="space-y-4">
          {(awards.data ?? []).map((a) => (
            <Card key={a.id}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-semibold text-navy-900">{a.title}</p>
                  <p className="text-sm text-gray-500">
                    {a.supplier} · {a.currency} {Number(a.unit_price).toLocaleString("en-IN")} a unit{Number(a.tooling_cost) ? ` + ${rupees(a.tooling_cost)} tooling` : ""}{a.lead_time ? ` · ${a.lead_time}` : ""}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone="navy">{a.status_label}</Badge>
                  {a.purchase_order_id ? <Link to="/purchase/orders/$orderId" params={{ orderId: String(a.purchase_order_id) }} className="btn-link">{a.purchase_order_number}</Link> : null}
                  {a.can_raise ? <button type="button" className="btn-primary" onClick={() => setRaising(a)}>Raise purchase order</button> : null}
                </div>
              </div>
              <ul className="mt-2 text-sm text-gray-700">
                {a.parts.map((p) => <li key={p.id}>{p.quantity} × {p.part_name} <span className="text-gray-500">· {p.material} · {p.technology}</span></li>)}
              </ul>
              {!a.purchase_order_id && !a.can_raise && a.currency !== "INR" ? <p className="mt-1 text-xs text-gray-500">In {a.currency}: ERP purchase orders are in rupees.</p> : null}
              {!a.purchase_order_id && !a.can_raise && a.supplier_company_id === null ? <p className="mt-1 text-xs text-gray-500">The supplier hasn't set up their company yet.</p> : null}
            </Card>
          ))}
        </div>
      )}
      {raising ? <RaiseFromAward award={raising} onClose={() => setRaising(null)} /> : null}
    </div>
  );
}

function RaiseFromAward({ award, onClose }: { award: Award; onClose: () => void }) {
  const navigate = useNavigate();
  const items = useItems();
  const warehouses = useWarehouses();
  const stores = (warehouses.data?.warehouses ?? []).filter((w) => w.is_active);
  const mine = (items.data ?? []).filter((i) => i.is_active && i.tracks_stock);
  const services = (items.data ?? []).filter((i) => i.is_active && i.kind === "service");
  const [picked, setPicked] = useState<Record<number, number | null>>({});
  const [tooling, setTooling] = useState<number | null>(null);
  const [shipTo, setShipTo] = useState<number | null>(null);
  const store = shipTo ?? stores.find((w) => w.is_default)?.id ?? stores[0]?.id ?? null;
  const choice = (p: Schemas["AwardPartOut"]) => (p.id in picked ? picked[p.id] : mine.find((i) => i.name.toLowerCase() === p.part_name.toLowerCase())?.id ?? null);
  const raise = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/purchase/marketplace-awards/{order_id}/purchase-order", {
      params: { path: { order_id: award.id } },
      body: { ship_to_id: store!, tooling_item_id: tooling, lines: award.parts.map((p) => ({ part_id: p.id, item_id: choice(p) ?? 0 })) },
    })),
    onSuccess: (po) => navigate({ to: "/purchase/orders/$orderId", params: { orderId: String(po.id) } }),
  });
  return (
    <Modal wide title={`Purchase order for ${award.title}`} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!store || award.parts.some((p) => !choice(p)) || raise.isPending} onClick={() => raise.mutate()}>Draft the PO</button>
      </>
    }>
      <p className="text-sm text-gray-600">Each part at {rupees(award.unit_price)} a unit, as quoted. Choose which of your items each part is (add new items under Inventory first if needed).</p>
      <Field label="Deliver to">
        {(id) => <select id={id} className="field-input" value={store ?? ""} onChange={(e) => setShipTo(Number(e.target.value))}>{stores.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select>}
      </Field>
      <table className="w-full">
        <thead className="border-b border-gray-100"><tr><th scope="col" className="table-head">Part</th><th scope="col" className="table-head">Your item</th></tr></thead>
        <tbody className="divide-y divide-gray-100">
          {award.parts.map((p) => (
            <tr key={p.id}>
              <td className="table-cell text-sm">{p.quantity} × {p.part_name}<p className="text-xs text-gray-500">{p.material} · {p.technology}</p></td>
              <td className="table-cell">
                <select className="field-input" aria-label={`Your item for ${p.part_name}`} value={choice(p) ?? ""} onChange={(e) => setPicked({ ...picked, [p.id]: e.target.value ? Number(e.target.value) : null })}>
                  <option value="">Choose</option>
                  {mine.map((i) => <option key={i.id} value={i.id}>{i.code} · {i.name}</option>)}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {Number(award.tooling_cost) ? (
        <Field label={`Tooling (${rupees(award.tooling_cost)}, one-time)`} hint="Choose a service item to add it as a line, or leave it out.">
          {(id) => (
            <select id={id} className="field-input" value={tooling ?? ""} onChange={(e) => setTooling(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Leave it off the PO</option>
              {services.map((i) => <option key={i.id} value={i.id}>{i.code} · {i.name}</option>)}
            </select>
          )}
        </Field>
      ) : null}
      <ErrorText error={raise.error} />
    </Modal>
  );
}
