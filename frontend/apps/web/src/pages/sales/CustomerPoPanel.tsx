import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { CustomerPoFields, poDetailsBody, poDetailsFrom } from "../../components/CustomerPoFields";
import { Badge, Card, ErrorText, Field, Loading, Modal } from "../../components/ui";
import { day, money, rupees } from "../../lib/format";
import { PdfButton } from "../../components/PdfButton";
import { JOB_STATUSES, JobModal, STATUS_TONE } from "../production/JobsPage";

type Order = Schemas["SalesOrderOut"];
type Activity = Schemas["ActivityOut"];

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";

/** How the customer's PO came in, its name and value, the company's own fields and the PO file. */
export function CustomerPoCard({ order, onSaved }: { order: Order; onSaved: (o: Order) => void }) {
  const [editing, setEditing] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const path = { params: { path: { order_id: order.id } } };
  const attach = useMutation({
    mutationFn: async (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return unwrap(await api.POST("/api/v1/sales-orders/{order_id}/request-file", {
        ...path, body: body as unknown as { file: string }, bodySerializer: (b) => b as unknown as FormData,
      }));
    },
    onSuccess: onSaved,
  });
  const detach = useMutation({
    mutationFn: async () => unwrap(await api.DELETE("/api/v1/sales-orders/{order_id}/request-file", path)),
    onSuccess: onSaved,
  });
  const items = Number(order.foreign_taxable_value);
  const mismatch = order.po_value != null && Math.abs(Number(order.po_value) - items) >= 0.5;

  return (
    <Card
      title="The customer's PO"
      description="How it came in and what your team calls it."
      actions={order.edit_po_details ? <button type="button" className="btn-secondary py-1" onClick={() => setEditing(true)}>Edit details</button> : null}
    >
      <dl className="grid gap-4 text-sm sm:grid-cols-4">
        <div><dt className="text-gray-500">PO name</dt><dd className="font-semibold text-navy-900">{order.po_name || "—"}</dd>
          {order.customer_po_number ? <dd className="text-xs text-gray-500">Their number: {order.customer_po_number}</dd> : null}</div>
        <div><dt className="text-gray-500">Received via</dt><dd>{order.received_via || "Not recorded"}</dd>
          {order.received_from ? <dd className="text-xs text-gray-500">{order.received_from}</dd> : null}</div>
        <div><dt className="text-gray-500">Received on</dt><dd>{when(order.received_at)}</dd></div>
        <div>
          <dt className="text-gray-500">PO value</dt>
          <dd>{order.po_value != null ? money(order.po_value, order.currency) : "—"}</dd>
          {mismatch ? <dd className="text-xs font-semibold text-amber-700">Items come to {money(items, order.currency)}</dd> : null}
        </div>
        {order.custom_fields.map((f) => (
          <div key={f.id}><dt className="text-gray-500">{f.name}</dt><dd>{f.value ? (f.kind === "date" ? day(f.value) : f.value) : "—"}</dd></div>
        ))}
      </dl>
      <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-gray-100 pt-3 text-sm">
        <span className="text-gray-500">PO file:</span>
        {order.request_file_url ? (
          <>
            <PdfButton url={order.request_file_url} label={order.request_file_name} className="btn-link" />
            {order.edit_po_details ? (
              <button type="button" className="btn-link text-red-600" disabled={detach.isPending}
                onClick={() => window.confirm("Remove the PO file?") && detach.mutate()}>Remove</button>
            ) : null}
          </>
        ) : <span className="text-gray-500">none attached</span>}
        {order.edit_po_details ? (
          <>
            <input ref={fileInput} type="file" className="sr-only" aria-label="PO file" accept=".pdf,.png,.jpg,.jpeg,.doc,.docx,.xls,.xlsx,.eml,.msg"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) attach.mutate(f); e.target.value = ""; }} />
            <button type="button" className="btn-secondary py-1" disabled={attach.isPending} onClick={() => fileInput.current?.click()}>
              {attach.isPending ? "Uploading…" : order.request_file_url ? "Replace" : "Attach the PO"}
            </button>
          </>
        ) : null}
      </div>
      <ErrorText error={attach.error ?? detach.error} />
      {editing ? <EditPoDetails order={order} onClose={() => setEditing(false)} onSaved={(o) => { onSaved(o); setEditing(false); }} /> : null}
    </Card>
  );
}

