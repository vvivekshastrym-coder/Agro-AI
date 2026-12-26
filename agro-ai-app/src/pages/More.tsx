import { tr } from "../lib/tr";
import { useNavigate } from "react-router-dom";
import { Icon, type IconName } from "../components/Icon";

const ITEMS: { icon: IconName; label: string; sub: string; to?: string; soon?: string }[] = [
  { icon: "shop", label: "Agro AI Mart", sub: "Fresh produce direct from farms", to: "/mart" },
  { icon: "shop", label: "Sell on Agro AI Mart", sub: "Farmer storefront and direct sales", to: "/mart/seller" },
  { icon: "lock", label: "Account & Security", sub: "Profile, land, crops, sign out", to: "/profile" },
  { icon: "bug", label: "Pest Radar", sub: "Village-level outbreak risk", to: "/pest-radar" },
  { icon: "swap", label: "Inputs Compare", sub: "Seed, fertilizer, pesticide prices", to: "/inputs" },
  { icon: "truck", label: "Logistics", sub: "Book verified transport", to: "/transport" },
  { icon: "drone", label: "Drone Marketplace", sub: "Spray, scout, or NDVI mapping", to: "/drone-services" },
  { icon: "satellite", label: "Satellite Twin", sub: "Digital twin of your field", soon: "satellite" },
  { icon: "leaf", label: "Carbon Credits", sub: "Passive income for low-input farming", soon: "carbon" },
  { icon: "shield", label: "Auto Insurance", sub: "Weather-triggered, zero paperwork", soon: "insurance" },
  { icon: "flask", label: "Soil DNA Lab", sub: "Mail-in microbiome test", soon: "soil_dna" },
  { icon: "id", label: "Farm Passport", sub: "Your farm's permanent record", soon: "farm_passport" },
  { icon: "bank", label: "Government Schemes", sub: "PM-KISAN, NABARD, PMFBY", to: "/schemes" },
  { icon: "card", label: "Alternative Credit", sub: "Credit score for the unbanked", soon: "credit" },
  { icon: "bank", label: "Bank Loans", sub: "Farm loan options", soon: "bank_loans" },
  { icon: "card", label: "Plans & credits", sub: "Your plan and what is left", to: "/plans" },
  { icon: "info", label: "About Agro AI", sub: "Building Bharat's Smart Farming OS", to: "/about" },
];

export default function More() {
  const navigate = useNavigate();

  return (
    <div className="flex flex-col gap-3.5 px-4 py-4 lg:p-8">
      <h1 className="page-title">{tr("More services")}</h1>
      <button onClick={() => navigate("/market")} className="relative flex flex-col items-start overflow-hidden rounded-[22px] bg-forest p-4 text-left text-cream">
        <span className="text-[11px] font-bold uppercase tracking-wide opacity-85">{tr("Mandi Market")}</span>
        <span className="mt-1.5 max-w-[240px] font-display text-[22px] font-bold leading-tight">{tr("Check prices before you sell")}</span>
        <span className="mt-1.5 max-w-[240px] text-[12.5px] leading-snug opacity-90">{tr("Government market reports and team-entered prices, by state, district and crop.")}</span>
        <span className="mt-3 inline-flex h-11 items-center gap-1.5 rounded-full bg-saffron px-4 text-sm font-bold text-ink">{tr("See Mandi prices")}<Icon name="chevron" size={16} /></span>
        <Icon name="trend" size={84} className="absolute bottom-3 right-3 opacity-30" />
      </button>
      <div className="grid gap-2 lg:grid-cols-2">
        {ITEMS.map((it) => (
          <button
            key={it.label}
            onClick={() => navigate(it.to ?? `/coming-soon/${it.soon}`)}
            className="flex min-h-[60px] w-full items-center gap-3 rounded-[14px] border border-line bg-white px-3.5 py-2.5 text-left"
          >
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-saffron-pale text-forest">
              <Icon name={it.icon} size={22} />
            </span>
            <span className="flex min-w-0 flex-1 flex-col gap-px">
              <span className="text-[15px] font-semibold">{tr(it.label)}</span>
              <span className="text-[12.5px] text-ink-soft">{tr(it.sub)}</span>
            </span>
            {it.soon ? (
              <span className="rounded-lg bg-[#F4ECDA] px-2 py-0.5 text-[11px] font-bold text-ink-soft">{tr("Soon")}</span>
            ) : (
              <Icon name="chevron" size={18} className="text-ink-soft" />
            )}
          </button>
        ))}
      </div>
    </div>
  );
}
