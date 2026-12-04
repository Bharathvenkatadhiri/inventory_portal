import { Link, Outlet } from "@tanstack/react-router";

import { TabHints } from "../../components/TabHints";
import { useHidden } from "../../lib/options";
import { useCan } from "../../lib/session";

const TABS = [
  { to: "/settings/company", label: "Company", hint: "Your company's name, GST registration and address, printed on every document." },
  { to: "/settings/marketplace", label: "Marketplace profile", hint: "How buyers and suppliers see your company on MakeSetu." },
  { to: "/settings/names", label: "Names and sources", hint: "How customer POs are named, the ways they reach you (email, phone, MakeSetu…) and your own extra fields on them." },
  { to: "/settings/people", label: "People", hint: "Everyone who can sign in to your company, each with a role." },
  { to: "/settings/roles", label: "Roles", hint: "What each role can see and do." },
  { to: "/settings/teams", label: "Teams", hint: "Departments such as Purchase, Store or QC, for approvals, alerts and reports." },
  { to: "/settings/billing", label: "Billing", needs: "billing.manage", hint: "Your MakeSetu plan and what it costs." },
  { to: "/settings/approvals", label: "Approvals", needs: "org.manage", hint: "Which documents need approval before they go out, and who approves them." },
  { to: "/settings/audit", label: "Audit log", needs: "audit.view", hint: "Who changed what, and when. Entries can't be edited." },
] as const;

export function SettingsLayout() {
  const can = useCan();
  const hidden = useHidden();
  const tabs = TABS.filter((tab) => (!("needs" in tab) || can(tab.needs)) && !hidden.path(tab.to));
  return (
    <div>
      <nav className="mb-6 flex gap-1 overflow-x-auto border-b border-gray-200" aria-label="Settings">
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
