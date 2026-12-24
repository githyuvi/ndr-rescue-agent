import { Link } from "react-router";
import { api } from "../shared/api";
import { formatDay, formatTime, isoDay } from "../shared/format";
import type { ChatThread } from "../shared/types";
import { ErrorNote, Loading } from "../shared/ui";
import { useLoad } from "../shared/useLoad";
import { useChatChanges, useChatLogout } from "./ChatApp";

const when = (iso: string) => (isoDay(new Date(iso)) === isoDay(new Date()) ? formatTime(iso) : formatDay(iso));

export const Avatar = ({ brand }: { brand: string }) => (
  <span className="avatar" aria-hidden="true">{brand.slice(0, 2).toUpperCase()}</span>
);

export default function Threads() {
  const { data, error, reload } = useLoad(() => api.get<ChatThread[]>("/api/chat/threads"), "threads");
  useChatChanges(reload);
  const logout = useChatLogout();

  return (
    <div className="phone">
      <header className="chat-head">
        <h1>Chats</h1>
        <button className="link" onClick={logout}>Sign out</button>
      </header>
      <main id="main" className="scroll">
        <ErrorNote error={error} />
        {!data && !error && <Loading />}
        {data?.length === 0 && <p className="muted pad">No messages yet. They appear here when a delivery needs you.</p>}
        <ul className="threads">
          {data?.map((thread) => (
            <li key={thread.id}>
              <Link to={`/chat/threads/${thread.id}`}>
                <Avatar brand={thread.brand} />
                <span className="thread-text">
                  <strong>{thread.brand}</strong>
                  <span className="muted ellipsis">{thread.item}{thread.open ? "" : " · closed"}</span>
                  <span className="ellipsis">{thread.last_text ?? ""}</span>
                </span>
                <span className="thread-meta">
                  {thread.last_at && <time dateTime={thread.last_at}>{when(thread.last_at)}</time>}
                  {thread.unread > 0 && (
                    <span className="badge" aria-label={`${thread.unread} unread`}>{thread.unread}</span>
                  )}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}
