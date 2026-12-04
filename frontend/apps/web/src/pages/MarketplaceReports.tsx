import { api, unwrap } from "@makesetu/api";
import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import { Card, ErrorText, Field, Loading, Notice, PageHeader } from "../components/ui";
import { rupees } from "../lib/format";

function Stat({ label, value, note }: { label: string; value: ReactNode; note?: string }) {
  return (
    <div className="card">
      <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">{label}</p>
      <p className="mt-1 text-2xl font-extrabold text-navy-900">{value}</p>
      {note ? <p className="mt-1 text-xs text-gray-500">{note}</p> : null}
    </div>
  );
}

function usePeriod() {
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const query = { start: start || null, end: end || null };
  const picker = (period?: { start: string; end: string }) => (
    <div className="flex flex-wrap items-end gap-3">
      <Field label="From">{(id) => <input id={id} type="date" className="field-input" value={start || period?.start || ""} onChange={(e) => setStart(e.target.value)} />}</Field>
      <Field label="To">{(id) => <input id={id} type="date" className="field-input" value={end || period?.end || ""} onChange={(e) => setEnd(e.target.value)} />}</Field>
    </div>
  );
  return { query, picker };
}

function Upgrade({ plan }: { plan: string }) {
  return (
    <Notice tone="amber">
      Marketplace reports come with the {plan} plan. <Link to="/settings/billing" className="font-semibold underline">See plans</Link>
    </Notice>
  );
}

/** Purchase > RFQ report: how RFQs went, what was awarded, and what quoting saved. */
export function RfqReportPage() {
  const { query, picker } = usePeriod();
  const page = useQuery({ queryKey: ["rfq-report", query], queryFn: async () => unwrap(await api.GET("/api/v1/purchase/rfq-report", { params: { query } })) });
  const r = page.data?.report;
  return (
    <div className="space-y-6">
      <PageHeader title="RFQ report" description="RFQs dated in the period: quotes in, what you awarded, and what comparing quotes saved. Amounts before GST." />
      {picker(page.data?.period)}
      {page.isLoading ? <Loading /> : page.error ? <ErrorText error={page.error} /> : !page.data?.allowed ? <Upgrade plan={page.data!.needs_plan} /> : r ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="RFQs sent" value={r.rfqs_sent} note={`${r.rfqs_on_marketplace} on the marketplace · ${r.rfqs_awarded} awarded`} />
            <Stat label="Quotes received" value={r.quotes_received} note={`${r.average_quotes_per_rfq} per RFQ · ${r.marketplace_quotes} via the marketplace`} />
            <Stat label="Awarded" value={rupees(r.awarded_value)} note={`${r.new_suppliers_from_marketplace} supplier(s) found on the marketplace`} />
            <Stat label="Saved against the average quote" value={rupees(r.savings_vs_average)} note="On lines with two or more quotes" />
          </div>
          <Card title="Awarded, by supplier">
            {r.suppliers.length ? (
              <table className="w-full">
                <thead className="border-b border-gray-100"><tr><th scope="col" className="table-head">Supplier</th><th scope="col" className="table-head text-right">Lines won</th><th scope="col" className="table-head text-right">Value</th></tr></thead>
                <tbody className="divide-y divide-gray-100">
                  {r.suppliers.map((s) => (
                    <tr key={s.supplier}><td className="table-cell text-sm">{s.supplier}{s.via_marketplace ? <span className="ml-2 text-xs text-navy-700">via the marketplace</span> : null}</td>
                      <td className="table-cell text-right text-sm">{s.lines_won}</td><td className="table-cell text-right text-sm">{rupees(s.value)}</td></tr>
                  ))}
                </tbody>
              </table>
            ) : <p className="text-sm text-gray-500">Nothing awarded in this period.</p>}
          </Card>
        </>
      ) : null}
    </div>
  );
}

/** Sales > Quote report: quotes sent, won and lost, and how far off the price was. */
export function QuoteReportPage() {
  const { query, picker } = usePeriod();
  const page = useQuery({ queryKey: ["quote-report", query], queryFn: async () => unwrap(await api.GET("/api/v1/sales/quote-report", { params: { query } })) });
  const r = page.data?.report;
  return (
    <div className="space-y-6">
      <PageHeader title="Quote report" description="RFQs dated in the period: what you quoted, what you won, and how far above the winning rate you were when you lost. Amounts before GST." />
      {picker(page.data?.period)}
      {page.isLoading ? <Loading /> : page.error ? <ErrorText error={page.error} /> : !page.data?.allowed ? <Upgrade plan={page.data!.needs_plan} /> : r ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Quotes sent" value={r.quotes_sent} note={`${r.marketplace_quotes} on the marketplace · ${r.rfqs_opened} marketplace RFQs opened`} />
          <Stat label="Win rate" value={r.win_rate != null ? `${r.win_rate}%` : "—"} note={`${r.won} won · ${r.lost} lost · ${r.waiting} waiting`} />
          <Stat label="Value won" value={rupees(r.value_won)} />
          <Stat label="Price gap when lost" value={r.average_price_gap_percent != null ? `${r.average_price_gap_percent}% above` : "—"}
            note={r.lines_lost_on_price ? `Average over ${r.lines_lost_on_price} line(s) awarded to someone else` : "No lines lost on price"} />
        </div>
      ) : null}
    </div>
  );
}
