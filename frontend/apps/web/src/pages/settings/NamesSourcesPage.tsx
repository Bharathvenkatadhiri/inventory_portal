import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Badge, Card, Empty, ErrorText, Field, Loading, PageHeader, Toggle } from "../../components/ui";
import { rupees } from "../../lib/format";
import { useCan, useWritable } from "../../lib/session";

type Channel = Schemas["ChannelOut"];
type CustomField = Schemas["CustomFieldOut"];

export const ASKS_FOR = [
  ["email", "Email address"],
  ["phone", "Phone number and caller"],
  ["note", "A note"],
] as const;
const DIRECTIONS = [
  ["in", "Coming in (customer POs, vendor invoices)"],
  ["out", "Going out (our POs, invoices, challans)"],
  ["both", "Both"],
] as const;
const KINDS = [
  ["text", "Text"],
  ["number", "Number"],
  ["date", "Date"],
  ["list", "List"],
] as const;

export function NamesSourcesPage() {
  const can = useCan();
  const writable = useWritable();
  const manage = can("org.manage") && writable;
  return (
    <div className="space-y-6">
      <PageHeader
        title="Names and sources"
        description="How your customer POs are named, the ways documents reach you, and the extra fields you keep on each customer PO."
      />
      <PoNames manage={manage} />
      <Sources manage={manage} />
      <OwnFields manage={manage} />
      {can("job.manage") ? <Processes manage={writable} /> : null}
    </div>
  );
}

function PoNames({ manage }: { manage: boolean }) {
  const queryClient = useQueryClient();
  const setting = useQuery({ queryKey: ["po-names"], queryFn: async () => unwrap(await api.GET("/api/v1/settings/po-names")) });
  const [format, setFormat] = useState<string | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async (body: Schemas["PoNamingIn"]) => unwrap(await api.PUT("/api/v1/settings/po-names", { body })),
    onSuccess: (data) => {
      queryClient.setQueryData(["po-names"], data);
      setFormat(null);
      setNext(null);
    },
  });
  if (setting.isLoading) return <Card title="PO names"><Loading /></Card>;
  if (setting.error || !setting.data) return <Card title="PO names"><ErrorText error={setting.error} /></Card>;
  const s = setting.data;
  return (
    <Card
      title="PO names"
      description="The name your team uses for each customer PO, e.g. DEC-OPN9. Your order numbers (SO-…) and GST invoice numbers don't change."
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate({ format: format ?? s.format, next_number: next === null || next === "" ? undefined : Number(next) });
        }}
      >
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <Field
              label="Format"
              hint="Leave empty to type names by hand. Tokens: {n} running number ({n:3} gives 009), {MON} DEC, {MM} 12, {YYYY} 2026, {YY} 26, {FY} 2627, {CUST} customer code."
            >
              {(id) => (
                <input id={id} className="field-input font-mono" disabled={!manage} value={format ?? s.format}
                  placeholder="{MON}-OPN{n}" onChange={(e) => setFormat(e.target.value)} />
              )}
            </Field>
          </div>
          <Field label="Next number">
            {(id) => (
              <input id={id} type="number" min={1} className="field-input" disabled={!manage} value={next ?? String(s.next_number)}
                onChange={(e) => setNext(e.target.value)} />
            )}
          </Field>
        </div>
        <p className="text-sm text-gray-600">
          {s.format ? <>The next customer PO will be named <span className="font-mono font-semibold text-navy-900">{s.example}</span>.</> : "No format: PO names are typed on each order, or left empty."}
        </p>
        <ErrorText error={save.error} />
        {manage ? (
          <div className="flex justify-end">
            <button type="submit" className="btn-primary" disabled={save.isPending || (format === null && next === null)}>
              {save.isPending ? "Saving…" : "Save format"}
            </button>
          </div>
        ) : null}
      </form>
      <div className="mt-4 space-y-3 border-t border-gray-100 pt-4">
        <Toggle label="Restart the number each month" description="DEC-OPN1, DEC-OPN2… then JAN-OPN1." checked={s.reset_monthly}
          disabled={!manage || save.isPending} onChange={(value) => save.mutate({ reset_monthly: value })} />
        <Toggle label="Let people type their own name" description="Otherwise every customer PO takes the next name in the series." checked={s.allow_override}
          disabled={!manage || save.isPending} onChange={(value) => save.mutate({ allow_override: value })} />
      </div>
    </Card>
  );
}

