import { CURRENCIES, money } from "../lib/format";
import { Field, Notice } from "./ui";

/**
 * Currency and exchange rate for a quotation, sales order or invoice. Prices
 * are entered in the currency; GST and the books stay in rupees at the rate.
 */
export function CurrencyFields({ currency, rate, onCurrency, onRate, overseas, rateOnly = false }: {
  currency: string;
  rate: string;
  onCurrency?: (code: string) => void;
  onRate: (rate: string) => void;
  overseas: boolean;
  rateOnly?: boolean;
}) {
  return (
    <>
      {rateOnly ? null : (
        <Field label="Currency" hint="Prices on the lines are in this currency.">
          {(id) => (
            <select id={id} className="field-input" value={currency} onChange={(e) => onCurrency?.(e.target.value)}>
              {CURRENCIES.map((c) => <option key={c.code} value={c.code}>{c.code} · {c.name}</option>)}
            </select>
          )}
        </Field>
      )}
      {currency !== "INR" ? (
        <Field label={`Exchange rate (₹ for 1 ${currency})`} hint="GST and your accounts are worked out in rupees at this rate.">
          {(id) => <input id={id} className="field-input" inputMode="decimal" value={rate} onChange={(e) => onRate(e.target.value.replace(/[^\d.]/g, ""))} />}
        </Field>
      ) : null}
      {overseas ? (
        <div className="sm:col-span-3">
          <Notice>This customer is outside India: an export, zero-rated under your Letter of Undertaking, so no GST is charged.</Notice>
        </div>
      ) : null}
    </>
  );
}

type CurrencyDoc = { currency: string; exchange_rate: string | number; is_export: boolean; foreign_taxable_value: string | number; foreign_total: string | number };

/** Under a document's rupee totals: what the customer pays in their currency, and the rate used. */
export function CurrencySummary({ doc }: { doc: CurrencyDoc }) {
  if (doc.currency === "INR" && !doc.is_export) return null;
  return (
    <dl className="ml-auto mt-2 w-full max-w-xs space-y-1 rounded-lg bg-navy-50 p-3 text-sm">
      {doc.currency !== "INR" ? (
        <>
          <div className="flex justify-between"><dt className="text-gray-600">Taxable value ({doc.currency})</dt><dd>{money(doc.foreign_taxable_value, doc.currency)}</dd></div>
          <div className="flex justify-between font-semibold"><dt>Customer pays ({doc.currency})</dt><dd>{money(doc.foreign_total, doc.currency)}</dd></div>
          <p className="text-xs text-gray-500">At ₹{Number(doc.exchange_rate)} for 1 {doc.currency}. The rupee figures above are what GST and your accounts use.</p>
        </>
      ) : null}
      {doc.is_export ? <p className="text-xs font-semibold text-navy-900">Export: zero-rated under your LUT, no GST.</p> : null}
    </dl>
  );
}

/** A document's total as the customer sees it: "$1,250.00" with the rupee total under it, or just rupees. */
export function DocTotal({ total, currency, foreignTotal }: { total: string | number; currency: string; foreignTotal: string | number }) {
  if (currency === "INR") return <>{money(total)}</>;
  return (
    <span className="inline-flex flex-col items-end">
      <span>{money(foreignTotal, currency)}</span>
      <span className="text-xs text-gray-500">{money(total)}</span>
    </span>
  );
}
