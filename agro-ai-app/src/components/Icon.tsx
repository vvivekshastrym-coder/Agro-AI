/** Line icons used by the app design (24x24, stroke follows the current text colour). */
const PATHS = {
  home: "M3 11l9-8 9 8M5 10v10h14V10M10 20v-6h4v6",
  scan: "M4 8V5a1 1 0 011-1h3M16 4h3a1 1 0 011 1v3M20 16v3a1 1 0 01-1 1h-3M8 20H5a1 1 0 01-1-1v-3M8 16c0-5 3-8 8-8 0 5-3 8-8 8zm0 0l4-4",
  chat: "M4 5h16v11H9l-5 4z",
  cloud: "M7 18h10a4 4 0 000-8 6 6 0 00-11.5 1.5A3.5 3.5 0 007 18z",
  trend: "M4 17l6-6 4 4 6-7M15 8h5v5",
  menu: "M4 6h16M4 12h16M4 18h16",
  globe: "M12 3a9 9 0 100 18 9 9 0 000-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
  user: "M12 4a4 4 0 100 8 4 4 0 000-8zM4 21c0-4 4-6 8-6s8 2 8 6",
  chevron: "M9 5l7 7-7 7",
  check: "M4 12l5 5L20 6",
  camera: "M4 8h3l2-3h6l2 3h3v11H4zM12 10a3.5 3.5 0 100 7 3.5 3.5 0 000-7z",
  image: "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M9 8.5h.01",
  pin: "M12 21s7-6.2 7-11.5a7 7 0 10-14 0C5 14.8 12 21 12 21zM12 7a2.5 2.5 0 100 5 2.5 2.5 0 000-5z",
  leaf: "M5 19c0-9 5-14 14-14 0 9-5 14-14 14zM5 19l8-8",
  shop: "M4 9l1-5h14l1 5M4 9v11h16V9M4 9a2.5 2.5 0 005 0 2.5 2.5 0 006 0 2.5 2.5 0 005 0M9 20v-6h6v6",
  lock: "M6 11h12v10H6zM8 11V8a4 4 0 018 0v3",
  bug: "M8 9a4 4 0 018 0v6a4 4 0 01-8 0zM12 11v8M4 8l4 3M20 8l-4 3M3 14h5M21 14h-5M5 21l4-3M19 21l-4-3",
  swap: "M7 4v16M3 8l4-4 4 4M17 20V4M13 16l4 4 4-4",
  truck: "M3 6h11v10H3zM14 10h4l3 3v3h-7M7 16a2 2 0 100 4 2 2 0 000-4zM17 16a2 2 0 100 4 2 2 0 000-4z",
  drone: "M9 9h6v6H9zM9 9L5 5M15 9l4-4M9 15l-4 4M15 15l4 4M3 5h4M17 5h4M3 19h4M17 19h4",
  satellite: "M7 11l4-4 6 6-4 4zM5 5l4 4M15 15l4 4M4 20a7 7 0 007-1",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
  flask: "M9 3h6M10 3v6l-5 10a1.5 1.5 0 001.4 2h11.2a1.5 1.5 0 001.4-2L14 9V3M8 15h8",
  id: "M3 5h18v14H3zM8 9a2 2 0 100 4 2 2 0 000-4zM5 16c.5-2 5.5-2 6 0M14 10h4M14 14h4",
  bank: "M3 9l9-5 9 5M5 10v8M10 10v8M14 10v8M19 10v8M3 20h18",
  card: "M3 6h18v12H3zM3 10h18M7 15h4",
  info: "M12 3a9 9 0 100 18 9 9 0 000-18zM12 11v6M12 7h.01",
  plus: "M12 5v14M5 12h14",
  mic: "M12 3a3 3 0 00-3 3v6a3 3 0 006 0V6a3 3 0 00-3-3zM5 11a7 7 0 0014 0M12 18v3",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 20, className = "" }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={`shrink-0 ${className}`}>
      <path d={PATHS[name]} />
    </svg>
  );
}
