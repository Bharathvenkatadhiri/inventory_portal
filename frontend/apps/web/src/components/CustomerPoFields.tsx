import { api, unwrap, type Schemas } from "@makesetu/api";
import { useQuery } from "@tanstack/react-query";

import { money } from "../lib/format";
import { Field } from "./ui";

/** How a customer PO came in, its name and value, and the company's own fields (Settings → Names and sources). */
export type PoDetails = {
  po_name: string;
  po_value: string;
  received_via_id: number | null;
  received_from: string;
  received_at: string; // datetime-local, in the browser's time
  extra: Record<string, string>;
};

type OrderWithPo = Pick<Schemas["SalesOrderOut"], "po_name" | "po_value" | "received_via_id" | "received_from" | "received_at" | "extra">;

const pad = (n: number) => String(n).padStart(2, "0");
const toLocalInput = (iso: string | null | undefined) => {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

export function poDetailsFrom(order: OrderWithPo | null): PoDetails {
  return {
    po_name: order?.po_name ?? "",
    po_value: order?.po_value != null ? String(Number(order.po_value)) : "",
    received_via_id: order?.received_via_id ?? null,
    received_from: order?.received_from ?? "",
    received_at: toLocalInput(order?.received_at),
    extra: Object.fromEntries(Object.entries(order?.extra ?? {}).map(([k, v]) => [k, String(v ?? "")])),
  };
}

/** The request body fields for PoDetails. */
export function poDetailsBody(d: PoDetails) {
  return {
    po_name: d.po_name.trim(),
    po_value: d.po_value.trim() === "" ? null : d.po_value.trim(),
    received_via_id: d.received_via_id,
    received_from: d.received_from,
    received_at: d.received_at ? new Date(d.received_at).toISOString() : null,
    extra: d.extra,
  };
}

const FROM_LABEL: Record<string, string> = { email: "Their email", phone: "Phone number and caller", note: "Details" };

export function useInChannels() {
  return useQuery({
    queryKey: ["channels", "in"],
    queryFn: async () => unwrap(await api.GET("/api/v1/settings/channels", { params: { query: { direction: "in" } } })),
  });
}

export function CustomerPoFields({ value, onChange, customerId, orderDate, currency, itemsTotal, isNew }: {
  value: PoDetails;
  onChange: (next: PoDetails) => void;
  customerId: number | null;
  orderDate: string;
  currency: string;
  itemsTotal: number | null; // the items' taxable value, in the order's currency
  isNew: boolean; // a new order takes the next PO name when left empty
}) {
  const channels = useInChannels();
  const fields = useQuery({ queryKey: ["custom-fields"], queryFn: async () => unwrap(await api.GET("/api/v1/settings/custom-fields")) });
  const next = useQuery({
    queryKey: ["next-po-name", customerId, orderDate],
    queryFn: async () => unwrap(await api.GET("/api/v1/sales-orders/next-po-name", {
      params: { query: { customer_id: customerId ?? undefined, order_date: orderDate || undefined } },
    })),
  });
  const set = (patch: Partial<PoDetails>) => onChange({ ...value, ...patch });
  const via = (channels.data ?? []).find((c) => c.id === value.received_via_id);
  const automatic = next.data?.automatic ?? false;
  const locked = automatic && !(next.data?.allow_override ?? true);
  const suggestion = next.data?.po_name ?? "";
  const poValue = Number(value.po_value);
  const mismatch = value.po_value.trim() !== "" && itemsTotal !== null && Math.abs(poValue - itemsTotal) >= 0.5;

  return (
    <>
      <Field
        label="PO name"
        hint={automatic
          ? (value.po_name ? "Your company's name for this PO." : isNew ? `Leave empty for the next name: ${suggestion}.` : "Leave empty for the next name in your series.")
          : "Your team's name for this PO, e.g. DEC-OPN9. Set a format under Settings → Names and sources."}
      >
        {(id) => (
          <input id={id} className="field-input" maxLength={60} value={value.po_name} disabled={locked && !value.po_name}
            placeholder={automatic ? suggestion : ""} onChange={(e) => set({ po_name: e.target.value })} />
        )}
      </Field>
      <Field label="Received via" hint="How the customer's PO reached you.">
        {(id) => (
          <select id={id} className="field-input" value={value.received_via_id ?? ""}
            onChange={(e) => set({ received_via_id: e.target.value ? Number(e.target.value) : null })}>
            <option value="">Not recorded</option>
            {(channels.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        )}
      </Field>
      {via && via.asks_for !== "partner" ? (
        <Field label={FROM_LABEL[via.asks_for] ?? "From"}>
          {(id) => (
            <input id={id} className="field-input" maxLength={200} value={value.received_from}
              type={via.asks_for === "email" ? "email" : "text"}
              placeholder={via.asks_for === "phone" ? "98400 12345, Ravi (purchase)" : ""}
              onChange={(e) => set({ received_from: e.target.value })} />
          )}
        </Field>
      ) : (
        <Field label="From">
          {(id) => <input id={id} className="field-input" maxLength={200} value={value.received_from} placeholder="Who sent it" onChange={(e) => set({ received_from: e.target.value })} />}
        </Field>
      )}
      <Field label="Received on">
        {(id) => <input id={id} type="datetime-local" className="field-input" value={value.received_at} onChange={(e) => set({ received_at: e.target.value })} />}
      </Field>
      <Field label={`PO value (${currency === "INR" ? "₹" : currency}, before GST)`} hint="As written on the PO, to check against the items.">
        {(id) => (
          <div>
            <input id={id} className="field-input" inputMode="decimal" value={value.po_value} onChange={(e) => set({ po_value: e.target.value })} />
            {mismatch ? (
              <p className="mt-1 text-xs font-semibold text-amber-700" role="status">
                The items come to {money(itemsTotal ?? 0, currency)}, but the PO says {money(poValue, currency)}.
              </p>
            ) : null}
          </div>
        )}
      </Field>
      {(fields.data ?? []).map((f) => {
        const v = value.extra[String(f.id)] ?? "";
        const put = (x: string) => set({ extra: { ...value.extra, [String(f.id)]: x } });
        return (
          <Field key={f.id} label={`${f.name}${f.required ? "" : " (optional)"}`}>
            {(id) => f.kind === "list" ? (
              <select id={id} className="field-input" value={v} onChange={(e) => put(e.target.value)}>
                <option value="">Choose</option>
                {f.choices.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            ) : (
              <input id={id} className="field-input" value={v} type={f.kind === "date" ? "date" : "text"}
                inputMode={f.kind === "number" ? "decimal" : undefined} onChange={(e) => put(e.target.value)} />
            )}
          </Field>
        );
      })}
    </>
  );
}
