import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "./api.js";
import { useAuth } from "./auth.jsx";

const AI_LINE = "Answered by our AI assistant";
const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
const PHOTO_MAX = 5 * 1024 * 1024;
const TEAM_LINE = "our team will reply by email and in your tickets.";

/** Turns an API failure into one friendly line: our own plain messages for a long or busy message, a short generic line for the rest, never a reason. */
function friendly(e) {
  if (e && (e.status === 400 || e.status === 409 || e.status === 429 || e.status === 0) && e.message) return e.message;
  if (e && e.status === 404) return "Chat isn't available right now. You can raise a ticket from My tickets instead.";
  return "Something went wrong on our side. Please try again.";
}

/** Tells whether live chat is switched on and whether photo checks are on, asking only while a customer is signed in; any failure means hidden. */
function useChatEnabled(user) {
  const [cfg, setCfg] = useState({ on: false, photo: false });
  useEffect(() => {
    if (!user) { setCfg({ on: false, photo: false }); return undefined; }
    let live = true;
    Promise.resolve().then(() => api.chatConfig()).then((c) => live && setCfg({ on: Boolean(c && c.enabled), photo: Boolean(c && c.enabled && c.photo_check) }))
      .catch(() => live && setCfg({ on: false, photo: false }));
    return () => { live = false; };
  }, [user]);
  return cfg;
}

/** Holds the photo the customer picked: checks type and size on the spot, keeps a preview address for the thumbnail and frees it when removed. */
function usePhoto() {
  const [photo, setPhoto] = useState(null);
  const [preview, setPreview] = useState("");
  const [problem, setProblem] = useState("");
  const clear = useCallback(() => { setPhoto(null); setPreview((p) => { if (p) URL.revokeObjectURL(p); return ""; }); }, []);
  const pick = useCallback((file) => {
    if (!file) return;
    if (!PHOTO_TYPES.includes(file.type)) { setProblem("Please choose a JPEG, PNG or WebP photo."); return; }
    if (file.size > PHOTO_MAX) { setProblem("That photo is too large. Please choose one under 5 MB."); return; }
    setProblem("");
    setPreview((p) => { if (p) URL.revokeObjectURL(p); return URL.createObjectURL(file); });
    setPhoto(file);
  }, []);
  return { photo, preview, problem, pick, clear, setProblem };
}

/** One message in the chat: the customer's on the right in lime, answers on the left in white (AI answers carry a small grey line); a loaded photo asks the list to scroll to the end. */
function Bubble({ m, onImage }) {
  const mine = m.role === "customer";
  return (
    <div className={`chat-msg ${mine ? "chat-mine" : "chat-theirs"}`}>
      {(m.preview || m.photo_id) && <img className="chat-photo" src={m.preview || `/api/portal/photos/${m.photo_id}`} alt="Your photo" onLoad={onImage} />}
      {m.body && <p>{m.body}</p>}
      {m.role === "ai" && <small className="chat-ai-line">{AI_LINE}</small>}
    </div>
  );
}

