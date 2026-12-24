import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../shared/api";
import { ErrorNote } from "../shared/ui";
import { outbox } from "./ChatApp";

export default function ChatLogin() {
  const navigate = useNavigate();
  const [phone, setPhone] = useState("");
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api.post("/api/chat/login", { phone });
      outbox.clear();
      navigate("/chat/threads");
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <main className="center" id="main">
      <form className="card login" onSubmit={submit}>
        <h1>Delivery chat</h1>
        <p className="muted">Enter your mobile number to see the messages about your deliveries.</p>
        <label htmlFor="phone">Mobile number</label>
        <input
          id="phone" type="tel" inputMode="tel" autoComplete="tel" maxLength={20} required autoFocus
          value={phone} onChange={(e) => setPhone(e.target.value)}
        />
        <ErrorNote error={error} />
        <button className="primary blue" disabled={busy}>{busy ? "Please wait…" : "Continue"}</button>
        <Link to="/">Back</Link>
      </form>
    </main>
  );
}
