import { api } from "@makesetu/api";
import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderApp } from "../../test/render";
import { FindWorkPage } from "./FindWorkPage";

const row = (over: Record<string, unknown>) => ({
  rfq_id: 1, number: "RFQ-2627-0002", title: "Valve body castings", buyer: { id: 9, name: "Sri Lakshmi Precision", city: "Chennai", state: "Tamil Nadu" },
  respond_by: "2026-12-10", required_by: null, lines: 1, processes: ["CNC turning"], materials: ["Stainless steel"], match_score: 100,
  opened: false, declined: false, nda_required: false, invite_id: null, invite_status: "", ...over,
});

function serve(body: unknown) {
  return vi.spyOn(api, "GET").mockResolvedValue({ data: body, response: new Response(null, { status: 200 }) } as never);
}

afterEach(() => vi.restoreAllMocks());

describe("FindWorkPage", () => {
  it("lists marketplace RFQs with how well they match and the month's count", async () => {
    serve({
      opened_this_month: { used: 3, limit: 10 }, profile_ready: true, matching: true, matching_plan: "",
      items: [row({}), row({ rfq_id: 2, title: "Brackets", match_score: 0, nda_required: true, opened: true })],
    });
    renderApp(<FindWorkPage />);
    expect(await screen.findByText("100% match")).toBeInTheDocument();
    expect(screen.getByText("No process match")).toBeInTheDocument();
    expect(screen.getByText("NDA")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "View" })).toBeInTheDocument();
    expect(screen.getByText(/RFQs opened this month: 3 of 10/)).toBeInTheDocument();
    expect(screen.queryByText(/Add your processes/)).toBeNull();
    expect(screen.queryByText(/come with the/)).toBeNull();
  });

  it("asks for the profile's processes when they're missing", async () => {
    serve({ opened_this_month: { used: 0, limit: 10 }, profile_ready: false, matching: false, matching_plan: "Growth", items: [] });
    renderApp(<FindWorkPage />);
    expect(await screen.findByText(/Add your processes and materials/)).toBeInTheDocument();
    expect(screen.getByText("No open RFQs on the marketplace right now")).toBeInTheDocument();
    expect(screen.getByText(/come with the Growth plan/)).toBeInTheDocument();
  });
});
