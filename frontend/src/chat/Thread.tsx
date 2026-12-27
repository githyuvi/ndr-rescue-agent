import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent, type KeyboardEvent } from "react";
import { Link, useParams } from "react-router";
import { api, fetchAllPages } from "../shared/api";
import { formatDay, formatTime } from "../shared/format";
import type { ChatMessage, ChatThread, Page } from "../shared/types";
import { ErrorNote, errorText, Loading } from "../shared/ui";
import { useLoad } from "../shared/useLoad";
import { outbox, useChatChanges } from "./ChatApp";
import { Avatar } from "./Threads";

export default function ThreadRoute() {
  const { id = "" } = useParams();
  return <Thread key={id} id={id} />;
}

function Thread({ id }: { id: string }) {
  const base = `/api/chat/threads/${encodeURIComponent(id)}`;
  // Always the whole thread: a reply queued earlier can become visible after a newer message.
  const messages = useLoad(
    () => fetchAllPages<ChatMessage>((p) => api.get<Page<ChatMessage>>(p), `${base}/messages`, "after"),
    id,
  );
  // There is no single-thread endpoint, so the header comes from the list.
  const threads = useLoad(() => api.get<ChatThread[]>("/api/chat/threads"), "threads");
  useChatChanges(() => {
    void messages.reload();
    void threads.reload();
  });
  const thread = threads.data?.find((t) => t.id === id);
  const pending = useSyncExternalStore(outbox.subscribe, () => outbox.items(id));
  const sending = pending.some((p) => p.status === "sending");
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const readUpTo = useRef("");

  const items = messages.data;
  const known = new Set(items?.map((m) => m.id));
  const waiting = pending.filter((p) => !(p.messageId && known.has(p.messageId)));

  useEffect(() => {
    if (items) outbox.settle(id, new Set(items.map((m) => m.id)));
  }, [id, items]);

  // A message the server has accepted is fetched back.
  const sent = pending.filter((p) => p.status === "sent").length;
  const { reload } = messages;
  useEffect(() => {
    if (sent) void reload();
  }, [sent, reload]);

  useEffect(() => {
    function markRead() {
      const last = items?.filter((m) => !m.mine).at(-1);
      if (!last || document.visibilityState !== "visible" || readUpTo.current === last.id) return;
      readUpTo.current = last.id;
      api.post(`${base}/read`, { up_to_message_id: last.id }).catch(() => {
        readUpTo.current = "";
      });
    }
    markRead();
    document.addEventListener("visibilitychange", markRead);
    return () => document.removeEventListener("visibilitychange", markRead);
  }, [base, items]);

  const count = (items?.length ?? 0) + waiting.length;
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [count]);

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (outbox.submit(id, text)) setText("");
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  const brand = thread?.brand ?? "";
  let day = "";
  return (
    <div className="phone">
      <header className="chat-head">
        <Link to="/chat/threads">← Back</Link>
        <div className="who">
          <Avatar brand={brand} />
          <h1>{brand || "Chat"}</h1>
          <span className="muted">{thread?.item}</span>
        </div>
        <span />
      </header>
      <main id="main" className="scroll">
        <ErrorNote error={messages.error} />
        {!items && !messages.error && <Loading />}
        <div className="bubbles" role="log" aria-label="Messages">
          {items?.map((message) => {
            const newDay = formatDay(message.at) !== day;
            day = formatDay(message.at);
            return (
              <div key={message.id} className={message.mine ? "msg mine" : "msg"}>
                {newDay && <p className="day">{day}</p>}
                <p className="meta">
                  <span>{message.mine ? "You" : message.from_desk ? "Support team" : "Automated assistant"}</span>
                  <time dateTime={message.at}>{formatTime(message.at)}</time>
                </p>
                <p className="bubble">{message.text}</p>
              </div>
            );
          })}
          {waiting.map((p) => (
            <div key={p.clientMessageId} className={`msg mine ${p.status}`}>
              <p className="meta">
                <span>You</span>
                <span>{p.status === "sending" ? "Sending…" : p.status === "failed" ? "Not sent" : "Sent"}</span>
              </p>
              <p className="bubble">{p.text}</p>
              {p.status === "failed" && (
                <p className="retry">
                  <span className="error">{errorText(p.error)}</span>
                  <button disabled={sending} onClick={() => outbox.retry(id, p.clientMessageId)}>Retry</button>
                  <button className="link" onClick={() => outbox.discard(id, p.clientMessageId)}>Delete</button>
                </p>
              )}
            </div>
          ))}
        </div>
        <div ref={end} />
      </main>
      {thread?.mode === "human" && <p className="muted note">You are chatting with our support team.</p>}
      {thread && !thread.open && <p className="muted note">This conversation is closed.</p>}
      <form className="composer" onSubmit={submit}>
        <label htmlFor="text" className="sr-only">Your message</label>
        <textarea
          id="text" rows={1} maxLength={2000} placeholder="Type a message" value={text}
          onChange={(e) => setText(e.target.value)} onKeyDown={onKeyDown}
        />
        <button className="send" aria-label="Send message" disabled={sending || !text.trim()}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11 21 3l-8 18-2-7-8-3Z" /></svg>
        </button>
      </form>
    </div>
  );
}
