import { describe, expect, it } from "vitest";

import { allocationQuery, leftAfter } from "./AllocationsPage";

describe("purchase allocation", () => {
  it("works out what's left on a bill line", () => {
    const aluminium = { quantity: "200", allocated_quantity: "100" };
    expect(leftAfter(aluminium, 60)).toBe(40);
    expect(leftAfter(aluminium, 120)).toBe(-20);  // over-allocated: the form blocks it
    // Editing an allocation of 60: its own 60 is free again.
    expect(leftAfter(aluminium, 160, 60)).toBe(0);
  });

  it("sends only the filters that are set", () => {
    expect(allocationQuery({ supplier: "", bill: "", order: "", part: "", from: "", to: "" })).toEqual({
      supplier_id: undefined, bill_id: undefined, sales_order_id: undefined, sales_order_line_id: undefined, date_from: undefined, date_to: undefined,
    });
    expect(allocationQuery({ supplier: "3", bill: "", order: "7", part: "12", from: "2026-12-01", to: "" })).toMatchObject({
      supplier_id: 3, sales_order_id: 7, sales_order_line_id: 12, date_from: "2026-12-01",
    });
  });
});
