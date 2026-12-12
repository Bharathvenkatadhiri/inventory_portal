import { describe, expect, it } from "vitest";

import { specBody, specForm } from "./PartDetails";

describe("part details form", () => {
  it("starts blank and sends blank numbers as nulls", () => {
    const form = { ...specForm(undefined), drawing_number: " DRG-101 ", diameter_mm: "40" };
    const body = specBody(form);
    expect(body.drawing_number).toBe("DRG-101");
    expect(body.diameter_mm).toBe("40");
    expect(body.length_mm).toBeNull();
    expect(body.shape).toBe("");
  });
});
