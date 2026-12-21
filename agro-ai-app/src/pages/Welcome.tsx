import { useEffect, useState } from "react";
import { AgroLogo } from "../components/AgroLogo";
import { Icon, type IconName } from "../components/Icon";

/** Splash, then (first launch only) language, intro and role choice, as in the app design. */

const LANGUAGES = [
  { code: "en", native: "English", name: "English" },
  { code: "kn", native: "ಕನ್ನಡ", name: "Kannada" },
  { code: "hi", native: "हिन्दी", name: "Hindi" },
  { code: "te", native: "తెలుగు", name: "Telugu" },
  { code: "ta", native: "தமிழ்", name: "Tamil" },
];

const EN = {
  welcome: "Welcome to Agro AI",
  lead: "One app for farm care, selling, buying and moving your harvest.",
  features: ["Diagnose crop problems from a photo", "Weather, mandi prices and government schemes", "Buy and sell on Agro AI Mart", "Book transport and drone services"],
  start: "Get started",
  how: "How will you use the app? You can add more roles later.",
  farmer: "Farmer", farmerSub: "Crop care, weather, mandi, Mart",
  driver: "Driver", driverSub: "Take transport jobs",
  seller: "Seller", sellerSub: "Sell products on Agro AI Mart",
  note: "Choosing Driver or Seller does not unlock it straight away. Each role needs its own details and a check by our team.",
};

const COPY: Record<string, typeof EN> = {
  en: EN,
  kn: {
    welcome: "ಆಗ್ರೋ AI ಗೆ ಸ್ವಾಗತ",
    lead: "ಬೆಳೆ ಆರೈಕೆ, ಮಾರಾಟ, ಖರೀದಿ ಮತ್ತು ಸಾಗಣೆಗೆ ಒಂದೇ ಆ್ಯಪ್.",
    features: ["ಫೋಟೋದಿಂದ ಬೆಳೆ ಸಮಸ್ಯೆ ಪತ್ತೆ", "ಹವಾಮಾನ, ಮಂಡಿ ಬೆಲೆ ಮತ್ತು ಸರ್ಕಾರಿ ಯೋಜನೆಗಳು", "ಆಗ್ರೋ AI ಮಾರ್ಟ್‌ನಲ್ಲಿ ಖರೀದಿ ಮತ್ತು ಮಾರಾಟ", "ಸಾಗಣೆ ಮತ್ತು ಡ್ರೋನ್ ಸೇವೆ ಬುಕ್ ಮಾಡಿ"],
    start: "ಪ್ರಾರಂಭಿಸಿ",
    how: "ನೀವು ಆ್ಯಪ್ ಅನ್ನು ಹೇಗೆ ಬಳಸುತ್ತೀರಿ? ನಂತರ ಇನ್ನಷ್ಟು ಪಾತ್ರಗಳನ್ನು ಸೇರಿಸಬಹುದು.",
    farmer: "ರೈತ", farmerSub: "ಬೆಳೆ ಆರೈಕೆ, ಹವಾಮಾನ, ಮಂಡಿ, ಮಾರ್ಟ್",
    driver: "ಚಾಲಕ", driverSub: "ಸಾಗಣೆ ಕೆಲಸ ತೆಗೆದುಕೊಳ್ಳಿ",
    seller: "ಮಾರಾಟಗಾರ", sellerSub: "ಆಗ್ರೋ AI ಮಾರ್ಟ್‌ನಲ್ಲಿ ಮಾರಾಟ ಮಾಡಿ",
    note: "ಚಾಲಕ ಅಥವಾ ಮಾರಾಟಗಾರ ಆಯ್ಕೆ ಮಾಡಿದ ತಕ್ಷಣ ತೆರೆಯುವುದಿಲ್ಲ. ಪ್ರತಿ ಪಾತ್ರಕ್ಕೂ ವಿವರಗಳು ಮತ್ತು ನಮ್ಮ ತಂಡದ ಪರಿಶೀಲನೆ ಬೇಕು.",
  },
  hi: {
    welcome: "Agro AI में आपका स्वागत है",
    lead: "खेत की देखभाल, बेचना, खरीदना और ढुलाई के लिए एक ही ऐप।",
    features: ["फोटो से फसल की समस्या पहचानें", "मौसम, मंडी भाव और सरकारी योजनाएँ", "Agro AI Mart पर खरीदें और बेचें", "ढुलाई और ड्रोन सेवा बुक करें"],
    start: "शुरू करें",
    how: "आप ऐप कैसे इस्तेमाल करेंगे? बाद में और भूमिकाएँ जोड़ सकते हैं।",
    farmer: "किसान", farmerSub: "फसल देखभाल, मौसम, मंडी, Mart",
    driver: "ड्राइवर", driverSub: "ढुलाई का काम लें",
    seller: "विक्रेता", sellerSub: "Agro AI Mart पर सामान बेचें",
    note: "ड्राइवर या विक्रेता चुनने से वह तुरंत चालू नहीं होता। हर भूमिका के लिए अपनी जानकारी और हमारी टीम की जाँच ज़रूरी है।",
  },
};

const FEATURE_ICONS: IconName[] = ["scan", "trend", "shop", "truck"];

