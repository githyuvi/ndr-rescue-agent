import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Outlet, useNavigate } from "react-router";
import { api } from "../shared/api";
import { browserSource, openStream } from "../shared/sse";
import { Outbox } from "./outbox";

export const outbox = new Outbox((thread, body) =>
  api.post(`/api/chat/threads/${encodeURIComponent(thread)}/messages`, body),
);

type Listener = () => void;
const Changes = createContext<(listener: Listener) => () => void>(() => () => {});

/** Runs ``listener`` whenever the stream says something changed. */
export function useChatChanges(listener: Listener) {
  const subscribe = useContext(Changes);
  const latest = useRef(listener);
  latest.current = listener;
  useEffect(() => subscribe(() => latest.current()), [subscribe]);
}

/** One stream for the signed-in screens. */
export function ChatSignedIn() {
  const [listeners] = useState(() => new Set<Listener>());
  const [subscribe] = useState(() => (listener: Listener) => {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  });

  useEffect(() => {
    const notify = () => listeners.forEach((l) => l());
    return openStream({
      url: "/api/chat/stream",
      create: browserSource,
      onEvent: notify,
      onResync: notify,
    });
  }, [listeners]);

  return (
    <Changes.Provider value={subscribe}>
      <Outlet />
    </Changes.Provider>
  );
}

export function useChatLogout() {
  const navigate = useNavigate();
  return async () => {
    try {
      await api.post("/api/chat/logout");
    } catch {
      // a session that is already gone is logged out
    }
    outbox.clear();
    navigate("/chat");
  };
}
