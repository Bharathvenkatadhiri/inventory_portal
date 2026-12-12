import { useActive } from "./session";

/**
 * Options the MakeSetu technology team can hide for every organization, and
 * the page each one opens (organizations/hidden_options.py lists the same
 * keys; keep the two in step; docs/hidden-features.md describes each). A
 * hidden page leaves menus, tabs and buttons, opening it shows a notice, its
 * code is only downloaded if someone opens it (lazy routes in router.tsx),
 * and most of its API answers "not available".
 */
export const OPTION_PATHS: Record<string, string | null> = {
  qc: "/qc",
  approvals: "/approvals",
  production: "/production",
  inventory: "/inventory",
  "purchase.rfqs": "/purchase/rfqs",
  "purchase.quotations_received": "/purchase/quotations-received",
  "purchase.receipts": "/purchase/receipts",
  "purchase.notes": "/purchase/notes",
  "purchase.rfq_report": "/purchase/rfq-report",
  "sales.find_work": "/sales/find-work",
  "sales.rfqs_received": "/sales/rfqs-received",
  "sales.quotations": "/sales/quotations",
  "sales.orders_received": "/sales/orders-received",
  "sales.dispatches": "/sales/dispatches",
  "sales.notes": "/sales/notes",
  "sales.quote_report": "/sales/quote-report",
  "accounts.tds": "/accounts/tds",
  "accounts.msme": "/accounts/msme",
  "accounts.gst_portal": "/accounts/gst-portal",
  "accounts.gst_returns": "/accounts/gst-returns",
  "production.work_orders": "/production/work-orders",
  "production.entries": "/production/entries",
  "production.boms": "/production/boms",
  "production.costing": "/production/costing",
  "production.mrp": "/production/mrp",
  "production.maintenance": "/production/maintenance",
  "inventory.batches": "/inventory/batches",
  "partners.discover": "/partners/discover",
  "settings.marketplace_profile": "/settings/marketplace",
  "settings.names": "/settings/names",
  "settings.teams": "/settings/teams",
  "settings.approval_rules": "/settings/approvals",
  // A panel on order pages, not a page of its own.
  "orders.progress_panel": null,
};

function under(path: string, prefix: string) {
  return path === prefix || path.startsWith(`${prefix}/`);
}

/** The hidden option whose page `path` is (or is under), if any. */
export function hiddenOptionAt(hidden: readonly string[], path: string): string | undefined {
  return hidden.find((key) => {
    const prefix = OPTION_PATHS[key];
    return prefix != null && under(path, prefix);
  });
}

/** Whether an option, or the page at a path, is hidden for everyone. */
export function useHidden() {
  const { hidden } = useActive();
  return {
    option: (key: string) => hidden.includes(key),
    path: (path: string) => hiddenOptionAt(hidden, path) !== undefined,
  };
}
