import type { Schemas } from "@makesetu/api";
import { useId, useMemo, useRef, useState } from "react";

type Item = Schemas["ItemOut"];

const MAX_SHOWN = 50;

/** Items whose code, name, HSN, category or description contain every word typed. */
export function matchParts(items: readonly Item[], query: string): Item[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return items.slice(0, MAX_SHOWN);
  return items
    .filter((i) => {
      const text = `${i.code} ${i.name} ${i.hsn_code} ${i.category} ${i.description}`.toLowerCase();
      return words.every((w) => text.includes(w));
    })
    .slice(0, MAX_SHOWN);
}

/**
 * A searchable pick of one Part master item (a combobox): type part of the
 * code, name, HSN or category, then choose with the mouse or the arrow
 * keys and Enter. Used on sales order lines and bill lines.
 */
export function PartLookup({ items, value, onChange, label, placeholder = "Search Part master", invalid = false }: {
  items: readonly Item[];
  value: number | null;
  onChange: (id: number | null) => void;
  label: string;
  placeholder?: string;
  invalid?: boolean;
}) {
  const listId = useId();
  const chosen = items.find((i) => i.id === value) ?? null;
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const matches = useMemo(() => matchParts(items, query), [items, query]);

  const pick = (item: Item | null) => {
    onChange(item ? item.id : null);
    setQuery("");
    setOpen(false);
  };
  const shown = open ? query : chosen ? `${chosen.code} · ${chosen.name}` : query;

  return (
    <div className="relative">
      <input
        ref={input}
        className={`field-input ${invalid ? "border-red-400" : ""}`}
        role="combobox"
        aria-label={label}
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-invalid={invalid || undefined}
        aria-activedescendant={open && matches[active] ? `${listId}-${matches[active].id}` : undefined}
        placeholder={placeholder}
        value={shown}
        onFocus={() => { setOpen(true); setActive(0); }}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onChange={(e) => { setQuery(e.target.value); setOpen(true); setActive(0); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((a) => Math.min(a + 1, matches.length - 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
          else if (e.key === "Enter" && open && matches[active]) { e.preventDefault(); pick(matches[active]); }
          else if (e.key === "Escape") { setOpen(false); setQuery(""); }
        }}
      />
      {chosen && !open ? (
        <button type="button" className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-red-600"
          aria-label={`Clear ${label}`} onClick={() => { pick(null); input.current?.focus(); }}>✕</button>
      ) : null}
      {open ? (
        <ul id={listId} role="listbox" aria-label={label}
          className="absolute z-20 mt-1 max-h-64 w-full min-w-[280px] overflow-y-auto rounded-lg border border-gray-200 bg-white py-1 shadow-lg">
          {matches.length === 0 ? <li className="px-3 py-2 text-sm text-gray-500">No part matches “{query}”.</li> : null}
          {matches.map((item, index) => (
            <li key={item.id} id={`${listId}-${item.id}`} role="option" aria-selected={item.id === value}
              className={`cursor-pointer px-3 py-2 text-sm ${index === active ? "bg-navy-50" : ""}`}
              onMouseEnter={() => setActive(index)}
              onMouseDown={(e) => { e.preventDefault(); pick(item); }}>
              <span className="font-semibold text-navy-900">{item.code}</span> · {item.name}
              <span className="ml-1 text-xs text-gray-500">{item.unit}{item.hsn_code ? ` · HSN ${item.hsn_code}` : ""}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
