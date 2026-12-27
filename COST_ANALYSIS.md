# Hosting cost analysis (Railway)

This page compares the major blocks of the system by the **hosting** cost they cause on Railway. LLM spend is left out: it is metered on its own (ARCHITECTURE.md §9.1, SD-49).

It uses **no prices**. Each kind of operation gets a relative weight. The point is to find which blocks cost the most and what drives them. To turn units into money, measure them against a real Railway bill (§5).

Facts come from the code as of 2026-12-26, for ingestion as of 2026-12-27. Traffic volumes that nobody knows yet are variables.

---

## 1. Cost dimensions and weights

Railway bills for three separate things. They cannot be added together until you calibrate them (§5), so each has its own unit.

| Dimension | Unit | What Railway bills |
|---|---|---|
| **Baseline** | **M** = one always-on process running for one hour | Memory held over time, whether busy or idle |
| **Activity** | **cu** (cost unit), weights below | CPU time, and the database I/O that leads to CPU time and disk |
| **Storage** | **G** = one GB-month on the Postgres volume | Volume size |

Egress (bytes sent out) is a fourth line on the bill. Here it is small, and it is covered in §3.9.

**Activity weights** (relative; adjust them once measured):

| Symbol | Operation | Weight (cu) | Why this weight |
|---|---|---|---|
| `r` | DB read, small indexed query | 1 | One network round trip, pages usually cached |
| `w` | DB row write (insert, update or upsert) | 3 | New row version, index updates, WAL, later vacuum |
| `tx` | DB transaction commit | 2 | WAL flush to disk |
| `n` | `pg_notify` | 0.5 | Small, but wakes every listener |
| `h_in` | Inbound HTTP request handled | 3 | TLS, auth or session lookup, JSON in and out |
| `h_out` | Outbound HTTP call (TMS, or the LLM's transport only) | 8 | TLS, JSON parsing, a coroutine held open while waiting, egress |
| `sse` | One frame pushed on an open SSE stream | 0.5 | One write to an open socket |
| `rl` | Taking one TMS rate-limit slot | 11 | 2 upserts + 1 conditional update (3 `w`) + its own commit (`tx`), in `app/db/repos/ops.py` |

Two composite costs used below:

- **One TMS request** = `h_out` + `rl` = **19 cu**, before retries. Reads fail 6–14% of the time (ARCHITECTURE.md §6.1), and failed requests also take a slot, so reads cost about ×1.1.
- **One console fan-out** = `sse` + `h_in` + 3 `r` = **6.5 cu per open console**. Live updates carry ids only, so every open console fetches the details again (ARCHITECTURE.md §6.2).

---

## 2. Volume variables

| Variable | Meaning | Known value |
|---|---|---|
| `O` | Open NDRs in the TMS feed | about 2,000 at pilot (ARCHITECTURE.md §9.2) |
| `D` | New NDRs a day | about 400 at pilot |
| `p` | Share of customers who reply | TBD |
| `t` | Customer messages per conversation that gets a reply | TBD |
| `q` | Share of turns that call the LLM | TBD (yes, no and STOP are matched in code) |
| `C` | Ops consoles open at once | TBD |
| `E` | Environments running | 2 (dev, production) |

Where a worked example needs numbers, it uses **p = 0.6, t = 4, q = 0.5, C = 5**. These are **illustrative only**.

---

## 3. Blocks

Each figure is per environment per day, unless noted.

### 3.1 Always-on baseline (web, worker, Postgres)

- Three services, always on (DEPLOYMENT.md), so **3 × 24 = 72 M** per environment, and **144 M a day for dev and production together**.
- Traffic does not change this. It is the only block that costs the same at zero traffic.
- Which service holds the most memory is **TBD**: read it from Railway's metrics. Postgres is the likely candidate, because of its buffer cache.

### 3.2 Feed ingestion (poller and sweep): **the second-largest activity block**

| Part | How often | Cost per run | cu a day |
|---|---|---|---|
| Tail poll (new NDRs) | 1 a minute, usually one TMS request | TMS request 19 + `poll_state` update (`w`+`tx`) 5 + about 6 reads ≈ 30. Known NDRs are not written | 1,440 × 30 ≈ **43,000** |
| Closed check | Every 5 min, one TMS request | TMS request 19 + 1 read = 20 | 288 × 20 ≈ **6,000** |
| Sweep (closures) | `O`/50 pages, at most every 15 min: 40 pages, so up to 3,840 pages a day. At least every 30 min when nothing closes | TMS request 19 + **50 row updates**, sent as one statement (50 `w` = 150) + `poll_state` update (`w`+`tx`) 5 + about 5 reads ≈ 179 | 3,840 × 179 ≈ **687,000** |
| New NDRs stored | `D` a day | contact, shipment, NDR, conversation, job and timeline writes (6 `w`) + `tx` + `n` ≈ 21 | 400 × 21 ≈ **8,400** |
| **Total** | | | **≈ 744,000** |

**What drives it:** the sweep marks every open NDR it sees (`feed_sweep_id` and `last_seen_open_at`, `app/db/repos/shipments.py`), because an NDR without the mark has closed. So every open NDR gets a new row version up to 96 times a day, even when nothing changed. That is about 192,000 row writes a day at pilot scale, which also means dead rows for vacuum to clean up. The mark has no index, so a write touches no index entries. The tail poll writes only NDRs that are new.

**How it scales:** the sweep grows with `O` (open NDRs), not with customer traffic; the tail poll and the closed check stay about the same. The TMS rate limit caps the sweep: sweeps stop at 12 requests a minute (`rate_ceiling_p2`), so at most about 17,000 pages a day per key, or about **3.1 M cu a day**. That ceiling is reached at roughly 4.5× pilot.

### 3.3 Background loops (fixed, no matter the traffic): **the largest activity block**

| Loop | How often | Cost per run | cu a day |
|---|---|---|---|
| Job-runner fallback poll | **every 1 s in each of 8 slots** when idle (`app/jobs/runner.py`, `POLL_S` and `concurrency`), so 8 claims a second | 2 small queries (`r` each) + begin and commit with nothing to flush ≈ 3 | 691,200 × 3 ≈ **2,074,000** |
| Heartbeats, web and worker | every 15 s each | upsert `w` + `tx` = 5 | 11,520 × 5 ≈ **58,000** |
| Worker monitor (web) | every 30 s | `r` | ≈ **2,900** |
| Maintenance and recovery | every 10 min | ≈ 15 | ≈ **2,200** |
| **Total** | | | **≈ 2,136,000** |

**What drives it:** the job runner is woken by `NOTIFY`. The 1 s poll covers a missed notification and picks up jobs that fall due later (retries, timers), but all 8 slots run it all day, every day. It costs the same with no customers at all. The figure depends heavily on the weight of an empty claim, so calibrate that first (§5).

### 3.4 First contact and no-reply timers

- Opener, for each new NDR: claim 3 + lease `w` + state `w` + message `w` + timeline `w` + reminder job `w` + `tx` + `n` + `sse` ≈ 24, so **400 × 24 ≈ 9,600**.
- Reminder and handover, for each NDR that gets no reply: 2 jobs of about 20 each, so `D × (1 − p) × 40`. Example: **≈ 6,400**.
- No TMS call is needed for first contact (ARCHITECTURE.md §4.1).

### 3.5 Customer conversation turns

For each customer message:

| Step | Cost (cu) |
|---|---|
| Chat API receives it: `h_in`, message `w`, job `w`, `tx`, `n` | 11.5 |
| Worker runs the turn: claim, lease `w`, about 5 `r`, state `w`, reply `w`, timeline `w`, cost record `w`, `tx`, `n` | 25.5 |
| LLM transport, only on `q` of turns | 8 × q |
| Customer receives the reply: `sse`, then fetch (`h_in` + 2 `r`) | 5.5 |
| Ops consoles see it: console fan-out × `C` | 6.5 × C |
| **Per turn** | **≈ 42.5 + 8q + 6.5C** |

Pincode checks in the address flow add one TMS request (19), unless the pincode is cached.

**Daily:** `D × p × t × (42.5 + 8q + 6.5C)`. Example: 960 turns × 79 ≈ **76,000**.

**What drives it:** the number of messages, multiplied by the number of open consoles. With 5 consoles, console fan-out is about 40% of each turn's cost.

### 3.6 Write-back to the TMS

For each confirmed outcome: request (write `w`, job `w`, `tx`), then send (claim 3, TMS request 19, result `w`, state `w`, timeline `w`, `tx`, `n`), then console fan-out × `C`. That comes to **≈ 45 + 6.5C**.

- Retries: × (1 + 5xx rate). A lost response adds a reconciling shipment read (+19).
- **Daily:** at most `D` outcomes. Example, with about 240 outcomes at C = 5: **≈ 19,000**.
- It is small, because each NDR gets at most one write per action (ledger rule L1).

### 3.7 Live updates (SSE)

- Each open stream costs memory in the web process, which counts in the baseline, and a heartbeat frame every 20 s (`app/api/sse.py`): 4,320 × 0.5 ≈ **2,200 cu per connection-day**.
- Example: 5 consoles open all day ≈ **11,000**. Customer streams are open only while the chat is on screen.
- One dedicated `LISTEN` connection per process feeds every stream, so more viewers do not add database connections.

### 3.8 Eval hooks

- These are the same turn as §3.5, run inline in the web process, plus TMS calls on the grader's key. A rate-limited turn can hold a request open for up to 35 s.
- The cost depends on grading traffic only, and the web process is already running (counted in §3.1).

### 3.9 Storage and egress

- **Growth that is kept:** NDRs, conversations, messages, the timeline (append-only), cost records. Volume: about `D` × (conversation + messages + timeline rows) a day. Row sizes are **TBD**.
- **Cleaned up already:** finished jobs, old rate-limit windows, expired sessions, the pincode cache, expired eval keys. These do not grow without limit.
- **Bloat:** the sweep's row updates (§3.2) leave dead rows. Autovacuum reclaims them; it costs CPU, and the space is not given back to the volume.
- **Egress:** the frontend bundle on each page load, API JSON, SSE frames, and TMS request bodies. Responses from the TMS are ingress. Egress is likely small next to compute.

---

## 4. Summary

The example day at pilot scale, per environment (p = 0.6, t = 4, q = 0.5, C = 5):

| Block | cu a day | Share | Grows with |
|---|---|---|---|
| Baseline, 3 always-on services | 72 M (separate unit) | — | Number of services × environments |
| **Background loops** | **≈ 2,136,000** | **≈ 71%** | Nothing: fixed |
| **Feed ingestion** | **≈ 744,000** | **≈ 25%** | Open NDRs `O`, capped by the TMS rate limit |
| Customer turns | ≈ 76,000 | ≈ 3% | Messages × open consoles |
| Write-back | ≈ 19,000 | ≈ 0.6% | Outcomes |
| First contact and timers | ≈ 16,000 | ≈ 0.5% | New NDRs |
| SSE heartbeats | ≈ 11,000 | ≈ 0.4% | Connection-hours |
| **Total activity** | **≈ 3.0 M** | | |

**What this shows:**

1. **About 96% of activity cost does not depend on customers.** The feed reads and the background loops run the same whether or not anyone talks to the agent. Work driven by customers (turns, writes, first contact) is about 4%.
2. **Dev costs about as much as production when nobody uses it.** It runs its own poller, sweep, loops and three services. `railway down` (DEPLOYMENT.md) stops web and worker; Postgres stays up.
3. **The TMS rate limit caps ingestion cost.** At 10× pilot, customer-driven blocks grow 10×, but the sweep stops at its ceiling (§3.2).

**Levers, in order of effect.** None of these is built. Each would change a constant or a behaviour, so check the LLD first (CLAUDE.md §3).

| Lever | Block | Effect | Trade-off, and the document to check |
|---|---|---|---|
| Raise the job runner's fallback poll from 1 s to something like 10 s | Background loops | ≈ 2,074,000 down to ≈ 207,000 | A job whose `NOTIFY` is lost, and a job due later (a retry or a timer), can start up to 10 s late (LLD 04) |
| Sweep less often (`SWEEP_TARGET_CYCLE`) | Ingestion | Every 30 min instead of 15 halves the 192,000 row writes and the 3,840 requests a day | Closures are noticed later, so more customers are messaged about an NDR that has just closed (LLD 03 §3.12) |
| Take dev down when it is not in use | All, in dev | Removes about half the total bill | Dev must be redeployed before use |
| Heartbeat every 30 s instead of 15 s | Background loops | Halves ≈ 58,000 | Must still meet "worker failure noticed within 2 min" (ARCHITECTURE.md §9.1) |
| Put changed fields in live events, so consoles do not fetch again | Turns, write-back | Removes most of `6.5 × C` per event | Larger events, and a change to the ids-only design (ARCHITECTURE.md §6.2) |

---

## 5. Turning units into money

1. Run production for a week at normal load, and dev idle.
2. From Railway's usage page, note each service's CPU, memory, egress and volume over that week.
3. **Baseline:** the memory cost of an idle environment ÷ (3 × 168 hours) is the price of one **M**.
4. **Activity:** CPU cost ÷ the week's cu total (§4, using real `p`, `t`, `q`, `C`) is the price of one **cu**. If the split across services does not match §3, adjust the weights in §1.
5. **Storage:** read volume growth per week, and divide by NDRs ingested, to get G per NDR.
