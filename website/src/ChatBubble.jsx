import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "./api.js";
import { useAuth } from "./auth.jsx";

const AI_LINE = "Answered by our AI assistant";
const TEAM_LINE = "our team will reply by email and in your tickets.";

/** Turns an API failure into one friendly line: our own plain messages for a long or busy message, a short generic line for the rest, never a reason. */
function friendly(e) {
  if (e && (e.status === 400 || e.status === 409 || e.status === 429 || e.status === 0) && e.message) return e.message;
  if (e && e.status === 404) return "Chat isn't available right now. You can raise a ticket from My tickets instead.";
  return "Something went wrong on our side. Please try again.";
}

/** Tells whether live chat is switched on, asking only while a customer is signed in; any failure means hidden. */
function useChatEnabled(user) {
  const [on, setOn] = useState(false);
  useEffect(() => {
    if (!user) { setOn(false); return undefined; }
    let live = true;
    Promise.resolve().then(() => api.chatConfig()).then((c) => live && setOn(Boolean(c && c.enabled))).catch(() => live && setOn(false));
    return () => { live = false; };
  }, [user]);
  return on;
}

/** One message in the chat: the customer's on the right in lime, answers on the left in white (AI answers carry a small grey line). */
function Bubble({ m }) {
  const mine = m.role === "customer";
  return (
    <div className={`chat-msg ${mine ? "chat-mine" : "chat-theirs"}`}>
      <p>{m.body}</p>
      {m.role === "ai" && <small className="chat-ai-line">{AI_LINE}</small>}
    </div>
  );
}

/** The chat panel: the message list, the typing indicator, the input and the one-click Create a ticket button. */
function Panel({ onClose }) {
  const [messages, setMessages] = useState([]);
  const [sessionId, setSessionId] = useState(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [offer, setOffer] = useState(false);
  const [ticket, setTicket] = useState(null);
  const [handing, setHanding] = useState(false);
  const [problem, setProblem] = useState("");
  const list = useRef(null);

  // Picks the conversation up where the customer left it.
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.chatSession()).then((s) => {
      if (live && s && s.session_id) { setSessionId(s.session_id); setMessages(s.messages || []); }
    }).catch(() => {});
    return () => { live = false; };
  }, []);

  // Keeps the newest message in view.
  useEffect(() => { if (list.current) list.current.scrollTop = list.current.scrollHeight; }, [messages, sending, ticket]);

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
        {messages.map((m) => <Bubble key={m.id} m={m} />)}
        {sending && <p className="chat-typing" role="status">Lumo is typing…</p>}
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
      {!ticket && (
        <form className="chat-form" onSubmit={send}>
          <input aria-label="Your message" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type your question" maxLength={1000} autoComplete="off" />
          <button type="submit" className="pill p-lime" disabled={sending || !text.trim()}>Send</button>
        </form>
      )}
      {canHandOver && !offer && <button type="button" className="chat-team-link" disabled={handing || sending} onClick={handOver}>Create a ticket</button>}
    </section>
  );
}

/** The chat bubble in the bottom-right corner: only for a signed-in customer and only while the lead has live chat on; otherwise nothing is drawn. */
export default function ChatBubble() {
  const { user } = useAuth();
  const enabled = useChatEnabled(user);
  const [open, setOpen] = useState(false);
  if (!user || !enabled) return null;
  return (
    <div className="chat-wrap">
      {open && <Panel onClose={() => setOpen(false)} />}
      <button type="button" className="chat-fab" aria-label={open ? "Hide chat" : "Open chat"} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? "×" : "Chat"}
      </button>
    </div>
  );
}
