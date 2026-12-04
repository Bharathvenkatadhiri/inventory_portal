import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { Badge, Card, ErrorText, Field, Loading, Notice, PageHeader, Toggle } from "../../components/ui";
import { day } from "../../lib/format";
import { useWritable } from "../../lib/session";

type Profile = Schemas["MarketplaceProfileOut"];
type ProfileIn = Schemas["MarketplaceProfileIn"];

const key = ["marketplace-profile"] as const;

/** The processes and materials an RFQ line or a profile can name (and Discover filters on). */
export function useMarketplaceOptions() {
  const profile = useQuery({ queryKey: key, queryFn: async () => unwrap(await api.GET("/api/v1/organization/marketplace-profile")) });
  return { processes: profile.data?.capability_options ?? [], materials: profile.data?.material_options ?? [], isLoading: profile.isLoading };
}
const PATH = "/api/v1/organization/marketplace-profile" as const;

function toForm(p: Profile): ProfileIn {
  return {
    listed: p.listed, public_page: p.public_page, about: p.about, website: p.website, year_founded: p.year_founded, employees: p.employees,
    annual_turnover: p.annual_turnover, capacity: p.capacity, minimum_order_quantity: p.minimum_order_quantity,
    typical_lead_time_days: p.typical_lead_time_days, capabilities: p.capabilities, materials: p.materials,
    contact_name: p.contact_name, contact_role: p.contact_role, contact_phone: p.contact_phone, contact_email: p.contact_email,
  };
}

const asNumber = (value: string) => (value.trim() === "" ? null : Number(value));

/** Sends FormData through the typed client (multipart, not JSON). */
function multipart<T>(form: FormData) {
  return { body: form as unknown as T, bodySerializer: (body: unknown) => body as FormData };
}

