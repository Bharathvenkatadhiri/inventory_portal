import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useState } from "react";

import { Badge, Card, Empty, ErrorText, Field, Loading, Modal, Notice, PageHeader } from "../components/ui";
import { day } from "../lib/format";
import { useCan, useWritable } from "../lib/session";
import { useMarketplaceOptions } from "./settings/MarketplaceProfilePage";
import { RatingBadge } from "../components/OrderProgress";

type Row = Schemas["DiscoverRowOut"];

const PARTNER_LABEL: Record<string, string> = { active: "Your supplier", invited: "Request sent", declined: "Declined", blocked: "Blocked" };

/** Partners > Discover: manufacturers on the marketplace, by what they make and where. */
export function DiscoverPage() {
  const { rfq } = useSearch({ strict: false }) as { rfq?: number };
  const options = useMarketplaceOptions();
  const [q, setQ] = useState("");
  const [process, setProcess] = useState("");
  const [material, setMaterial] = useState("");
  const [state, setState] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const filters = { q, process, material, state };
  const list = useQuery({
    queryKey: ["discover", filters],
    queryFn: async () => unwrap(await api.GET("/api/v1/marketplace/suppliers", { params: { query: filters } })),
  });
  return (
    <div className="space-y-6">
      <PageHeader title="Discover suppliers" description="Manufacturers on the MakeSetu marketplace. Add one as a supplier, or ask them to quote on an RFQ; a marketplace supplier who wins becomes your partner."
        actions={<Link to="/partners" className="btn-secondary">Back to Partners</Link>} />
      {rfq ? <Notice tone="navy">Choose a manufacturer and ask them to quote on your RFQ.</Notice> : null}
      <Card>
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="Search">{(id) => <input id={id} className="field-input" placeholder="Name, city or what they make" value={q} onChange={(e) => setQ(e.target.value)} />}</Field>
          <Field label="Process">
            {(id) => (
              <select id={id} className="field-input" value={process} onChange={(e) => setProcess(e.target.value)}>
                <option value="">Any</option>
                {options.processes.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
              </select>
            )}
          </Field>
          <Field label="Material">
            {(id) => (
              <select id={id} className="field-input" value={material} onChange={(e) => setMaterial(e.target.value)}>
                <option value="">Any</option>
                {options.materials.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
              </select>
            )}
          </Field>
          <Field label="State">{(id) => <input id={id} className="field-input" placeholder="e.g. Karnataka" value={state} onChange={(e) => setState(e.target.value)} />}</Field>
        </div>
      </Card>
      {list.isLoading ? <Loading /> : list.error ? <ErrorText error={list.error} /> : !list.data?.length ? (
        <Empty title="No manufacturers match">Try fewer filters.</Empty>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {list.data.map((s) => <SupplierCard key={s.company_id} supplier={s} onOpen={() => setOpen(s.company_id)} />)}
        </div>
      )}
      {open !== null ? <SupplierModal companyId={open} rfqId={rfq} onClose={() => setOpen(null)} /> : null}
    </div>
  );
}

function SupplierCard({ supplier: s, onOpen }: { supplier: Row; onOpen: () => void }) {
  return (
    <Card>
      <div className="flex gap-3">
        {s.photo_url ? <img src={s.photo_url} alt="" className="h-16 w-16 shrink-0 rounded-lg object-cover" /> : null}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <p className="font-semibold text-navy-900">{s.name}</p>
            <RatingBadge rating={s.rating} count={s.ratings} />
            {s.partner_status ? <Badge tone={s.partner_status === "active" ? "green" : "gray"}>{PARTNER_LABEL[s.partner_status] ?? s.partner_status}</Badge> : null}
          </div>
          <p className="text-xs text-gray-500">{[s.city, s.state].filter(Boolean).join(", ")}{s.employees ? ` · ${s.employees} people` : ""}
            {s.typical_lead_time_days ? ` · about ${s.typical_lead_time_days} days` : ""}</p>
          {s.about ? <p className="mt-1 text-sm text-gray-600">{s.about}</p> : null}
          <p className="mt-1 text-xs text-gray-600">{[...s.processes, ...s.materials].join(" · ")}</p>
          {s.certifications.length ? <p className="mt-1 text-xs text-green-700">{s.certifications.join(" · ")}</p> : null}
          <button type="button" className="btn-link mt-2 text-sm" onClick={onOpen}>View profile</button>
        </div>
      </div>
    </Card>
  );
}

function SupplierModal({ companyId, rfqId, onClose }: { companyId: number; rfqId?: number; onClose: () => void }) {
  const can = useCan();
  const writable = useWritable();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const detail = useQuery({
    queryKey: ["discover-supplier", companyId],
    queryFn: async () => unwrap(await api.GET("/api/v1/marketplace/suppliers/{company_id}", { params: { path: { company_id: companyId } } })),
  });
  const rfqs = useQuery({ queryKey: ["rfqs"], queryFn: async () => unwrap(await api.GET("/api/v1/rfqs")) });
  const openRfqs = (rfqs.data ?? []).filter((r) => r.status === "draft" || r.status === "sent");
  const [chosenRfq, setChosenRfq] = useState<number | "">(rfqId ?? "");
  const connect = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/partners", { body: { relation: "supplier", company_id: companyId, gstin: null, email: null } })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["discover-supplier", companyId] });
      void queryClient.invalidateQueries({ queryKey: ["discover"] });
    },
  });
  const ask = useMutation({
    mutationFn: async (id: number) => unwrap(await api.POST("/api/v1/rfqs/{rfq_id}/suppliers", { params: { path: { rfq_id: id } }, body: { supplier_id: companyId } })),
    onSuccess: (r) => navigate({ to: "/purchase/rfqs/$rfqId", params: { rfqId: String(r.id) } }),
  });
  const d = detail.data;
  return (
    <Modal wide title={d?.name ?? "Supplier"} onClose={onClose}>
      {detail.isLoading ? <Loading /> : detail.error ? <ErrorText error={detail.error} /> : d ? (
        <div className="space-y-4 text-sm">
          {d.ratings ? <RatingBadge rating={d.rating} count={d.ratings} /> : <p className="text-xs text-gray-500">No ratings from buyers yet.</p>}
          <p className="text-gray-500">{[d.city, d.state].filter(Boolean).join(", ")} · GSTIN {d.gstin}{d.year_founded ? ` · since ${d.year_founded}` : ""}
            {d.employees ? ` · ${d.employees} people` : ""}{d.annual_turnover ? ` · ₹${d.annual_turnover}` : ""}</p>
          {d.about ? <p className="whitespace-pre-line text-gray-700">{d.about}</p> : null}
          <dl className="grid gap-2 sm:grid-cols-2">
            <div><dt className="field-label">Processes</dt><dd>{d.processes.join(", ") || "—"}</dd></div>
            <div><dt className="field-label">Materials</dt><dd>{d.materials.join(", ") || "—"}</dd></div>
            <div><dt className="field-label">Capacity</dt><dd>{d.capacity || "—"}</dd></div>
            <div><dt className="field-label">Minimum order · lead time</dt><dd>{d.minimum_order_quantity ?? "—"} · {d.typical_lead_time_days ? `${d.typical_lead_time_days} days` : "—"}</dd></div>
          </dl>
          {d.certification_details.length ? (
            <div><p className="field-label">Certifications</p>
              <ul className="space-y-1">{d.certification_details.map((c) => (
                <li key={c.id}>{c.name}{c.valid_until ? ` · valid until ${day(c.valid_until)}` : ""} {c.expired ? <Badge tone="red">Expired</Badge> : null}
                  {c.document_url ? <> · <a href={c.document_url} target="_blank" rel="noreferrer" className="btn-link">Certificate</a></> : null}</li>
              ))}</ul>
            </div>
          ) : null}
          {d.photos.length ? (
            <div className="grid grid-cols-3 gap-2">
              {d.photos.map((p) => <img key={p.id} src={p.url} alt={p.caption || "Photo"} title={p.caption} className="h-24 w-full rounded-lg object-cover" />)}
            </div>
          ) : null}
          {d.contact.name || d.contact.phone || d.contact.email ? (
            <p className="text-gray-600">Contact: {[d.contact.name && `${d.contact.name}${d.contact.role ? ` (${d.contact.role})` : ""}`, d.contact.phone, d.contact.email].filter(Boolean).join(" · ")}</p>
          ) : null}
          {d.website ? <a href={d.website} target="_blank" rel="noreferrer" className="btn-link">{d.website}</a> : null}

          <div className="space-y-3 border-t border-gray-100 pt-4">
            {writable && can("po.create") && openRfqs.length ? (
              <div className="flex flex-wrap items-end gap-2">
                <Field label="Ask them to quote on">
                  {(id) => (
                    <select id={id} className="field-input" value={chosenRfq} onChange={(e) => setChosenRfq(e.target.value ? Number(e.target.value) : "")}>
                      <option value="">Choose an open RFQ…</option>
                      {openRfqs.map((r) => <option key={r.id} value={r.id}>{r.number} · {r.title}</option>)}
                    </select>
                  )}
                </Field>
                <button type="button" className="btn-primary" disabled={chosenRfq === "" || ask.isPending} onClick={() => chosenRfq !== "" && ask.mutate(chosenRfq)}>Ask to quote</button>
              </div>
            ) : null}
            {writable && can("partners.manage") && !d.partner_status ? (
              <button type="button" className="btn-secondary" disabled={connect.isPending} onClick={() => connect.mutate()}>Add as a supplier</button>
            ) : null}
            {connect.isSuccess ? <Notice tone="green">Request sent. They become your supplier when they accept.</Notice> : null}
            <ErrorText error={connect.error ?? ask.error} />
          </div>
        </div>
      ) : null}
    </Modal>
  );
}
