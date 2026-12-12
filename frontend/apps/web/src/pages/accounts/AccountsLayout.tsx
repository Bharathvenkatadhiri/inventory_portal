import { Link, Outlet } from "@tanstack/react-router";

import { TabHints } from "../../components/TabHints";
import { useHidden } from "../../lib/options";
import { useActive, useCan } from "../../lib/session";

const TABS = [
  { to: "/accounts/receivables", label: "Receivables", side: "selling", hint: "Money customers owe you, from your sales invoices (Sales → Invoices)." },
  { to: "/accounts/payables", label: "Payables", side: "buying", hint: "Money you owe suppliers, from their bills (Purchase → Bills)." },
  { to: "/accounts/payments", label: "Payments", hint: "Money in from customers and out to suppliers. Record a payment from Receivables or Payables." },
  { to: "/accounts/tds", label: "TDS", side: "buying", hint: "Tax you deduct when paying suppliers, worked out on each bill, and what's due to the government." },
  { to: "/accounts/msme", label: "MSME", side: "buying", hint: "Bills from micro and small suppliers that must be paid within 45 days at most." },
  { to: "/accounts/gst-portal", label: "E-invoice & EWB", hint: "E-invoices (IRN) for your sales invoices and e-way bills for goods on the move." },
  { to: "/accounts/gst-returns", label: "GST returns", needs: "ledger.view", hint: "GSTR-1 and GSTR-3B for a month, from your invoices, notes and bills." },
] as const;

export function AccountsLayout() {
  const { company } = useActive();
  const can = useCan();
  const hidden = useHidden();
  const tabs = TABS.filter((tab) => (!("side" in tab) || (tab.side === "selling" ? company.selling_enabled : company.buying_enabled))
    && (!("needs" in tab) || can(tab.needs)) && !hidden.path(tab.to));
  return (
    <div>
      <nav className="mb-6 flex gap-1 overflow-x-auto border-b border-gray-200" aria-label="Accounts">
        {tabs.map((tab) => (
          <Link
            key={tab.to}
            to={tab.to}
            className="-mb-px whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm font-semibold text-gray-500 hover:text-navy-900"
            activeProps={{ className: "border-accent-500 text-navy-900" }}
          >
            {tab.label}
          </Link>
        ))}
      </nav>
      <TabHints tabs={tabs} />
      <Outlet />
    </div>
  );
}

export type Direction = "received" | "made";

/** "Overdue 12 days" in red, "Paid" in green, and so on. */
export const PAYMENT_TONES: Record<string, "gray" | "green" | "amber" | "red" | "navy" | "orange"> = {
  unpaid: "gray",
  partly_paid: "orange",
  paid: "green",
  overdue: "red",
  credit: "navy",
};