function store(key: string, value: string, storage: "local" | "session" = "local") {
  try {
    (storage === "local" ? localStorage : sessionStorage).setItem(key, value);
  } catch {
    // private mode: the welcome screens simply show again
  }
}

function seenBefore() {
  try {
    return localStorage.getItem("agro_welcomed") === "1";
  } catch {
    return true;
  }
}

export default function Welcome({ onDone }: { onDone: () => void }) {
  const [returning] = useState(seenBefore);
  const [step, setStep] = useState<"splash" | "language" | "intro" | "role">("splash");
  const [lang, setLang] = useState("en");
  const copy = COPY[lang] ?? EN;

  useEffect(() => {
    store("agro_splash_shown", "1", "session");
    if (!returning) return;
    const timer = setTimeout(onDone, 1500);
    return () => clearTimeout(timer);
  }, [returning, onDone]);

  function finish(role: "farmer" | "driver" | "seller") {
    store("agro_welcomed", "1");
    store("agro_role_intent", role === "driver" ? "driver" : "farmer");
    // Login sends the person on to this page after they sign in.
    if (role === "seller") store("agro_return_to", "/mart/seller", "session");
    onDone();
  }

  if (step === "splash") {
    return (
      <div onClick={returning ? onDone : undefined} className="relative flex min-h-screen flex-col items-center overflow-hidden bg-forest">
        <svg viewBox="0 0 390 260" preserveAspectRatio="none" className="absolute bottom-0 left-0 h-[260px] w-full" aria-hidden="true">
          <path d="M0 120c60-50 120-50 200-20s130 20 190-20v220H0z" fill="#2A6439" />
          <path d="M0 170c70-40 140-30 210 0s120 10 180-15v105H0z" fill="#183D22" />
        </svg>
        <AgroLogo className="mt-[190px] h-60 w-60 rounded-full bg-white object-cover" />
        {!returning && (
          <div className="absolute inset-x-6 bottom-14 mx-auto max-w-md">
            <button onClick={() => setStep("language")} className="flex min-h-[52px] w-full items-center justify-center rounded-[14px] bg-saffron text-base font-semibold text-ink">Get started</button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-md flex-col px-4 pb-6 pt-12">
      {step === "language" && (
        <>
          <AgroLogo className="h-12 w-12 rounded-full bg-white object-cover" />
          <h1 className="page-title mt-5">Choose your language</h1>
          <p className="mt-1 text-sm text-ink-soft">ನಿಮ್ಮ ಭಾಷೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ · अपनी भाषा चुनें</p>
          <div role="radiogroup" aria-label="Language" className="mt-5 flex flex-col gap-2">
            {LANGUAGES.map((l) => (
              <button key={l.code} role="radio" aria-checked={lang === l.code} onClick={() => setLang(l.code)}
                className={`flex min-h-[60px] items-center justify-between rounded-[14px] border bg-white px-4 py-2.5 text-left ${lang === l.code ? "border-[1.5px] border-forest" : "border-line"}`}>
                <span>
                  <span className="block text-base font-semibold">{l.native}</span>
                  <span className="text-xs text-ink-soft">{l.name}</span>
                </span>
                <span className={`flex h-7 w-7 items-center justify-center rounded-full border ${lang === l.code ? "border-forest bg-forest text-white" : "border-line"}`}>
                  {lang === l.code && <Icon name="check" size={16} />}
                </span>
              </button>
            ))}
          </div>
          <button onClick={() => { store("agroai_lang", lang); setStep("intro"); }} className="btn-primary mt-auto">Continue</button>
        </>
      )}

      {step === "intro" && (
        <>
          <AgroLogo className="mx-auto h-20 w-20 rounded-full bg-white object-cover" />
          <h1 className="page-title mt-5 text-center">{copy.welcome}</h1>
          <p className="mt-2 text-center text-sm text-ink-soft">{copy.lead}</p>
          <ul className="card mt-6 flex flex-col gap-3.5">
            {copy.features.map((text, i) => (
              <li key={text} className="flex items-center gap-3 text-sm font-semibold">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-leaf-pale text-forest"><Icon name={FEATURE_ICONS[i]} size={22} /></span>
                {text}
              </li>
            ))}
          </ul>
          <button onClick={() => setStep("role")} className="btn-primary mt-auto">{copy.start}</button>
        </>
      )}

      {step === "role" && (
        <>
          <h1 className="page-title">{copy.welcome}</h1>
          <p className="mt-2 text-sm text-ink-soft">{copy.how}</p>
          <div className="mt-4 flex flex-col gap-2.5">
            {([["farmer", "leaf", copy.farmer, copy.farmerSub], ["driver", "truck", copy.driver, copy.driverSub], ["seller", "shop", copy.seller, copy.sellerSub]] as const).map(([role, icon, title, sub]) => (
              <button key={role} onClick={() => finish(role)} className="card flex min-h-[86px] items-center gap-3 text-left">
                <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-leaf-pale text-forest"><Icon name={icon} size={24} /></span>
                <span className="flex-1">
                  <span className="block text-base font-semibold">{title}</span>
                  <span className="text-xs text-ink-soft">{sub}</span>
                </span>
                <Icon name="chevron" size={18} className="text-ink-soft" />
              </button>
            ))}
          </div>
          <p className="mt-3 text-xs text-ink-soft">{copy.note}</p>
        </>
      )}
    </div>
  );
}
