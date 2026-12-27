import { useEffect, useRef, useState } from "react";
import { Link, Route, Routes, useLocation, useNavigate } from "react-router";
import ChatLogin from "./chat/ChatLogin";
import { ChatSignedIn } from "./chat/ChatApp";
import Thread from "./chat/Thread";
import Threads from "./chat/Threads";
import Brands from "./console/Brands";
import ConsoleApp from "./console/ConsoleApp";
import Conversations from "./console/Conversations";
import Detail from "./console/Detail";
import Login from "./console/Login";
import MetricsPage from "./console/MetricsPage";
import { setUnauthorizedHandler } from "./shared/api";
import { CUSTOMER_PHONES, DESK_PASSWORD, DESK_USERS, LEAD_PASSWORD, LEAD_USER } from "./shared/demoLogins";

/** Demo-only logins for the hackathon: fake credentials, published in the README (SD-84). */
function DemoLogins() {
  const [pick, setPick] = useState("");
  const [kind, name] = pick.split(":");
  const login =
    kind === "lead" ? { label: "Username", value: name, password: LEAD_PASSWORD }
    : kind === "desk" ? { label: "Username", value: name, password: DESK_PASSWORD }
    : kind === "customer" ? { label: "Mobile number", value: name, password: null }
    : null;
  return (
    <div className="demo">
      <label htmlFor="demo-login">Demo logins (demo only)</label>
      <select id="demo-login" value={pick} onChange={(e) => setPick(e.target.value)}>
        <option value="">Choose a login…</option>
        <optgroup label="Ops lead">
          <option value={`lead:${LEAD_USER}`}>{LEAD_USER}</option>
        </optgroup>
        <optgroup label={`Desk users (${DESK_USERS.length})`}>
          {DESK_USERS.map((u) => <option key={u} value={`desk:${u}`}>{u}</option>)}
        </optgroup>
        <optgroup label={`Customers (${CUSTOMER_PHONES.length})`}>
          {CUSTOMER_PHONES.map((n, i) => <option key={n} value={`customer:${n}`}>Customer {i + 1}: {n}</option>)}
        </optgroup>
      </select>
      {login && (
        <p className="muted" aria-live="polite">
          {login.label}: <code>{login.value}</code>
          {login.password ? <> · Password: <code>{login.password}</code></> : " · no password"}
          {" · "}<Link to={login.password ? "/console/login" : "/chat"}>Open the sign-in</Link>
        </p>
      )}
    </div>
  );
}

function Home() {
  return (
    <main className="center" id="main">
      <div className="card login">
        <h1>NDR Rescue</h1>
        <Link className="button primary blue" to="/chat">I'm a customer</Link>
        <Link className="button primary" to="/console">Ops console</Link>
        <DemoLogins />
      </div>
    </main>
  );
}

export default function App() {
  const navigate = useNavigate();
  const location = useLocation();
  const current = useRef(location);
  current.current = location;

  // Registered during render: the first screen's requests start before the parent's effects run.
  setUnauthorizedHandler((area) => {
    const { pathname, search } = current.current;
    if (area === "chat") navigate("/chat", { replace: true });
    else if (pathname !== "/console/login") {
      navigate("/console/login", { replace: true, state: { from: pathname + search } });
    }
  });

  useEffect(() => {
    document.title = location.pathname.startsWith("/console") ? "NDR Rescue · Console" : "NDR Rescue";
  }, [location.pathname]);

  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/chat" element={<ChatLogin />} />
      <Route element={<ChatSignedIn />}>
        <Route path="/chat/threads" element={<Threads />} />
        <Route path="/chat/threads/:id" element={<Thread />} />
      </Route>
      <Route path="/console/login" element={<Login />} />
      <Route path="/console" element={<ConsoleApp />}>
        <Route element={<Conversations />}>
          <Route index element={null} />
          <Route path="conversations/:id" element={<Detail />} />
        </Route>
        <Route path="metrics" element={<MetricsPage />} />
        <Route path="brands" element={<Brands />} />
      </Route>
      <Route path="*" element={<main className="center" id="main"><p>Page not found. <Link to="/">Home</Link></p></main>} />
    </Routes>
  );
}
