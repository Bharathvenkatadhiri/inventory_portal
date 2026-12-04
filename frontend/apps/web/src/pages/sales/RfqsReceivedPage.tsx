import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Badge, Card, Empty, ErrorText, Field, Loading, Modal, PageHeader } from "../../components/ui";
import { day, quantity, rupees } from "../../lib/format";
import { ReasonModal, StatusBadge } from "../purchase/PurchaseLayout";
import { MessageButton } from "../../components/Messaging";
import { QuoteHistoryModal, RfqChanges } from "../../components/QuoteHistory";

type Received = Schemas["RfqReceivedOut"];

/** Sales > RFQs received: customers asking us to quote, on MakeSetu. */
export function RfqsReceivedPage() {
  const list = useQuery({ queryKey: ["rfqs-received"], queryFn: async () => unwrap(await api.GET("/api/v1/sales/rfqs-received")) });
  const [quoting, setQuoting] = useState<Received | null>(null);
  const [declining, setDeclining] = useState<Received | null>(null);
  const [history, setHistory] = useState<Received | null>(null);
  const [managing, setManaging] = useState(false);
  const queryClient = useQueryClient();
  return (
    <div className="space-y-6">
      <PageHeader title="RFQs received" description="Customers asking you to quote. Your rates go straight into their comparison; if they award you, their purchase order follows."
        actions={<button type="button" className="btn-secondary" onClick={() => setManaging(true)}>Quote templates</button>} />
      {managing ? <TemplatesModal onClose={() => setManaging(false)} /> : null}
      {list.isLoading ? <Loading /> : list.error ? <ErrorText error={list.error} /> : (list.data ?? []).length === 0 ? (
        <Empty title="No requests for quotation yet" />
      ) : (
        <div className="space-y-4">
          {(list.data ?? []).map((r) => (
            <Card key={r.invite_id}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-semibold text-navy-900">{r.title} <span className="text-sm font-normal text-gray-500">{r.rfq_number}</span>
                    {r.via_marketplace ? <> <Badge tone="navy">Via marketplace</Badge></> : null}</p>
                  <p className="text-sm text-gray-500">
                    {r.buyer.name} · {day(r.rfq_date)}{r.respond_by ? ` · quote by ${day(r.respond_by)}` : ""}{r.required_by ? ` · needed by ${day(r.required_by)}` : ""}{r.deliver_to ? ` · to ${r.deliver_to}` : ""}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge status={r.status === "awarded" || r.status === "quoted" ? "accepted" : r.status === "invited" ? "awaiting" : "declined"} label={r.status_label} />
                  <MessageButton rfqId={r.rfq_id} label={`Message ${r.buyer.name}`} />
                  {r.can_quote ? <button type="button" className="btn-primary" onClick={() => setQuoting(r)}>{r.status === "quoted" ? "Change quote" : "Quote"}</button> : null}
                  {r.can_quote && r.status !== "declined" ? <button type="button" className="btn-secondary" onClick={() => setDeclining(r)}>Won't quote</button> : null}
                </div>
              </div>
              {r.nda_required && !r.nda_accepted ? <NdaBanner received={r} /> : null}
              {r.rejection_reason ? <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{r.buyer.name} turned your quote down: {r.rejection_reason}</p> : null}
              {r.revision_requested ? <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900"><span className="font-semibold">{r.buyer.name} asks you to revise your quote:</span> {r.revision_note}</p> : null}
              {r.quoted_before_change ? <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">The RFQ changed after you quoted. Check the changes below and revise if your price or dates change.</p> : null}
              {r.amendments.length ? <details className="mt-3"><summary className="cursor-pointer text-sm font-semibold text-navy-900">Changes since it was sent ({r.amendments.length})</summary><div className="mt-2"><RfqChanges changes={r.amendments} /></div></details> : null}
              {r.revisions ? <button type="button" className="btn-link mt-2 text-sm" onClick={() => setHistory(r)}>Your earlier versions ({r.revisions})</button> : null}
              <table className="mt-3 w-full">
                <thead className="border-b border-gray-100">
                  <tr><th scope="col" className="table-head">Item</th><th scope="col" className="table-head text-right">Quantity</th><th scope="col" className="table-head text-right">Your rate</th></tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {r.lines.map((l) => (
                    <tr key={l.rfq_line_id}>
                      <td className="table-cell text-sm">{l.item_name} <span className="text-gray-500">{l.item_code}{l.hsn_code ? ` · HSN ${l.hsn_code}` : ""}</span>
                        {l.description ? <p className="text-xs text-gray-500">{l.description}</p> : null}
                        {l.technology_label || l.material_label ? <p className="text-xs text-gray-500">{[l.technology_label, l.material_label].filter(Boolean).join(" · ")}</p> : null}
                        {l.drawing_url ? <a href={l.drawing_url} className="btn-link text-xs">Drawing</a> : l.has_drawing ? <p className="text-xs text-gray-500">Drawing: accept the NDA to open it</p> : null}
                        {l.awarded_to_you === true ? <Badge tone="green">Awarded to you</Badge> : l.awarded_to_you === false ? <Badge>Not awarded</Badge> : null}</td>
                      <td className="table-cell text-right text-sm">{quantity(l.quantity, l.unit)}</td>
                      <td className="table-cell text-right text-sm">{l.rate != null ? `${rupees(l.rate)} + ${Number(l.gst_rate)}% GST` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {r.notes ? <p className="mt-2 whitespace-pre-line text-sm text-gray-600">{r.notes}</p> : null}
            </Card>
          ))}
        </div>
      )}
      {quoting ? <QuoteModal received={quoting} onClose={() => setQuoting(null)} /> : null}
      {history ? <OurHistory received={history} onClose={() => setHistory(null)} /> : null}
      {declining ? (
        <ReasonModal title="Won't quote" label={`Tell ${declining.buyer.name} why (optional but helpful).`} button="Send"
          onClose={() => setDeclining(null)} send={async (reason) => {
            unwrap(await api.POST("/api/v1/sales/rfqs-received/{invite_id}/decline", { params: { path: { invite_id: declining.invite_id } }, body: { reason } }));
            queryClient.invalidateQueries({ queryKey: ["rfqs-received"] });
            setDeclining(null);
          }} />
      ) : null}
    </div>
  );
}

type QuoteRow = { rate: string; gst_rate: string };

/** A quote's lines and terms; used by suppliers here and by buyers entering one for a supplier. */
export function QuoteFields({ lines, rows, setRows, terms, setTerms }: {
  lines: { id: number; item_name: string; item_code: string; quantity: string | number; unit: string }[];
  rows: Record<number, QuoteRow>; setRows: (rows: Record<number, QuoteRow>) => void;
  terms: QuoteTerms; setTerms: (terms: QuoteTerms) => void;
}) {
  const set = (field: keyof QuoteTerms) => (e: { target: { value: string } }) => setTerms({ ...terms, [field]: e.target.value });
  return (
    <>
      <table className="w-full">
        <thead className="border-b border-gray-100">
          <tr><th scope="col" className="table-head">Item</th><th scope="col" className="table-head w-32">Rate (₹, before GST)</th><th scope="col" className="table-head w-24">GST %</th></tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {lines.map((l) => (
            <tr key={l.id}>
              <td className="table-cell text-sm">{quantity(l.quantity, l.unit)} {l.item_name} <span className="text-gray-500">{l.item_code}</span></td>
              <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`Rate, ${l.item_name}`} placeholder="Not quoting" value={rows[l.id]?.rate ?? ""}
                onChange={(e) => setRows({ ...rows, [l.id]: { ...(rows[l.id] ?? { gst_rate: "" }), rate: e.target.value } })} /></td>
              <td className="table-cell"><input className="field-input" inputMode="decimal" aria-label={`GST rate, ${l.item_name}`} value={rows[l.id]?.gst_rate ?? ""}
                onChange={(e) => setRows({ ...rows, [l.id]: { ...(rows[l.id] ?? { rate: "" }), gst_rate: e.target.value } })} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="grid gap-3 sm:grid-cols-4">
        <Field label="Quote ref.">{(id) => <input id={id} className="field-input" value={terms.their_reference} maxLength={60} onChange={set("their_reference")} />}</Field>
        <Field label="Delivery (days)">{(id) => <input id={id} className="field-input" inputMode="numeric" value={terms.delivery_days} onChange={set("delivery_days")} />}</Field>
        <Field label="Payment (days)">{(id) => <input id={id} className="field-input" inputMode="numeric" value={terms.payment_terms_days} onChange={set("payment_terms_days")} />}</Field>
        <Field label="Valid until">{(id) => <input id={id} type="date" className="field-input" value={terms.valid_until} onChange={set("valid_until")} />}</Field>
      </div>
      <Field label="Tooling, one-time (₹, before GST)" hint="Patterns, dies or fixtures charged once, apart from the rates.">{(id) => <input id={id} className="field-input max-w-xs" inputMode="decimal" value={terms.tooling_cost} onChange={set("tooling_cost")} placeholder="0" />}</Field>
      <Field label="Remarks">{(id) => <input id={id} className="field-input" value={terms.remarks} maxLength={300} onChange={set("remarks")} />}</Field>
    </>
  );
}

export type QuoteTerms = { their_reference: string; delivery_days: string; payment_terms_days: string; valid_until: string; remarks: string; tooling_cost: string };

export function quoteBody(lineIds: number[], rows: Record<number, QuoteRow>, terms: QuoteTerms) {
  return {
    their_reference: terms.their_reference, remarks: terms.remarks, valid_until: terms.valid_until || null,
    tooling_cost: terms.tooling_cost.trim() || "0",
    delivery_days: terms.delivery_days ? Number(terms.delivery_days) : null,
    payment_terms_days: terms.payment_terms_days ? Number(terms.payment_terms_days) : null,
    lines: lineIds.map((id) => ({ rfq_line_id: id, rate: rows[id]?.rate?.trim() || null, gst_rate: rows[id]?.gst_rate?.trim() || null })),
  };
}

function TemplatesModal({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const templates = useQuery({ queryKey: ["quote-templates"], queryFn: async () => unwrap(await api.GET("/api/v1/sales/quote-templates")) });
  const remove = useMutation({
    mutationFn: async (id: number) => unwrap(await api.DELETE("/api/v1/sales/quote-templates/{template_id}", { params: { path: { template_id: id } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["quote-templates"] }),
  });
  const data = templates.data;
  return (
    <Modal title="Quote templates" onClose={onClose}>
      {!data ? <Loading /> : !data.allowed ? <p className="text-sm text-gray-600">Quote templates come with the {data.needs_plan} plan.</p> : !data.templates.length ? (
        <p className="text-sm text-gray-600">None yet. When you quote, fill in the terms and use Save template; next time, fill them in one go.</p>
      ) : (
        <ul className="divide-y divide-gray-100 text-sm">
          {data.templates.map((t) => (
            <li key={t.id} className="flex items-start justify-between gap-3 py-2">
              <div><p className="font-semibold text-navy-900">{t.name}</p>
                <p className="text-xs text-gray-500">{[t.delivery_days != null && `${t.delivery_days} days`, t.payment_terms_days != null && `${t.payment_terms_days} days' credit`,
                  t.validity_days != null && `valid ${t.validity_days} days`, Number(t.tooling_cost) && `tooling ${rupees(t.tooling_cost)}`, t.remarks].filter(Boolean).join(" · ")}</p></div>
              <button type="button" className="text-red-700 hover:underline" onClick={() => remove.mutate(t.id)}>Delete</button>
            </li>
          ))}
        </ul>
      )}
      <ErrorText error={remove.error} />
    </Modal>
  );
}

function OurHistory({ received, onClose }: { received: Received; onClose: () => void }) {
  const revisions = useQuery({
    queryKey: ["our-quote-revisions", received.invite_id],
    queryFn: async () => unwrap(await api.GET("/api/v1/sales/rfqs-received/{invite_id}/revisions", { params: { path: { invite_id: received.invite_id } } })),
  });
  if (!revisions.data) return null;
  return <QuoteHistoryModal title={`Your earlier quotes on ${received.rfq_number}`} revisions={revisions.data} onClose={onClose} />;
}

function NdaBanner({ received: r }: { received: Received }) {
  const queryClient = useQueryClient();
  const accept = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/sales/rfqs-received/{invite_id}/nda", { params: { path: { invite_id: r.invite_id } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["rfqs-received"] }),
  });
  return (
    <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      <p className="font-semibold">{r.buyer.name} asks you to accept an NDA before you see the drawings or quote.</p>
      <p className="mt-1 max-h-40 overflow-y-auto whitespace-pre-line">{r.nda_text}</p>
      <button type="button" className="btn-primary mt-2" disabled={accept.isPending} onClick={() => accept.mutate()}>Accept the NDA</button>
      <ErrorText error={accept.error} />
    </div>
  );
}

export function QuoteModal({ received: r, onClose }: { received: Received; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [rows, setRows] = useState<Record<number, QuoteRow>>(Object.fromEntries(r.lines.map((l) => [l.rfq_line_id, {
    rate: l.rate != null ? String(Number(l.rate)) : "", gst_rate: l.gst_rate != null ? String(Number(l.gst_rate)) : "",
  }])));
  const [terms, setTerms] = useState<QuoteTerms>({
    their_reference: r.their_reference, delivery_days: r.delivery_days != null ? String(r.delivery_days) : "",
    payment_terms_days: r.payment_terms_days != null ? String(r.payment_terms_days) : "", valid_until: r.valid_until ?? "", remarks: r.remarks,
    tooling_cost: Number(r.tooling_cost) ? String(Number(r.tooling_cost)) : "",
  });
  const templates = useQuery({ queryKey: ["quote-templates"], queryFn: async () => unwrap(await api.GET("/api/v1/sales/quote-templates")) });
  const [templateName, setTemplateName] = useState("");
  const applyTemplate = (id: number) => {
    const t = templates.data?.templates.find((x) => x.id === id);
    if (!t) return;
    const until = t.validity_days != null ? new Date(Date.now() + t.validity_days * 864e5).toISOString().slice(0, 10) : terms.valid_until;
    setTerms({
      ...terms, delivery_days: t.delivery_days != null ? String(t.delivery_days) : terms.delivery_days,
      payment_terms_days: t.payment_terms_days != null ? String(t.payment_terms_days) : terms.payment_terms_days,
      valid_until: until, remarks: t.remarks || terms.remarks, tooling_cost: Number(t.tooling_cost) ? String(Number(t.tooling_cost)) : terms.tooling_cost,
    });
  };
  const saveTemplate = useMutation({
    mutationFn: async () => {
      const today = new Date(new Date().toISOString().slice(0, 10)).getTime();
      const validity = terms.valid_until ? Math.max(0, Math.round((new Date(terms.valid_until).getTime() - today) / 864e5)) : null;
      return unwrap(await api.POST("/api/v1/sales/quote-templates", { body: {
        name: templateName, delivery_days: terms.delivery_days ? Number(terms.delivery_days) : null,
        payment_terms_days: terms.payment_terms_days ? Number(terms.payment_terms_days) : null, validity_days: validity,
        tooling_cost: terms.tooling_cost.trim() || "0", remarks: terms.remarks,
      } }));
    },
    onSuccess: () => { setTemplateName(""); void queryClient.invalidateQueries({ queryKey: ["quote-templates"] }); },
  });
  const file = useMutation({
    mutationFn: async (upload: File | null) => {
      const path = { params: { path: { invite_id: r.invite_id } } };
      if (!upload) return unwrap(await api.DELETE("/api/v1/sales/rfqs-received/{invite_id}/quote-file", path));
      const form = new FormData();
      form.append("file", upload);
      return unwrap(await api.POST("/api/v1/sales/rfqs-received/{invite_id}/quote-file", {
        ...path, body: form as unknown as { file: string }, bodySerializer: (b) => b as unknown as FormData }));
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["rfqs-received"] }),
  });
  const fileUrl = file.data ? file.data.quote_file_url : r.quote_file_url;
  const send = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/sales/rfqs-received/{invite_id}/quote", {
      params: { path: { invite_id: r.invite_id } }, body: quoteBody(r.lines.map((l) => l.rfq_line_id), rows, terms),
    })),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["rfqs-received"] }); queryClient.invalidateQueries({ queryKey: ["find-work"] }); onClose(); },
  });
  return (
    <Modal wide title={`Quote to ${r.buyer.name} · ${r.rfq_number}`} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={send.isPending} onClick={() => send.mutate()}>Send quote</button>
      </>
    }>
      <p className="text-sm text-gray-600">Leave a rate blank for anything you won't supply. GST left blank uses the item's rate.</p>
      {templates.data?.allowed && templates.data.templates.length ? (
        <Field label="Fill the terms from a template">
          {(id) => (
            <select id={id} className="field-input max-w-sm" value="" onChange={(e) => e.target.value && applyTemplate(Number(e.target.value))}>
              <option value="">Choose a template…</option>
              {templates.data!.templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          )}
        </Field>
      ) : null}
      <QuoteFields lines={r.lines.map((l) => ({ id: l.rfq_line_id, item_name: l.item_name, item_code: l.item_code, quantity: l.quantity, unit: l.unit }))}
        rows={rows} setRows={setRows} terms={terms} setTerms={setTerms} />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="field-label mb-0">Your quote document</span>
        {fileUrl ? <a href={fileUrl} className="btn-link">Attached</a> : <span className="text-gray-500">None (optional)</span>}
        <label className="btn-link cursor-pointer">
          {file.isPending ? "Uploading…" : fileUrl ? "Replace" : "Attach"}
          <input type="file" className="sr-only" accept=".pdf,.xlsx,.xls,.docx,.doc,.png,.jpg,.jpeg,.zip" onChange={(e) => { const f = e.target.files?.[0]; if (f) file.mutate(f); e.target.value = ""; }} />
        </label>
        {fileUrl ? <button type="button" className="text-red-700 hover:underline" onClick={() => file.mutate(null)}>Remove</button> : null}
      </div>
      {templates.data?.allowed ? (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Save these terms as a template">{(id) => <input id={id} className="field-input" maxLength={80} placeholder="e.g. Standard castings" value={templateName} onChange={(e) => setTemplateName(e.target.value)} />}</Field>
          <button type="button" className="btn-secondary" disabled={!templateName.trim() || saveTemplate.isPending} onClick={() => saveTemplate.mutate()}>Save template</button>
          {saveTemplate.isSuccess ? <span className="text-sm text-green-700">Saved.</span> : null}
        </div>
      ) : templates.data ? <p className="text-xs text-gray-500">Quote templates come with the {templates.data.needs_plan} plan.</p> : null}
      <ErrorText error={send.error ?? file.error ?? saveTemplate.error} />
    </Modal>
  );
}