function Sources({ manage }: { manage: boolean }) {
  const queryClient = useQueryClient();
  const sources = useQuery({ queryKey: ["channels"], queryFn: async () => unwrap(await api.GET("/api/v1/settings/channels")) });
  const [name, setName] = useState("");
  const [asksFor, setAsksFor] = useState("phone");
  const [direction, setDirection] = useState("in");
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["channels"] });
  const add = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/settings/channels", { body: { name, asks_for: asksFor, direction } })),
    onSuccess: () => {
      setName("");
      refresh();
    },
  });
  const toggle = useMutation({
    mutationFn: async (c: Channel) => unwrap(await api.PUT("/api/v1/settings/channels/{channel_id}", {
      params: { path: { channel_id: c.id } }, body: { name: c.name, asks_for: c.asks_for, direction: c.direction, is_active: !c.is_active },
    })),
    onSuccess: refresh,
  });
  return (
    <Card title="Sources" description="The ways customer POs and other documents reach you, or go out. Email, Phone and MakeSetu are built in.">
      {sources.isLoading ? <Loading /> : sources.error ? <ErrorText error={sources.error} /> : (
        <ul className="divide-y divide-gray-100 rounded-lg border border-gray-200">
          {(sources.data ?? []).map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-3 px-3 py-2">
              <div>
                <p className="text-sm font-semibold text-navy-900">
                  {c.name} {c.built_in ? <Badge>Built in</Badge> : null} {!c.is_active ? <Badge tone="amber">Switched off</Badge> : null}
                </p>
                <p className="text-xs text-gray-500">{c.direction_label} · asks for {c.asks_for_label.toLowerCase()}</p>
              </div>
              {manage && !c.built_in ? (
                <button type="button" className="btn-secondary py-1" disabled={toggle.isPending} onClick={() => toggle.mutate(c)}>
                  {c.is_active ? "Switch off" : "Switch on"}
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <ErrorText error={toggle.error} />
      {manage ? (
        <form
          className="mt-4 grid gap-3 border-t border-gray-100 pt-4 sm:grid-cols-4"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate();
          }}
        >
          <Field label="New source">
            {(id) => <input id={id} className="field-input" value={name} placeholder="e.g. WhatsApp" onChange={(e) => setName(e.target.value)} />}
          </Field>
          <Field label="Asks for">
            {(id) => (
              <select id={id} className="field-input" value={asksFor} onChange={(e) => setAsksFor(e.target.value)}>
                {ASKS_FOR.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            )}
          </Field>
          <Field label="Used for">
            {(id) => (
              <select id={id} className="field-input" value={direction} onChange={(e) => setDirection(e.target.value)}>
                {DIRECTIONS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            )}
          </Field>
          <div className="flex items-end">
            <button type="submit" className="btn-primary w-full" disabled={!name.trim() || add.isPending}>Add source</button>
          </div>
          <div className="sm:col-span-4"><ErrorText error={add.error} /></div>
        </form>
      ) : null}
    </Card>
  );
}

function OwnFields({ manage }: { manage: boolean }) {
  const queryClient = useQueryClient();
  const list = useQuery({ queryKey: ["custom-fields"], queryFn: async () => unwrap(await api.GET("/api/v1/settings/custom-fields")) });
  const [name, setName] = useState("");
  const [kind, setKind] = useState("text");
  const [choices, setChoices] = useState("");
  const [required, setRequired] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["custom-fields"] });
  const add = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/settings/custom-fields", {
      body: { name, kind, required, choices: kind === "list" ? choices.split(",").map((c) => c.trim()).filter(Boolean) : [] },
    })),
    onSuccess: () => {
      setName("");
      setChoices("");
      setRequired(false);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: async (f: CustomField) => unwrap(await api.DELETE("/api/v1/settings/custom-fields/{field_id}", { params: { path: { field_id: f.id } } })),
    onSuccess: refresh,
  });
  const fields = list.data ?? [];
  return (
    <Card title="Your own fields on customer POs" description="Extra details your team keeps on each customer PO, such as Project or Plant. They appear on New sales order and on the order page.">
      {list.isLoading ? <Loading /> : list.error ? <ErrorText error={list.error} /> : fields.length === 0 ? (
        <Empty title="No fields of your own yet" />
      ) : (
        <ul className="divide-y divide-gray-100 rounded-lg border border-gray-200">
          {fields.map((f) => (
            <li key={f.id} className="flex items-center justify-between gap-3 px-3 py-2">
              <div>
                <p className="text-sm font-semibold text-navy-900">{f.name} {f.required ? <Badge tone="amber">Required</Badge> : null}</p>
                <p className="text-xs text-gray-500">
                  {KINDS.find(([k]) => k === f.kind)?.[1] ?? f.kind}{f.kind === "list" ? `: ${f.choices.join(", ")}` : ""}
                </p>
              </div>
              {manage ? (
                <button type="button" className="btn-secondary py-1" disabled={remove.isPending}
                  onClick={() => window.confirm(`Remove ${f.name}? Orders keep what was entered, but it won't be shown.`) && remove.mutate(f)}>
                  Remove
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <ErrorText error={remove.error} />
      {manage ? (
        <form
          className="mt-4 grid gap-3 border-t border-gray-100 pt-4 sm:grid-cols-4"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate();
          }}
        >
          <Field label="New field">
            {(id) => <input id={id} className="field-input" value={name} placeholder="e.g. Project" onChange={(e) => setName(e.target.value)} />}
          </Field>
          <Field label="Kind">
            {(id) => (
              <select id={id} className="field-input" value={kind} onChange={(e) => setKind(e.target.value)}>
                {KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            )}
          </Field>
          {kind === "list" ? (
            <Field label="Choices" hint="Separate with commas.">
              {(id) => <input id={id} className="field-input" value={choices} placeholder="Metro, Dam" onChange={(e) => setChoices(e.target.value)} />}
            </Field>
          ) : (
            <label className="flex items-end gap-2 pb-2 text-sm text-gray-700">
              <input type="checkbox" checked={required} onChange={(e) => setRequired(e.target.checked)} /> Required
            </label>
          )}
          <div className="flex items-end gap-2">
            {kind === "list" ? (
              <label className="flex items-center gap-2 pb-2 text-sm text-gray-700">
                <input type="checkbox" checked={required} onChange={(e) => setRequired(e.target.checked)} /> Required
              </label>
            ) : null}
            <button type="submit" className="btn-primary flex-1" disabled={!name.trim() || add.isPending}>Add field</button>
          </div>
          <div className="sm:col-span-4"><ErrorText error={add.error} /></div>
        </form>
      ) : null}
    </Card>
  );
}


/** Operations (turning, grinding, plating…) and their hourly rates, used on vendor invoices and cost workings. */
function Processes({ manage }: { manage: boolean }) {
  const queryClient = useQueryClient();
  const list = useQuery({ queryKey: ["processes", "all"], queryFn: async () => unwrap(await api.GET("/api/v1/processes")) });
  const [name, setName] = useState("");
  const [rate, setRate] = useState("");
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["processes"] });
  const add = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/processes", { body: { name, rate_per_hour: rate.trim() === "" ? null : rate } })),
    onSuccess: () => {
      setName("");
      setRate("");
      refresh();
    },
  });
  const toggle = useMutation({
    mutationFn: async (p: Schemas["ProcessOut"]) => unwrap(await api.PUT("/api/v1/processes/{process_id}", {
      params: { path: { process_id: p.id } }, body: { name: p.name, rate_per_hour: p.rate_per_hour, is_active: !p.is_active },
    })),
    onSuccess: refresh,
  });
  const rows = list.data ?? [];
  return (
    <Card title="Processes" description="The operations you and your vendors do, with an hourly rate. Vendor invoices on a sales order record them with their hours.">
      {list.isLoading ? <Loading /> : list.error ? <ErrorText error={list.error} /> : rows.length === 0 ? (
        <Empty title="No processes yet" />
      ) : (
        <ul className="divide-y divide-gray-100 rounded-lg border border-gray-200">
          {rows.map((p) => (
            <li key={p.id} className="flex items-center justify-between gap-3 px-3 py-2">
              <p className="text-sm font-semibold text-navy-900">
                {p.name} {!p.is_active ? <Badge tone="amber">Switched off</Badge> : null}
                <span className="ml-2 text-xs font-normal text-gray-500">{p.rate_per_hour != null ? `${rupees(p.rate_per_hour)} an hour` : "no rate"}</span>
              </p>
              {manage ? (
                <button type="button" className="btn-secondary py-1" disabled={toggle.isPending} onClick={() => toggle.mutate(p)}>
                  {p.is_active ? "Switch off" : "Switch on"}
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <ErrorText error={toggle.error} />
      {manage ? (
        <form className="mt-4 grid gap-3 border-t border-gray-100 pt-4 sm:grid-cols-3" onSubmit={(event) => { event.preventDefault(); add.mutate(); }}>
          <Field label="New process">{(id) => <input id={id} className="field-input" maxLength={80} placeholder="e.g. CNC turning" value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          <Field label="Rate per hour (₹, optional)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} />}</Field>
          <div className="flex items-end"><button type="submit" className="btn-primary w-full" disabled={!name.trim() || add.isPending}>Add process</button></div>
          <div className="sm:col-span-3"><ErrorText error={add.error} /></div>
        </form>
      ) : null}
    </Card>
  );
}
