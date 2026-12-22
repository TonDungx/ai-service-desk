"use client";
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, CATEGORY, Config, Message, money, Status, usePoll } from "../lib";

type Row = {
  id: number; channel: "web" | "whatsapp" | "sms"; category: string | null; address: string | null; is_emergency: boolean;
  human_takeover: boolean; status: Status; last_body: string | null; last_at: string | null; send_failed: boolean; needs_person: boolean;
};
type Detail = {
  id: number; channel: Row["channel"]; customer: string; category: string | null; address: string | null; details: string | null; preferred_time: string | null;
  is_emergency: boolean; human_takeover: boolean; quote_cents: number | null; contractor: string | null; status: Status;
  messages: Message[]; moves: Status[]; job_token: string | null;
  unsent: { id: number; template: string; attempts: number; last_error: string | null }[];
  audit: { actor: string; old_status: Status; new_status: Status; at: string }[];
};

const STATUS: Record<Status, string> = {
  requested: "New request", quoted: "Quote sent", approved: "Quote accepted", contractor_accepted: "Contractor accepted",
  confirmed: "Confirmed", completed: "Completed", paid: "Paid", disputed: "Disputed", cancelled: "Cancelled",
};
const MOVE: Partial<Record<Status, string>> = {
  approved: "Customer accepted the quote", contractor_accepted: "Contractor accepted by phone", confirmed: "Confirm booking",
  completed: "Mark as completed", paid: "Mark as paid", disputed: "Open a dispute",
};
const CHANNEL = { web: "Web chat", whatsapp: "WhatsApp", sms: "SMS" };
const SENDER = { customer: "Customer", ai: "Assistant (AI)", staff: "Staff", system: "Automatic message" };
const TEMPLATE: Record<string, string> = { booking_confirmed: "Booking confirmation", quote_sent: "Quote", cancelled: "Cancellation" };
const time = (iso: string) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function SignIn({ config, done }: { config: Config | null; done: () => void }) {
  const [problem, setProblem] = useState("");
  const go = (path: string, body: object) => api(path, body).then(done, (e) => setProblem(e.message));
  return (
    <main className="single">
      <h1>Patchwork dispatch board</h1>
      <div className="sheet">
        {config?.demo_login && <>
          <button className="btn main" onClick={() => go("/staff/demo", {})}>Enter the demo as staff</button>
          <p className="soft">No password needed. All customers and jobs are fictional.</p>
        </>}
        <form onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); go("/staff/login", { name: f.get("name"), password: f.get("password") }); }}>
          <label>Your name<input className="field" name="name" autoComplete="name" required maxLength={60} /></label>
          <label>Password<input className="field" name="password" type="password" autoComplete="current-password" required /></label>
          <button className="btn">Sign in</button>
        </form>
        {problem && <p className="error" role="alert">{problem}</p>}
      </div>
      <a href="/">Customer chat</a>
    </main>
  );
}