/** The chat panel: the message list, the typing indicator, the input and the one-click Create a ticket button. */
function Panel({ onClose, photoOn }) {
  const [messages, setMessages] = useState([]);
  const [sessionId, setSessionId] = useState(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [offer, setOffer] = useState(false);
  const [ticket, setTicket] = useState(null);
  const [handing, setHanding] = useState(false);
  const [problem, setProblem] = useState("");
  const [checking, setChecking] = useState(false);
  const [consent, setConsent] = useState(false);
  const [tick, setTick] = useState(false);
  const shot = usePhoto();
  const fileInput = useRef(null);
  const list = useRef(null);

  // Picks the conversation up where the customer left it.
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.chatSession()).then((s) => {
      if (live && s && s.session_id) { setSessionId(s.session_id); setMessages(s.messages || []); setConsent(Boolean(s.photo_consent)); }
    }).catch(() => {});
    return () => { live = false; };
  }, []);

  // Keeps the newest message in view, again once a photo has loaded and made the list taller.
  const toEnd = useCallback(() => { if (list.current) list.current.scrollTop = list.current.scrollHeight; }, []);
  useEffect(toEnd, [toEnd, messages, sending, ticket]);

  /** Sends the typed message and shows the answer; a failure puts the text back so nothing typed is lost. */
  const send = useCallback(async (e) => {
    e.preventDefault();
    const body = text.trim();
    if (!body || sending) return;
    const temp = { id: `tmp-${Date.now()}`, role: "customer", body };
    setProblem("");
    setText("");
    setSending(true);
    setMessages((m) => [...m, temp]);
    try {
      const r = await api.chatSend(body, sessionId);
      setSessionId(r.session_id);
      setMessages((m) => [...m.filter((x) => x.id !== temp.id), ...r.messages]);
      setOffer(Boolean(r.offer_handoff));
    } catch (err) {
      setMessages((m) => m.filter((x) => x.id !== temp.id));
      setText(body);
      setProblem(friendly(err));
    }
    setSending(false);
  }, [text, sending, sessionId]);

  /** Sends the picked photo (with the typed text, if any), shows "Checking your photo…" while the AI looks, then the findings; a failure puts everything back. */
  const sendPhoto = useCallback(async () => {
    const file = shot.photo;
    const body = text.trim();
    const temp = { id: `tmp-${Date.now()}`, role: "customer", body, preview: shot.preview };
    setProblem("");
    setSending(true);
    setChecking(true);
    setMessages((m) => [...m, temp]);
    setText("");
    try {
      const r = await api.chatPhoto(file, body, sessionId, consent || tick);
      setSessionId(r.session_id);
      setConsent(true);
      setMessages((m) => [...m.filter((x) => x.id !== temp.id), ...r.messages]);
      setOffer(Boolean(r.offer_handoff));
      shot.clear();
    } catch (err) {
      setMessages((m) => m.filter((x) => x.id !== temp.id));
      setText(body);
      setProblem(friendly(err));
    }
    setChecking(false);
    setSending(false);
  }, [shot, text, sessionId, consent, tick]);

  /** Creates the ticket from this chat with one click: shows the ticket number and its link, or one friendly line. */
  const handOver = useCallback(async () => {
    setHanding(true);
    setProblem("");
    try { setTicket(await api.chatHandoff(sessionId)); } catch (err) { setProblem(friendly(err)); }
    setHanding(false);
  }, [sessionId]);

  const canHandOver = Boolean(sessionId) && !ticket;
  return (
    <section className="chat-panel" role="dialog" aria-label="Lumo Support chat" onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
      <header className="chat-head">
        <strong>Lumo Support</strong>
        <button type="button" className="chat-x" aria-label="Close chat" onClick={onClose}>×</button>
      </header>
      <div className="chat-list" ref={list} role="log" aria-live="polite">
        {messages.length === 0 && !sending && <p className="chat-hello">Hi! Ask us anything about Lumo. If we can't answer, you can create a ticket and our team will.</p>}
        {messages.map((m) => <Bubble key={m.id} m={m} onImage={toEnd} />)}
        {sending && <p className="chat-typing" role="status">{checking ? "Checking your photo…" : "Lumo is typing…"}</p>}
        {ticket && (
          <div className="chat-done" role="status">
            <p>{ticket.message || `Ticket #${ticket.ticket_id} created – ${TEAM_LINE}`}</p>
            <Link to={ticket.ticket_path || ticket.my_tickets_path || "/tickets"} className="pill p-lime chat-link">View ticket #{ticket.ticket_id}</Link>
          </div>
        )}
      </div>
      {problem && <p className="chat-error" role="alert">{problem}</p>}
      {!ticket && offer && (
        <div className="chat-offer">
          <button type="button" className="pill p-lime" disabled={handing || sending} onClick={handOver}>Create a ticket</button>
        </div>
      )}
      {!ticket && shot.photo && (
        <div className="chat-attach" role="group" aria-label="Photo to send">
          <div className="chat-thumb"><img src={shot.preview} alt="Your photo, ready to send" /><button type="button" aria-label="Remove photo" onClick={shot.clear} disabled={sending}>×</button></div>
          {consent ? <p className="chat-consent-note">Our AI will look at this photo.</p> : (
            <label className="chat-consent"><input type="checkbox" checked={tick} onChange={(e) => setTick(e.target.checked)} disabled={sending} />Let our AI look at this photo</label>
          )}
        </div>
      )}
      {!ticket && (shot.problem) && <p className="chat-error" role="alert">{shot.problem}</p>}
      {!ticket && (
        <form className="chat-form" onSubmit={(e) => { if (shot.photo) { e.preventDefault(); if (!sending && (consent || tick)) sendPhoto(); } else send(e); }}>
          {photoOn && (
            <>
              <input ref={fileInput} type="file" accept="image/jpeg,image/png,image/webp" hidden aria-label="Choose a photo" onChange={(e) => { shot.pick(e.target.files && e.target.files[0]); e.target.value = ""; }} />
              <button type="button" className="chat-clip" aria-label="Attach photo" title="Attach photo" disabled={sending || Boolean(shot.photo)} onClick={() => fileInput.current && fileInput.current.click()}>
                <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" d="M4 8.5A2.5 2.5 0 0 1 6.5 6h1.3l1.2-2h6l1.2 2h1.3A2.5 2.5 0 0 1 20 8.5v8A2.5 2.5 0 0 1 17.5 19h-11A2.5 2.5 0 0 1 4 16.5zM12 16a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z" /></svg>
              </button>
            </>
          )}
          <input aria-label="Your message" value={text} onChange={(e) => setText(e.target.value)} placeholder={shot.photo ? "Add a message (optional)" : "Type your question"} maxLength={1000} autoComplete="off" />
          <button type="submit" className="pill p-lime" disabled={sending || (shot.photo ? !(consent || tick) : !text.trim())}>{shot.photo ? "Send photo" : "Send"}</button>
        </form>
      )}
      {canHandOver && !offer && <button type="button" className="chat-team-link" disabled={handing || sending} onClick={handOver}>Create a ticket</button>}
    </section>
  );
}

/** The chat bubble in the bottom-right corner: only for a signed-in customer and only while the lead has live chat on; otherwise nothing is drawn. */
export default function ChatBubble() {
  const { user } = useAuth();
  const { on: enabled, photo: photoOn } = useChatEnabled(user);
  const [open, setOpen] = useState(false);
  if (!user || !enabled) return null;
  return (
    <div className="chat-wrap">
      {open && <Panel onClose={() => setOpen(false)} photoOn={photoOn} />}
      <button type="button" className="chat-fab" aria-label={open ? "Hide chat" : "Open chat"} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? "×" : "Chat"}
      </button>
    </div>
  );
}
