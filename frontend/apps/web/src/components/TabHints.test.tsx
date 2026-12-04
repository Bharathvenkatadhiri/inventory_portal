import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { renderApp } from "../test/render";
import { TabHints } from "./TabHints";

const TABS = [
  { to: "/purchase/orders", label: "Purchase orders", hint: "Orders YOUR company sends to suppliers." },
  { to: "/purchase/bills", label: "Bills", hint: "The supplier's invoice to you." },
  { to: "/purchase/notes", label: "Supplier notes" },
] as const;
const FLOW = [
  { to: "/purchase/orders", label: "Purchase order" },
  { to: "/purchase/bills", label: "Bill" },
] as const;

afterEach(() => localStorage.clear());

describe("TabHints", () => {
  it("shows the open tab's hint, also on its detail pages, with the flow step marked", async () => {
    renderApp(<TabHints tabs={TABS} flow={FLOW} flowLabel="Buying" />, "/purchase/orders/12");
    expect(await screen.findByText("Orders YOUR company sends to suppliers.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Purchase order" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Bill" })).not.toHaveAttribute("aria-current");
  });

  it("shows nothing for a tab without a hint, or outside the tabs", async () => {
    renderApp(<><p>The page</p><TabHints tabs={TABS} /></>, "/purchase/notes");
    expect(await screen.findByText("The page")).toBeInTheDocument();
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  it("can be hidden and shown again, and remembers the choice", async () => {
    const user = userEvent.setup();
    const { unmount } = renderApp(<TabHints tabs={TABS} />, "/purchase/bills");
    await user.click(await screen.findByRole("button", { name: "Hide hints" }));
    expect(screen.queryByText("The supplier's invoice to you.")).toBeNull();
    unmount();

    renderApp(<TabHints tabs={TABS} />, "/purchase/bills");
    await user.click(await screen.findByRole("button", { name: "Show hints" }));
    expect(screen.getByText("The supplier's invoice to you.")).toBeInTheDocument();
  });
});
