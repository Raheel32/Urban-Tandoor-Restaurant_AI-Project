// The website's settings, read from site/.env when the site is built (Vite puts every VITE_... value into the code).
// None of these are secrets: anyone can see them in the browser.
const clean = (url) => (url || "").trim().replace(/\/$/, "");

export const API_URL = clean(import.meta.env.VITE_API_URL) || "http://127.0.0.1:8000";   // menu, deals, branches
export const APP_URL = clean(import.meta.env.VITE_APP_URL) || "http://localhost:5173";    // chat, order, book
export const WHATSAPP = (import.meta.env.VITE_WHATSAPP_NUMBER || "").replace(/\D/g, "");  // digits only, or empty

// A WhatsApp link that opens a chat with the restaurant, optionally with a message already typed.
export const whatsappLink = (text = "") =>
  WHATSAPP ? `https://wa.me/${WHATSAPP}${text ? `?text=${encodeURIComponent(text)}` : ""}` : null;

// Google Maps search for an address (no key needed). "(demo address)" is a note in the sample data, not an address.
export const cleanAddress = (address) => (address || "").replace(/\s*\(demo address\)\s*/i, "").trim();
export const mapsLink = (address) => `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(cleanAddress(address))}`;
export const mapsEmbed = (address) => `https://www.google.com/maps?q=${encodeURIComponent(cleanAddress(address))}&output=embed`;

export const pkr = (n) => `Rs. ${Math.round(Number(n) || 0).toLocaleString("en-PK")}`;