export function MarketplaceProfilePage() {
  const queryClient = useQueryClient();
  const writable = useWritable();
  const profile = useQuery({ queryKey: key, queryFn: async () => unwrap(await api.GET(PATH)) });
  const [form, setForm] = useState<ProfileIn | null>(null);
  useEffect(() => { if (profile.data) setForm(toForm(profile.data)); }, [profile.data]);
  const done = (data: Profile) => queryClient.setQueryData(key, data);
  const save = useMutation({ mutationFn: async (body: ProfileIn) => unwrap(await api.PUT(PATH, { body })), onSuccess: done });

  if (profile.isLoading || !form) return profile.error ? <ErrorText error={profile.error} /> : <Loading />;
  const data = profile.data!;
  const edit = data.can_edit && writable;
  const set = <K extends keyof ProfileIn>(field: K, value: ProfileIn[K]) => setForm({ ...form, [field]: value });
  const toggle = (field: "capabilities" | "materials", value: string) => {
    const list = form[field] ?? [];
    set(field, list.includes(value) ? list.filter((v) => v !== value) : [...list, value]);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Marketplace profile"
        description="How buyers see your company when they look for suppliers, and what decides which marketplace RFQs reach you."
      />
      {data.missing.length && edit ? (
        <Notice tone="amber">
          <span className="font-semibold">Worth adding:</span> {data.missing.join(" · ")}
        </Notice>
      ) : null}

      <Card title="About the company">
        <div className="grid gap-4">
          <Toggle
            label="Show us to buyers"
            description="Off: you can still quote on RFQs you find, but buyers won't find you when they search."
            checked={!!form.listed} disabled={!edit} onChange={(v) => set("listed", v)}
          />
          <Toggle
            label="Public page on the MakeSetu website"
            description="Anyone can find your company in the supplier directory, without signing in. It shows this profile, never your contact details or GSTIN. Needs 'Show us to buyers' on."
            checked={!!form.public_page} disabled={!edit || !form.listed} onChange={(v) => set("public_page", v)}
          />
          {data.public_url ? <p className="text-sm">Your page: <a href={data.public_url} target="_blank" rel="noreferrer" className="btn-link">{window.location.origin}{data.public_url}</a></p> : null}
          <Field label="What you make" hint="A few lines buyers read first: parts, industries, volumes.">
            {(id) => <textarea id={id} className="field-input" rows={4} maxLength={3000} disabled={!edit}
              value={form.about ?? ""} onChange={(e) => set("about", e.target.value)} />}
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Website">
              {(id) => <input id={id} className="field-input" disabled={!edit} value={form.website ?? ""} placeholder="example.com"
                onChange={(e) => set("website", e.target.value)} />}
            </Field>
            <Field label="Founded">
              {(id) => <input id={id} className="field-input" inputMode="numeric" disabled={!edit} value={form.year_founded ?? ""}
                onChange={(e) => set("year_founded", asNumber(e.target.value))} />}
            </Field>
            <Field label="People">
              {(id) => (
                <select id={id} className="field-input" disabled={!edit} value={form.employees ?? ""} onChange={(e) => set("employees", e.target.value)}>
                  <option value="">Choose…</option>
                  {data.employee_bands.map((band) => <option key={band} value={band}>{band}</option>)}
                </select>
              )}
            </Field>
            <Field label="Annual turnover" hint="E.g. 5-10 crore">
              {(id) => <input id={id} className="field-input" maxLength={30} disabled={!edit} value={form.annual_turnover ?? ""}
                onChange={(e) => set("annual_turnover", e.target.value)} />}
            </Field>
            <Field label="Minimum order (pieces)">
              {(id) => <input id={id} className="field-input" inputMode="numeric" disabled={!edit} value={form.minimum_order_quantity ?? ""}
                onChange={(e) => set("minimum_order_quantity", asNumber(e.target.value))} />}
            </Field>
            <Field label="Typical lead time (days)">
              {(id) => <input id={id} className="field-input" inputMode="numeric" disabled={!edit} value={form.typical_lead_time_days ?? ""}
                onChange={(e) => set("typical_lead_time_days", asNumber(e.target.value))} />}
            </Field>
          </div>
          <Field label="Capacity" hint="In your words: shifts, machines, tonnage or pieces a month.">
            {(id) => <input id={id} className="field-input" maxLength={300} disabled={!edit} value={form.capacity ?? ""}
              onChange={(e) => set("capacity", e.target.value)} />}
          </Field>
        </div>
      </Card>

      <Card title="Processes and materials" description="Marketplace RFQs that need these are matched to you in Sales → Find work.">
        <ChipGroup label="Processes" options={data.capability_options} chosen={form.capabilities ?? []} disabled={!edit}
          onToggle={(v) => toggle("capabilities", v)} />
        <div className="mt-5">
          <ChipGroup label="Materials" options={data.material_options} chosen={form.materials ?? []} disabled={!edit}
            onToggle={(v) => toggle("materials", v)} />
        </div>
      </Card>

      <Card title="Contact for buyers" description="Shown on your profile. Messages about RFQs and orders still come into the app.">
        <div className="grid gap-4 sm:grid-cols-2">
          {([["contact_name", "Name"], ["contact_role", "Role"], ["contact_phone", "Phone"], ["contact_email", "Email"]] as const).map(([field, label]) => (
            <Field key={field} label={label}>
              {(id) => <input id={id} className="field-input" disabled={!edit} value={form[field] ?? ""}
                onChange={(e) => set(field, e.target.value)} />}
            </Field>
          ))}
        </div>
      </Card>

      {edit ? (
        <div className="flex items-center gap-3">
          <button type="button" className="btn-primary" disabled={save.isPending} onClick={() => save.mutate(form)}>Save profile</button>
          {save.isSuccess ? <Notice tone="green">Saved.</Notice> : null}
          <ErrorText error={save.error} />
        </div>
      ) : null}

      <Card title="Ratings from buyers" description="Buyers rate you on each order once the goods arrive; the average shows in Discover.">
        {data.ratings ? (
          <div className="space-y-2 text-sm">
            <p className="text-base font-bold text-navy-900">{data.rating?.toFixed(1)} ★ <span className="text-sm font-normal text-gray-500">from {data.ratings} {data.ratings === 1 ? "order" : "orders"}</span></p>
            <ul className="divide-y divide-gray-100">
              {data.recent_ratings.map((r, i) => (
                <li key={i} className="py-1.5"><span className="text-amber-500">{"★".repeat(r.stars)}</span><span className="text-gray-300">{"★".repeat(5 - r.stars)}</span>
                  {" "}{r.buyer} · {r.order_number} · {day(r.created_at)}{r.comment ? <span className="block text-gray-600">{r.comment}</span> : null}</li>
              ))}
            </ul>
          </div>
        ) : <p className="text-sm text-gray-500">No ratings yet.</p>}
      </Card>
      <Photos profile={data} edit={edit} onChange={done} />
      <Certifications profile={data} edit={edit} onChange={done} />
    </div>
  );
}

function ChipGroup({ label, options, chosen, disabled, onToggle }: {
  label: string; options: { key: string; label: string }[]; chosen: string[]; disabled: boolean; onToggle: (key: string) => void;
}) {
  return (
    <fieldset>
      <legend className="field-label">{label}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map((option) => {
          const on = chosen.includes(option.key);
          return (
            <button key={option.key} type="button" aria-pressed={on} disabled={disabled} onClick={() => onToggle(option.key)}
              className={`rounded-full border px-3 py-1 text-sm ${on ? "border-accent-500 bg-accent-50 font-semibold text-accent-700" : "border-gray-300 text-gray-600 hover:border-navy-300"} disabled:opacity-60`}>
              {option.label}
            </button>
          );
        })}
      </div>
    </fieldset>
  );
}