export default function StaffPage() {
  const { data: config } = usePoll<Config>("/config", 60000);
  const { data: list, error, reload: reloadList } = usePoll<Row[]>("/staff/requests", 3000);
  const [open, setOpen] = useState<number | null>(null);
  const urgent = list?.filter((r) => r.is_emergency && ["requested", "quoted", "approved", "contractor_accepted"].includes(r.status)).length ?? 0;
  useEffect(() => { document.title = `${urgent ? `(${urgent} urgent) ` : ""}Dispatch board, Patchwork demo`; }, [urgent]);

  if (error?.status === 401) return <SignIn config={config} done={reloadList} />;
  const label = (c: Row["channel"]) => {
    const mode = config?.channels[c];
    return CHANNEL[c] + (mode === "simulated" ? " (simulated)" : mode === "off" ? " (not connected)" : "");
  };
  return (
    <main className={`board ${open ? "open" : ""}`}>
      <header className="bar">
        <h1>Dispatch board</h1>
        <div className="row">
          <span>{config && `AI: ${{ ollama: "Ollama", gemini: "Gemini", simulated: "simulated", off: "not connected" }[config.llm]}`}</span>
          <button className="link" onClick={() => api("/staff/logout", {}).then(() => { setOpen(null); reloadList(); })}>Sign out</button>
        </div>
      </header>
      <nav className="list" aria-label="Requests">
        {error && <p className="error" style={{ padding: "1rem" }} role="alert">{error.message}</p>}
        {list?.length === 0 && <p style={{ padding: "1.25rem" }}>No requests yet. Send one from the <a href="/">customer chat</a>.</p>}
        {list?.map((r) => (
          <button key={r.id} aria-current={open === r.id} onClick={() => setOpen(r.id)}>
            <b>{r.category ? CATEGORY[r.category]?.[0] : "Not sorted yet"} <span className="soft">{r.id}</span></b>
            <span className="soft">{STATUS[r.status]}</span>
            {r.is_emergency && <span className="urgent">Emergency</span>}
            {!r.is_emergency && r.needs_person && <span className="urgent">Needs a person</span>}
            {r.send_failed && <span className="urgent">A message was not delivered</span>}
            <span className="last">{r.last_body}</span>
            <span className="last">{label(r.channel)}{r.last_at && `, ${time(r.last_at)}`}</span>
          </button>
        ))}
      </nav>
      {open ? <Request key={open} id={open} label={label} close={() => setOpen(null)} changed={reloadList} />
        : <p className="empty hint">Pick a request to read the chat, send a quote or confirm the booking.</p>}
    </main>
  );
}

