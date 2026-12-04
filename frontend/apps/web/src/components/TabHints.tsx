import { Link, useRouterState } from "@tanstack/react-router";
import { useState } from "react";

export type HintTab = { to: string; label: string; hint?: string };
export type FlowStep = { to: string; label: string };

const STORAGE_KEY = "makesetu:tab-hints";

function hintsOn(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) !== "off";
  } catch {
    return true;
  }
}

function remember(on: boolean) {
  try {
    if (on) localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, "off");
  } catch {
    // Private browsing: the choice lasts until the page reloads.
  }
}

function isActive(path: string, to: string) {
  return path === to || path.startsWith(`${to}/`);
}

/**
 * A one-line hint under a module's tabs, for the tab that's open: what it is
 * for, and what it is not (a customer's PO goes under Sales orders, not
 * Purchase orders). When the tab is a step in the module's flow, the flow is
 * shown with that step marked. People can hide hints; the choice is kept in
 * this browser.
 */
export function TabHints({ tabs, flow, flowLabel }: { tabs: readonly HintTab[]; flow?: readonly FlowStep[]; flowLabel?: string }) {
  const path = useRouterState({ select: (s) => s.location.pathname });
  const [on, setOn] = useState(hintsOn);
  const tab = tabs.find((t) => isActive(path, t.to));
  if (!tab?.hint) return null;

  if (!on) {
    return (
      <div className="-mt-4 mb-4 flex justify-end">
        <button type="button" className="text-xs font-semibold text-gray-500 hover:text-navy-900" onClick={() => { remember(true); setOn(true); }}>
          Show hints
        </button>
      </div>
    );
  }

  const inFlow = flow?.some((step) => isActive(path, step.to));
  return (
    <aside className="-mt-3 mb-6 rounded-lg bg-navy-50 px-3 py-2 text-sm text-navy-900" aria-label={`About ${tab.label}`}>
      <div className="flex items-start gap-2">
        <svg viewBox="0 0 20 20" className="mt-0.5 h-4 w-4 flex-none text-navy-600" fill="currentColor" aria-hidden="true">
          <path fillRule="evenodd" d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Zm-7-4a1 1 0 1 1-2 0 1 1 0 0 1 2 0ZM9 9a.75.75 0 0 0 0 1.5h.25v2.75a.75.75 0 0 0 1.5 0V10a1 1 0 0 0-1-1H9Z" clipRule="evenodd" />
        </svg>
        <p className="flex-1">{tab.hint}</p>
        <button type="button" className="flex-none text-xs font-semibold text-gray-500 hover:text-navy-900" onClick={() => { remember(false); setOn(false); }}>
          Hide hints
        </button>
      </div>
      {flow && inFlow ? (
        <ol className="mt-2 flex flex-wrap items-center gap-1 pl-6 text-xs" aria-label={flowLabel}>
          {flowLabel ? <li className="mr-1 font-semibold text-gray-500">{flowLabel}:</li> : null}
          {flow.map((step, i) => {
            const here = isActive(path, step.to);
            return (
              <li key={step.to} className="flex items-center gap-1">
                {i > 0 ? <span aria-hidden="true" className="text-gray-400">→</span> : null}
                <Link
                  to={step.to}
                  className={here ? "rounded-full bg-navy-900 px-2 py-0.5 font-semibold text-white" : "rounded-full px-2 py-0.5 text-navy-700 hover:bg-white"}
                >
                  {step.label}
                </Link>
              </li>
            );
          })}
        </ol>
      ) : null}
    </aside>
  );
}