function Photos({ profile, edit, onChange }: { profile: Profile; edit: boolean; onChange: (p: Profile) => void }) {
  const [caption, setCaption] = useState("");
  const add = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      form.append("caption", caption);
      return unwrap(await api.POST(`${PATH}/photos`, multipart<{ file: string; caption?: string }>(form)));
    },
    onSuccess: (data) => { setCaption(""); onChange(data); },
  });
  const remove = useMutation({
    mutationFn: async (id: number) => unwrap(await api.DELETE(`${PATH}/photos/{photo_id}`, { params: { path: { photo_id: id } } })),
    onSuccess: onChange,
  });
  return (
    <Card title="Photos" description="Your shop floor, machines and parts you've made. PNG, JPEG or WebP, up to 5 MB, 12 at most.">
      {profile.photos.length ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {profile.photos.map((photo) => (
            <figure key={photo.id} className="overflow-hidden rounded-lg border border-gray-200">
              <img src={photo.url} alt={photo.caption || "Photo"} className="h-28 w-full object-cover" />
              <figcaption className="flex items-center justify-between gap-2 px-2 py-1 text-xs text-gray-600">
                <span className="truncate">{photo.caption}</span>
                {edit ? <button type="button" className="text-red-700 hover:underline" onClick={() => remove.mutate(photo.id)}>Remove</button> : null}
              </figcaption>
            </figure>
          ))}
        </div>
      ) : <p className="text-sm text-gray-500">No photos yet.</p>}
      {edit && profile.photos.length < 12 ? (
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <Field label="Caption (optional)">
            {(id) => <input id={id} className="field-input w-64" maxLength={150} value={caption} onChange={(e) => setCaption(e.target.value)} />}
          </Field>
          <label className="btn-secondary cursor-pointer">
            {add.isPending ? "Uploading…" : "Add a photo"}
            <input type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) add.mutate(file);
              e.target.value = "";
            }} />
          </label>
        </div>
      ) : null}
      <div className="mt-2"><ErrorText error={add.error ?? remove.error} /></div>
    </Card>
  );
}

function Certifications({ profile, edit, onChange }: { profile: Profile; edit: boolean; onChange: (p: Profile) => void }) {
  const [name, setName] = useState("");
  const [validUntil, setValidUntil] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const add = useMutation({
    mutationFn: async () => {
      const form = new FormData();
      form.append("name", name);
      if (validUntil) form.append("valid_until", validUntil);
      if (file) form.append("file", file);
      return unwrap(await api.POST(`${PATH}/certifications`, multipart<{ name: string }>(form)));
    },
    onSuccess: (data) => { setName(""); setValidUntil(""); setFile(null); onChange(data); },
  });
  const remove = useMutation({
    mutationFn: async (id: number) =>
      unwrap(await api.DELETE(`${PATH}/certifications/{certification_id}`, { params: { path: { certification_id: id } } })),
    onSuccess: onChange,
  });
  return (
    <Card title="Certifications" description="ISO 9001, IATF 16949, AS9100 and the like, with the certificate if you have it (PDF or image).">
      {profile.certifications.length ? (
        <ul className="divide-y divide-gray-100">
          {profile.certifications.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
              <span className="font-semibold text-navy-900">{c.name}</span>
              <span className="flex items-center gap-3 text-gray-500">
                {c.valid_until ? <span>Valid until {day(c.valid_until)}</span> : null}
                {c.expired ? <Badge tone="red">Expired</Badge> : null}
                {c.document_url ? <a href={c.document_url} target="_blank" rel="noreferrer" className="btn-link">Certificate</a> : null}
                {edit ? <button type="button" className="text-red-700 hover:underline" onClick={() => remove.mutate(c.id)}>Remove</button> : null}
              </span>
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-gray-500">None added.</p>}
      {edit ? (
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <Field label="Certification">
            {(id) => <input id={id} className="field-input w-56" maxLength={100} placeholder="ISO 9001:2015" value={name} onChange={(e) => setName(e.target.value)} />}
          </Field>
          <Field label="Valid until">
            {(id) => <input id={id} type="date" className="field-input" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />}
          </Field>
          <label className="btn-secondary cursor-pointer">
            {file ? file.name : "Attach certificate"}
            <input type="file" accept="application/pdf,image/png,image/jpeg" className="sr-only" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <button type="button" className="btn-primary" disabled={!name.trim() || add.isPending} onClick={() => add.mutate()}>Add</button>
        </div>
      ) : null}
      <div className="mt-2"><ErrorText error={add.error ?? remove.error} /></div>
    </Card>
  );
}
