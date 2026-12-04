import { fireEvent, screen } from "@testing-library/react";
import { api } from "@makesetu/api";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderApp } from "../test/render";
import { MessagesLink, NotificationBell } from "./Messaging";

const BELL = {
  unread: 2,
  unread_messages: 1,
  items: [
    { id: 3, kind: "quote_received", title: "Quote from Kaveri on RFQ-2627-0001", body: "Fasteners", link: "/purchase/rfqs/1",
      created_at: new Date().toISOString(), read: false },
    { id: 2, kind: "message", title: "Message from Tejas", body: "Dispatch date?", link: "/messages/4",
      created_at: new Date().toISOString(), read: false },
    { id: 1, kind: "rfq_received", title: "RFQ from Vaigai", body: "", link: "/sales/rfqs-received",
      created_at: "2026-11-20T10:00:00Z", read: true },
  ],
};

// The typed client keeps its own reference to fetch, so its GET is what's stubbed.
function serve(body: unknown) {
  return vi.spyOn(api, "GET").mockResolvedValue({ data: body, response: new Response(null, { status: 200 }) } as never);
}

afterEach(() => vi.restoreAllMocks());

describe("NotificationBell", () => {
  it("shows how many are unread and lists them, newest first", async () => {
    serve(BELL);
    renderApp(<NotificationBell />);
    const bell = await screen.findByRole("button", { name: "Notifications, 2 unread" });
    fireEvent.click(bell);
    const items = screen.getAllByRole("menuitem");
    expect(items.map((i) => i.textContent)).toEqual([
      expect.stringContaining("Quote from Kaveri"),
      expect.stringContaining("Message from Tejas"),
      expect.stringContaining("RFQ from Vaigai"),
    ]);
    expect(screen.getAllByLabelText("Unread")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Mark all read" })).toBeInTheDocument();
  });

  it("says so when there's nothing", async () => {
    serve({ unread: 0, unread_messages: 0, items: [] });
    renderApp(<NotificationBell />);
    fireEvent.click(await screen.findByRole("button", { name: "Notifications" }));
    expect(screen.getByText("Nothing yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark all read" })).toBeNull();
  });
});

describe("MessagesLink", () => {
  it("counts conversations with something new", async () => {
    serve(BELL);
    renderApp(<MessagesLink />);
    expect(await screen.findByRole("link", { name: "Messages, 1 with something new" })).toHaveAttribute("href", "/messages");
  });
});
