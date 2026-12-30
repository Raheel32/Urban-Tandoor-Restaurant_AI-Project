// Small line icons drawn with SVG (no icon library needed). They inherit the text colour (currentColor).
const Svg = ({ size = 20, width = 2, children }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={width}
       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{children}</svg>
);

export const Flame = ({ size = 22 }) => (
  <Svg size={size}><path d="M12 3c1 3 4 4.5 4 8.5a4 4 0 0 1-8 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 0-7.5z" /></Svg>
);
export const Bag = (p) => <Svg {...p}><path d="M6 7h12l-1 13H7L6 7z" /><path d="M9 7a3 3 0 0 1 6 0" /></Svg>;
export const Mic = (p) => <Svg {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></Svg>;
export const Square = (p) => <Svg {...p}><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" /></Svg>;
export const Send = (p) => <Svg width={2.2} {...p}><path d="M12 19V5" /><path d="M6 11l6-6 6 6" /></Svg>;
export const Back = (p) => <Svg width={2.4} size={18} {...p}><path d="M15 5l-7 7 7 7" /></Svg>;
export const Close = (p) => <Svg width={2.4} size={18} {...p}><path d="M6 6l12 12M18 6L6 18" /></Svg>;
export const Down = (p) => <Svg size={14} {...p}><path d="M6 9l6 6 6-6" /></Svg>;
export const Trash = (p) => <Svg size={16} {...p}><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" /></Svg>;
export const Check = (p) => <Svg width={3.2} size={13} {...p}><path d="M5 12l5 5 9-10" /></Svg>;
export const Again = (p) => <Svg size={22} {...p}><path d="M3 12a9 9 0 1 0 3-6.7" /><path d="M3 4v5h5" /></Svg>;
export const Phone = (p) => (
  <Svg size={17} {...p}><path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2" /></Svg>
);
export const Clock = (p) => <Svg size={18} {...p}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></Svg>;
export const Warn = (p) => <Svg size={18} {...p}><path d="M12 4l9 16H3z" /><path d="M12 10v4M12 17v.5" /></Svg>;
export const Stop = (p) => <Svg size={18} {...p}><circle cx="12" cy="12" r="9" /><path d="M6 6l12 12" /></Svg>;
export const Retry = (p) => <Svg size={18} {...p}><path d="M4 12a8 8 0 0 1 14-5M20 12a8 8 0 0 1-14 5" /><path d="M18 3v4h-4M6 21v-4h4" /></Svg>;
export const Wifi = (p) => <Svg size={18} {...p}><path d="M2 8.5a15 15 0 0 1 20 0M5 12a10 10 0 0 1 14 0M8.5 15.5a5 5 0 0 1 7 0" /><path d="M12 19h.01" /><path d="M3 3l18 18" /></Svg>;
export const Person = (p) => <Svg size={20} {...p}><circle cx="12" cy="8" r="4" /><path d="M4 20c1.5-4 4.500-5.500 8-5.500s6.500 1.500 8 5.500" /></Svg>;
export const Go = (p) => <Svg width={2.2} size={16} {...p}><path d="M9 5l7 7-7 7" /></Svg>;
export const Copy = (p) => <Svg size={16} {...p}><rect x="8" y="8" width="12" height="12" rx="2" /><path d="M16 8V4H4v12h4" /></Svg>;
export const WifiOn = (p) => <Svg {...p}><path d="M2 8.500a15 15 0 0 1 20 0M5 12a10 10 0 0 1 14 0M8.500 15.500a5 5 0 0 1 7 0" /><path d="M12 19h.01" /></Svg>;
export const Bubble = (p) => <Svg {...p}><path d="M4 5h16v11H11l-5 4v-4H4z" /><path d="M8 9h8M8 12h5" /></Svg>;
export const Star = (p) => <Svg {...p}><path d="M12 4l2.500 5.200 5.700.8-4.100 4 1 5.700L12 17l-5.100 2.700 1-5.700-4.100-4 5.700-.8z" /></Svg>;
export const Insta = (p) => <Svg {...p}><rect x="4" y="4" width="16" height="16" rx="5" /><circle cx="12" cy="12" r="3.600" /><path d="M16.500 7.500h.01" /></Svg>;
export const Spin = (p) => <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M12 3v18M4.200 7.500l15.600 9M19.800 7.500l-15.600 9" /></Svg>;
export const Expand = (p) => <Svg size={16} width={2.2} {...p}><path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7" /></Svg>;
export const Plate = (p) => <Svg size={22} {...p}><circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="4" /></Svg>;

// The six "category" tiles on the Welcome screen pick their picture by the category's name.
export function CategoryIcon({ name }) {
  const n = (name || "").toLowerCase();
  const color = { color: "var(--red)" };
  if (n.includes("bever") || n.includes("drink")) return <span style={color}><Svg size={22}><path d="M7 4h10l-1 16H8L7 4z" /><path d="M7 9h10" /></Svg></span>;
  if (n.includes("bbq") || n.includes("grill")) return <span style={color}><Svg size={22}><path d="M4 11h16v3a6 6 0 0 1-6 6h-4a6 6 0 0 1-6-6v-3z" /><path d="M8 7c0-2 2-2 2-4M13 7c0-2 2-2 2-4" /></Svg></span>;
  if (n.includes("fast") || n.includes("burger")) return <span style={color}><Svg size={22}><path d="M4 10a8 5 0 0 1 16 0z" /><path d="M4 14h16M5 18h14" /></Svg></span>;
  if (n.includes("pizza")) return <span style={color}><Svg size={22}><path d="M12 3l9 17H3z" /><circle cx="11" cy="13" r="1" /><circle cx="14" cy="16" r="1" /></Svg></span>;
  if (n.includes("dessert") || n.includes("sweet")) return <span style={color}><Svg size={22}><path d="M5 11h14l-2 9H7z" /><path d="M8 11a4 4 0 0 1 8 0" /></Svg></span>;
  if (n.includes("deal")) return <span style={color}><Svg size={22}><path d="M20 12l-8 8-8-8 8-8 8 8z" /><path d="M12 8v8M8 12h8" /></Svg></span>;
  if (n.includes("book") || n.includes("table")) return <span style={color}><Svg size={22}><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M4 10h16M9 3v4M15 3v4" /></Svg></span>;
  return <span style={color}><Svg size={22}><path d="M3 13h18a9 9 0 0 1-18 0z" /><path d="M8 9c0-2 2-2 2-4M13 9c0-2 2-2 2-4" /></Svg></span>;
}
