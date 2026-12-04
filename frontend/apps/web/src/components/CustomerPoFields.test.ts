import { describe, expect, it } from "vitest";

import { poDetailsBody, poDetailsFrom } from "./CustomerPoFields";

describe("customer PO details", () => {
  it("starts empty for a new order", () => {
    expect(poDetailsFrom(null)).toEqual({ po_name: "", po_value: "", received_via_id: null, received_from: "", received_at: "", extra: {} });
  });

  it("round-trips an order's details into a request body", () => {
    const details = poDetailsFrom({
      po_name: "DEC-OPN9", po_value: "1000.00", received_via_id: 3, received_from: "buyer@vaigai.example",
      received_at: "2026-12-04T09:30:00Z", extra: { "7": "Metro" },
    });
    expect(details.po_value).toBe("1000");
    expect(details.received_at).toMatch(/^2026-12-0\dT\d{2}:\d{2}$/);
    const body = poDetailsBody({ ...details, po_name: "  DEC-OPN9 " });
    expect(body).toMatchObject({ po_name: "DEC-OPN9", po_value: "1000", received_via_id: 3, extra: { "7": "Metro" } });
    expect(new Date(body.received_at!).toISOString()).toBe("2026-12-04T09:30:00.000Z");
  });

  it("sends nothing for an empty value or time", () => {
    const body = poDetailsBody(poDetailsFrom(null));
    expect([body.po_value, body.received_at]).toEqual([null, null]);
  });
});
