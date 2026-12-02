import { api, unwrap, type Schemas } from "@makesetu/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";

import { notificationsKey } from "../components/Messaging";
import { Badge, Empty, ErrorText, Loading, PageHeader } from "../components/ui";
import { useWritable } from "../lib/session";

type Thread = Schemas["ThreadOut"];
type Detail = Schemas["ThreadDetailOut"];

const threadsKey = ["threads"] as const;
const OPEN_POLL_MS = 20_000;

function when(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  const today = new Date();
  return date.toDateString() === today.toDateString()
    ? date.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })
    : date.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export function MessagesPage() {
  const params = useParams({ strict: false }) as { threadId?: string };
  const openId = params.threadId ? Number(params.threadId) : null;
  const threads = useQuery({
    queryKey: threadsKey,
    queryFn: async () => unwrap(await api.GET("/api/v1/messages/threads")),
    refetchInterval: OPEN_POLL_MS,
  });

  return (
    <div>
      <PageHeader title="Messages" description="Conversations with your customers and suppliers, each about an RFQ or an order." />
      <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
        <section aria-label="Conversations" className={`card p-0 ${openId ? "hidden lg:block" : ""}`}>
          {threads.isLoading ? <div className="p-4"><Loading /></div> : threads.error ? <div className="p-4"><ErrorText error={threads.error} /></div>
            : threads.data?.length ? (
              <ul className="divide-y divide-gray-100">
                {threads.data.map((t) => <ThreadRow key={t.id} thread={t} open={t.id === openId} />)}
              </ul>
            ) : (
              <div className="p-4">
                <Empty title="No conversations yet">
                  Start one from an RFQ or a purchase order with the Message button.
                </Empty>
              </div>
            )}
        </section>
        {openId ? <Conversation key={openId} id={openId} /> : (
          <div className="card hidden items-center justify-center text-sm text-gray-500 lg:flex">Choose a conversation.</div>
        )}
      </div>
    </div>
  );
}

function ThreadRow({ thread, open }: { thread: Thread; open: boolean }) {
  return (
    <li>
      <Link to="/messages/$threadId" params={{ threadId: String(thread.id) }}
        className={`block px-4 py-3 hover:bg-navy-50 ${open ? "bg-navy-50" : ""}`}>
        <span className="flex items-baseline justify-between gap-2">
          <span className={`truncate text-sm ${thread.unread ? "font-bold text-navy-900" : "font-semibold text-gray-700"}`}>
            {thread.counterparty.name}
          </span>
          <span className="shrink-0 text-[11px] text-gray-400">{when(thread.last_message_at)}</span>
        </span>
        <span className="block truncate text-xs text-gray-500">{thread.subject}</span>
        <span className="mt-0.5 flex items-center justify-between gap-2">
          <span className="truncate text-xs text-gray-600">{thread.preview}</span>
          {thread.unread ? <Badge tone="orange">{thread.unread}</Badge> : null}
        </span>
      </Link>
    </li>
  );
}

function Conversation({ id }: { id: number }) {
  const queryClient = useQueryClient();
  const writable = useWritable();
  const end = useRef<HTMLDivElement>(null);
  const [body, setBody] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const thread = useQuery({
    queryKey: ["thread", id],
    queryFn: async () => unwrap(await api.GET("/api/v1/messages/threads/{thread_id}", { params: { path: { thread_id: id } } })),
    refetchInterval: OPEN_POLL_MS,
  });
  // Opening it marks it read: refresh the list and the header counts.
  useEffect(() => {
    if (thread.dataUpdatedAt) {
      void queryClient.invalidateQueries({ queryKey: threadsKey });
      void queryClient.invalidateQueries({ queryKey: notificationsKey });
    }
  }, [thread.dataUpdatedAt, queryClient]);
  const count = thread.data?.messages.length ?? 0;
  useEffect(() => end.current?.scrollIntoView({ block: "end" }), [count]);

  const send = useMutation({
    mutationFn: async () => {
      const form = new FormData();
      form.append("body", body);
      if (file) form.append("file", file);
      return unwrap(await api.POST("/api/v1/messages/threads/{thread_id}/messages", {
        params: { path: { thread_id: id } },
        body: form as unknown as { body?: string },
        bodySerializer: (b) => b as unknown as FormData,
      }));
    },
    onSuccess: (data: Detail) => {
      setBody("");
      setFile(null);
      queryClient.setQueryData(["thread", id], data);
      void queryClient.invalidateQueries({ queryKey: threadsKey });
    },
  });

  if (thread.isLoading) return <div className="card"><Loading /></div>;
  if (thread.error || !thread.data) return <div className="card"><ErrorText error={thread.error ?? "Couldn't open this conversation."} /></div>;
  const t = thread.data;
  const canSend = writable && !t.closed && (body.trim() !== "" || file !== null);

  return (
    <section className="card flex min-h-[28rem] flex-col p-0" aria-label={`Conversation with ${t.counterparty.name}`}>
      <header className="border-b border-gray-100 px-4 py-3">
        <Link to="/messages" className="btn-link mb-1 text-xs lg:hidden">← All conversations</Link>
        <p className="text-sm font-bold text-navy-900">{t.counterparty.name}</p>
        <p className="text-xs text-gray-500">
          {t.subject} · <Link to={t.about.link as "/"} className="btn-link text-xs">Open the {t.about.kind === "rfq" ? "RFQ" : "order"}</Link>
        </p>
      </header>
      <ol className="flex-1 space-y-3 overflow-y-auto px-4 py-4" aria-live="polite">
        {t.messages.length ? t.messages.map((m) => (
          <li key={m.id} className={`flex ${m.mine ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[80%] rounded-xl px-3 py-2 text-sm ${m.mine ? "bg-navy-800 text-white" : "bg-gray-100 text-navy-900"}`}>
              <p className={`mb-0.5 text-[11px] ${m.mine ? "text-navy-100" : "text-gray-500"}`}>
                {m.sender_name}{m.mine ? "" : `, ${m.company_name}`} · {when(m.created_at)}
              </p>
              {m.body ? <p className="whitespace-pre-wrap break-words">{m.body}</p> : null}
              {m.attachment_url ? (
                <a href={m.attachment_url} className={`mt-1 inline-flex items-center gap-1 underline ${m.mine ? "text-white" : "text-navy-800"}`}>
                  📎 {m.attachment_name}
                </a>
              ) : null}
            </div>
          </li>
        )) : <li className="text-center text-sm text-gray-500">No messages yet. Say hello.</li>}
        <div ref={end} />
      </ol>
      <form className="border-t border-gray-100 p-3" onSubmit={(e) => { e.preventDefault(); if (canSend) send.mutate(); }}>
        {t.closed ? <p className="text-sm text-gray-500">This conversation is closed.</p> : (
          <>
            <label htmlFor="message-body" className="sr-only">Message</label>
            <textarea id="message-body" className="field-input" rows={2} maxLength={5000} placeholder="Write a message…"
              value={body} disabled={!writable} onChange={(e) => setBody(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && canSend) send.mutate(); }} />
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <label className="btn-link cursor-pointer text-sm">
                {file ? `📎 ${file.name}` : "Attach a file"}
                <input type="file" className="sr-only" disabled={!writable} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              </label>
              <div className="flex items-center gap-3">
                {file ? <button type="button" className="text-xs text-gray-500 hover:underline" onClick={() => setFile(null)}>Remove file</button> : null}
                <button type="submit" className="btn-primary" disabled={!canSend || send.isPending}>Send</button>
              </div>
            </div>
            <ErrorText error={send.error} />
          </>
        )}
      </form>
    </section>
  );
}
