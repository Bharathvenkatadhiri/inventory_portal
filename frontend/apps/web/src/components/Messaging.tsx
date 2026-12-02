import { api, unwrap } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";

import { ErrorText } from "./ui";

export const notificationsKey = ["notifications"] as const;
const POLL_MS = 60_000;

/** The bell's data, polled while the app is open (shared with the Messages link). */
export function useNotifications() {
  return useQuery({
    queryKey: notificationsKey,
    queryFn: async () => unwrap(await api.GET("/api/v1/notifications")),
    refetchInterval: POLL_MS,
    refetchIntervalInBackground: false,
  });
}

function ago(iso: string): string {
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

function Count({ n }: { n: number }) {
  if (!n) return null;
  return (
    <span className="absolute -right-1 -top-1 min-w-[1.1rem] rounded-full bg-accent-500 px-1 text-center text-[10px] font-bold leading-[1.1rem] text-white">
      {n > 99 ? "99+" : n}
    </span>
  );
}

export function MessagesLink() {
  const { data } = useNotifications();
  const unread = data?.unread_messages ?? 0;
  return (
    <Link to="/messages" className="relative rounded-lg p-2 text-gray-500 hover:bg-navy-50 hover:text-navy-900"
      aria-label={unread ? `Messages, ${unread} with something new` : "Messages"}>
      <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
        <path d="M4 5h16v11H8l-4 4V5z" strokeLinejoin="round" />
      </svg>
      <Count n={unread} />
    </Link>
  );
}

export function NotificationBell() {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { data } = useNotifications();
  useEffect(() => {
    const close = (event: MouseEvent) => box.current && !box.current.contains(event.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const read = useMutation({
    mutationFn: async (body: { ids?: number[]; all?: boolean }) => unwrap(await api.POST("/api/v1/notifications/read", { body: { ids: body.ids ?? [], all: body.all ?? false } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: notificationsKey }),
  });
  const unread = data?.unread ?? 0;
  return (
    <div className="relative" ref={box}>
      <button type="button" className="relative rounded-lg p-2 text-gray-500 hover:bg-navy-50 hover:text-navy-900"
        aria-haspopup="menu" aria-expanded={open} aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
        onClick={() => setOpen(!open)}>
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
          <path d="M6 16V11a6 6 0 1112 0v5l2 2H4l2-2zM10 20a2 2 0 004 0" strokeLinejoin="round" />
        </svg>
        <Count n={unread} />
      </button>
      {open ? (
        <div role="menu" className="absolute right-0 z-50 mt-2 w-80 rounded-xl border border-gray-200 bg-white shadow-lg">
          <div className="flex items-center justify-between border-b border-gray-100 px-4 py-2">
            <p className="text-sm font-bold text-navy-900">Notifications</p>
            {unread ? <button type="button" className="btn-link text-xs" onClick={() => read.mutate({ all: true })}>Mark all read</button> : null}
          </div>
          <ul className="max-h-96 overflow-y-auto">
            {data?.items.length ? data.items.map((n) => (
              <li key={n.id}>
                <button type="button" role="menuitem"
                  className={`block w-full px-4 py-2 text-left hover:bg-navy-50 ${n.read ? "" : "bg-accent-50/40"}`}
                  onClick={() => {
                    if (!n.read) read.mutate({ ids: [n.id] });
                    setOpen(false);
                    if (n.link) void navigate({ to: n.link as "/" });
                  }}>
                  <span className="flex items-start gap-2">
                    {n.read ? null : <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-accent-500" aria-label="Unread" />}
                    <span className="min-w-0">
                      <span className="block text-sm font-semibold text-navy-900">{n.title}</span>
                      {n.body ? <span className="block truncate text-xs text-gray-500">{n.body}</span> : null}
                      <span className="block text-[11px] text-gray-400">{ago(n.created_at)}</span>
                    </span>
                  </span>
                </button>
              </li>
            )) : <li className="px-4 py-6 text-center text-sm text-gray-500">Nothing yet.</li>}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

/** Opens (or starts) the conversation about an RFQ with one supplier, or about a purchase order. */
export function MessageButton({ rfqId, supplierId, purchaseOrderId, label = "Message", className = "btn-secondary" }: {
  rfqId?: number; supplierId?: number; purchaseOrderId?: number; label?: string; className?: string;
}) {
  const navigate = useNavigate();
  const start = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/messages/threads", {
      body: { rfq_id: rfqId ?? null, supplier_id: supplierId ?? null, purchase_order_id: purchaseOrderId ?? null },
    })),
    onSuccess: (thread) => navigate({ to: "/messages/$threadId", params: { threadId: String(thread.id) } }),
  });
  return (
    <span className="inline-flex flex-col">
      <button type="button" className={className} disabled={start.isPending} onClick={() => start.mutate()}>{label}</button>
      {start.error ? <ErrorText error={start.error} /> : null}
    </span>
  );
}
