import { api, unwrap, type Schemas } from "@makesetu/api";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { money } from "../../lib/format";

/** One cost working step on a quotation line, as typed. */
export type Step = {
  key: number; process_id: number | null; description: string; hours_per_unit: string; rate_per_hour: string;
  cost_per_unit: string; vendor_id: number | null;
};
let nextKey = 1;

export const blankStep = (): Step =>
  ({ key: nextKey++, process_id: null, description: "", hours_per_unit: "", rate_per_hour: "", cost_per_unit: "", vendor_id: null });

export const stepsFrom = (ops: Schemas["QuoteOperationOut"][]): Step[] => ops.map((o) => ({
  key: nextKey++, process_id: o.process_id ?? null, description: o.description,
  hours_per_unit: Number(o.hours_per_unit) ? String(Number(o.hours_per_unit)) : "",
  rate_per_hour: Number(o.rate_per_hour) ? String(Number(o.rate_per_hour)) : "",
  cost_per_unit: Number(o.cost_per_unit) ? String(Number(o.cost_per_unit)) : "", vendor_id: o.vendor_id ?? null,
}));

const blank = (v: string) => (v.trim() === "" ? null : v.trim());

/** The request body; steps with nothing in them are left out. */
export function stepsBody(steps: Step[]) {
  return steps
    .filter((s) => s.process_id !== null || s.description.trim() || s.vendor_id !== null || Number(s.cost_per_unit) || Number(s.hours_per_unit))
    .map((s) => ({
      process_id: s.process_id, description: s.description.trim(), hours_per_unit: blank(s.hours_per_unit),
      rate_per_hour: blank(s.rate_per_hour), cost_per_unit: blank(s.cost_per_unit), vendor_id: s.vendor_id,
    }));
}

/** Cost a piece in rupees: hours × rate (the process's rate when none is typed) + cost a piece, over the steps. */
export function unitCost(steps: Step[], processRate: (id: number) => number = () => 0) {
  return steps.reduce((sum, s) => {
    const rate = s.rate_per_hour.trim() !== "" ? Number(s.rate_per_hour) || 0 : s.process_id !== null ? processRate(s.process_id) : 0;
    return sum + (Number(s.hours_per_unit) || 0) * rate + (Number(s.cost_per_unit) || 0);
  }, 0);
}

/** The rate a cost suggests with a margin, in the quotation's currency (2 decimals). */
export function suggestedRate(cost: number, marginPercent: number, exchangeRate = 1) {
  if (!(cost > 0) || !(exchangeRate > 0)) return null;
  return Math.round((cost * (1 + (marginPercent || 0) / 100)) / exchangeRate * 100) / 100;
}

