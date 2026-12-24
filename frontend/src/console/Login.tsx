import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api } from "../shared/api";
import { ErrorNote } from "../shared/ui";

export default function Login() {
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from;
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api.post("/api/auth/login", { username, password });
      navigate(from?.startsWith("/console") ? from : "/console");
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <main className="center" id="main">
      <form className="card login" onSubmit={submit}>
        <h1>Ops console</h1>
        <label htmlFor="username">Username</label>
        <input id="username" autoComplete="username" required autoFocus maxLength={64}
          value={username} onChange={(e) => setUsername(e.target.value)} />
        <label htmlFor="password">Password</label>
        <input id="password" type="password" autoComplete="current-password" required maxLength={256}
          value={password} onChange={(e) => setPassword(e.target.value)} />
        <ErrorNote error={error} />
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        <Link to="/">Back</Link>
      </form>
    </main>
  );
}
