import { tr } from "../lib/tr";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiUrl, getAccessToken } from "../lib/api";

type Opened = { key: string; title: string; districts: string[]; path: string };

const seenKey = (o: Opened) => `agroai_opened_seen_${o.key}`;

/** The in-app message for people who tapped "Notify me": shown once the feature has really opened. */
export default function OpenedNotice() {
  const navigate = useNavigate();
  const [items, setItems] = useState<Opened[]>([]);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const token = await getAccessToken();
        if (!token) return;
        const res = await fetch(apiUrl("/api/coming-soon/mine"), { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
        if (!res.ok) return;
        const opened: Opened[] = (await res.json()).opened || [];
        if (alive) setItems(opened.filter((o) => !localStorage.getItem(seenKey(o))));
      } catch {
        /* offline: it will show next time */
      }
    })();
    return () => { alive = false; };
  }, []);

  function dismiss(o: Opened) {
    localStorage.setItem(seenKey(o), "1");
    setItems((list) => list.filter((x) => x.key !== o.key));
  }

  return (
    <>
      {items.map((o) => (
        <div key={o.key} role="status" className="flex items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 p-3.5 lg:col-span-4">
          <div>
            <p className="text-xs font-bold text-emerald-950">{o.title}{" "}{tr("is now open")}</p>
            <p className="text-[11px] text-emerald-800">{tr("Available in")}{" "}{o.districts.join(", ")}{tr(". You asked us to tell you.")}</p>
          </div>
          <div className="flex shrink-0 gap-1.5">
            <button onClick={() => dismiss(o)} className="px-2 py-1.5 text-xs font-semibold text-emerald-900">{tr("Close")}</button>
            <button onClick={() => { dismiss(o); navigate(o.path); }} className="rounded-xl bg-forest px-3 py-1.5 text-xs font-bold text-white">{tr("Open")}</button>
          </div>
        </div>
      ))}
    </>
  );
}
