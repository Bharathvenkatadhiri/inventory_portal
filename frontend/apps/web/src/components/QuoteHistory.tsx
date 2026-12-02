import type { Schemas } from "@makesetu/api";

import { day, rupees } from "../lib/format";
import { Modal } from "./ui";

type Revision = Schemas["RfqQuoteRevisionOut"];
type Change = { number: number; reason: string; changes: string[]; created_at: string; created_by?: string };

function when(iso: string) {
  return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

/** Earlier versions of a supplier's quote, newest first. */
export function QuoteHistoryModal({ title, revisions, onClose }: { title: string; revisions: Revision[]; onClose: () => void }) {
  return (
    <Modal wide title={title} onClose={onClose}>
      {revisions.length === 0 ? <p className="text-sm text-gray-500">No earlier versions.</p> : (
        <ol className="space-y-4">
          {revisions.map((r, i) => (
            <li key={i} className="rounded-lg border border-gray-200 p-3 text-sm">
              <p className="font-semibold text-navy-900">Version quoted {r.quoted_at ? when(r.quoted_at) : ""}, replaced {when(r.created_at)}{r.changed_by ? ` by ${r.changed_by}` : ""}</p>
              <ul className="mt-1 text-gray-700">
                {r.lines.map((l) => <li key={l.rfq_line_id}>{l.item_name}: {rupees(l.rate)} + {Number(l.gst_rate)}% GST</li>)}
              </ul>
              <p className="mt-1 text-xs text-gray-500">
                {[r.their_reference && `Ref. ${r.their_reference}`, r.delivery_days != null && `${r.delivery_days} days`,
                  r.payment_terms_days != null && `${r.payment_terms_days} days' credit`, r.valid_until && `valid to ${day(r.valid_until)}`, r.remarks]
                  .filter(Boolean).join(" · ")}
              </p>
            </li>
          ))}
        </ol>
      )}
    </Modal>
  );
}

/** The changes made to an RFQ after it was sent, newest first. */
export function RfqChanges({ changes }: { changes: Change[] }) {
  if (!changes.length) return null;
  return (
    <ol className="space-y-2 text-sm">
      {changes.map((c) => (
        <li key={c.number} className="rounded-lg bg-amber-50 px-3 py-2 text-amber-900">
          <p><span className="font-semibold">Change {c.number}</span>, {when(c.created_at)}{c.created_by ? ` by ${c.created_by}` : ""}: {c.reason}</p>
          <ul className="ml-4 list-disc text-xs">{c.changes.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </li>
      ))}
    </ol>
  );
}
