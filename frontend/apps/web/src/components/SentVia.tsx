import { api, unwrap } from "@makesetu/api";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { ErrorText, Field, Modal } from "./ui";

/** The sent_* fields every outgoing document carries (purchase orders, invoices, challans). */
export type Sent = { sent_via_id?: number | null; sent_via: string; sent_to: string; sent_at?: string | null };
type SentBody = { sent_via_id: number | null; sent_to: string };

export function useOutChannels() {
  return useQuery({
    queryKey: ["channels", "out"],
    queryFn: async () => unwrap(await api.GET("/api/v1/settings/channels", { params: { query: { direction: "out" } } })),
  });
}

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "";

/** "Sent via Email to … on …", with a button to record how it went. Recorded only: nothing is sent from here. */
export function SentVia<T>({ doc, canRecord, save, onSaved }: {
  doc: Sent;
  canRecord: boolean;
  save: (body: SentBody) => Promise<T>;
  onSaved: (data: T) => void;
}) {
  const [editing, setEditing] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-gray-500">Sent:</span>
      {doc.sent_via ? (
        <span>
          via <span className="font-semibold text-navy-900">{doc.sent_via}</span>
          {doc.sent_to ? <> to {doc.sent_to}</> : null}
          {doc.sent_at ? <span className="text-xs text-gray-500"> · {when(doc.sent_at)}</span> : null}
        </span>
      ) : <span className="text-gray-500">not recorded</span>}
      {canRecord ? (
        <button type="button" className="btn-link" onClick={() => setEditing(true)}>{doc.sent_via ? "Change" : "Record how it went"}</button>
      ) : null}
      {editing ? <RecordSent doc={doc} save={save} onClose={() => setEditing(false)} onSaved={(data) => { onSaved(data); setEditing(false); }} /> : null}
    </div>
  );
}

function RecordSent<T>({ doc, save, onClose, onSaved }: { doc: Sent; save: (body: SentBody) => Promise<T>; onClose: () => void; onSaved: (data: T) => void }) {
  const channels = useOutChannels();
  const [viaId, setViaId] = useState<number | null>(doc.sent_via_id ?? null);
  const [to, setTo] = useState(doc.sent_to);
  const via = (channels.data ?? []).find((c) => c.id === viaId);
  const record = useMutation({ mutationFn: () => save({ sent_via_id: viaId, sent_to: to }), onSuccess: onSaved });
  return (
    <Modal title="How it was sent" onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
        <button type="button" className="btn-primary" disabled={record.isPending} onClick={() => record.mutate()}>Save</button>
      </>
    }>
      <p className="mb-3 text-sm text-gray-600">This only records how the document went. Send the PDF yourself (download it with the PDF button).</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Sent via">
          {(id) => (
            <select id={id} className="field-input" value={viaId ?? ""} onChange={(e) => setViaId(e.target.value ? Number(e.target.value) : null)}>
              <option value="">Not recorded</option>
              {(channels.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          )}
        </Field>
        {via && via.asks_for !== "partner" ? (
          <Field label={via.asks_for === "email" ? "Email address" : via.asks_for === "phone" ? "Phone number" : "Details"}>
            {(id) => (
              <input id={id} className="field-input" maxLength={200} type={via.asks_for === "email" ? "email" : "text"} value={to}
                onChange={(e) => setTo(e.target.value)} />
            )}
          </Field>
        ) : null}
      </div>
      <ErrorText error={record.error} />
    </Modal>
  );
}

/** A "Sent via" filter for document lists. */
export function SentViaFilter({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const channels = useOutChannels();
  return (
    <select className="field-input max-w-[200px]" aria-label="Sent via" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Sent any way</option>
      {(channels.data ?? []).map((c) => <option key={c.id} value={c.id}>Sent via {c.name}</option>)}
    </select>
  );
}
