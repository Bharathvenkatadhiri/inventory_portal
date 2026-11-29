import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { rupees } from "../lib/format";
import { Badge, Card, Empty, ErrorText, Field, Loading, Modal, PageHeader } from "./ui";

type DocType = "po" | "so" | "bill" | "payment";
type Rule = Schemas["ApprovalRuleOut"];
type Request = Schemas["ApprovalRequestOut"];

const STEP_TONE: Record<string, "green" | "red" | "amber"> = { approved: "green", rejected: "red", "": "amber" };

/** A document's approval chain (multi-level approvals), if it went through one. */
export function ApprovalChain({ type, id }: { type: DocType; id: number }) {
  const chain = useQuery({
    queryKey: ["approval-chain", type, id],
    queryFn: async () => unwrap(await api.GET("/api/v1/approvals/document", { params: { query: { document_type: type, object_id: id } } })),
  });
  const r = chain.data;
  if (!r) return null;
  return (
    <div className="rounded border border-gray-200 p-3 text-sm">
      <p className="font-semibold text-navy-900">Approvals · {r.rule_name} <Badge tone={r.status === "approved" ? "green" : r.status === "pending" ? "amber" : "gray"}>{r.status_label}</Badge></p>
      <ol className="mt-2 space-y-1">
        {r.steps.map((s) => (
          <li key={s.position} className="flex flex-wrap items-center gap-2">
            <span className="w-5 text-gray-400">{s.position}.</span>
            <span>{s.approver_label}</span>
            <Badge tone={STEP_TONE[s.decision] ?? "gray"}>{s.decision ? `${s.decision_label} by ${s.decided_by}` : r.status === "pending" ? "Waiting" : "—"}</Badge>
            {s.note ? <span className="text-xs text-gray-500">“{s.note}”</span> : null}
          </li>
        ))}
      </ol>
      {r.my_turn ? <p className="mt-2 text-xs font-semibold text-amber-700">It's your turn to approve this.</p> : null}
    </div>
  );
}

function docLink(r: Request) {
  if (r.document_type === "po") return <Link to="/purchase/orders/$orderId" params={{ orderId: String(r.object_id) }} className="font-semibold text-navy-900 hover:underline">{r.document_number}</Link>;
  if (r.document_type === "so") return <Link to="/sales/orders/$orderId" params={{ orderId: String(r.object_id) }} className="font-semibold text-navy-900 hover:underline">{r.document_number}</Link>;
  if (r.document_type === "bill") return <Link to="/purchase/bills" search={{ bill: r.object_id }} className="font-semibold text-navy-900 hover:underline">{r.document_number}</Link>;
  return <Link to="/accounts/payments" className="font-semibold text-navy-900 hover:underline">{r.document_number}</Link>;
}

/** /approvals: what's waiting for this person. */
export function ApprovalsInboxPage() {
  const inbox = useQuery({ queryKey: ["approvals-inbox"], queryFn: async () => unwrap(await api.GET("/api/v1/approvals/inbox")) });
  return (
    <div className="space-y-6">
      <PageHeader title="Waiting for my approval" description="Documents that have reached your level in their approval chain. Open one to approve it or send it back." />
      <Card className="overflow-x-auto p-0">
        {inbox.isLoading ? <Loading /> : inbox.error ? <div className="p-5"><ErrorText error={inbox.error} /></div> : (inbox.data ?? []).length === 0 ? (
          <div className="p-5"><Empty title="Nothing waiting for you" /></div>
        ) : (
          <table className="w-full min-w-[640px]">
            <thead className="border-b border-gray-100">
              <tr>
                <th scope="col" className="table-head">Document</th>
                <th scope="col" className="table-head text-right">Amount</th>
                <th scope="col" className="table-head">Rule</th>
                <th scope="col" className="table-head">Submitted by</th>
                <th scope="col" className="table-head">Progress</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {(inbox.data ?? []).map((r) => (
                <tr key={r.id}>
                  <td className="table-cell text-sm">{r.document_type_label} {docLink(r)}</td>
                  <td className="table-cell text-right text-sm">{rupees(r.amount)}</td>
                  <td className="table-cell text-sm">{r.rule_name}</td>
                  <td className="table-cell text-sm">{r.submitted_by}</td>
                  <td className="table-cell text-sm">{r.steps.filter((s) => s.decision === "approved").length} of {r.steps.length} approved</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

/** Settings > Approvals: the multi-level rules. */
export function ApprovalRulesPage() {
  const rules = useQuery({ queryKey: ["approval-rules"], queryFn: async () => unwrap(await api.GET("/api/v1/approval-rules")) });
  const [editing, setEditing] = useState<Rule | "new" | null>(null);
  const data = rules.data;
  return (
    <div className="space-y-6">
      <PageHeader
        title="Approval rules"
        description="Send bigger documents through more than one approver, in order: for example, POs over ₹1 lakh to the Purchase Manager and then the Org Admin. Nobody approves their own document or two levels of one. Documents below every rule follow the usual single approval."
        actions={data?.available ? <button type="button" className="btn-primary" onClick={() => setEditing("new")}>New rule</button> : null}
      />
      {rules.isLoading ? <Loading /> : rules.error || !data ? <ErrorText error={rules.error} /> : !data.available ? (
        <Empty title="Multi-level approvals are on the Pro plan">Upgrade under Settings, Billing.</Empty>
      ) : data.rules.length === 0 ? <Empty title="No rules yet" /> : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.rules.map((r) => (
            <Card key={r.id} className={r.is_active ? "" : "opacity-60"}>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="font-semibold text-navy-900">{r.name}</p>
                  <p className="text-sm text-gray-500">{r.document_type_label}s from {rupees(r.min_amount)}</p>
                </div>
                <button type="button" className="btn-link" onClick={() => setEditing(r)}>Edit</button>
              </div>
              <ol className="mt-2 list-decimal pl-5 text-sm">{r.levels.map((l) => <li key={l.position}>{l.label}</li>)}</ol>
            </Card>
          ))}
        </div>
      )}
      {editing ? <RuleForm rule={editing === "new" ? null : editing} onClose={() => setEditing(null)} /> : null}
    </div>
  );
}

type Level = { kind: "role" | "user"; id: number | null };

function RuleForm({ rule, onClose }: { rule: Rule | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const roles = useQuery({ queryKey: ["roles"], queryFn: async () => unwrap(await api.GET("/api/v1/roles")) });
  const people = useQuery({ queryKey: ["people"], queryFn: async () => unwrap(await api.GET("/api/v1/people")) });
  const [type, setType] = useState<string>(rule?.document_type ?? "po");
  const [name, setName] = useState(rule?.name ?? "");
  const [amount, setAmount] = useState(rule ? String(Number(rule.min_amount)) : "");
  const [active, setActive] = useState(rule?.is_active ?? true);
  const [levels, setLevels] = useState<Level[]>(rule ? rule.levels.map((l) => (l.user_id ? { kind: "user" as const, id: l.user_id } : { kind: "role" as const, id: l.role_id ?? null }))
    : [{ kind: "role", id: null }]);
  const done = () => { queryClient.invalidateQueries({ queryKey: ["approval-rules"] }); onClose(); };
  const save = useMutation({
    mutationFn: async () => {
      const body = { document_type: type, name, min_amount: amount || "0", is_active: active,
        levels: levels.map((l) => (l.kind === "role" ? { role_id: l.id, user_id: null } : { role_id: null, user_id: l.id })) };
      return rule ? unwrap(await api.PUT("/api/v1/approval-rules/{rule_id}", { params: { path: { rule_id: rule.id } }, body }))
        : unwrap(await api.POST("/api/v1/approval-rules", { body }));
    },
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: async () => unwrap(await api.DELETE("/api/v1/approval-rules/{rule_id}", { params: { path: { rule_id: rule!.id } } })),
    onSuccess: done,
  });
  const set = (i: number, patch: Partial<Level>) => setLevels(levels.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  return (
    <Modal title={rule ? `Edit ${rule.name}` : "New approval rule"} onClose={onClose} footer={
      <>
        {rule ? <button type="button" className="btn-danger mr-auto" onClick={() => remove.mutate()}>Delete</button> : null}
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>Save</button>
      </>
    }>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="For">
          {(id) => (
            <select id={id} className="field-input" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="po">Purchase orders</option><option value="so">Sales orders</option>
              <option value="bill">Purchase bills</option><option value="payment">Payments made</option>
            </select>
          )}
        </Field>
        <Field label="From amount (₹, with GST)">{(id) => <input id={id} className="field-input" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
      </div>
      <Field label="Name">{(id) => <input id={id} className="field-input" maxLength={80} value={name} placeholder="e.g. POs over 1 lakh" onChange={(e) => setName(e.target.value)} />}</Field>
      <fieldset>
        <legend className="text-sm font-semibold text-gray-700">Approvers, in order</legend>
        <div className="mt-1 space-y-2">
          {levels.map((l, i) => (
            <div key={i} className="flex items-center gap-2">
              <span className="w-5 text-sm text-gray-400">{i + 1}.</span>
              <select className="field-input w-28" aria-label={`Level ${i + 1} kind`} value={l.kind} onChange={(e) => set(i, { kind: e.target.value as Level["kind"], id: null })}>
                <option value="role">Role</option><option value="user">Person</option>
              </select>
              <select className="field-input" aria-label={`Level ${i + 1} approver`} value={l.id ?? ""} onChange={(e) => set(i, { id: e.target.value ? Number(e.target.value) : null })}>
                <option value="">Choose</option>
                {l.kind === "role"
                  ? (roles.data ?? []).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)
                  : (people.data?.members ?? []).map((m) => <option key={m.user_id} value={m.user_id}>{m.name} · {m.role.name}</option>)}
              </select>
              {levels.length > 1 ? <button type="button" className="text-gray-400 hover:text-red-600" aria-label={`Remove level ${i + 1}`} onClick={() => setLevels(levels.filter((_, j) => j !== i))}>✕</button> : null}
            </div>
          ))}
        </div>
        {levels.length < 5 ? <button type="button" className="btn-link mt-1" onClick={() => setLevels([...levels, { kind: "role", id: null }])}>+ Add a level</button> : null}
      </fieldset>
      {rule ? <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="rounded border-gray-300 text-accent-500" checked={active} onChange={(e) => setActive(e.target.checked)} />Active</label> : null}
      <ErrorText error={save.error ?? remove.error} />
    </Modal>
  );
}
