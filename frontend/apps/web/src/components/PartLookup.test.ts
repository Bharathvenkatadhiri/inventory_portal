import type { Schemas } from "@makesetu/api";
import { describe, expect, it } from "vitest";

import { matchParts } from "./PartLookup";

const item = (id: number, code: string, name: string, extra: Partial<Schemas["ItemOut"]> = {}) =>
  ({ id, code, name, hsn_code: "", category: "", description: "", unit: "NOS", ...extra }) as Schemas["ItemOut"];

describe("matchParts", () => {
  const items = [item(1, "FG-PART-A", "Part A"), item(2, "RM-AL", "Aluminium", { hsn_code: "7601" }), item(3, "RM-SR", "Steel rod", { category: "Bar stock" })];

  it("finds by code, name, HSN or category, every word counting", () => {
    expect(matchParts(items, "alu").map((i) => i.id)).toEqual([2]);
    expect(matchParts(items, "7601").map((i) => i.id)).toEqual([2]);
    expect(matchParts(items, "bar")).toHaveLength(1);
    expect(matchParts(items, "rm rod").map((i) => i.id)).toEqual([3]);
    expect(matchParts(items, "part b")).toEqual([]);
  });

  it("lists everything (up to 50) before anything is typed", () => {
    expect(matchParts(items, "  ")).toHaveLength(3);
    const many = Array.from({ length: 80 }, (_, i) => item(i, `P${i}`, `Part ${i}`));
    expect(matchParts(many, "")).toHaveLength(50);
  });
});
