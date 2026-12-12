import { describe, expect, it } from "vitest";

import { blankStep, stepsBody, suggestedRate, unitCost } from "./CostWorkings";

describe("cost workings", () => {
  const material = { ...blankStep(), description: "EN8 bar", cost_per_unit: "102" };
  const turning = { ...blankStep(), process_id: 4, hours_per_unit: "0.25" };

  it("add hours at the process's rate to the cost a piece", () => {
    expect(unitCost([material, turning], (id) => (id === 4 ? 600 : 0))).toBe(252);
    expect(unitCost([{ ...turning, rate_per_hour: "500" }], () => 600)).toBe(125);
  });

  it("suggest a rate with the margin, in the quotation's currency", () => {
    expect(suggestedRate(252, 15)).toBe(289.8);
    expect(suggestedRate(252, 15, 84)).toBe(3.45);
    expect(suggestedRate(0, 15)).toBeNull();
    expect(suggestedRate(252, 15, 0)).toBeNull();
  });

  it("leave empty steps out and blanks as nulls", () => {
    expect(stepsBody([blankStep(), turning])).toEqual([
      { process_id: 4, description: "", hours_per_unit: "0.25", rate_per_hour: null, cost_per_unit: null, vendor_id: null },
    ]);
  });
});
