import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useParams } from "react-router";
import { api, ApiError, fetchAllPages, takeover } from "../shared/api";
import {
  formatDateTime, formatDay, formatRupees, formatTime, formatCost, formatValue, humanise, reasonReading, shorten,
} from "../shared/format";
import { SLOTS, type ConversationDetail, type Page, type TimelineEvent } from "../shared/types";
import { ErrorNote, Loading, Pairs, Reason } from "../shared/ui";
import { useLoad } from "../shared/useLoad";
import { useMe, useOpsEvents } from "./ConsoleApp";
import { actionPayload, permissions, type DeskAction } from "./logic";

const TABS = ["messages", "details", "writes", "timeline"] as const;
// The two reasons the server accepts (app/domain/dates.py).
const RTO_REASONS = ["Customer confirmed cancellation", "Customer says not ordered; confirmed cancellation"];

export default function DetailRoute() {
  const { id = "" } = useParams();
  return <Detail key={id} id={id} />;
}

function Detail({ id }: { id: string }) {
  const me = useMe();
  const { search } = useLocation();
  const base = `/api/conversations/${encodeURIComponent(id)}`;
  const detail = useLoad(() => api.get<ConversationDetail>(base), id);
  const awb = detail.data?.awb;
  const timeline = useLoad(
    async () =>
      awb
        ? fetchAllPages<TimelineEvent>(
            (p) => api.get<Page<TimelineEvent>>(p),
            `/api/shipments/${encodeURIComponent(awb)}/timeline?limit=200`,
            "cursor",
          )
        : [],
    awb ?? "",
  );
  const [tab, setTab] = useState<(typeof TABS)[number]>("messages");
  const [error, setError] = useState<unknown>();
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);

  const reload = () => {
    void detail.reload();
    void timeline.reload();
  };
  useOpsEvents((event) => {
    if (event === null || event.conversation_id === id) reload();
  });
  useEffect(() => {
    if (awb) heading.current?.focus();
  }, [awb]);

  /** Runs one write, then reloads. True when it succeeded. */
  async function run(task: () => Promise<unknown>, done: string): Promise<boolean> {
    setBusy(true);
    setError(undefined);
    setNotice("");
    try {
      await task();
      setNotice(done);
      return true;
    } catch (e) {
      // On a stale version the reload below brings the new one; the user presses again.
      setError(e instanceof ApiError && e.code === "VERSION_CONFLICT"
        ? new ApiError(409, e.code, "The conversation changed while you were looking. It has been reloaded; check it and try again.")
        : e);
      return false;
    } finally {
      await detail.reload();
      void timeline.reload();
      setBusy(false);
    }
  }

  const c = detail.data;
  const back = <Link className="back" to={{ pathname: "/console", search }}>← All conversations</Link>;
  if (!c) {
    return (
      <aside className="detail card">
        {back}
        <ErrorNote error={detail.error} />
        {!detail.error && <Loading />}
      </aside>
    );
  }
  const can = permissions(c, me);
  const holder = c.assigned_to === me.id ? "you" : `user #${c.assigned_to}`;

  return (
    <aside className="detail card" aria-label={`Conversation ${c.awb}`}>
      {back}
      <h2 ref={heading} tabIndex={-1}>{c.awb}</h2>
      <p className="muted">
        {c.brand} · <Reason code={c.reason_code} understood={c.understood_reason} /> · {c.channel}
      </p>
      {c.ndr.courier_remark && (
        <p className="muted any">Courier remark: <bdi>{shorten(c.ndr.courier_remark, 200)}</bdi></p>
      )}
      <p>
        <span className={`pill s-${c.state}`}>{humanise(c.state)}</span>
        {c.outcome && <span className="pill">{humanise(c.outcome)}</span>}
        {c.needs_ops && <span className="pill alert">Needs ops: {humanise(c.needs_ops_reason ?? "")}</span>}
        <span className="pill">{c.mode === "human" ? `Held by ${holder}` : "Agent is replying"}</span>
      </p>
      <div className="row">
        {can.canTakeover && (
          <button className="primary" disabled={busy}
            onClick={() => run(() => takeover(api, id, c.version), "You have taken over.")}>Take over</button>
        )}
        {can.canHandback && (
          <button disabled={busy}
            onClick={() => run(() => api.post(`${base}/handback`), "Handed back to the agent.")}>Hand back</button>
        )}
      </div>
      <ErrorNote error={error ?? detail.error} />
      <p role="status" className="notice">{notice}</p>

      <div className="chips" role="group" aria-label="Sections">
        {TABS.map((name) => (
          <button key={name} className="chip" aria-pressed={tab === name} onClick={() => setTab(name)}>
            {humanise(name)}
          </button>
        ))}
      </div>

      {tab === "messages" && (
        <>
          <ol className="transcript">
            {c.messages.length === 0 && <li className="muted">No messages yet.</li>}
            {c.messages.map((m) => (
              <li key={m.id} className={`${m.direction} ${m.delivery}`}>
                <p className="meta">
                  <span>{humanise(m.author)} · {humanise(m.kind)}</span>
                  <time dateTime={m.at}>{formatDay(m.at)}, {formatTime(m.at)}</time>
                </p>
                <p className="bubble">{m.text ?? "(no text)"}</p>
                <p className="meta">
                  <span>{humanise(m.delivery)}{m.block_reason ? `: ${humanise(m.block_reason)}` : ""}</span>
                </p>
              </li>
            ))}
          </ol>
          {can.canReply
            ? <Reply busy={busy} send={(text) => run(() => api.post(`${base}/messages`, { text }), "Message sent.")} />
            : <p className="muted">Take over the conversation to reply.</p>}
        </>
      )}

      {tab === "details" && (
        <>
          <h3>Customer</h3>
          <Pairs values={{ ...c.customer, opted_out: c.customer.opted_out ? "Yes" : "No" }} />
          <h3>Failed delivery</h3>
          <Pairs values={{
            ndr_id: c.ndr_id,
            reason_code: c.reason_code,
            agent_reading: reasonReading(c.understood_reason),
            courier_remark: c.ndr.courier_remark,
            attempt_no: c.ndr.attempt_no,
            attempted_at: formatDateTime(c.ndr.attempted_at),
            payment_mode: c.ndr.payment_mode,
            cod_amount: c.ndr.cod_amount === null ? null : formatRupees(c.ndr.cod_amount),
          }} />
          <h3>Address</h3>
          <Pairs values={c.ndr.address} />
          <h3>Items</h3>
          <ul>{c.ndr.items.map((item, i) => (
            <li key={i}>{formatValue(item.name)} × {formatValue(item.qty)} <span className="muted">{formatValue(item.sku)}</span></li>
          ))}</ul>
          <h3>Conversation</h3>
          <Pairs values={{
            language: c.language,
            deadline_at: formatDateTime(c.deadline_at),
            first_contact_at: formatDateTime(c.first_contact_at),
            last_message_at: formatDateTime(c.last_message_at),
            cost: formatCost(c.cost_usd),
            stop_plan: c.stop_plan,
          }} />
          <h3>Pending details</h3>
          <Pairs values={c.pending_details} />
          <h3>Tries</h3>
          <Pairs values={c.tries} />
        </>
      )}

      {tab === "writes" && (
        <ul className="writes">
          {c.writes.length === 0 && <li className="muted">No writes yet.</li>}
          {c.writes.map((w) => (
            <li key={w.id}>
              <p>
                <strong>{humanise(w.action)}</strong> <span className={`pill w-${w.status}`}>{humanise(w.status)}</span>
                {w.reject_code && <span className="pill alert">{w.reject_code}</span>}
              </p>
              <p className="muted">
                {humanise(w.source)} · {formatDateTime(w.created_at)}
                {w.settled_at ? ` · settled ${formatTime(w.settled_at)}` : ""} · {w.attempts} attempt(s)
                {w.replayed ? " · replayed" : ""}
              </p>
              <Pairs values={w.payload} />
            </li>
          ))}
        </ul>
      )}

      {tab === "timeline" && (
        <>
          <ErrorNote error={timeline.error} />
          <ol className="timeline">
            {timeline.data?.map((e) => (
              <li key={e.id}>
                <strong>{humanise(e.type)}</strong>
                <span className="muted">{formatDateTime(e.at)} · {e.source}</span>
                {Object.keys(e.details).length > 0 && (
                  <details><summary>Details</summary><Pairs values={e.details} /></details>
                )}
              </li>
            ))}
          </ol>
        </>
      )}

      {can.canAct && (
        <DeskActions busy={busy} run={(action, payload) =>
          run(() => api.post(`${base}/actions`, { action, payload }), `${humanise(action)} accepted. See Writes for its status.`)} />
      )}
      {c.needs_ops && (
        <OpsResolved busy={busy}
          resolve={(note) => run(() => api.post(`${base}/ops-resolved`, { note }), "Marked as resolved.")} />
      )}
    </aside>
  );
}

