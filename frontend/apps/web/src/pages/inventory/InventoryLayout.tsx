import { api, unwrap } from "@makesetu/api";
import { useQuery } from "@tanstack/react-query";
import { Link, Outlet } from "@tanstack/react-router";

import { TabHints } from "../../components/TabHints";
import { useHidden } from "../../lib/options";
import { useActive, useCan } from "../../lib/session";

const TABS = [
  { to: "/inventory/items", label: "Items", hint: "The master list of parts, raw materials, tools and services. Purchase orders, sales orders and jobs all pick their lines from here." },
  { to: "/inventory/warehouses", label: "Warehouses", hint: "Stores, godowns and the shop floor: anywhere stock is kept." },
  { to: "/inventory/stock", label: "Stock", needs: "stock.view", hint: "What's on hand now. Goods receipts (Purchase) add to it; dispatches (Sales) and production take from it." },
  { to: "/inventory/batches", label: "Batches", needs: "stock.view", feature: "batch_serial", hint: "Items tracked by batch or serial number, and where each batch came from and went." },
] as const;

export function InventoryLayout() {
  const can = useCan();
  const features = useActive().features;
  const hidden = useHidden();
  const tabs = TABS.filter((tab) => (!("needs" in tab) || can(tab.needs)) && (!("feature" in tab) || features.includes(tab.feature))
    && !hidden.path(tab.to));
  return (
    <div>
      <nav className="mb-6 flex gap-1 overflow-x-auto border-b border-gray-200" aria-label="Inventory">
        {tabs.map((tab) => (
          <Link
            key={tab.to}
            to={tab.to}
            className="-mb-px whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm font-semibold text-gray-500 hover:text-navy-900"
            activeProps={{ className: "border-accent-500 text-navy-900" }}
          >
            {tab.label}
          </Link>
        ))}
      </nav>
      <TabHints tabs={tabs} />
      <Outlet />
    </div>
  );
}

// Shared by the inventory pages.

export function useInventoryOptions() {
  return useQuery({
    queryKey: ["inventory-options"],
    queryFn: async () => unwrap(await api.GET("/api/v1/inventory/options")),
    staleTime: Infinity,
  });
}

export function useItems(params: { q?: string; kind?: string; category?: string } = {}) {
  return useQuery({
    queryKey: ["items", params],
    queryFn: async () => unwrap(await api.GET("/api/v1/items", { params: { query: params } })),
  });
}

export function useWarehouses(includeSystem = false) {
  return useQuery({
    queryKey: ["warehouses", includeSystem],
    queryFn: async () => unwrap(await api.GET("/api/v1/warehouses", { params: { query: { include_system: includeSystem } } })),
  });
}

/** Turns an optional number field's text into what the API takes ("" means none). */
export function optionalNumber(text: string): string | null {
  return text.trim() === "" ? null : text.trim();
}
