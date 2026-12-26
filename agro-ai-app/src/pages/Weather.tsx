import { tr } from "../lib/tr";
import { useEffect, useState } from "react";
import { fetchWeather, geocode } from "../lib/ai";
import { useApp } from "../lib/AppContext";
import { Icon } from "../components/Icon";

const WCODE: Record<number, string> = {
  0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
  45: "Fog", 48: "Depositing rime fog",
  51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
  61: "Light rain", 63: "Rain", 65: "Heavy rain",
  71: "Light snow", 73: "Snow", 75: "Heavy snow",
  80: "Rain showers", 81: "Rain showers", 82: "Violent rain showers",
  95: "Thunderstorm", 96: "Thunderstorm w/ hail", 99: "Thunderstorm w/ hail"
};

export default function Weather() {
  const { location, profile } = useApp();
  // Weather uses the saved village from profile
  const targetPlace = profile?.village
    ? `${profile.village}, ${profile.district || "Karnataka"}`
    : location;

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<any>(null);
  const [label, setLabel] = useState(targetPlace);

  const [search, setSearch] = useState("");

  function useCurrentLocation() {
    if (!navigator.geolocation) return setError(tr("This device cannot share its location."));
    setLoading(true);
    setError(null);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          setData(await fetchWeather(pos.coords.latitude, pos.coords.longitude));
          setLabel("Your current location");
        } catch {
          setError(tr("Live weather data unavailable. Please try again."));
        } finally {
          setLoading(false);
        }
      },
      () => {
        setError(tr("Location permission was not given."));
        setLoading(false);
      },
      { timeout: 10000 }
    );
  }

  async function refresh(placeToQuery?: string) {
    const query = placeToQuery || targetPlace;
    setLoading(true);
    setError(null);
    try {
      const geo = await geocode(query);
      setLabel(geo.label);
      const w = await fetchWeather(geo.lat, geo.lon);
      setData(w);
    } catch {
      // Fallback geocode to district or state if village specific fails
      try {
        const fallbackQuery = profile?.district || "Mandya, Karnataka";
        const fallbackGeo = await geocode(fallbackQuery);
        setLabel(profile?.village ? `${profile.village} (${fallbackGeo.label})` : fallbackGeo.label);
        const w = await fetchWeather(fallbackGeo.lat, fallbackGeo.lon);
        setData(w);
      } catch {
        setError(tr("Live weather data unavailable. Please try again."));
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh(targetPlace);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [targetPlace]);

  const today = data?.daily
    ? {
        max: Math.round(data.daily.temperature_2m_max[0]),
        min: Math.round(data.daily.temperature_2m_min[0]),
        rain: data.daily.precipitation_probability_max[0],
        code: data.daily.weathercode[0]
      }
    : null;

  function advisory() {
    if (!data?.daily) return "";
    const maxRain = Math.max(...data.daily.precipitation_probability_max);
    if (maxRain >= 60) return "Heavy rain likely this week — hold off on spraying and check drainage.";
    const maxTemp = Math.max(...data.daily.temperature_2m_max);
    if (maxTemp >= 38) return "High heat expected — irrigate in early morning or evening to reduce stress.";
    return "Conditions look stable — a good window for routine field work.";
  }

  const now = data?.current;
  const clock = (iso?: string) => (iso ? iso.slice(11, 16) : "—");

  return (
    <div className="flex flex-col gap-3.5 p-4 lg:grid lg:grid-cols-2 lg:items-start lg:gap-6 lg:p-8">
      <section className="card flex flex-col gap-2.5 lg:col-span-2">
        <p className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wide text-ink-soft"><Icon name="pin" size={14} />{tr("Select weather & farm location")}</p>
        <div className="flex flex-wrap gap-2">
          <button onClick={useCurrentLocation} disabled={loading} className="pill !border-forest !text-forest"><Icon name="pin" size={16} />{tr("Use My Current Location")}</button>
          <button onClick={() => refresh()} disabled={loading} className="pill !border-forest !text-forest">{loading ? tr("Loading…") : tr("Refresh")}</button>
        </div>
        <form onSubmit={(e) => { e.preventDefault(); if (search.trim()) refresh(search.trim()); }}>
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={tr("Search village, town or district")} className="field" />
        </form>
        {profile?.village && <p className="text-xs">{tr("Farm Profile:")}{" "}<strong>{profile.village}, {profile.district || profile.state}</strong></p>}
      </section>

      {error && <p className="text-sm text-red-700 lg:col-span-2">{error}</p>}

      <section className="rounded-[18px] bg-forest p-4 text-cream">
        <p className="text-sm font-semibold">{label}</p>
        <div className="mt-1 flex items-center gap-3">
          <span className="font-display text-5xl font-bold">{now ? `${Math.round(now.temperature_2m)}°` : "—"}</span>
          {now && today && <span className="text-xs">
            <span className="block text-base font-semibold">{tr(WCODE[now.weathercode] || "—")}</span>
            {tr("Feels like")}{" "}{Math.round(now.apparent_temperature)}{tr("° · Humidity")}{" "}{now.relative_humidity_2m}%<br />H:{today.max}° L:{today.min}°
          </span>}
        </div>
        {now && today && <dl className="mt-3 grid grid-cols-2 gap-2 border-t border-white/20 pt-3 text-xs">
          <div><dt className="opacity-75">{tr("Wind")}</dt><dd className="font-semibold">{Math.round(now.wind_speed_10m)} km/h</dd></div>
          <div><dt className="opacity-75">{tr("Rain now")}</dt><dd className="font-semibold">{now.precipitation} mm</dd></div>
          <div><dt className="opacity-75">{tr("Rain chance")}</dt><dd className="font-semibold">{today.rain}%</dd></div>
          <div><dt className="opacity-75">{tr("Sunrise / sunset")}</dt><dd className="font-semibold">{clock(data.daily.sunrise?.[0])} / {clock(data.daily.sunset?.[0])}</dd></div>
        </dl>}
        <p className="mt-2 text-[11px] opacity-75">{tr("Source: Open-Meteo")}</p>
      </section>

      <div className="min-w-0">
        <h2 className="section-title mb-2">{tr("7-day forecast")}</h2>
        {data?.daily ? (
          <div className="no-scrollbar flex gap-2 overflow-x-auto">
            {data.daily.time.map((t: string, i: number) => (
              <div key={t} className="flex w-[74px] shrink-0 flex-col items-center gap-1 rounded-2xl border border-line bg-white py-2.5">
                <span className="text-xs font-semibold">{i === 0 ? tr("Today") : new Date(t).toLocaleDateString(undefined, { weekday: "short" })}</span>
                <Icon name="cloud" className="text-forest" />
                <span className="text-sm font-bold">{Math.round(data.daily.temperature_2m_max[i])}°</span>
                <span className="text-xs text-ink-soft">{Math.round(data.daily.temperature_2m_min[i])}°</span>
                <span className="text-[10px] text-ink-soft">{data.daily.precipitation_probability_max[i]}{tr("% rain")}</span>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm italic text-ink-soft">{tr("No forecast loaded yet.")}</p>
        )}
      </div>

      {data?.daily && (
        <div className="lg:col-span-2">
          <h2 className="section-title mb-2">{tr("Farm advisory")}</h2>
          <p className="card flex gap-2 text-sm"><Icon name="check" size={18} className="text-forest" />{advisory()}</p>
        </div>
      )}
    </div>
  );
}