/** How a line's price is worked out: processes and hours, material and outside work. Only our team sees it. */
export function CostWorkingsEditor({ steps, onChange, line, currency, exchangeRate, onUseRate }: {
  steps: Step[]; onChange: (steps: Step[]) => void; line: number; currency: string; exchangeRate: number;
  onUseRate: (rate: string) => void;
}) {
  const processes = useQuery({
    queryKey: ["processes", "active"],
    queryFn: async () => unwrap(await api.GET("/api/v1/processes", { params: { query: { active: true } } })),
  });
  const suppliers = useQuery({ queryKey: ["purchase-suppliers"], retry: false, queryFn: async () => unwrap(await api.GET("/api/v1/purchase/suppliers")) });
  const [margin, setMargin] = useState("15");
  const rateOf = (id: number) => Number((processes.data ?? []).find((p) => p.id === id)?.rate_per_hour ?? 0);
  const set = (key: number, patch: Partial<Step>) => onChange(steps.map((s) => (s.key === key ? { ...s, ...patch } : s)));
  const cost = unitCost(steps, rateOf);
  const rate = suggestedRate(cost, Number(margin), currency === "INR" ? 1 : exchangeRate);
  const label = (n: number, what: string) => `${what}, line ${line} step ${n}`;

  return (
    <div className="rounded-md border border-gray-200 bg-gray-50 p-3">
      <p className="mb-2 text-xs text-gray-500">Cost workings, a piece, in rupees. Only your team sees these; the customer sees the rate.</p>
      {steps.length ? (
        <table className="w-full">
          <thead><tr>
            <th scope="col" className="table-head">Process or item</th><th scope="col" className="table-head w-24">Hours a piece</th>
            <th scope="col" className="table-head w-24">₹ an hour</th><th scope="col" className="table-head w-24">+ ₹ a piece</th>
            <th scope="col" className="table-head">Vendor (outside work)</th><th scope="col" className="table-head w-24 text-right">₹ a piece</th>
            <th scope="col" className="table-head w-8"><span className="sr-only">Remove</span></th>
          </tr></thead>
          <tbody>
            {steps.map((s, i) => {
              const hourRate = s.rate_per_hour.trim() !== "" ? Number(s.rate_per_hour) || 0 : s.process_id !== null ? rateOf(s.process_id) : 0;
              return (
                <tr key={s.key}>
                  <td className="table-cell">
                    <select className="field-input" aria-label={label(i + 1, "Process")} value={s.process_id ?? ""}
                      onChange={(e) => set(s.key, { process_id: e.target.value ? Number(e.target.value) : null })}>
                      <option value="">No process (material, other)</option>
                      {(processes.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    </select>
                    <input className="field-input mt-1 text-xs" placeholder="e.g. EN8 bar 1.2 kg at ₹85" aria-label={label(i + 1, "What it is")}
                      maxLength={100} value={s.description} onChange={(e) => set(s.key, { description: e.target.value })} />
                  </td>
                  <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={label(i + 1, "Hours a piece")} value={s.hours_per_unit} onChange={(e) => set(s.key, { hours_per_unit: e.target.value })} /></td>
                  <td className="table-cell">
                    <input className="field-input" inputMode="decimal" aria-label={label(i + 1, "Rate an hour")} value={s.rate_per_hour}
                      placeholder={s.process_id !== null && rateOf(s.process_id) ? String(rateOf(s.process_id)) : ""}
                      onChange={(e) => set(s.key, { rate_per_hour: e.target.value })} />
                  </td>
                  <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={label(i + 1, "Cost a piece")} value={s.cost_per_unit} onChange={(e) => set(s.key, { cost_per_unit: e.target.value })} /></td>
                  <td className="table-cell">
                    <select className="field-input" aria-label={label(i + 1, "Vendor")} value={s.vendor_id ?? ""}
                      onChange={(e) => set(s.key, { vendor_id: e.target.value ? Number(e.target.value) : null })}>
                      <option value="">In house</option>
                      {(suppliers.data ?? []).map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
                    </select>
                  </td>
                  <td className="table-cell text-right text-sm">{money((Number(s.hours_per_unit) || 0) * hourRate + (Number(s.cost_per_unit) || 0))}</td>
                  <td className="table-cell"><button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Remove ${label(i + 1, "step")}`} onClick={() => onChange(steps.filter((x) => x.key !== s.key))}>✕</button></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : null}
      <div className="mt-2 flex flex-wrap items-center gap-3 text-sm">
        <button type="button" className="btn-link" onClick={() => onChange([...steps, blankStep()])}>+ Add a step</button>
        {cost > 0 ? (
          <>
            <span className="ml-auto">Cost a piece <span className="font-semibold">{money(cost)}</span></span>
            <label className="flex items-center gap-1">
              + margin
              <input className="field-input w-16 py-1" inputMode="decimal" aria-label={`Margin %, line ${line}`} value={margin} onChange={(e) => setMargin(e.target.value)} />%
            </label>
            {rate != null ? (
              <button type="button" className="btn-secondary py-1" onClick={() => onUseRate(String(rate))}>Use {money(rate, currency)} as the rate</button>
            ) : <span className="text-xs text-gray-500">Enter the exchange rate to suggest a rate.</span>}
          </>
        ) : null}
      </div>
    </div>
  );
}
