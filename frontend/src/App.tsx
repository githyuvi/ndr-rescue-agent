import { useEffect, useRef } from "react";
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

function Home() {
  return (
    <main className="center" id="main">
      <div className="card login">
        <h1>NDR Rescue</h1>
        <Link className="button primary blue" to="/chat">I'm a customer</Link>
        <Link className="button primary" to="/console">Ops console</Link>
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
