import { api, unwrap } from "@makesetu/api";
import { useQuery } from "@tanstack/react-query";
import { Link, Outlet } from "@tanstack/react-router";

import { TabHints } from "../../components/TabHints";
import { useHidden } from "../../lib/options";
import { useCan } from "../../lib/session";

const TABS = [
  { to: "/sales/find-work", label: "Find work", needs: "marketplace.quote", hint: "RFQs buyers have put on the MakeSetu marketplace. Quote on one to win new customers." },
  { to: "/sales/rfqs-received", label: "RFQs received", hint: "Customers asking YOU for a price. Reply with your rates; if they award you, their PO follows." },
  { to: "/sales/quotations", label: "Quotations", hint: "Selling, step 1 (optional): prices you offer a customer. An accepted quotation becomes a sales order. Prices suppliers offer you are under Purchase → Quotations received." },
  { to: "/sales/orders-received", label: "Orders received", hint: "POs customers sent you on MakeSetu. Accept one and it becomes a sales order. A PO that came by email or phone isn't here: enter it under Sales orders → New sales order." },
  { to: "/sales/orders", label: "Sales orders", hint: "A customer's PO to YOUR company is a sales order. If it came by email or phone, enter it here with New sales order and put their PO number on it. Its job (Production → Jobs) tracks the cost and margin." },
  { to: "/sales/dispatches", label: "Dispatches", hint: "Goods sent to customers on a delivery challan. Dispatching takes the goods out of stock. Dispatch from the sales order page." },
  { to: "/sales/invoices", label: "Invoices", hint: "Your GST invoices to customers for what you dispatched. They're what customers owe you: Accounts → Receivables and GST returns. Suppliers' invoices to you are Purchase → Bills." },
  { to: "/sales/notes", label: "Credit / debit notes", hint: "Corrections you issue against your own invoices: returns, discounts or rate changes." },
  { to: "/sales/quote-report", label: "Quote report", hint: "How your quotes went: what you quoted, what you won, and how far off the winning rate you were." },
] as const;

const FLOW = [
  { to: "/sales/quotations", label: "Quotation" },
  { to: "/sales/orders", label: "Sales order (customer's PO)" },
  { to: "/sales/dispatches", label: "Dispatch" },
  { to: "/sales/invoices", label: "Invoice" },
  { to: "/accounts/receivables", label: "Get paid" },
] as const;

export function SalesLayout() {
  const can = useCan();
  const hidden = useHidden();
  const tabs = TABS.filter((tab) => (!("needs" in tab) || can(tab.needs)) && !hidden.path(tab.to));
  return (
    <div>
      <nav className="mb-6 flex gap-1 overflow-x-auto border-b border-gray-200" aria-label="Sales">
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
      <TabHints tabs={tabs} flow={FLOW.filter((step) => !hidden.path(step.to))} flowLabel="Selling to a customer" />
      <Outlet />
    </div>
  );
}

export function salesOrderKey(id: number | string) {
  return ["sales-order", String(id)] as const;
}

export function useSalesOrder(id: number | string, enabled = true) {
  return useQuery({
    queryKey: salesOrderKey(id),
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/sales-orders/{order_id}", { params: { path: { order_id: Number(id) } } })),
  });
}
