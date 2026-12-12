import { describe, expect, it } from "vitest";

import { hiddenOptionAt, OPTION_PATHS } from "./options";

const ALL = Object.keys(OPTION_PATHS);
// The focused menu (organizations/hidden_options.py DEFAULT_HIDDEN): everything but Teams and approval rules.
const FOCUSED = ALL.filter((key) => !["settings.teams", "settings.approval_rules"].includes(key));

describe("hiddenOptionAt", () => {
  it("finds the hidden option for its page and the pages under it", () => {
    expect(hiddenOptionAt(ALL, "/purchase/rfqs")).toBe("purchase.rfqs");
    expect(hiddenOptionAt(ALL, "/purchase/rfqs/12/edit")).toBe("purchase.rfqs");
    expect(hiddenOptionAt(ALL, "/settings/approvals")).toBe("settings.approval_rules");
    expect(hiddenOptionAt(ALL, "/approvals")).toBe("approvals");
    expect(hiddenOptionAt(ALL, "/purchase/receipts")).toBe("purchase.receipts");
    expect(hiddenOptionAt(ALL, "/production/jobs")).toBe("production");
    expect(hiddenOptionAt(ALL, "/inventory/items")).toBe("inventory");
  });

  it("leaves the focused menu's pages alone", () => {
    for (const path of ["/", "/partners", "/purchase/orders", "/purchase/orders/3", "/purchase/bills", "/purchase/bills/new",
      "/sales/orders", "/sales/invoices", "/accounts/receivables", "/accounts/payables", "/accounts/payments",
      "/purchase-allocation", "/parts", "/settings/company", "/settings/people", "/settings/roles", "/settings/teams",
      "/settings/billing", "/settings/approvals", "/settings/audit"]) {
      expect(hiddenOptionAt(FOCUSED, path)).toBeUndefined();
    }
    // Only a whole path segment counts: /purchase/rfqs doesn't hide /purchase/rfqs-something.
    expect(hiddenOptionAt(["purchase.rfqs"], "/purchase/rfqsx")).toBeUndefined();
  });

  it("hides what the focused menu leaves out", () => {
    for (const path of ["/qc", "/approvals", "/production", "/inventory", "/purchase/rfqs", "/purchase/quotations-received",
      "/purchase/receipts", "/purchase/notes", "/purchase/rfq-report", "/sales/find-work", "/sales/rfqs-received",
      "/sales/quotations", "/sales/orders-received", "/sales/dispatches", "/sales/notes", "/sales/quote-report",
      "/accounts/tds", "/accounts/msme", "/accounts/gst-portal", "/accounts/gst-returns", "/settings/marketplace",
      "/settings/names", "/partners/discover"]) {
      expect(hiddenOptionAt(FOCUSED, path), path).toBeDefined();
    }
  });

  it("hides nothing when the list is empty", () => {
    expect(hiddenOptionAt([], "/production/mrp")).toBeUndefined();
  });

  it("knows the 33 options the server can hide", () => {
    expect(ALL).toHaveLength(33);
  });
});
