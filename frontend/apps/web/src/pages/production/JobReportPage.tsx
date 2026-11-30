import { api, downloadFile, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { Badge, Card, Empty, ErrorText, Loading, Notice, PageHeader } from "../../components/ui";
import { day, rupees } from "../../lib/format";

type Group = Schemas["JobGroupOut"];

function percent(value: string | number | null | undefined) {
  return value == null ? "—" : `${Number(value).toFixed(1)}%`;
}

function tone(value: string | number | null | undefined): "green" | "amber" | "red" | "gray" {
  if (value == null) return "gray";
  const n = Number(value);
  return n < 0 ? "red" : n < 15 ? "amber" : "green";
}

/** Production > Jobs > Profitability: margin by customer and by month. */
export function JobReportPage() {
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const query = { ...(start ? { start } : {}), ...(end ? { end } : {}) };
  const report = useQuery({
    queryKey: ["jobs", "report", start, end],
    queryFn: async () => unwrap(await api.GET("/api/v1/jobs/report", { params: { query } })),
  });
  const r = report.data;
  const csv = useMutation({ mutationFn: async () => downloadFile(`/api/v1/jobs/report.csv?${new URLSearchParams(query).toString()}`) });

  const groups = (title: string, rows: Group[]) => (
    <Card title={title} className="overflow-x-auto">
      <table className="w-full min-w-[560px]">
        <thead className="border-b border-gray-100">
          <tr>
            <th scope="col" className="table-head">{title === "By customer" ? "Customer" : "Month ordered"}</th>
            <th scope="col" className="table-head text-right">Jobs</th>
            <th scope="col" className="table-head text-right">Value</th>
            <th scope="col" className="table-head text-right">Cost</th>
            <th scope="col" className="table-head text-right">Margin</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {rows.map((g) => (
            <tr key={g.key || g.label}>
              <td className="table-cell text-sm">{g.label}</td>
              <td className="table-cell text-right text-sm">{g.jobs}</td>
              <td className="table-cell text-right text-sm">{rupees(g.value)}</td>
              <td className="table-cell text-right text-sm">{rupees(g.cost)}</td>
              <td className="table-cell text-right text-sm">{rupees(g.margin)} <Badge tone={tone(g.margin_percent)}>{percent(g.margin_percent)}</Badge></td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Job profitability"
        description="Jobs ordered in the period (cancelled ones left out): value, cost so far and margin, before GST. Jobs still running will cost more yet."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <input type="date" className="field-input" aria-label="From" value={start} onChange={(e) => setStart(e.target.value)} />
            <input type="date" className="field-input" aria-label="To" value={end} onChange={(e) => setEnd(e.target.value)} />
            <button type="button" className="btn-secondary" disabled={csv.isPending} onClick={() => csv.mutate()}>Download CSV</button>
            <Link to="/production/jobs" className="btn-secondary">Jobs</Link>
          </div>
        }
      />
      <ErrorText error={csv.error} />
      {report.isLoading ? <Loading /> : report.error ? <ErrorText error={report.error} /> : !r ? null : r.jobs.length === 0 ? (
        <Empty title="No jobs in this period">Jobs count by the date they were ordered. This financial year is shown unless you pick dates.</Empty>
      ) : (
        <>
          <p className="text-sm text-gray-600">{day(r.start)} to {day(r.end)}</p>
          {r.truncated ? <Notice tone="amber">There are more jobs in this period than the report covers: the totals are for the first {r.total.jobs}. Pick a shorter period.</Notice> : null}
          <dl className="grid gap-3 sm:grid-cols-4">
            {[["Jobs", String(r.total.jobs)], ["Value", rupees(r.total.value)], ["Cost", rupees(r.total.cost)],
              ["Margin", `${rupees(r.total.margin)} (${percent(r.total.margin_percent)})`]].map(([label, value]) => (
              <div key={label} className="rounded-lg border border-gray-100 bg-white p-3">
                <dt className="text-xs text-gray-500">{label}</dt><dd className="text-lg font-semibold">{value}</dd>
              </div>
            ))}
          </dl>
          <div className="grid gap-6 lg:grid-cols-2">
            {groups("By customer", r.by_customer)}
            {groups("By month", r.by_month)}
          </div>
          <Card title="Jobs, lowest margin first" className="overflow-x-auto">
            <table className="w-full min-w-[640px]">
              <thead className="border-b border-gray-100">
                <tr>
                  <th scope="col" className="table-head">Job</th>
                  <th scope="col" className="table-head">Customer</th>
                  <th scope="col" className="table-head text-right">Value</th>
                  <th scope="col" className="table-head text-right">Cost</th>
                  <th scope="col" className="table-head text-right">Margin</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {[...r.jobs].sort((a, b) => Number(a.margin_percent ?? 0) - Number(b.margin_percent ?? 0)).map((j) => (
                  <tr key={j.id}>
                    <td className="table-cell text-sm"><span className="font-semibold">{j.number}</span> <span className="text-gray-500">{j.title}</span></td>
                    <td className="table-cell text-sm">{j.customer || "—"}</td>
                    <td className="table-cell text-right text-sm">{rupees(j.value)}</td>
                    <td className="table-cell text-right text-sm">{rupees(j.cost)}</td>
                    <td className="table-cell text-right text-sm">{rupees(j.margin)} <Badge tone={tone(j.margin_percent)}>{percent(j.margin_percent)}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}
