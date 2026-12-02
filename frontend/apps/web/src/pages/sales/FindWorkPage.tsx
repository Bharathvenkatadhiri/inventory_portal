import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { MessageButton } from "../../components/Messaging";
import { Badge, Card, Empty, ErrorText, Loading, Modal, Notice, PageHeader } from "../../components/ui";
import { day, ofLimit, quantity } from "../../lib/format";
import { useWritable } from "../../lib/session";
import { ReasonModal } from "../purchase/PurchaseLayout";
import { QuoteModal } from "./RfqsReceivedPage";
import { RfqChanges } from "../../components/QuoteHistory";

type Row = Schemas["FindWorkRowOut"];
type Detail = Schemas["FindWorkDetailOut"];
type Received = Schemas["RfqReceivedOut"];
const key = ["find-work"] as const;

function MatchBadge({ score }: { score: number | null | undefined }) {
  if (score == null) return null;
  if (score >= 75) return <Badge tone="green">{score}% match</Badge>;
  if (score > 0) return <Badge tone="amber">{score}% match</Badge>;
  return <Badge>No process match</Badge>;
}

/** Sales > Find work: RFQs on the marketplace this company could quote on, best match first. */
export function FindWorkPage() {
  const list = useQuery({ queryKey: key, queryFn: async () => unwrap(await api.GET("/api/v1/sales/find-work")) });
  const [open, setOpen] = useState<number | null>(null);
  const data = list.data;
  return (
    <div className="space-y-6">
      <PageHeader title="Find work" description="RFQs buyers have put on the MakeSetu marketplace. Open one to see its lines and drawings, then quote; your quote sits beside their partners' quotes." />
      {data && !data.profile_ready ? (
        <Notice tone="amber">
          Add your processes and materials in <Link to="/settings/marketplace" className="font-semibold underline">Settings → Marketplace profile</Link> so matching RFQs come first.
        </Notice>
      ) : null}
      {data && !data.matching ? (
        <p className="text-sm text-gray-500">Match scores and alerts for RFQs that fit you come with the {data.matching_plan} plan; for now the soonest due are first.</p>
      ) : null}
      {data ? (
        <p className="text-sm text-gray-500">RFQs opened this month: {ofLimit(data.opened_this_month.used, data.opened_this_month.limit)}. Opening an RFQ for the first time counts; looking again doesn't.</p>
      ) : null}
      {list.isLoading ? <Loading /> : list.error ? <ErrorText error={list.error} /> : !data?.items.length ? (
        <Empty title="No open RFQs on the marketplace right now">New ones show up here as buyers post them.</Empty>
      ) : (
        <div className="space-y-3">
          {data.items.map((r) => <RfqRow key={r.rfq_id} row={r} onOpen={() => setOpen(r.rfq_id)} />)}
        </div>
      )}
      {open !== null ? <RfqModal rfqId={open} row={data?.items.find((r) => r.rfq_id === open)} onClose={() => setOpen(null)} /> : null}
    </div>
  );
}

