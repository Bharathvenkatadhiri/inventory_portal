import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { day } from "../lib/format";
import { Card, ErrorText, Field, Loading } from "./ui";

type Progress = Schemas["ProgressOut"];

function when(iso: string) {
  return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

/** The stages as steps, those reached filled in. */
function Steps({ progress }: { progress: Progress }) {
  const at = progress.stages.findIndex((s) => s.key === progress.stage);
  return (
    <ol className="mb-4 flex flex-wrap gap-x-1 gap-y-2 text-xs" aria-label="Order stage">
      {progress.stages.map((s, i) => (
        <li key={s.key} aria-current={i === at ? "step" : undefined}
          className={`rounded-full px-3 py-1 font-semibold ${i < at ? "bg-green-50 text-green-700" : i === at ? "bg-accent-500 text-white" : "bg-gray-100 text-gray-500"}`}>
          {s.label}
        </li>
      ))}
    </ol>
  );
}

function Timeline({ progress }: { progress: Progress }) {
  if (!progress.updates.length) return <p className="text-sm text-gray-500">No updates yet.</p>;
  return (
    <ol className="space-y-3">
      {progress.updates.map((u) => (
        <li key={u.id} className="border-l-2 border-gray-200 pl-3 text-sm">
          <p className="text-xs text-gray-500">{when(u.created_at)}{u.by ? ` · ${u.by}` : ""}{u.stage_label ? ` · moved to ${u.stage_label}` : ""}</p>
          {u.note ? <p className="whitespace-pre-line text-gray-800">{u.note}</p> : null}
          {u.photo_url ? <a href={u.photo_url} target="_blank" rel="noreferrer"><img src={u.photo_url} alt="Progress photo" className="mt-1 h-28 rounded-lg object-cover" /></a> : null}
        </li>
      ))}
    </ol>
  );
}

function Shipments({ progress }: { progress: Progress }) {
  if (!progress.shipments.length) return null;
  return (
    <div className="mt-4">
      <p className="field-label">Shipments</p>
      <ul className="divide-y divide-gray-100 text-sm">
        {progress.shipments.map((s) => (
          <li key={s.id} className="py-1.5">
            <span className="font-semibold">{s.number}</span> · {day(s.dispatch_date)}
            {s.courier || s.tracking_number ? <> · {s.courier} <span className="font-mono">{s.tracking_number}</span></> : null}
            {s.vehicle_number ? <span className="text-gray-500"> · {s.vehicle_number}{s.transporter ? `, ${s.transporter}` : ""}</span> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Stars({ value, onChange, label }: { value: number; onChange?: (n: number) => void; label: string }) {
  return (
    <span className="inline-flex" role={onChange ? "radiogroup" : "img"} aria-label={label}>
      {[1, 2, 3, 4, 5].map((n) => onChange ? (
        <button key={n} type="button" role="radio" aria-checked={value === n} aria-label={`${n} of 5`} onClick={() => onChange(n)}
          className={`text-2xl leading-none ${n <= value ? "text-amber-400" : "text-gray-300"}`}>★</button>
      ) : <span key={n} className={`text-lg leading-none ${n <= value ? "text-amber-400" : "text-gray-300"}`} aria-hidden="true">★</span>)}
    </span>
  );
}

/** "4.6 ★ (12)" or nothing. */
export function RatingBadge({ rating, count }: { rating: number | null | undefined; count: number }) {
  if (rating == null || !count) return null;
  return <span className="text-xs font-semibold text-amber-700" aria-label={`Rated ${rating} of 5 from ${count} orders`}>{rating.toFixed(1)} ★ <span className="font-normal text-gray-500">({count})</span></span>;
}

function Rate({ poId, progress }: { poId: number; progress: Progress }) {
  const queryClient = useQueryClient();
  const [stars, setStars] = useState(progress.rating?.stars ?? 0);
  const [comment, setComment] = useState(progress.rating?.comment ?? "");
  const [editing, setEditing] = useState(!progress.rating);
  const save = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/purchase-orders/{order_id}/rating", { params: { path: { order_id: poId } }, body: { stars, comment } })),
    onSuccess: (data) => { queryClient.setQueryData(["po-progress", poId], data); setEditing(false); },
  });
  if (!progress.can_rate && !progress.rating) return null;
  return (
    <div className="mt-4 border-t border-gray-100 pt-4">
      <p className="field-label">Your rating of this supplier</p>
      {progress.rating && !editing ? (
        <div className="text-sm">
          <Stars value={progress.rating.stars} label={`You rated ${progress.rating.stars} of 5`} />
          {progress.rating.comment ? <p className="text-gray-700">{progress.rating.comment}</p> : null}
          {progress.can_rate ? <button type="button" className="btn-link text-xs" onClick={() => setEditing(true)}>Change</button> : null}
        </div>
      ) : (
        <div className="space-y-2">
          <Stars value={stars} onChange={setStars} label="Stars" />
          <Field label="What went well, or didn't (optional)">
            {(id) => <input id={id} className="field-input" maxLength={500} value={comment} onChange={(e) => setComment(e.target.value)} />}
          </Field>
          <p className="text-xs text-gray-500">The supplier sees it, and buyers see their average in Discover.</p>
          <button type="button" className="btn-primary" disabled={!stars || save.isPending} onClick={() => save.mutate()}>Save rating</button>
          <ErrorText error={save.error} />
        </div>
      )}
    </div>
  );
}

/** On the buyer's purchase order: the supplier's progress, shipments, and the rating. */
export function SupplierProgressCard({ poId }: { poId: number }) {
  const progress = useQuery({
    queryKey: ["po-progress", poId],
    queryFn: async () => unwrap(await api.GET("/api/v1/purchase-orders/{order_id}/progress", { params: { path: { order_id: poId } } })),
  });
  const p = progress.data;
  if (progress.isLoading) return <Card title="Supplier progress"><Loading /></Card>;
  if (!p || (!p.available && !p.can_rate && !p.rating)) return null;
  return (
    <Card title="Supplier progress" description={p.available ? "Posted by the supplier as the work moves; dispatches and your receipts move it on too." : undefined}>
      {p.available ? <><Steps progress={p} /><Timeline progress={p} /><Shipments progress={p} /></> : null}
      <Rate poId={poId} progress={p} />
    </Card>
  );
}

/** On the supplier's sales order: post progress the customer sees on their PO. */
export function OrderProgressCard({ orderId, hasCustomerPo }: { orderId: number; hasCustomerPo: boolean }) {
  const queryClient = useQueryClient();
  const key = ["so-progress", orderId];
  const progress = useQuery({
    queryKey: key,
    queryFn: async () => unwrap(await api.GET("/api/v1/sales-orders/{order_id}/progress", { params: { path: { order_id: orderId } } })),
  });
  const [note, setNote] = useState("");
  const [stage, setStage] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const post = useMutation({
    mutationFn: async () => {
      const form = new FormData();
      form.append("note", note);
      form.append("stage", stage);
      if (photo) form.append("photo", photo);
      return unwrap(await api.POST("/api/v1/sales-orders/{order_id}/progress", {
        params: { path: { order_id: orderId } }, body: form as unknown as { note?: string }, bodySerializer: (b) => b as unknown as FormData,
      }));
    },
    onSuccess: (data) => { queryClient.setQueryData(key, data); setNote(""); setStage(""); setPhoto(null); },
  });
  const p = progress.data;
  if (progress.isLoading) return <Card title="Progress"><Loading /></Card>;
  if (!p) return null;
  return (
    <Card title="Progress" description={hasCustomerPo ? "Your customer sees these updates on their purchase order." : "For your own record; this customer didn't order on MakeSetu."}>
      <Steps progress={p} />
      {p.can_post ? (
        <div className="mb-4 space-y-2 rounded-lg border border-gray-200 p-3">
          <Field label="Update">{(id) => <textarea id={id} className="field-input" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. First 200 machined; QC tomorrow." />}</Field>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Stage reached">
              {(id) => (
                <select id={id} className="field-input" value={stage} onChange={(e) => setStage(e.target.value)}>
                  <option value="">No change</option>
                  {p.stages.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
                </select>
              )}
            </Field>
            <label className="btn-secondary cursor-pointer">
              {photo ? photo.name : "Add a photo"}
              <input type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} />
            </label>
            <button type="button" className="btn-primary" disabled={post.isPending || (!note.trim() && !stage && !photo)} onClick={() => post.mutate()}>Post update</button>
          </div>
          <ErrorText error={post.error} />
        </div>
      ) : null}
      <Timeline progress={p} />
      <Shipments progress={p} />
    </Card>
  );
}

/** Adds or changes a dispatch's courier and tracking number. */
export function TrackingEditor({ dispatchId, courier: c0, trackingNumber: t0, onSaved }: {
  dispatchId: number; courier: string; trackingNumber: string; onSaved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [courier, setCourier] = useState(c0);
  const [tracking, setTracking] = useState(t0);
  const save = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/dispatches/{dispatch_id}/tracking", {
      params: { path: { dispatch_id: dispatchId } }, body: { courier, tracking_number: tracking } })),
    onSuccess: () => { setOpen(false); onSaved(); },
  });
  if (!open) return <button type="button" className="btn-link" onClick={() => setOpen(true)}>{t0 ? "Tracking" : "Add tracking"}</button>;
  return (
    <span className="flex flex-wrap items-center gap-2">
      <input className="field-input w-28 py-1 text-xs" aria-label="Courier" placeholder="Courier" value={courier} onChange={(e) => setCourier(e.target.value)} maxLength={60} />
      <input className="field-input w-32 py-1 text-xs" aria-label="Tracking number" placeholder="Tracking no." value={tracking} onChange={(e) => setTracking(e.target.value)} maxLength={60} />
      <button type="button" className="btn-link" disabled={save.isPending} onClick={() => save.mutate()}>Save</button>
      {save.error ? <span className="text-xs text-red-700">{String(save.error as Error)}</span> : null}
    </span>
  );
}
