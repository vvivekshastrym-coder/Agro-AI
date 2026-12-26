import { tr } from "../lib/tr";
import { signOut } from "../lib/useAuth";
import { useNavigate } from "react-router-dom";
import { useEffect, useRef, useState } from "react";
import { agroChat, CHAT_LANGS, chatLangCode, deleteAgroChat, getAgroChat, getAgroChatConversation, listAgroChats, setAgroChatConversation, type ChatSummary } from "../lib/ai";
import { useApp } from "../lib/AppContext";
import { supabase } from "../lib/supabaseClient";
import { Icon } from "../components/Icon";
import ReportAnswer from "../components/ReportAnswer";

interface Msg {
  role: "user" | "bot" | "err";
  text: string;
}

const CHIPS = [
  "Mere tomato ke patton par yellow spots aa rahe hain, kya karu?",
  "Best time to plant wheat this season?",
  "How do I apply for the PM-KISAN scheme?",
  "Urea dose per acre for sugarcane?"
];

export default function AgroGPT() {
  const { language, location, farmSummary, crops, profile } = useApp();
  const navigate = useNavigate();
  const [chatLang, setChatLang] = useState(() => localStorage.getItem("agro_chat_lang") || chatLangCode(language));
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [listening, setListening] = useState(false);
  const [voiceNote, setVoiceNote] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [chats, setChats] = useState<ChatSummary[] | null>(null);
  const [historyError, setHistoryError] = useState("");
  const logRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const recognitionRef = useRef<any>(null);
  const appLanguage = useRef(language);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [messages]);

  // Changing the app language in the header moves the chat language with it.
  useEffect(() => {
    if (appLanguage.current === language) return;
    appLanguage.current = language;
    chooseLanguage(chatLangCode(language));
  }, [language]);

  // Reopen the chat that was on screen before leaving this page.
  useEffect(() => {
    const id = getAgroChatConversation();
    if (id) openChat(id);
    return () => recognitionRef.current?.abort();
  }, []);

  function chooseLanguage(code: string) {
    setChatLang(code);
    localStorage.setItem("agro_chat_lang", code);
  }

  async function send(text: string) {
    if (!text.trim() || sending) return;
    setMessages((m) => [...m, { role: "user", text }]);
    setInput("");
    setSending(true);
    try {
      const reply = await agroChat(text, chatLang, location, farmSummary);
      setMessages((m) => [...m, { role: "bot", text: reply }]);
      const { data: userData } = await supabase.auth.getUser();
      if (userData?.user) {
        await supabase.from("chat_messages").insert([
          { user_id: userData.user.id, role: "user", content: text },
          { user_id: userData.user.id, role: "assistant", content: reply }
        ]);
      }
    } catch (err: any) {
      setMessages((m) => [...m, { role: "err", text: err?.message || "Agro GPT is unavailable right now. Please try again." }]);
    } finally {
      setSending(false);
    }
  }

  function typeByVoice(note: string) {
    setVoiceNote(note);
    inputRef.current?.focus();
  }

  function speak() {
    if (listening) {
      recognitionRef.current?.stop();
      return;
    }
    const Recognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!Recognition) {
      typeByVoice("Tap the mic on your keyboard and speak your question.");
      return;
    }
    const recognition = new Recognition();
    recognition.lang = `${chatLang}-IN`;
    recognition.interimResults = false;
    recognition.onresult = (event: any) => send(event.results[0][0].transcript);
    recognition.onerror = () => typeByVoice("Could not hear you. Try again, or type your question.");
    recognition.onend = () => setListening(false);
    recognitionRef.current = recognition;
    setVoiceNote("");
    setListening(true);
    recognition.start();
  }

  async function loadChats() {
    setHistoryError("");
    try {
      setChats(await listAgroChats());
    } catch (err: any) {
      setHistoryError(err?.message || tr("Could not load your chats."));
    }
  }

  function openHistory() {
    setShowHistory(true);
    loadChats();
  }

  function newChat() {
    setAgroChatConversation(null);
    setMessages([]);
    setVoiceNote("");
    setShowHistory(false);
  }

  async function openChat(id: string) {
    if (sending) return;
    try {
      const saved = await getAgroChat(id);
      setAgroChatConversation(id);
      setMessages(saved.map((m) => ({ role: m.role === "user" ? "user" : "bot", text: m.content })));
      setShowHistory(false);
    } catch (err: any) {
      setHistoryError(err?.message || tr("Could not open that chat."));
    }
  }

  async function removeChat(id: string) {
    if (!window.confirm(tr("Delete this conversation?"))) return;
    const wasOpen = getAgroChatConversation() === id;
    try {
      await deleteAgroChat(id);
      if (wasOpen) setMessages([]);
      await loadChats();
    } catch (err: any) {
      setHistoryError(err?.message || tr("Could not delete that chat."));
    }
  }

  return (
    <div className="mx-auto flex max-w-[760px] flex-col gap-3.5 p-4 lg:py-8">
      <div className="flex items-center justify-between gap-2">
        <button onClick={openHistory} disabled={sending} className="pill">
          <Icon name="menu" size={16} />{tr("History")}
        </button>
        <h1 className="font-display text-[20px] font-bold">Agro GPT</h1>
        <button onClick={newChat} disabled={sending} className="pill !border-forest !bg-forest !text-white">
          <Icon name="plus" size={16} />{tr("New chat")}
        </button>
      </div>
      <div className="no-scrollbar -mx-4 flex shrink-0 gap-2 overflow-x-auto px-4" aria-label={tr("Chat language")}>
        {CHAT_LANGS.map((l) => (
          <button key={l.code} onClick={() => chooseLanguage(l.code)} aria-pressed={chatLang === l.code} className={`pill shrink-0 ${chatLang === l.code ? "!border-forest !bg-forest !text-white" : ""}`}>
            {l.label}
          </button>
        ))}
      </div>

      {!messages.length && (
        <div className="flex flex-col items-center gap-2 py-3 text-center">
          <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-forest text-saffron"><Icon name="leaf" size={28} /></span>
          <h2 className="font-display text-[22px] font-bold">{tr("Namaste! I'm Agro GPT.")}</h2>
          <p className="max-w-[320px] text-sm text-ink-soft">{tr("The central AI brain of Agro AI. I read your farm's weather, location, crop, and history before every answer.")}</p>
          {farmSummary && <p className="rounded-full bg-leaf-pale px-3 py-1 text-xs text-forest">{tr("Farm profile linked:")}{" "}{profile?.village || location}{crops.length > 0 ? ` · ${crops.map((c) => c.crop_name).join(", ")}` : ""}</p>}
        </div>
      )}

      {(messages.length > 0 || sending) && (
        <div ref={logRef} className="flex max-h-[55vh] flex-col gap-2.5 overflow-y-auto">
          {messages.map((m, i) => (
            <div
              key={i}
              dir="auto"
              className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed ${
                m.role === "user"
                  ? "self-end rounded-br-md bg-forest text-white"
                  : m.role === "err"
                  ? "self-start rounded-bl-md bg-red-50 text-red-700"
                  : "self-start rounded-bl-md border border-line bg-white"
              }`}
            >
              {m.role === "bot" ? m.text.split("**").map((part, j) => (j % 2 ? <strong key={j}>{part}</strong> : part)) : m.text}
              {m.role === "bot" && <ReportAnswer source="AgroGPT" text={m.text} />}
            </div>
          ))}
          {sending && <div className="text-xs italic text-ink-soft">{tr("Agro GPT is thinking…")}</div>}
        </div>
      )}

      <div className="card flex flex-col gap-3">
        <textarea
          ref={inputRef}
          rows={2}
          dir="auto"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }}
          placeholder={tr("Ask about crops, weather, mandi prices, schemes…")}
          className="w-full resize-none bg-transparent text-[15px] focus:outline-none"
        />
        <div className="flex items-center justify-between gap-2">
          <button onClick={speak} disabled={sending} className="pill">
            <Icon name="mic" size={16} />{listening ? tr("Stop") : tr("Speak instead")}
          </button>
          <button onClick={() => send(input)} disabled={sending || !input.trim()} className="pill !border-forest !bg-forest !text-white">
            {tr("Ask Agro GPT")}
          </button>
        </div>
      </div>

      <div className="flex flex-col items-center gap-1.5 text-center">
        <button onClick={speak} disabled={sending} className="inline-flex min-h-11 items-center gap-2 rounded-full bg-[#3B873E] px-5 text-sm font-bold text-white disabled:opacity-60">
          <Icon name="mic" size={18} />{listening ? tr("Listening… tap to stop") : tr("Talk to Agro GPT — 12 Indian languages")}
        </button>
        <p className="text-xs text-ink-soft" role="status">{voiceNote || tr("Pick your language above, tap, then ask.")}</p>
        <p className="text-[11px] italic text-ink-soft">
          {chatLang.toLowerCase().startsWith("kn")
            ? "Agro GPT ಒಂದು AI; ತಪ್ಪಾಗಬಹುದು. ಔಷಧಿ ಅಥವಾ ಗೊಬ್ಬರ ಬಳಸುವ ಮೊದಲು ಕೃಷಿ ಅಧಿಕಾರಿಯನ್ನು ಕೇಳಿ."
            : "Agro GPT is an AI and can be wrong. Ask an agriculture officer before using any chemical or fertiliser."}
        </p>
      </div>

      {!messages.length && (
        <div className="flex flex-col gap-2">
          {CHIPS.map((c) => (
            <button key={c} onClick={() => send(tr(c))} disabled={sending} className="rounded-2xl bg-saffron-pale px-4 py-3 text-left text-sm font-semibold text-[#6E430A]">
              {tr(c)}
            </button>
          ))}
        </div>
      )}

      {showHistory && (
        <div className="fixed inset-0 z-50 flex bg-black/40" onClick={() => setShowHistory(false)}>
          <aside role="dialog" aria-label={tr("Chat history")} onClick={(e) => e.stopPropagation()} className="flex h-full w-[82%] max-w-[340px] flex-col gap-3 bg-cream p-4">
            <button onClick={newChat} className="pill justify-center !border-forest !bg-forest !text-white">
              <Icon name="plus" size={16} />{tr("New chat")}
            </button>
            <div className="flex flex-1 flex-col gap-1 overflow-y-auto">
              {historyError && <p className="text-sm text-red-700">{historyError}</p>}
              {!historyError && chats === null && <p className="text-sm text-ink-soft">{tr("Loading…")}</p>}
              {!historyError && chats?.length === 0 && <p className="text-sm text-ink-soft">{tr("No past chats yet.")}</p>}
              {chats?.map((c) => (
                <div key={c.id} className="flex items-center gap-1">
                  <button onClick={() => openChat(c.id)} className="flex min-h-11 min-w-0 flex-1 items-center gap-2 rounded-xl px-2 text-left text-sm hover:bg-leaf-pale">
                    <Icon name="chat" size={16} />
                    <span className="truncate" dir="auto">{c.title}</span>
                  </button>
                  <button onClick={() => removeChat(c.id)} aria-label={tr("Delete {n}", c.title)} className="flex h-11 w-11 shrink-0 items-center justify-center text-ink-soft">
                    <Icon name="trash" size={16} />
                  </button>
                </div>
              ))}
            </div>
            <div className="flex flex-col border-t border-line pt-2">
              <button onClick={() => navigate("/profile")} className="flex min-h-11 items-center gap-2 text-sm font-semibold">
                <Icon name="user" size={16} />{tr("Profile & farm")}
              </button>
              <button onClick={async () => { newChat(); await signOut(); navigate("/login", { replace: true }); }} className="flex min-h-11 items-center gap-2 text-sm font-semibold text-red-700">
                <Icon name="lock" size={16} />{tr("Sign out")}
              </button>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
