import type { Schemas } from "@makesetu/api";
import { describe, expect, it } from "vitest";

import { blankBillLine, billLineProblem, linesFromOrder } from "./BillEditor";
import { lineReady } from "./OrderEditor";

describe("bill lines", () => {
  it("needs a Part master item on Direct lines only", () => {
    const line = { ...blankBillLine(), description: "Aluminium", quantity: "10", rate: "300" };
    expect(billLineProblem(line)).toBe("A Direct line needs a Part master item.");
    expect(billLineProblem({ ...line, item_id: 4 })).toBeNull();
    expect(billLineProblem({ ...line, line_type: "overhead" })).toBeNull();
    expect(billLineProblem({ ...line, line_type: "asset", description: "" })).toBe("Describe what was bought.");
  });

  it("needs a line type, a quantity and a rate", () => {
    const line = { ...blankBillLine(), item_id: 4, quantity: "10", rate: "300" };
    expect(billLineProblem({ ...line, line_type: "" })).toBe("Choose the line type.");
    expect(billLineProblem({ ...line, quantity: "0" })).toBe("Enter the quantity.");
    expect(billLineProblem({ ...line, rate: "" })).toBe("Enter the rate.");
  });

  it("pre-fills what's left to bill on a purchase order, as Direct lines", () => {
    const order = {
      lines: [
        { id: 1, item_id: null, item_name: "Aluminium sheet", description: "Aluminium sheet", unit: "KGS", rate: "310", gst_rate: "18", billable_quantity: "70" },
        { id: 2, item_id: 9, item_name: "Hex bolt", description: "", unit: "NOS", rate: "6", gst_rate: "18", billable_quantity: "0" },
      ],
    } as unknown as Schemas["OrderOut"];
    const lines = linesFromOrder(order);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatchObject({ order_line_id: 1, line_type: "direct", item_id: null, description: "Aluminium sheet", quantity: "70", rate: "310", open: 70 });
    // A free-text PO line still needs its Part master item before a Direct bill line saves.
    expect(billLineProblem(lines[0])).toBe("A Direct line needs a Part master item.");
  });
});

describe("purchase order lines", () => {
  it("are free text: a description, quantity, rate and GST", () => {
    const line = { item_id: null, description: "Coolant", quantity: "20", rate: "150", gst_rate: "18" };
    expect(lineReady(line)).toBe(true);
    expect(lineReady({ ...line, description: " " })).toBe(false);
    expect(lineReady({ ...line, rate: "" })).toBe(false);
    expect(lineReady({ ...line, item_id: 3, description: "" })).toBe(true);
  });
});
