"use client";
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, CATEGORY, Config, Message, money, shrinkPhoto, Status, usePoll } from "./lib";

type Chat = {
  request: null | {
    id: number; status: Status; category: string | null; address: string | null; details: string | null; preferred_time: string | null;
    human_takeover: boolean; is_emergency: boolean; quote_cents: number | null; contractor: string | null;
  };
  messages: Message[]; typing?: boolean;
};

const T = {
  en: {
    sheet: "Your job sheet", nr: "Request", trade: "Type of work", address: "Address", details: "Problem", time: "Preferred time",
    blank: "Filled in as you chat", quote: "Quote", contractor: "Contractor",
    hello: "Hello! Tell me what needs fixing. Your address, a time that suits you and a photo all help.",
    placeholder: "Describe the problem", send: "Send", photo: "Add photo", removePhoto: "Remove photo", photoReady: "Photo attached.",
    photoBad: "This photo could not be opened. Try a JPEG or PNG.",
    again: "Start a new request", you: "You", ai: "Assistant (AI)", staff: "Staff", system: "Patchwork",
    writing: "The assistant is writing", confirmed: "Confirmed",
    note: "Personal demo. The company is fictional, so please don't enter real personal details. The assistant can't confirm bookings; only staff can.",
    simulated: "AI replies are simulated: no language model is connected.",
    steps: { requested: "Request received", quoted: "Quote sent", approved: "Quote accepted", contractor_accepted: "Contractor found",
      confirmed: "Booking confirmed" } as Record<string, string>,
    end: { completed: "Job completed", paid: "Job completed and paid", disputed: "Being reviewed", cancelled: "Request cancelled" } as Record<string, string>,
    staffLink: "Staff", other: "Tiếng Việt",
  },
  vi: {
    sheet: "Phiếu sửa chữa của bạn", nr: "Yêu cầu số", trade: "Loại công việc", address: "Địa chỉ", details: "Sự cố", time: "Thời gian thuận tiện",
    blank: "Sẽ được điền khi bạn trò chuyện", quote: "Báo giá", contractor: "Thợ phụ trách",
    hello: "Xin chào! Bạn cần sửa gì? Bạn cho biết thêm địa chỉ, thời gian thuận tiện, và gửi ảnh nếu có nhé.",
    placeholder: "Mô tả sự cố", send: "Gửi", photo: "Thêm ảnh", removePhoto: "Bỏ ảnh", photoReady: "Đã đính kèm ảnh.",
    photoBad: "Không mở được ảnh này. Bạn thử ảnh JPEG hoặc PNG nhé.",
    again: "Tạo yêu cầu mới", you: "Bạn", ai: "Trợ lý (AI)", staff: "Nhân viên", system: "Patchwork",
    writing: "Trợ lý đang trả lời", confirmed: "Đã xác nhận",
    note: "Đây là bản demo cá nhân, công ty là hư cấu. Vui lòng không nhập thông tin cá nhân thật. Trợ lý không thể xác nhận lịch, chỉ nhân viên mới xác nhận được.",
    simulated: "Câu trả lời AI đang được giả lập (simulated): chưa kết nối mô hình ngôn ngữ.",
    steps: { requested: "Đã nhận yêu cầu", quoted: "Đã gửi báo giá", approved: "Đã đồng ý báo giá", contractor_accepted: "Đã có thợ nhận",
      confirmed: "Đã xác nhận lịch" } as Record<string, string>,
    end: { completed: "Đã làm xong", paid: "Đã làm xong và thanh toán", disputed: "Đang xem xét lại", cancelled: "Yêu cầu đã huỷ" } as Record<string, string>,
    staffLink: "Nhân viên", other: "English",
  },
};
const STEPS = ["requested", "quoted", "approved", "contractor_accepted", "confirmed"];

