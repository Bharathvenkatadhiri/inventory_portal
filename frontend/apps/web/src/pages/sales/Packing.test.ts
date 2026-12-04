import { describe, expect, it } from "vitest";

import { blankPackage, packagesBody } from "./Packing";

describe("packing rows", () => {
  it("send blanks as nulls and numbers as numbers", () => {
    const row = { ...blankPackage(2, 7), quantity: "50", gross_kg: "11.5" };
    expect(packagesBody([row])).toEqual([
      { number: 2, kind: "box", order_line_id: 7, quantity: "50", net_kg: null, gross_kg: "11.5" },
    ]);
  });

  it("leaves the number to the server when it's cleared", () => {
    expect(packagesBody([{ ...blankPackage(1), number: "" }])[0].number).toBeNull();
  });
});
