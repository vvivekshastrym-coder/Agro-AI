import { useState } from "react";
import { API_BASE_URL, getAccessToken } from "../lib/api";
import { signOut } from "../lib/useAuth";
import { useApp } from "../lib/AppContext";

const SITE = "https://www.agroai.live";

/** Privacy links and in-app account deletion (required by Google Play). */
export function AccountPrivacy() {
  const { language } = useApp();
  const kn = language.toLowerCase().startsWith("kn");
  const t = (en: string, knText: string) => (kn ? knText : en);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function remove() {
    setBusy(true);
    setError("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error("no session");
      const res = await fetch(`${API_BASE_URL}/api/auth/me`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error(String(res.status));
    } catch {
      setError(t("Could not delete your account. Please try again.", "ನಿಮ್ಮ ಖಾತೆಯನ್ನು ಅಳಿಸಲಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ."));
      setBusy(false);
      return;
    }
    await signOut().catch(() => undefined);
    window.location.replace("/login");
  }

  return (
    <div className="card flex flex-col gap-2 text-sm">
      <div className="flex gap-4">
        <a className="min-h-11 py-2 font-semibold text-forest underline" href={`${SITE}/privacy`} target="_blank" rel="noreferrer">{t("Privacy Policy", "ಗೌಪ್ಯತಾ ನೀತಿ")}</a>
        <a className="min-h-11 py-2 font-semibold text-forest underline" href={`${SITE}/terms`} target="_blank" rel="noreferrer">{t("Terms", "ನಿಯಮಗಳು")}</a>
      </div>
      {!asking ? (
        <button type="button" className="min-h-11 text-left font-semibold text-red-700" onClick={() => setAsking(true)}>
          {t("Delete my account", "ನನ್ನ ಖಾತೆಯನ್ನು ಅಳಿಸಿ")}
        </button>
      ) : (
        <div role="alertdialog" className="flex flex-col gap-2 rounded-xl border border-red-200 bg-red-50 p-3">
          <p>{t("This permanently removes your farm details, diagnosis history and chats, and signs you out. It cannot be undone. Order and payment records that the law requires us to keep remain.",
            "ಇದು ನಿಮ್ಮ ಜಮೀನಿನ ವಿವರ, ರೋಗ ಪತ್ತೆ ಇತಿಹಾಸ ಮತ್ತು ಚಾಟ್‌ಗಳನ್ನು ಶಾಶ್ವತವಾಗಿ ತೆಗೆದು ನಿಮ್ಮನ್ನು ಸೈನ್ ಔಟ್ ಮಾಡುತ್ತದೆ. ಇದನ್ನು ರದ್ದುಮಾಡಲಾಗದು. ಕಾನೂನಿನ ಪ್ರಕಾರ ಇಡಬೇಕಾದ ಆರ್ಡರ್ ಮತ್ತು ಪಾವತಿ ದಾಖಲೆಗಳು ಉಳಿಯುತ್ತವೆ.")}</p>
          {error && <p role="alert" className="font-semibold text-red-700">{error}</p>}
          <div className="flex gap-2">
            <button type="button" disabled={busy} className="min-h-11 flex-1 rounded-xl bg-red-700 font-bold text-white disabled:opacity-60" onClick={() => void remove()}>
              {busy ? t("Deleting…", "ಅಳಿಸಲಾಗುತ್ತಿದೆ…") : t("Yes, delete", "ಹೌದು, ಅಳಿಸಿ")}
            </button>
            <button type="button" disabled={busy} className="min-h-11 flex-1 rounded-xl border border-line bg-white font-bold" onClick={() => setAsking(false)}>
              {t("Keep my account", "ಖಾತೆ ಉಳಿಸಿ")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
