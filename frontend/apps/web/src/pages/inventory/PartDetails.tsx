import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { PdfButton } from "../../components/PdfButton";
import { ErrorText, Field, Loading, Modal } from "../../components/ui";

type Spec = Schemas["PartSpecOut"];
const TEXT = ["drawing_number", "revision", "raw_material", "shape"] as const;
const NUMBERS = ["diameter_mm", "width_mm", "thickness_mm", "length_mm", "density_g_cc", "finish_weight_kg", "raw_weight_kg"] as const;
type Form = Record<(typeof TEXT)[number] | (typeof NUMBERS)[number], string>;

const SHAPES = ["Round bar", "Hex bar", "Flat", "Square bar", "Plate", "Sheet", "Block", "Tube", "Casting", "Forging"];
const NUMBER_LABELS: Record<(typeof NUMBERS)[number], string> = {
  diameter_mm: "Diameter (mm)", width_mm: "Width (mm)", thickness_mm: "Thickness (mm)", length_mm: "Length (mm)",
  density_g_cc: "Density (g/cc)", finish_weight_kg: "Finish weight (kg)", raw_weight_kg: "Raw weight (kg)",
};

/** The form's values from the saved details ("" for none). */
export function specForm(spec: Spec | undefined): Form {
  const out = {} as Form;
  for (const f of TEXT) out[f] = spec?.[f] ?? "";
  for (const f of NUMBERS) out[f] = spec?.[f] != null ? String(Number(spec[f])) : "";
  return out;
}

/** The request body: blank numbers clear the field. */
export function specBody(form: Form) {
  const numbers = Object.fromEntries(NUMBERS.map((f) => [f, form[f].trim() === "" ? null : form[f].trim()]));
  return { ...Object.fromEntries(TEXT.map((f) => [f, form[f].trim()])), ...numbers } as Schemas["PartSpecIn"];
}

/** A made part's drawing, raw material, stock size and weights (Items → Part details). */
export function PartDetailsModal({ item, onClose }: { item: Schemas["ItemOut"]; onClose: () => void }) {
  const spec = useQuery({
    queryKey: ["part-details", item.id],
    queryFn: async () => unwrap(await api.GET("/api/v1/items/{item_id}/part-details", { params: { path: { item_id: item.id } } })),
  });
  if (!spec.data) {
    return <Modal title={`Part details · ${item.code}`} onClose={onClose}>{spec.error ? <ErrorText error={spec.error} /> : <Loading />}</Modal>;
  }
  return <PartDetailsForm item={item} spec={spec.data} onClose={onClose} />;
}

function PartDetailsForm({ item, spec, onClose }: { item: Schemas["ItemOut"]; spec: Spec; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState(() => specForm(spec));
  const fileInput = useRef<HTMLInputElement>(null);
  const path = { params: { path: { item_id: item.id } } };
  const refresh = (data: Spec) => {
    queryClient.setQueryData(["part-details", item.id], data);
    queryClient.invalidateQueries({ queryKey: ["items"] });
  };
  const save = useMutation({
    mutationFn: async () => unwrap(await api.PUT("/api/v1/items/{item_id}/part-details", { ...path, body: specBody(form) })),
    onSuccess: (data) => { refresh(data); onClose(); },
  });
  const attach = useMutation({
    mutationFn: async (file: File) => {
      const body = new FormData();
      body.append("file", file);
      return unwrap(await api.POST("/api/v1/items/{item_id}/drawing", {
        ...path, body: body as unknown as { file: string }, bodySerializer: (b) => b as unknown as FormData,
      }));
    },
    onSuccess: refresh,
  });
  const detach = useMutation({
    mutationFn: async () => unwrap(await api.DELETE("/api/v1/items/{item_id}/drawing", path)),
    onSuccess: refresh,
  });
  const edit = spec.editable;
  const input = (f: keyof Form, extra: { inputMode?: "decimal"; list?: string; maxLength?: number } = {}) => (id: string) => (
    <input id={id} className="field-input" value={form[f]} readOnly={!edit} {...extra}
      onChange={(e) => setForm({ ...form, [f]: e.target.value })} />
  );

  return (
    <Modal wide title={`Part details · ${item.code} ${item.name}`} onClose={onClose} footer={
      <>
        <button type="button" className="btn-secondary" onClick={onClose}>{edit ? "Cancel" : "Close"}</button>
        {edit ? <button type="button" className="btn-primary" disabled={save.isPending} onClick={() => save.mutate()}>Save</button> : null}
      </>
    }>
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-4">
          <Field label="Drawing number">{input("drawing_number", { maxLength: 60 })}</Field>
          <Field label="Revision">{input("revision", { maxLength: 20 })}</Field>
          <Field label="Raw material" hint="e.g. EN8, SS304">{input("raw_material", { maxLength: 80 })}</Field>
          <Field label="Shape">{input("shape", { list: "part-shapes", maxLength: 40 })}</Field>
        </div>
        <datalist id="part-shapes">{SHAPES.map((s) => <option key={s} value={s} />)}</datalist>
        <div className="grid gap-4 sm:grid-cols-4">
          {NUMBERS.map((f) => <Field key={f} label={NUMBER_LABELS[f]}>{input(f, { inputMode: "decimal" })}</Field>)}
        </div>
        {spec.estimated_raw_kg != null ? (
          <p className="text-sm text-gray-600">
            From the saved shape, size and density the stock weighs about <span className="font-semibold">{Number(spec.estimated_raw_kg)} kg</span>.
            {edit && form.raw_weight_kg !== String(Number(spec.estimated_raw_kg)) ? (
              <button type="button" className="btn-link ml-2" onClick={() => setForm({ ...form, raw_weight_kg: String(Number(spec.estimated_raw_kg)) })}>
                Use as the raw weight
              </button>
            ) : null}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-gray-500">Drawing:</span>
          {spec.drawing_url ? (
            <>
              <PdfButton url={spec.drawing_url} label={spec.drawing_name} className="btn-link" />
              {edit ? (
                <button type="button" className="btn-link text-red-600" disabled={detach.isPending}
                  onClick={() => window.confirm("Remove the drawing?") && detach.mutate()}>Remove</button>
              ) : null}
            </>
          ) : <span className="text-gray-500">none attached</span>}
          {edit ? (
            <>
              <input ref={fileInput} type="file" className="sr-only" aria-label="Drawing file"
                accept=".pdf,.png,.jpg,.jpeg,.dxf,.dwg,.step,.stp,.iges,.igs,.stl,.zip"
                onChange={(e) => { const f = e.target.files?.[0]; if (f) attach.mutate(f); e.target.value = ""; }} />
              <button type="button" className="btn-secondary py-1" disabled={attach.isPending} onClick={() => fileInput.current?.click()}>
                {attach.isPending ? "Uploading…" : spec.drawing_url ? "Replace" : "Attach a drawing"}
              </button>
            </>
          ) : null}
        </div>
      </div>
      <ErrorText error={save.error ?? attach.error ?? detach.error} />
    </Modal>
  );
}