function RfqRow({ row: r, onOpen }: { row: Row; onOpen: () => void }) {
  return (
    <Card className={r.declined ? "opacity-60" : ""}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-semibold text-navy-900">{r.title} <span className="text-sm font-normal text-gray-500">{r.number}</span></p>
          <p className="text-sm text-gray-500">
            {r.buyer.name}{r.buyer.city ? `, ${r.buyer.city}` : ""} · {r.lines} {r.lines === 1 ? "line" : "lines"}
            {r.respond_by ? ` · quote by ${day(r.respond_by)}` : ""}{r.required_by ? ` · needed by ${day(r.required_by)}` : ""}
          </p>
          {r.processes.length || r.materials.length ? <p className="mt-1 text-xs text-gray-600">{[...r.processes, ...r.materials].join(" · ")}</p> : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <MatchBadge score={r.match_score} />
          {r.nda_required ? <Badge tone="amber">NDA</Badge> : null}
          {r.declined ? <Badge>Passed</Badge> : null}
          {r.invite_id ? <Badge tone="navy">{r.invite_status}</Badge> : null}
          <button type="button" className={r.opened ? "btn-secondary" : "btn-primary"} onClick={onOpen}>{r.opened || r.invite_id ? "View" : "Open"}</button>
        </div>
      </div>
    </Card>
  );
}

function RfqModal({ rfqId, row, onClose }: { rfqId: number; row?: Row; onClose: () => void }) {
  const queryClient = useQueryClient();
  const writable = useWritable();
  const [quoting, setQuoting] = useState<Received | null>(null);
  const [passing, setPassing] = useState(false);
  const path = { params: { path: { rfq_id: rfqId } } };
  const seen = !!row && (row.opened || row.invite_id !== null);
  // Opening (POST) counts the first time; after that it's read with GET.
  const detail = useQuery({
    queryKey: ["find-work", rfqId],
    queryFn: async () => seen
      ? unwrap(await api.GET("/api/v1/sales/find-work/{rfq_id}", path))
      : unwrap(await api.POST("/api/v1/sales/find-work/{rfq_id}/open", path)),
    retry: false,
  });
  const refresh = (d?: Detail) => {
    if (d) queryClient.setQueryData(["find-work", rfqId], d);
    void queryClient.invalidateQueries({ queryKey: key, exact: true });
  };
  // The first open counted: refresh the list's "opened" mark and the month's count.
  const firstOpen = detail.isSuccess && !seen;
  useEffect(() => { if (firstOpen) void queryClient.invalidateQueries({ queryKey: key, exact: true }); }, [firstOpen, queryClient]);
  const nda = useMutation({ mutationFn: async () => unwrap(await api.POST("/api/v1/sales/find-work/{rfq_id}/nda", path)), onSuccess: refresh });
  const quote = useMutation({
    mutationFn: async () => {
      const { invite_id } = unwrap(await api.POST("/api/v1/sales/find-work/{rfq_id}/join", path));
      return unwrap(await api.GET("/api/v1/sales/rfqs-received/{invite_id}", { params: { path: { invite_id } } }));
    },
    onSuccess: (received) => { refresh(); setQuoting(received); },
  });

  if (quoting) return <QuoteModal received={quoting} onClose={() => { onClose(); refresh(); }} />;
  const d = detail.data;
  const ndaPending = !!d && d.nda_required && !d.nda_accepted;
  return (
    <Modal wide title={d ? `${d.title} · ${d.number}` : "RFQ"} onClose={onClose} footer={
      <div className="flex flex-wrap items-center justify-end gap-2">
        {d && !d.declined && !d.invite_id ? <button type="button" className="btn-secondary" onClick={() => setPassing(true)}>Not for us</button> : null}
        {d ? <MessageButton rfqId={d.rfq_id} label={`Ask ${d.buyer.name}`} /> : null}
        {d && writable ? (
          <button type="button" className="btn-primary" disabled={ndaPending || quote.isPending} onClick={() => quote.mutate()}>
            {d.invite_id ? "Change your quote" : "Quote"}
          </button>
        ) : null}
      </div>
    }>
      {detail.isLoading ? <Loading /> : detail.error ? <ErrorText error={detail.error} /> : d ? (
        <div className="space-y-4">
          <p className="text-sm text-gray-600">
            {d.buyer.name}{d.buyer.city ? `, ${d.buyer.city}` : ""}{d.deliver_to ? ` · deliver to ${d.deliver_to}` : ""}
            {d.respond_by ? ` · quote by ${day(d.respond_by)}` : ""}{d.required_by ? ` · needed by ${day(d.required_by)}` : ""}
          </p>
          {ndaPending ? (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              <p className="font-semibold">Accept {d.buyer.name}'s NDA to open the drawings and quote.</p>
              <p className="mt-1 max-h-40 overflow-y-auto whitespace-pre-line">{d.nda_text}</p>
              <button type="button" className="btn-primary mt-2" disabled={!writable || nda.isPending} onClick={() => nda.mutate()}>Accept the NDA</button>
            </div>
          ) : null}
          <table className="w-full">
            <thead className="border-b border-gray-100">
              <tr><th scope="col" className="table-head">Item</th><th scope="col" className="table-head text-right">Quantity</th></tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {d.detail_lines.map((l, i) => (
                <tr key={i}>
                  <td className="table-cell text-sm">{l.item_name}
                    {l.description ? <p className="text-xs text-gray-500">{l.description}</p> : null}
                    {l.technology_label || l.material_label ? (
                      <p className="text-xs text-gray-500">
                        {l.technology_label ? <span className={l.process_match === true ? "text-green-700" : l.process_match === false ? "text-amber-700" : ""}>{l.technology_label}{l.process_match === true ? " ✓" : l.process_match === false ? " (not in your profile)" : ""}</span> : null}
                        {l.technology_label && l.material_label ? " · " : ""}
                        {l.material_label ? <span className={l.material_match === true ? "text-green-700" : l.material_match === false ? "text-amber-700" : ""}>{l.material_label}{l.material_match === true ? " ✓" : l.material_match === false ? " (not in your profile)" : ""}</span> : null}
                      </p>
                    ) : null}
                    {l.drawing_url ? <a href={l.drawing_url} className="btn-link text-xs">Drawing</a> : l.has_drawing ? <p className="text-xs text-gray-500">Drawing after the NDA</p> : null}
                  </td>
                  <td className="table-cell text-right text-sm">{quantity(l.quantity, l.unit)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.notes ? <p className="whitespace-pre-line text-sm text-gray-600">{d.notes}</p> : null}
          {d.changes.length ? <div><p className="field-label">Changes since it was posted</p><RfqChanges changes={d.changes} /></div> : null}
          <p className="text-xs text-gray-500">Your quote goes in Sales → RFQs received, where you can change it until the buyer awards. If they choose you, you become their supplier partner and their purchase order arrives in Orders received.</p>
          <ErrorText error={nda.error ?? quote.error} />
        </div>
      ) : null}
      {passing ? (
        <ReasonModal title="Not for us" label="Why? (optional; only you see it)" button="Pass on it" onClose={() => setPassing(false)}
          send={async (reason) => {
            unwrap(await api.POST("/api/v1/sales/find-work/{rfq_id}/decline", { ...path, body: { reason } }));
            refresh();
            setPassing(false);
            onClose();
          }} />
      ) : null}
    </Modal>
  );
}
