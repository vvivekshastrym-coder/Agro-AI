import { useNavigate } from "react-router-dom";
import { useApp } from "../lib/AppContext";
import { calculateProfileCompletion } from "../lib/farmerProfile";

const ITEMS = [
  { icon: "🌾", label: "Mandi Market", tier: "Must-have · live", to: "/market" },
  { icon: "🐛", label: "Pest Radar", tier: "Must-have · live", to: "/pest-radar" },
  { icon: "🛒", label: "Inputs Compare", tier: "Verified listings", to: "/inputs" },
  { icon: "🛍️", label: "Agro AI Mart", tier: "Verified sellers · browse", to: "/mart" },
  { icon: "🚚", label: "Logistics", tier: "Growth", soon: "logistics", to: "/transport" },
  { icon: "💳", label: "Credit Score", tier: "Growth", soon: "credit" },
  { icon: "🚁", label: "Drone Services", tier: "Mobile app · approved providers", to: "/drone-services" },
  { icon: "🛰️", label: "Satellite Twin", tier: "Growth", soon: "satellite" },
  { icon: "🌍", label: "Carbon Credits", tier: "Year 2", soon: "carbon" },
  { icon: "🛡️", label: "Auto Insurance", tier: "Year 2", soon: "insurance" },
  { icon: "🏦", label: "Bank Loans", tier: "Year 2", soon: "bank_loans" },
  { icon: "🧪", label: "Soil DNA Lab", tier: "Year 2", soon: "soil_dna" },
  { icon: "🪪", label: "Farm Passport", tier: "Year 2", soon: "farm_passport" },
  { icon: "🏛️", label: "Govt Schemes", tier: "Same as website", to: "/schemes" },
  { icon: "ℹ️", label: "About Agro AI", tier: "Company", to: "/about" }
];

export default function More() {
  const navigate = useNavigate();
  const { profile, farms } = useApp();

  const completion = calculateProfileCompletion(profile, farms);

  return (
    <div className="p-4 flex flex-col gap-4 lg:p-8">
      <div>
        <div className="text-xs text-ink-soft">More</div>
        <h2 className="text-xl font-semibold text-forest">All Agro AI services</h2>
      </div>

      {/* Featured Farmer Profile Card */}
      <div
        onClick={() => navigate("/profile")}
        className="p-4 rounded-3xl bg-forest text-sand shadow-sm cursor-pointer hover:bg-forest-light transition-all flex items-center justify-between"
      >
        <div className="flex items-center gap-3">
          <div className="w-12 h-12 rounded-2xl bg-white/10 flex items-center justify-center text-2xl">
            👨‍🌾
          </div>
          <div>
            <div className="text-xs font-bold uppercase tracking-wider text-sand/80">
              Farmer Profile (ರೈತರ ಪ್ರೊಫೈಲ್)
            </div>
            <div className="text-base font-bold text-white">
              {profile?.full_name || "Your Farm Profile"}
            </div>
            <div className="text-xs text-sand/80">
              {profile?.village ? `${profile.village}, ${profile.district}` : "Manage land, crops & account"}
              {" · "}
              <span className="font-bold">{completion.percentage}% complete</span>
            </div>
          </div>
        </div>
        <span className="text-lg font-bold">→</span>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-4">
        {ITEMS.map((it) => (
          <div
            key={it.label}
            onClick={() => navigate(it.to ?? `/coming-soon/${it.soon}`)}
            className="relative bg-white rounded-3xl p-3.5 shadow-soft border border-line cursor-pointer hover:border-forest/30 transition-all"
          >
            {(!it.to || it.soon) && (
              <span className="absolute top-2.5 right-2.5 bg-saffron-pale text-[#8A4E0F] text-[9.5px] font-bold px-1.5 py-0.5 rounded-full">
                Soon
              </span>
            )}
            <span className="text-xl">{it.icon}</span>
            <div className="text-sm font-semibold mt-1.5">{it.label}</div>
            <div className="text-[10.5px] text-ink-soft mt-0.5">{it.tier}</div>
          </div>
        ))}
      </div>

    </div>
  );
}
