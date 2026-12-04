import { Link, Navigate, Outlet } from "@tanstack/react-router";

import { TabHints } from "../../components/TabHints";
import { useHidden } from "../../lib/options";
import { useCan } from "../../lib/session";

const TABS = [
  { to: "/production/work-orders", label: "Work orders", needs: ["work_order.manage", "production.record"], hint: "Plans to make items in your own factory: what, how many, by when. Not an order to a supplier (Purchase → Purchase orders) or from a customer (Sales → Sales orders)." },
  { to: "/production/entries", label: "Production entries", needs: ["production.record"], hint: "Record what was made in-house. Materials come out of stock and the finished items go in." },
  { to: "/production/boms", label: "Bills of materials", needs: ["bom.manage", "production.record"], hint: "The recipe for an item you make: which materials and parts, and how many of each." },
  { to: "/production/job-work", label: "Job work", needs: ["job_work.manage"], hint: "Material you send to a vendor for processing (plating, heat treatment, machining) on a delivery challan. It stays your stock until it comes back." },
  { to: "/production/costing", label: "Costing", needs: ["costing.manage"], hint: "Rates for labour, machines and overheads, added to the cost of what you make in-house." },
  { to: "/production/mrp", label: "MRP", needs: ["mrp.plan"], hint: "What to buy and what to make, worked out from confirmed sales orders, stock and orders already open." },
  { to: "/production/jobs", label: "Jobs", needs: ["job.manage"], hint: "The cost sheet of a customer's order: each sales order has one job with its parts, vendor invoices, material and labour, so you can see the margin." },
  { to: "/production/maintenance", label: "Maintenance", needs: ["maintenance.manage", "breakdown.report"], hint: "Planned upkeep of machines, breakdowns, downtime and spares used." },
] as const;

/** Production's tabs and the permissions that show each (the main menu uses them too). */
export const PRODUCTION_TABS = TABS;

/** /production: the first tab this person can use. */
export function ProductionIndex() {
  const can = useCan();
  const hidden = useHidden();
  const first = TABS.find((tab) => !hidden.path(tab.to) && tab.needs.some((code) => can(code)));
  return <Navigate to={first?.to ?? "/production/jobs"} replace />;
}

export function ProductionLayout() {
  const can = useCan();
  const hidden = useHidden();
  const tabs = TABS.filter((tab) => !hidden.path(tab.to) && tab.needs.some((code) => can(code)));
  return (
    <div>
      <nav className="mb-6 flex gap-1 overflow-x-auto border-b border-gray-200" aria-label="Production">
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
