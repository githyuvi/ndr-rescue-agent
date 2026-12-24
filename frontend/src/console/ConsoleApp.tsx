import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router";
import { api } from "../shared/api";
import { browserSource, openStream } from "../shared/sse";
import type { OpsUser } from "../shared/types";
import { ErrorNote, Loading } from "../shared/ui";
import { useLoad } from "../shared/useLoad";

/** ``null`` means: reload everything. */
export type OpsEvent = { type?: string; conversation_id?: string } | null;
type Listener = (event: OpsEvent) => void;

const Console = createContext<{ me: OpsUser; subscribe: (l: Listener) => () => void } | null>(null);

export const useMe = () => useContext(Console)!.me;

export function useOpsEvents(listener: Listener) {
  const { subscribe } = useContext(Console)!;
  const latest = useRef(listener);
  latest.current = listener;
  useEffect(() => subscribe((e) => latest.current(e)), [subscribe]);
}

const NAV = [
  { to: "/console", label: "Conversations", path: "M4 5h16v11H9l-5 4V5Z" },
  { to: "/console/metrics", label: "Metrics", path: "M5 20V11m7 9V4m7 16v-6" },
  { to: "/console/brands", label: "Brands", path: "M4 4h8l8 8-8 8-8-8V4Zm4 4h.01" },
];

export default function ConsoleApp() {
  const me = useLoad(() => api.get<OpsUser>("/api/auth/me"), "me");
  const [listeners] = useState(() => new Set<Listener>());
  const [subscribe] = useState(() => (listener: Listener) => {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  });
  const [live, setLive] = useState(true);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const signedIn = me.data !== undefined;

  useEffect(() => {
    if (!signedIn) return;
    const notify = (event: OpsEvent) => listeners.forEach((l) => l(event));
    return openStream({
      url: "/api/stream",
      create: browserSource,
      onEvent: (data) => notify(data as OpsEvent),
      onResync: () => notify(null),
      onStatus: setLive,
    });
  }, [signedIn, listeners]);

  if (!me.data) {
    return (
      <main id="main" className="pad">
        {me.error ? <ErrorNote error={me.error} /> : <Loading />}
        {me.error ? <button onClick={me.reload}>Try again</button> : null}
      </main>
    );
  }

  async function logout() {
    try {
      await api.post("/api/auth/logout");
    } catch {
      // a session that is already gone is logged out
    }
    navigate("/console/login");
  }

  return (
    <Console.Provider value={{ me: me.data, subscribe }}>
      <a className="skip" href="#main">Skip to content</a>
      <div className="console">
        <nav className="rail" aria-label="Console">
          {NAV.map((item) => {
            const active = item.to === "/console"
              ? !NAV.some((other) => other !== item && pathname.startsWith(other.to))
              : pathname.startsWith(item.to);
            return (
              <Link key={item.to} to={item.to} className={active ? "active" : ""}
                aria-current={active ? "page" : undefined}>
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d={item.path} /></svg>
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="console-body">
          <header className="topbar">
            <strong>NDR Rescue · Ops console</strong>
            <span className="muted" role="status">{live ? "" : "Reconnecting…"}</span>
            <span className="user">{me.data.username} · {me.data.role === "ops_lead" ? "Ops lead" : "Desk"}</span>
            <button onClick={logout}>Sign out</button>
          </header>
          <main id="main">
            <Outlet />
          </main>
        </div>
      </div>
    </Console.Provider>
  );
}