function EditPoDetails({ order, onClose, onSaved }: { order: Order; onClose: () => void; onSaved: (o: Order) => void }) {
  const [po, setPo] = useState(() => poDetailsFrom(order));
  const save = useMutation({
    mutationFn: async () => unwrap(await api.PUT("/api/v1/sales-orders/{order_id}/po-details", {
      params: { path: { order_id: order.id } }, body: poDetailsBody(po),
    })),
    onSuccess: onSaved,
  });
  return (
    <Modal title={`The customer's PO · ${order.number}`} onClose={onClose} wide footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={save.isPending} onClick={() => save.mutate()}>Save</button>
      </>
    }>
      <div className="grid gap-4 sm:grid-cols-2">
        <CustomerPoFields value={po} onChange={setPo} customerId={order.customer.id} orderDate={order.order_date}
          currency={order.currency} itemsTotal={Number(order.foreign_taxable_value)} isNew={false} />
      </div>
      <ErrorText error={save.error} />
    </Modal>
  );
}

/** The order's job: its project status, and what it's worth against what it has cost. */
export function OrderJobCard({ order, writable, onChanged }: { order: Order; writable: boolean; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const job = order.job!;
  const manage = job.can_open && writable && job.status !== "cancelled";
  const status = useMutation({
    mutationFn: async (next: string) => unwrap(await api.POST("/api/v1/jobs/{job_id}/status", { params: { path: { job_id: job.id } }, body: { status: next } })),
    onSuccess: onChanged,
  });
  const costs = Object.entries(job.costs_by_kind as Record<string, string>).filter(([, v]) => Number(v) !== 0);
  return (
    <Card
      title={`Job ${job.number}`}
      description="Every confirmed customer PO has a job, so its costs and margin can be kept from day one."
      actions={job.can_open ? <button type="button" className="btn-secondary py-1" onClick={() => setOpen(true)}>Open the job</button> : null}
    >
      <div className="grid gap-4 text-sm sm:grid-cols-4">
        <div>
          <p className="text-gray-500">Project status</p>
          {manage ? (
            <select className="field-input mt-1" aria-label="Project status" value={job.status} disabled={status.isPending}
              onChange={(e) => status.mutate(e.target.value)}>
              {JOB_STATUSES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </select>
          ) : <Badge tone={STATUS_TONE[job.status] ?? "gray"}>{job.status_label}</Badge>}
        </div>
        <div><p className="text-gray-500">Value</p><p className="font-semibold">{rupees(job.value)}</p></div>
        <div><p className="text-gray-500">Cost so far</p><p className="font-semibold">{rupees(job.cost)}</p>
          {costs.length ? <p className="text-xs text-gray-500">{costs.map(([k, v]) => `${k} ${rupees(v)}`).join(" · ")}</p> : null}</div>
        <div><p className="text-gray-500">Margin</p>
          <p className={`font-semibold ${Number(job.margin) < 0 ? "text-red-700" : "text-green-700"}`}>
            {rupees(job.margin)}{job.margin_percent != null ? ` (${Number(job.margin_percent)}%)` : ""}
          </p></div>
      </div>
      <ErrorText error={status.error} />
      {open ? <JobModal jobId={job.id} manage={job.can_open && writable} onClose={() => { setOpen(false); onChanged(); }} /> : null}
    </Card>
  );
}

const ACTIVITY_KINDS = [
  ["call", "Call"],
  ["email_in", "Email received"],
  ["email_out", "Email sent"],
  ["task", "Task"],
  ["note", "Note"],
] as const;

/** Calls, emails, tasks and notes on the order. */
export function ActivitiesCard({ order, canAdd, onChanged }: { order: Order; canAdd: boolean; onChanged: () => void }) {
  const queryClient = useQueryClient();
  const key = ["order-activities", order.id];
  const list = useQuery({
    queryKey: key,
    queryFn: async () => unwrap(await api.GET("/api/v1/sales-orders/{order_id}/activities", { params: { path: { order_id: order.id } } })),
  });
  const [kind, setKind] = useState("call");
  const [subject, setSubject] = useState("");
  const [contact, setContact] = useState("");
  const [due, setDue] = useState("");
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: key });
    onChanged();
  };
  const add = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/sales-orders/{order_id}/activities", {
      params: { path: { order_id: order.id } }, body: { kind, subject, contact, done: false, due_date: kind === "task" && due ? due : null },
    })),
    onSuccess: () => {
      setSubject("");
      setContact("");
      setDue("");
      refresh();
    },
  });
  const tick = useMutation({
    mutationFn: async (a: Activity) => unwrap(await api.PUT("/api/v1/sales-orders/{order_id}/activities/{activity_id}", {
      params: { path: { order_id: order.id, activity_id: a.id } },
      body: { kind: a.kind, subject: a.subject, contact: a.contact, happened_at: a.happened_at, due_date: a.due_date, done: !a.done },
    })),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: async (a: Activity) => unwrap(await api.DELETE("/api/v1/sales-orders/{order_id}/activities/{activity_id}", {
      params: { path: { order_id: order.id, activity_id: a.id } },
    })),
    onSuccess: refresh,
  });
  const rows = list.data ?? [];
  return (
    <Card title="Activities" description="Calls, emails, tasks and notes about this order, so anyone can pick it up.">
      {list.isLoading ? <Loading /> : list.error ? <ErrorText error={list.error} /> : rows.length === 0 ? (
        <p className="text-sm text-gray-500">Nothing logged yet.</p>
      ) : (
        <ul className="divide-y divide-gray-100">
          {rows.map((a) => (
            <li key={a.id} className="flex items-start justify-between gap-3 py-2 text-sm">
              <div className="flex items-start gap-2">
                {a.kind === "task" ? (
                  <input type="checkbox" className="mt-1" aria-label={`Done: ${a.subject}`} checked={a.done} disabled={!canAdd || tick.isPending}
                    onChange={() => tick.mutate(a)} />
                ) : null}
                <div>
                  <p className={`font-semibold text-navy-900 ${a.kind === "task" && a.done ? "line-through text-gray-500" : ""}`}>
                    <Badge tone={a.kind === "task" && !a.done ? "amber" : "gray"}>{a.kind_label}</Badge> {a.subject}
                  </p>
                  <p className="text-xs text-gray-500">
                    {[a.contact, a.kind === "task" ? (a.due_date ? `due ${day(a.due_date)}` : "") : when(a.happened_at), a.user].filter(Boolean).join(" · ")}
                  </p>
                </div>
              </div>
              {canAdd ? (
                <button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Delete ${a.subject}`}
                  onClick={() => window.confirm("Delete this activity?") && remove.mutate(a)}>✕</button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <ErrorText error={tick.error ?? remove.error} />
      {canAdd ? (
        <form
          className="mt-4 grid gap-3 border-t border-gray-100 pt-4 sm:grid-cols-4"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate();
          }}
        >
          <Field label="Kind">
            {(id) => (
              <select id={id} className="field-input" value={kind} onChange={(e) => setKind(e.target.value)}>
                {ACTIVITY_KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            )}
          </Field>
          <div className="sm:col-span-2">
            <Field label={kind === "task" ? "To do" : "About"}>
              {(id) => <input id={id} className="field-input" maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />}
            </Field>
          </div>
          {kind === "task" ? (
            <Field label="Due">{(id) => <input id={id} type="date" className="field-input" value={due} onChange={(e) => setDue(e.target.value)} />}</Field>
          ) : (
            <Field label="With">{(id) => <input id={id} className="field-input" maxLength={200} value={contact} onChange={(e) => setContact(e.target.value)} />}</Field>
          )}
          <div className="flex justify-end sm:col-span-4">
            <ErrorText error={add.error} />
            <button type="submit" className="btn-primary" disabled={!subject.trim() || add.isPending}>{kind === "task" ? "Add task" : "Log it"}</button>
          </div>
        </form>
      ) : null}
    </Card>
  );
}
