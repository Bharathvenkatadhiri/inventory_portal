import { describe, expect, it } from "vitest";

import { hiddenOptionAt, OPTION_PATHS } from "./options";

const ALL = Object.keys(OPTION_PATHS);

describe("hiddenOptionAt", () => {
  it("finds the hidden option for its page and the pages under it", () => {
    expect(hiddenOptionAt(ALL, "/purchase/rfqs")).toBe("purchase.rfqs");
    expect(hiddenOptionAt(ALL, "/purchase/rfqs/12/edit")).toBe("purchase.rfqs");
    expect(hiddenOptionAt(ALL, "/settings/approvals")).toBe("settings.approval_rules");
    expect(hiddenOptionAt(ALL, "/approvals")).toBe("approvals");
  });

  it("leaves the pages people still use alone", () => {
    for (const path of ["/", "/purchase/orders", "/purchase/orders/3", "/sales/orders", "/sales/orders-received",
      "/production/jobs", "/production/job-work", "/inventory/items", "/partners", "/settings/company"]) {
      expect(hiddenOptionAt(ALL, path)).toBeUndefined();
    }
    // Only a whole path segment counts: /purchase/rfqs doesn't hide /purchase/rfqs-something.
    expect(hiddenOptionAt(["purchase.rfqs"], "/purchase/rfqsx")).toBeUndefined();
  });

  it("hides nothing when the list is empty", () => {
    expect(hiddenOptionAt([], "/production/mrp")).toBeUndefined();
  });

  it("knows the 20 options the server can hide", () => {
    expect(ALL).toHaveLength(20);
  });
});