function Request({ id, label, close, changed }: { id: number; label: (c: Row["channel"]) => string; close: () => void; changed: () => void }) {
  const { data: r, error, reload } = usePoll<Detail>(`/staff/requests/${id}`, 2000);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const end = useRef<HTMLLIElement>(null);
  const newest = r?.messages.at(-1)?.id;
  const toEnd = () => { end.current?.scrollIntoView({ block: "nearest" }); };
  useEffect(toEnd, [newest]);

  async function act(path: string, body: object): Promise<boolean> {
    setBusy(true);
    setProblem("");
    let ok = true;
    try { await api(path, body); } catch (e) { setProblem((e as Error).message); ok = false; }
    await reload();
    changed();
    setBusy(false);
    return ok;
  }
  const on = (action: string, body: object) => act(`/staff/requests/${id}/${action}`, body);
  const submit = (action: string, body: (f: FormData) => object) => async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    if (await on(action, body(new FormData(form)))) form.reset();
  };
  const failure = (o: { id: number; attempts: number; last_error: string | null }) => (
    <small className="error">Not delivered: {o.last_error} <button className="link" disabled={busy} onClick={() => act(`/staff/outbox/${o.id}/retry`, {})}>Resend</button></small>
  );

  if (!r) return <p className="empty">{error ? error.message : "Loading the request"}</p>;
  const next = r.moves.filter((m) => MOVE[m] && !(m === "contractor_accepted" && !r.contractor));
  return (
    <>
      <section className="pane">
        <div>
          {r.is_emergency && <p className="alarm">Emergency: contact this customer now.</p>}
          <header>
            <div>
              <button className="link back" onClick={close}>All requests</button>
              <h2>Request {r.id}</h2>
              <span className="soft">{label(r.channel)}, {r.customer}</span>
            </div>
            <button className="btn" disabled={busy} onClick={() => on("takeover", { on: !r.human_takeover })}>
              {r.human_takeover ? "Give back to AI" : "Take over chat"}
            </button>
          </header>
        </div>
        <ul className="talk">
          {r.messages.map((m) => (
            <li key={m.id} className={`msg ${m.held_reason === "handover note" ? "note" : m.held_reason ? "held" : m.sender === "customer" ? "" : m.sender === "system" ? "system" : "mine"}`}>
              <small>{m.held_reason === "handover note" ? "AI note for staff, not sent"
                : m.held_reason ? `Held back, not sent (${m.held_reason})` : `${SENDER[m.sender]}, ${time(m.created_at)}`}</small>
              {!(m.photo_id && m.body === "[photo]") && <p>{m.body}</p>}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {m.photo_id && <img src={`/api/staff/photos/${m.photo_id}`} alt="Photo from the customer" onLoad={toEnd} />}
              {m.simulated && <small>Delivery simulated</small>}
              {m.outbox_id && !m.sent_at && !!m.attempts && failure({ id: m.outbox_id, attempts: m.attempts, last_error: m.last_error ?? null })}
            </li>
          ))}
          <li ref={end} />
        </ul>
        <form className="row" onSubmit={submit("reply", (f) => ({ text: f.get("text") }))}>
          <input className="field" name="text" aria-label="Reply to the customer" placeholder="Reply to the customer" required maxLength={2000} autoComplete="off" />
          <button className="btn main" disabled={busy}>Send</button>
          {!r.human_takeover && <span className="soft" style={{ flexBasis: "100%" }}>Replying takes the chat over from the AI.</span>}
        </form>
      </section>

      <aside className="work">
        <div className="sheet">
          <h2>{STATUS[r.status]}</h2>
          <dl>
            <div><dt>Type of work</dt><dd className={r.category ? "" : "blank"}>{r.category ? CATEGORY[r.category]?.[0] : "Not known yet"}</dd></div>
            <div><dt>Address</dt><dd className={r.address ? "" : "blank"}>{r.address ?? "Not known yet"}</dd></div>
            <div><dt>Problem</dt><dd className={r.details ? "" : "blank"}>{r.details ?? "Not known yet"}</dd></div>
            <div><dt>Preferred time</dt><dd className={r.preferred_time ? "" : "blank"}>{r.preferred_time ?? "Not known yet"}</dd></div>
            {r.quote_cents && <div><dt>Quote</dt><dd>{money(r.quote_cents)}</dd></div>}
            {r.contractor && <div><dt>Contractor</dt><dd>{r.contractor}</dd></div>}
          </dl>
          {["confirmed", "completed", "paid"].includes(r.status) && <p style={{ margin: "1rem 0 0" }}><span className="stamp">Confirmed</span></p>}
        </div>

        <section>
          {problem && <p className="error" role="alert">{problem}</p>}
          {r.unsent.filter((o) => o.attempts > 0).map((o) => <p key={o.id}>{TEMPLATE[o.template]}. {failure(o)}</p>)}
          {r.status === "requested" && (
            <form className="row" onSubmit={submit("quote", (f) => ({ cents: Math.round(Number(f.get("usd")) * 100) }))}>
              <label style={{ flexBasis: "100%" }} htmlFor="usd">Quote in US dollars</label>
              <input className="field" id="usd" name="usd" type="number" min="1" max="1000000" step="0.01" required />
              <button className="btn main" disabled={busy}>Send quote</button>
            </form>
          )}
          {r.status === "approved" && (
            <form className="row" onSubmit={submit("contractor", (f) => ({ name: f.get("name") }))}>
              <label style={{ flexBasis: "100%" }} htmlFor="contractor">{r.contractor ? "Give the job to someone else" : "Contractor for this job"}</label>
              <input className="field" id="contractor" name="name" required maxLength={80} autoComplete="off" />
              <button className={r.contractor ? "btn" : "btn main"} disabled={busy}>Assign</button>
            </form>
          )}
          {r.job_token && (
            <div className="row">
              <button className="btn main" onClick={async () => { await navigator.clipboard.writeText(`${location.origin}/job/${r.job_token}`); setCopied(true); }}>
                {copied ? "Link copied" : "Copy contractor link"}
              </button>
              <a className="link" href={`/job/${r.job_token}`} target="_blank">Open it</a>
            </div>
          )}
          {next.map((m) => (
            <button key={m} className={`btn ${m === "contractor_accepted" || m === "disputed" ? "" : "main"}`} disabled={busy} onClick={() => on("status", { to: m })}>{MOVE[m]}</button>
          ))}
          {r.moves.includes("cancelled") && (
            <button className="btn bad" disabled={busy} onClick={() => confirm("Cancel this request and tell the customer?") && on("status", { to: "cancelled" })}>Cancel request</button>
          )}
        </section>

        {r.audit.length > 0 && (
          <section>
            <h2>History</h2>
            <ol className="log">
              {r.audit.map((a, i) => <li key={i}><b>{STATUS[a.new_status]}</b> by {a.actor}<br /><span className="soft">{time(a.at)}</span></li>)}
            </ol>
          </section>
        )}
      </aside>
    </>
  );
}
