import { useState } from "react";
import { supabase } from "../lib/supabaseClient";
import { API_BASE_URL } from "../lib/api";
import { useApp } from "../lib/AppContext";

/** Google Play requires that people can report an AI answer without leaving the app. It reaches staff as a support ticket. */
export default function ReportAnswer({ source, text }: { source: "AgroGPT" | "Crop diagnosis"; text: string }) {
  const { language } = useApp();
  const t = (en: string, kn: string) => ((language || "").toLowerCase().startsWith("kn") ? kn : en);
  const [state, setState] = useState<"idle" | "sending" | "sent" | "failed">("idle");

  async function report() {
    if (!window.confirm(t("Report this AI answer as wrong or unsafe?", "ಈ AI ಉತ್ತರ ತಪ್ಪು ಅಥವಾ ಅಸುರಕ್ಷಿತ ಎಂದು ವರದಿ ಮಾಡಬೇಕೆ?"))) return;
    setState("sending");
    try {
      const token = (await supabase.auth.getSession()).data.session?.access_token;
      const response = await fetch(`${API_BASE_URL}/api/mart/v1/support/tickets`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Agro-Client": "android", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ topic: "other", subject: `AI answer reported: ${source}`, message: `Reported ${source} answer:\n${text}`.slice(0, 3000) }),
      });
      setState(response.ok ? "sent" : "failed");
    } catch {
      setState("failed");
    }
  }

  if (state === "sent") return <p role="status" className="mt-1 text-[11px] text-ink-soft">{t("Reported. Our team will check it.", "ವರದಿಯಾಗಿದೆ. ನಮ್ಮ ತಂಡ ಪರಿಶೀಲಿಸುತ್ತದೆ.")}</p>;
  return (
    <div className="mt-1">
      <button type="button" onClick={report} disabled={state === "sending"} className="min-h-11 text-[11px] font-semibold text-ink-soft underline">
        {t("Report this answer", "ಈ ಉತ್ತರವನ್ನು ವರದಿ ಮಾಡಿ")}
      </button>
      {state === "failed" && <p role="alert" className="text-[11px] text-red-700">{t("Could not send the report. Please try again.", "ವರದಿ ಕಳುಹಿಸಲಾಗಲಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.")}</p>}
    </div>
  );
}