export default function CustomerPage() {
  const [lang, setLang] = useState<"en" | "vi">("en");
  const t = T[lang];
  const { data: chat, error, reload } = usePoll<Chat>("/chat", 2000);
  const { data: config } = usePoll<Config>("/config", 60000);
  const [text, setText] = useState("");
  const [photo, setPhoto] = useState<string | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const messageId = useRef<string | null>(null); // kept until the send works, so a retry is not a second message
  const end = useRef<HTMLLIElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const [ready, setReady] = useState(false); // false until this script runs: a click before that would reload the page
  const [wide, setWide] = useState(true);

  useEffect(() => {
    setText((typed) => typed || box.current?.value || ""); // typed before this script ran
    setReady(true);
    if (navigator.language.startsWith("vi")) setLang("vi");
    const q = matchMedia("(min-width: 861px)");
    const set = () => setWide(q.matches);
    set();
    q.addEventListener("change", set);
    return () => q.removeEventListener("change", set);
  }, []);
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);
  const toEnd = () => { end.current?.scrollIntoView({ block: "end" }); };
  // Not the number of rows: when an answer takes the place of the dots, that stays the same.
  const newest = chat?.messages.at(-1)?.id;
  useEffect(toEnd, [newest, chat?.typing]);

  async function send(e?: FormEvent) {
    e?.preventDefault();
    if (busy || (!text.trim() && !photo)) return;
    setBusy(true);
    setProblem("");
    messageId.current ??= crypto.randomUUID();
    try {
      await api("/chat", { id: messageId.current, body: text, photo });
      messageId.current = null;
      setText("");
      setPhoto(null);
      await reload();
    } catch (err) {
      setProblem((err as Error).message);
    }
    setBusy(false);
  }

  const req = chat?.request;
  const at = req ? STEPS.indexOf(req.status) : -1;
  const past = req && at === -1 ? t.end[req.status] : null;
  const field = (label: string, value: string | null | undefined) => (
    <div><dt>{label}</dt><dd className={value ? "" : "blank"}>{value || t.blank}</dd></div>
  );
  const sheetBody = (
    <>
      <dl>
        {field(t.trade, req?.category && CATEGORY[req.category]?.[lang === "en" ? 0 : 1])}
        {field(t.address, req?.address)}
        {field(t.details, req?.details)}
        {field(t.time, req?.preferred_time)}
        {req?.quote_cents ? field(t.quote, money(req.quote_cents)) : null}
        {req?.contractor && at >= 3 ? field(t.contractor, req.contractor) : null}
      </dl>
      {req && (past ? <p className="steps"><b>{past}</b></p> : (
        <ol className="steps">
          {STEPS.map((s, i) => (
            <li key={s} className={i < at ? "done" : i === at ? "done now" : ""} aria-current={i === at ? "step" : undefined}>
              {t.steps[s]}
            </li>
          ))}
        </ol>
      ))}
      {req?.status === "confirmed" && <p style={{ margin: "1rem 0 .5rem" }}><span className="stamp">{t.confirmed}</span></p>}
    </>
  );

  return (
    <main className="customer">
      <header className="bar">
        <h1>Patchwork Home Repair</h1>
        <div className="row" style={{ flexWrap: "nowrap" }}>
          <button className="link" lang={lang === "en" ? "vi" : "en"} onClick={() => setLang(lang === "en" ? "vi" : "en")}>{t.other}</button>
          <a className="link" href="/staff">{t.staffLink}</a>
        </div>
      </header>

      {wide ? <aside className="sheet"><h2>{t.sheet}{req && <span className="soft"> {t.nr} {req.id}</span>}</h2>{sheetBody}</aside> : (
        <details className="sheet" onToggle={toEnd}>
          <summary><div><h2>{t.sheet}</h2>
            {req && <span className="soft">{t.nr} {req.id}: {past || t.steps[req.status]}</span>}</div></summary>
          {sheetBody}
        </details>
      )}

      <section className="chat">
        <ul className="talk" aria-live="polite">
          <li className="msg"><small>{t.ai}</small><p>{t.hello}</p></li>
          {chat?.messages.map((m) => (
            <li key={m.id} className={`msg ${m.sender === "customer" ? "mine" : m.sender}`}>
              <small>{m.sender === "customer" ? t.you : t[m.sender]}</small>
              {!(m.photo_id && m.body === "[photo]") && <p>{m.body}</p>}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {m.photo_id && <img src={`/api/chat/photos/${m.photo_id}`} alt="" onLoad={toEnd} />}
            </li>
          ))}
          {chat?.typing && <li className="msg dots"><p><i /><i /><i /><span className="sr">{t.writing}</span></p></li>}
          <li ref={end} />
        </ul>
        <form className="compose" onSubmit={send}>
          {(problem || error) && <p className="error wide" role="alert">{problem || error?.message}</p>}
          {photo && <p className="wide">{t.photoReady} <button type="button" className="link" onClick={() => setPhoto(null)}>{t.removePhoto}</button></p>}
          <label className="btn" style={{ background: "#fff" }}>
            {t.photo}
            <input className="sr" type="file" accept="image/*" onChange={async (e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) await shrinkPhoto(file).then((p) => { setPhoto(p); setProblem(""); }, () => setProblem(t.photoBad));
            }} />
          </label>
          <textarea ref={box} className="field" rows={1} maxLength={2000} value={text} aria-label={t.placeholder} placeholder={t.placeholder}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }} />
          <button className="btn main" disabled={busy || !ready}>{t.send}</button>
        </form>
      </section>

      <footer className="foot soft">
        {config?.llm === "simulated" && <b>{t.simulated} </b>}{t.note}
        {req && <> <button className="link" style={{ padding: 0, minHeight: 0 }} onClick={async () => { await api("/chat/new", {}); reload(); }}>{t.again}</button></>}
      </footer>
    </main>
  );
}