function Reply({ busy, send }: { busy: boolean; send: (text: string) => Promise<boolean> }) {
  const [text, setText] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (await send(text.trim())) setText("");
  }
  return (
    <form onSubmit={submit} className="stack">
      <label htmlFor="reply">Reply to the customer</label>
      <textarea id="reply" rows={3} maxLength={1000} required value={text} onChange={(e) => setText(e.target.value)} />
      <button className="primary" disabled={busy || !text.trim()}>Send</button>
    </form>
  );
}

function DeskActions({ busy, run }: {
  busy: boolean; run: (action: DeskAction, payload: Record<string, string>) => Promise<boolean>;
}) {
  const [action, setAction] = useState<DeskAction>("reattempt");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form)) as Record<string, string>;
    if (action === "rto" && !window.confirm("Return this shipment to origin? This cannot be undone here.")) return;
    if (action === "opt_out" && !window.confirm("Opt this customer out of further messages?")) return;
    if (await run(action, actionPayload(action, values))) form.reset();
  }
  return (
    <form onSubmit={submit} className="stack desk">
      <h3>Desk action</h3>
      <label htmlFor="action">Action</label>
      <select id="action" value={action} onChange={(e) => setAction(e.target.value as DeskAction)}>
        <option value="reattempt">Book a re-attempt</option>
        <option value="address">Correct the address</option>
        <option value="prepaid">Switch to prepaid</option>
        <option value="rto">Return to origin</option>
        <option value="opt_out">Opt out</option>
      </select>
      {action === "reattempt" && (
        <>
          <label>Date<input type="date" name="date" required /></label>
          <label>Slot
            <select name="slot">{SLOTS.map((s) => <option key={s} value={s}>{humanise(s)}</option>)}</select>
          </label>
        </>
      )}
      {action === "address" && (
        <>
          <label>Address line<input name="line1" required /></label>
          <label>Landmark<input name="landmark" required /></label>
          <label>City (optional)<input name="city" /></label>
          <label>Pincode<input name="pincode" inputMode="numeric" required /></label>
        </>
      )}
      {action === "rto" && (
        <label>Reason
          <select name="reason">{RTO_REASONS.map((r) => <option key={r}>{r}</option>)}</select>
        </label>
      )}
      <button disabled={busy}>Submit action</button>
    </form>
  );
}

function OpsResolved({ busy, resolve }: { busy: boolean; resolve: (note: string) => Promise<boolean> }) {
  const [note, setNote] = useState("");
  return (
    <form className="stack desk" onSubmit={(e) => { e.preventDefault(); void resolve(note.trim()); }}>
      <label htmlFor="note">Resolution note</label>
      <textarea id="note" rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
      <button disabled={busy}>Mark ops item resolved</button>
    </form>
  );
}
