import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";

import { Badge, Card, Empty, ErrorText, Loading, Notice, PageHeader } from "../../components/ui";
import { day, quantity } from "../../lib/format";
import { useCan, useWritable } from "../../lib/session";

type Suggestion = Schemas["MrpSuggestionOut"];

/** Production > MRP: what to make and buy, and by when. */
export function MrpPage() {
  const can = useCan();
  const writable = useWritable();
  const queryClient = useQueryClient();
  const [horizon, setHorizon] = useState("90");
  const [done, setDone] = useState<string[]>([]);
  const plan = useQuery({
    queryKey: ["mrp", horizon],
    queryFn: async () => unwrap(await api.GET("/api/v1/mrp", { params: { query: horizon ? { horizon_days: Number(horizon) } : {} } })),
  });
  const make = useMutation({
    mutationFn: async (s: Suggestion) => unwrap(await api.POST("/api/v1/mrp/make", { body: { item_id: s.item_id, quantity: s.quantity, due_date: s.need_by, warehouse_id: null } })),
    onSuccess: (wo) => { setDone((d) => [...d, `Work order ${wo.number}`]); queryClient.invalidateQueries({ queryKey: ["work-orders"] }); },
  });
  const buy = useMutation({
    mutationFn: async (rows: Suggestion[]) => unwrap(await api.POST("/api/v1/mrp/buy", { body: {
      supplier_id: rows[0].supplier!.id, expected_date: rows.map((r) => r.need_by).sort()[0], warehouse_id: null,
      lines: rows.map((r) => ({ item_id: r.item_id, quantity: r.quantity })),
    } })),
    onSuccess: (po) => { setDone((d) => [...d, `Purchase order ${po.number}`]); queryClient.invalidateQueries({ queryKey: ["purchase-orders"] }); },
  });
  const rows = plan.data?.suggestions ?? [];
  const makes = rows.filter((s) => s.action === "make");
  const buys = rows.filter((s) => s.action === "buy");
  const bySupplier = new Map<number, Suggestion[]>();
  for (const s of buys) if (s.supplier) bySupplier.set(s.supplier.id, [...(bySupplier.get(s.supplier.id) ?? []), s]);
  const noSupplier = buys.filter((s) => !s.supplier);

  const table = (list: Suggestion[], action?: (s: Suggestion) => ReactNode) => (
    <table className="w-full min-w-[640px]">
      <thead className="border-b border-gray-100">
        <tr>
          <th scope="col" className="table-head">Item</th>
          <th scope="col" className="table-head text-right">Quantity</th>
          <th scope="col" className="table-head">Start / order by</th>
          <th scope="col" className="table-head">Needed by</th>
          <th scope="col" className="table-head">For</th>
          {action ? <th scope="col" className="table-head"><span className="sr-only">Action</span></th> : null}
        </tr>
      </thead>
      <tbody className="divide-y divide-gray-100">
        {list.map((s, i) => (
          <tr key={`${s.item_id}-${i}`}>
            <td className="table-cell text-sm">{s.item_name} <span className="text-gray-500">{s.item_code}</span></td>
            <td className="table-cell text-right text-sm">{quantity(s.quantity, s.unit)}</td>
            <td className="table-cell text-sm">{day(s.order_by)} {s.late ? <Badge tone="red">Late</Badge> : null}<p className="text-xs text-gray-500">{s.lead_time_days} days' lead time</p></td>
            <td className="table-cell text-sm">{day(s.need_by)}</td>
            <td className="table-cell text-xs text-gray-600">{s.reason}</td>
            {action ? <td className="table-cell text-right">{action(s)}</td> : null}
          </tr>
        ))}
      </tbody>
    </table>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="MRP"
        description="What to make and what to buy, and when to start, from confirmed sales orders and released work orders, through every level of the BOMs, after stock, open purchase orders and work orders already in hand. Each item's reorder level is kept as safety stock; set lead times on items."
        actions={
          <select className="field-input" aria-label="Look ahead" value={horizon} onChange={(e) => setHorizon(e.target.value)}>
            <option value="30">Next 30 days</option><option value="90">Next 90 days</option><option value="">Everything</option>
          </select>
        }
      />
      {done.length ? <Notice tone="green">Drafted: {done.join(", ")}. Review and issue them from Work orders and Purchase orders.</Notice> : null}
      <ErrorText error={make.error ?? buy.error} />
      {plan.isLoading ? <Loading /> : plan.error ? <ErrorText error={plan.error} /> : rows.length === 0 ? (
        <Empty title="Nothing to make or buy">Stock and orders already in hand cover the demand.</Empty>
      ) : (
        <>
          {makes.length ? (
            <Card title="Make" className="overflow-x-auto">
              {table(makes, (s) => can("work_order.manage") && writable ? (
                <button type="button" className="btn-link" disabled={make.isPending} onClick={() => make.mutate(s)}>Draft work order</button>
              ) : null)}
            </Card>
          ) : null}
          {[...bySupplier.entries()].map(([id, list]) => (
            <Card key={id} title={`Buy from ${list[0].supplier!.name}`} className="overflow-x-auto"
              actions={can("po.create") && writable ? <button type="button" className="btn-primary" disabled={buy.isPending} onClick={() => buy.mutate(list)}>Draft one PO</button> : null}>
              {table(list)}
            </Card>
          ))}
          {noSupplier.length ? (
            <Card title="Buy (no supplier yet)" description="Never ordered before: raise an RFQ or a purchase order by hand." className="overflow-x-auto"
              actions={<Link to="/purchase/rfqs/new" className="btn-secondary">New RFQ</Link>}>
              {table(noSupplier)}
            </Card>
          ) : null}
        </>
      )}
    </div>
  );
}
