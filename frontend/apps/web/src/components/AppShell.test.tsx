import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { active } from "../test/fixtures";
import { renderApp } from "../test/render";
import { PageOrHiddenNotice, SubscriptionBanner } from "./AppShell";

describe("SubscriptionBanner", () => {
  it("says nothing while a trial has plenty of time left", async () => {
    renderApp(
      <>
        <p>The page</p>
        <SubscriptionBanner active={active({ days_left: 13 })} />
      </>,
    );
    expect(await screen.findByText("The page")).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("warns near the end of the trial and links billing managers to billing", async () => {
    renderApp(<SubscriptionBanner active={active({ days_left: 3 }, ["billing.manage"])} />);
    expect(await screen.findByRole("status")).toHaveTextContent("free trial of Starter ends on 8 Dec 2026");
    expect(screen.getByRole("link", { name: "Choose how to pay" })).toHaveAttribute("href", "/settings/billing");
  });

  it("tells others to ask an admin once the subscription has ended", async () => {
    renderApp(<SubscriptionBanner active={active({ status: "lapsed", entitled: false })} />);
    const banner = await screen.findByRole("status");
    expect(banner).toHaveTextContent("nothing can be changed");
    expect(banner).toHaveTextContent("Ask your Org Admin");
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("PageOrHiddenNotice", () => {
  it("shows a notice instead of a page hidden for everyone", async () => {
    renderApp(<PageOrHiddenNotice hidden={["production.mrp"]} />, "/production/mrp");
    expect(await screen.findByText("This page isn't available")).toBeInTheDocument();
    expect(screen.getByText(/Nothing recorded here has been deleted/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Home →" })).toHaveAttribute("href", "/");
  });

  it("shows other pages as usual", async () => {
    renderApp(<><p>The page</p><PageOrHiddenNotice hidden={["production.mrp"]} /></>, "/production/jobs");
    expect(await screen.findByText("The page")).toBeInTheDocument();
    expect(screen.queryByText("This page isn't available")).toBeNull();
  });
});
