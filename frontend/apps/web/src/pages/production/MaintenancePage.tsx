import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Badge, Card, Empty, ErrorText, Field, Loading, Modal, PageHeader } from "../../components/ui";
import { day, rupees } from "../../lib/format";
import { useCan, useWritable } from "../../lib/session";
import { useItems, useWarehouses } from "../inventory/InventoryLayout";
import { ReasonModal } from "../purchase/PurchaseLayout";

type Plan = Schemas["MaintenancePlanOut"];
type Job = Schemas["MaintenanceJobOut"];

const STATE: Record<string, { label: string; tone: "green" | "amber" | "red" | "orange" }> = {
  ok: { label: "On schedule", tone: "green" }, due_soon: { label: "Due soon", tone: "amber" },
  due: { label: "Due", tone: "orange" }, overdue: { label: "Overdue", tone: "red" },
};

function refresh(queryClient: QueryClient) {
  for (const key of ["maintenance-plans", "maintenance-jobs", "maintenance-machines", "stock"]) queryClient.invalidateQueries({ queryKey: [key] });
}

function when(iso: string) {
  return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** Production > Maintenance: machines, open jobs, preventive plans. */
export function MaintenancePage() {
  const can = useCan();
  const writable = useWritable();
  const manage = can("maintenance.manage") && writable;
  const machines = useQuery({ queryKey: ["maintenance-machines"], queryFn: async () => unwrap(await api.GET("/api/v1/maintenance/machines")) });
  const jobs = useQuery({ queryKey: ["maintenance-jobs"], queryFn: async () => unwrap(await api.GET("/api/v1/maintenance/jobs", { params: { query: { status: "open" } } })) });
  const plans = useQuery({ queryKey: ["maintenance-plans"], enabled: can("maintenance.manage"), queryFn: async () => unwrap(await api.GET("/api/v1/maintenance/plans")) });
  const [reporting, setReporting] = useState(false);
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  const [openJob, setOpenJob] = useState<Job | null>(null);
  const queryClient = useQueryClient();
  const startPlan = useMutation({
    mutationFn: async (planId: number) => unwrap(await api.POST("/api/v1/maintenance/plans/{plan_id}/job", { params: { path: { plan_id: planId } } })),
    onSuccess: (job) => { refresh(queryClient); setOpenJob(job); },
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Maintenance"
        description="Preventive maintenance by days or running hours, breakdowns and how long machines were down, and the spares used. Running hours come from the machine hours on production entries."
        actions={can("breakdown.report") && writable ? <button type="button" className="btn-danger" onClick={() => setReporting(true)}>Report a breakdown</button> : null}
      />
      <Card title="Machines (last 90 days)" className="overflow-x-auto">
        {machines.isLoading ? <Loading /> : (machines.data ?? []).length === 0 ? <Empty title="No machines yet">Add machines under Production, Costing.</Empty> : (
          <table className="w-full min-w-[720px]">
            <thead className="border-b border-gray-100">
              <tr>
                <th scope="col" className="table-head">Machine</th>
                <th scope="col" className="table-head text-right">Ran</th>
                <th scope="col" className="table-head text-right">Breakdowns</th>
                <th scope="col" className="table-head text-right">Downtime</th>
                <th scope="col" className="table-head text-right" title="Mean time to repair">MTTR</th>
                <th scope="col" className="table-head text-right" title="Mean time between failures (running hours)">MTBF</th>
                <th scope="col" className="table-head text-right">Cost</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {(machines.data ?? []).map((m) => (
                <tr key={m.id}>
                  <td className="table-cell text-sm"><span className="font-semibold">{m.code}</span> {m.name} {m.down ? <Badge tone="red">Down since {when(m.down_since!)}</Badge> : null}</td>
                  <td className="table-cell text-right text-sm">{Number(m.running_hours)} h</td>
                  <td className="table-cell text-right text-sm">{m.breakdowns}</td>
                  <td className="table-cell text-right text-sm">{Number(m.downtime_hours)} h</td>
                  <td className="table-cell text-right text-sm">{m.mttr_hours != null ? `${Number(m.mttr_hours)} h` : "—"}</td>
                  <td className="table-cell text-right text-sm">{m.mtbf_hours != null ? `${Number(m.mtbf_hours)} h` : "—"}</td>
                  <td className="table-cell text-right text-sm">{rupees(m.cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Card title="Open jobs">
        {jobs.isLoading ? <Loading /> : (jobs.data ?? []).length === 0 ? <p className="text-sm text-gray-500">Nothing open.</p> : (
          <ul className="divide-y divide-gray-100">
            {(jobs.data ?? []).map((j) => (
              <li key={j.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span>
                  <button type="button" className="font-semibold text-navy-900 hover:underline" onClick={() => setOpenJob(j)}>{j.number}</button>{" "}
                  <Badge tone={j.kind === "breakdown" ? "red" : "navy"}>{j.kind_label}</Badge> {j.machine} · {j.problem}
                  <span className="block text-xs text-gray-500">Reported {when(j.reported_at)} by {j.reported_by}{j.down_for_hours != null ? ` · down ${Number(j.down_for_hours)} h so far` : ""}</span>
                </span>
                <Badge tone={j.status === "in_progress" ? "amber" : "gray"}>{j.status_label}</Badge>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {can("maintenance.manage") ? (
        <Card title="Preventive plans" actions={manage ? <button type="button" className="btn-secondary" onClick={() => setEditing("new")}>New plan</button> : null}>
          {plans.isLoading ? <Loading /> : (plans.data ?? []).length === 0 ? <p className="text-sm text-gray-500">No plans yet.</p> : (
            <ul className="divide-y divide-gray-100">
              {(plans.data ?? []).map((p) => (
                <li key={p.id} className={`flex flex-wrap items-center justify-between gap-2 py-2 text-sm ${p.is_active ? "" : "opacity-60"}`}>
                  <span>
                    <span className="font-semibold">{p.name}</span> · {p.machine}
                    <span className="block text-xs text-gray-500">
                      {[p.interval_days ? `every ${p.interval_days} days` : "", p.interval_hours ? `every ${Number(p.interval_hours)} running h` : ""].filter(Boolean).join(" or ")}
                      {p.last_done_on ? ` · last done ${day(p.last_done_on)}` : ""}
                      {p.due_on ? ` · due ${day(p.due_on)}` : ""}{p.hours_left != null ? ` · ${Number(p.hours_left)} h left` : ""}
                    </span>
                  </span>
                  <span className="flex items-center gap-2">
                    <Badge tone={STATE[p.state]?.tone ?? "gray"}>{STATE[p.state]?.label ?? p.state}</Badge>
                    {manage && !p.open_job_id ? <button type="button" className="btn-link" disabled={startPlan.isPending} onClick={() => startPlan.mutate(p.id)}>Open job</button> : null}
                    {manage ? <button type="button" className="btn-link" onClick={() => setEditing(p)}>Edit</button> : null}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <ErrorText error={startPlan.error} />
        </Card>
      ) : null}

      {reporting ? <ReportBreakdown machines={(machines.data ?? []).filter((m) => !m.down)} onClose={() => setReporting(false)} /> : null}
      {editing ? <PlanForm plan={editing === "new" ? null : editing} machines={machines.data ?? []} onClose={() => setEditing(null)} /> : null}
      {openJob ? <JobModal job={openJob} onClose={() => setOpenJob(null)} /> : null}
    </div>
  );
}

function ReportBreakdown({ machines, onClose }: { machines: Schemas["MachineHealthOut"][]; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [machineId, setMachineId] = useState<number | null>(machines[0]?.id ?? null);
  const [problem, setProblem] = useState("");
  const send = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/maintenance/breakdowns", { body: { machine_id: machineId!, problem, reported_at: null } })),
    onSuccess: () => { refresh(queryClient); onClose(); },
  });
  return (
    <Modal title="Report a breakdown" onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-danger" disabled={!machineId || !problem.trim() || send.isPending} onClick={() => send.mutate()}>Report</button>
      </>
    }>
      <Field label="Machine">
        {(id) => <select id={id} className="field-input" value={machineId ?? ""} onChange={(e) => setMachineId(Number(e.target.value))}>{machines.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}</select>}
      </Field>
      <Field label="What's wrong">{(id) => <textarea id={id} className="field-input" rows={3} maxLength={300} value={problem} onChange={(e) => setProblem(e.target.value)} />}</Field>
      <p className="text-xs text-gray-500">The machine counts as down from now until maintenance closes the job.</p>
      <ErrorText error={send.error} />
    </Modal>
  );
}

function PlanForm({ plan, machines, onClose }: { plan: Plan | null; machines: Schemas["MachineHealthOut"][]; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState({
    machine_id: plan?.machine_id ?? machines[0]?.id ?? 0, name: plan?.name ?? "", interval_days: plan?.interval_days ? String(plan.interval_days) : "",
    interval_hours: plan?.interval_hours ? String(Number(plan.interval_hours)) : "", checklist: plan?.checklist ?? "", last_done_on: plan?.last_done_on ?? "",
  });
  const [active, setActive] = useState(plan?.is_active ?? true);
  const set = (f: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [f]: e.target.value });
  const done = () => { refresh(queryClient); onClose(); };
  const save = useMutation({
    mutationFn: async () => {
      const body = { machine_id: Number(form.machine_id), name: form.name, checklist: form.checklist, is_active: active,
        interval_days: form.interval_days ? Number(form.interval_days) : null, interval_hours: form.interval_hours || null, last_done_on: form.last_done_on || null };
      return plan ? unwrap(await api.PUT("/api/v1/maintenance/plans/{plan_id}", { params: { path: { plan_id: plan.id } }, body }))
        : unwrap(await api.POST("/api/v1/maintenance/plans", { body }));
    },
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: async () => unwrap(await api.DELETE("/api/v1/maintenance/plans/{plan_id}", { params: { path: { plan_id: plan!.id } } })),
    onSuccess: done,
  });
  return (
    <Modal title={plan ? `Edit ${plan.name}` : "New preventive plan"} onClose={onClose} footer={
      <>
        {plan ? <button type="button" className="btn-danger mr-auto" onClick={() => remove.mutate()}>Delete</button> : null}
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!form.name.trim() || save.isPending} onClick={() => save.mutate()}>Save</button>
      </>
    }>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Machine">{(id) => <select id={id} className="field-input" value={form.machine_id} onChange={set("machine_id")}>{machines.map((m) => <option key={m.id} value={m.id}>{m.code} · {m.name}</option>)}</select>}</Field>
        <Field label="Name">{(id) => <input id={id} className="field-input" maxLength={100} placeholder="e.g. Spindle service" value={form.name} onChange={set("name")} />}</Field>
        <Field label="Every (days)">{(id) => <input id={id} className="field-input" inputMode="numeric" value={form.interval_days} onChange={set("interval_days")} />}</Field>
        <Field label="Or every (running hours)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={form.interval_hours} onChange={set("interval_hours")} />}</Field>
        <Field label="Last done on" hint="Leave blank to start the clock today.">{(id) => <input id={id} type="date" className="field-input" value={form.last_done_on} onChange={set("last_done_on")} />}</Field>
      </div>
      <Field label="Checklist" hint="One check per line.">{(id) => <textarea id={id} className="field-input" rows={4} value={form.checklist} onChange={set("checklist")} />}</Field>
      {plan ? <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="rounded border-gray-300 text-accent-500" checked={active} onChange={(e) => setActive(e.target.checked)} />Active</label> : null}
      <ErrorText error={save.error ?? remove.error} />
    </Modal>
  );
}

type Spare = { item_id: number | null; warehouse_id: number | null; quantity: string };

function JobModal({ job, onClose }: { job: Job; onClose: () => void }) {
  const queryClient = useQueryClient();
  const items = useItems();
  const warehouses = useWarehouses();
  const stores = (warehouses.data?.warehouses ?? []).filter((w) => w.is_active);
  const [action, setAction] = useState("");
  const [cause, setCause] = useState("");
  const [technician, setTechnician] = useState(job.technician);
  const [labour, setLabour] = useState("");
  const [other, setOther] = useState("");
  const [checks, setChecks] = useState<{ check: string; ok: boolean | null; note?: string }[]>((job.checklist_results ?? []) as { check: string; ok: boolean | null }[]);
  const [spares, setSpares] = useState<Spare[]>([]);
  const [cancelling, setCancelling] = useState(false);
  const path = { params: { path: { job_id: job.id } } };
  const done = () => { refresh(queryClient); onClose(); };
  const start = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/maintenance/jobs/{job_id}/start", { ...path, body: { technician, started_at: null } })),
    onSuccess: done,
  });
  const complete = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/maintenance/jobs/{job_id}/complete", { ...path, body: {
      action_taken: action, cause, technician, labour_cost: labour || "0", other_cost: other || "0", checklist_results: checks, started_at: null, finished_at: null,
      spares: spares.filter((s) => s.item_id && s.warehouse_id && s.quantity).map((s) => ({ item_id: s.item_id!, warehouse_id: s.warehouse_id!, quantity: s.quantity, batches: [] })),
    } })),
    onSuccess: done,
  });
  const live = job.status === "open" || job.status === "in_progress";
  const stock = (items.data ?? []).filter((i) => i.is_active && i.tracks_stock);
  return (
    <Modal wide title={`${job.number} · ${job.kind_label} on ${job.machine}`} onClose={onClose} footer={
      <>
        {job.can_manage ? <button type="button" className="btn-secondary mr-auto" onClick={() => setCancelling(true)}>Cancel job</button> : null}
        <button type="button" className="btn-secondary" onClick={onClose}>Close</button>
        {job.can_manage && job.status === "open" ? <button type="button" className="btn-secondary" disabled={start.isPending} onClick={() => start.mutate()}>Start work</button> : null}
        {job.can_manage ? <button type="button" className="btn-primary" disabled={!action.trim() || complete.isPending} onClick={() => complete.mutate()}>Mark done</button> : null}
      </>
    }>
      <p className="text-sm">{job.problem}</p>
      <p className="text-xs text-gray-500">Reported {when(job.reported_at)} by {job.reported_by}{job.started_at ? ` · work started ${when(job.started_at)}` : ""}</p>
      {!job.can_manage && live ? <p className="text-sm text-gray-600">Maintenance will close this job.</p> : null}
      {job.can_manage ? (
        <>
          {checks.length ? (
            <fieldset>
              <legend className="text-sm font-semibold text-gray-700">Checklist</legend>
              <ul className="mt-1 space-y-1">
                {checks.map((c, i) => (
                  <li key={i} className="flex items-center gap-3 text-sm">
                    <span className="flex-1">{c.check}</span>
                    {([true, false] as const).map((v) => (
                      <label key={String(v)} className="flex items-center gap-1">
                        <input type="radio" name={`check-${i}`} checked={c.ok === v} onChange={() => setChecks(checks.map((x, j) => (j === i ? { ...x, ok: v } : x)))} />
                        {v ? "OK" : "Not OK"}
                      </label>
                    ))}
                  </li>
                ))}
              </ul>
            </fieldset>
          ) : null}
          <Field label="What was done">{(id) => <textarea id={id} className="field-input" rows={2} value={action} onChange={(e) => setAction(e.target.value)} />}</Field>
          {job.kind === "breakdown" ? <Field label="Cause">{(id) => <input id={id} className="field-input" maxLength={300} value={cause} onChange={(e) => setCause(e.target.value)} />}</Field> : null}
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Technician">{(id) => <input id={id} className="field-input" maxLength={100} value={technician} onChange={(e) => setTechnician(e.target.value)} />}</Field>
            <Field label="Labour (₹)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={labour} onChange={(e) => setLabour(e.target.value)} />}</Field>
            <Field label="Other (₹)" hint="E.g. service engineer.">{(id) => <input id={id} className="field-input" inputMode="decimal" value={other} onChange={(e) => setOther(e.target.value)} />}</Field>
          </div>
          <fieldset>
            <legend className="text-sm font-semibold text-gray-700">Spares used (out of stock at average cost)</legend>
            {spares.map((s, i) => (
              <div key={i} className="mt-1 flex flex-wrap items-center gap-2">
                <select className="field-input w-56" aria-label={`Spare ${i + 1}`} value={s.item_id ?? ""} onChange={(e) => setSpares(spares.map((x, j) => (j === i ? { ...x, item_id: Number(e.target.value) } : x)))}>
                  <option value="">Choose</option>
                  {stock.map((it) => <option key={it.id} value={it.id}>{it.code} · {it.name}</option>)}
                </select>
                <select className="field-input w-40" aria-label={`Store for spare ${i + 1}`} value={s.warehouse_id ?? ""} onChange={(e) => setSpares(spares.map((x, j) => (j === i ? { ...x, warehouse_id: Number(e.target.value) } : x)))}>
                  {stores.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
                <input className="field-input w-24" inputMode="decimal" placeholder="Qty" aria-label={`Quantity of spare ${i + 1}`} value={s.quantity} onChange={(e) => setSpares(spares.map((x, j) => (j === i ? { ...x, quantity: e.target.value } : x)))} />
                <button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Remove spare ${i + 1}`} onClick={() => setSpares(spares.filter((_, j) => j !== i))}>✕</button>
              </div>
            ))}
            <button type="button" className="btn-link mt-1" onClick={() => setSpares([...spares, { item_id: null, warehouse_id: stores.find((w) => w.is_default)?.id ?? stores[0]?.id ?? null, quantity: "" }])}>+ Add a spare</button>
          </fieldset>
        </>
      ) : null}
      <ErrorText error={start.error ?? complete.error} />
      {cancelling ? (
        <ReasonModal title="Cancel this job" label="Why? E.g. reported by mistake." button="Cancel job" onClose={() => setCancelling(false)}
          send={async (reason) => { unwrap(await api.POST("/api/v1/maintenance/jobs/{job_id}/cancel", { ...path, body: { reason } })); done(); }} />
      ) : null}
    </Modal>
  );
}
