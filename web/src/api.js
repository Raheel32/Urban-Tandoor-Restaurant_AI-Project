// ONE place that talks to the API (FastAPI). Every screen calls these functions instead of using fetch() itself.
// See docs/APP_API.md for what each request does.

export const API_URL = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

// The browser remembers three things between visits (only on this phone):
//   ut_sid    the chat's key, so the chat and cart are still there when the customer comes back
//   ut_token  the login, when the customer chose to log in
//   ut_ref    a friend's code from their link, until an account is made
// localStorage can fail (private mode, blocked storage), so every use is wrapped in try/catch.
export const store = {
  get(key) {
    try { return localStorage.getItem(key); } catch { return null; }
  },
  set(key, value) {
    try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* not saved */ }
  },
};

// An error the customer can read: the API's "detail" message, plus the HTTP status (401, 429 ...).
export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function request(method, path, body) {
  const headers = { "Content-Type": "application/json" };
  const token = store.get("ut_token");
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(API_URL + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError("Restaurant se connect nahi ho pa raha. Internet check karein aur dobara koshish karein.", 0);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    let message = data.detail;
    if (Array.isArray(message)) message = "Please check what you typed and try again.";   // a form check (422) failed
    throw new ApiError(message || "Kuch ghalat ho gaya. Please try again.", response.status);
  }
  return data;
}

// Pictures come from the API as "/chat/images/MENU001": add the API's address in front.
export const imageUrl = (path) => (path ? API_URL + path : null);

// A voice note: the recording itself is the body (not JSON). The words come back to check before sending.
async function sendVoice(sid, blob, seconds) {
  const headers = { "Content-Type": (blob.type || "audio/webm").split(";")[0], "X-Voice-Seconds": String(Math.round(seconds * 10) / 10) };
  const token = store.get("ut_token");
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(`${API_URL}/chat/${sid}/voice`, { method: "POST", headers, body: blob });
  } catch {
    throw new ApiError("Restaurant se connect nahi ho pa raha. Internet check karein aur dobara koshish karein.", 0);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(data.detail || "Voice note nahi sun saka. Please type karein.", response.status);
  return data;
}

// The code of a friend's link, only when there is one: an API from before the stamp card refuses fields it does not know.
const friend = () => (store.get("ut_ref") ? { ref: store.get("ut_ref") } : {});

export const api = {
  voice: sendVoice,
  settings: () => request("GET", "/chat/settings"),
  branches: () => request("GET", "/chat/branches"),
  menu: (branch) => request("GET", `/chat/menu${branch ? `?branch=${encodeURIComponent(branch)}` : ""}`),
  deliveryAreas: () => request("GET", "/chat/delivery/areas"),
  banners: (branch) => request("GET", `/chat/banners${branch ? `?branch=${encodeURIComponent(branch)}` : ""}`),
  deals: (branch) => request("GET", `/chat/deals${branch ? `?branch=${encodeURIComponent(branch)}` : ""}`),

  startChat: (sid) => request("POST", "/chat/session", { sid: sid || null }),
  send: (sid, text) => request("POST", `/chat/${sid}/message`, { text }),
  setBranch: (sid, branch, move = false) => request("POST", `/chat/${sid}/cart/branch`, { branch, move }),
  add: (sid, menuId, quantity = 1) => request("POST", `/chat/${sid}/cart/add`, { menu_id: menuId, quantity }),
  addDeal: (sid, dealId, choices = [], quantity = 1) =>
    request("POST", `/chat/${sid}/cart/deal`, { deal_id: dealId, quantity, choices }),
  reportProblem: (sid, orderNo, kind, text) =>
    request("POST", `/chat/${sid}/orders/${encodeURIComponent(orderNo)}/complaint`, { kind, text }),
  rate: (sid, orderNo, rating) => request("POST", `/chat/${sid}/orders/${encodeURIComponent(orderNo)}/rating`, rating),
  ratingQuestion: (sid) => request("GET", `/chat/${sid}/rating-question`),
  talkToStaff: (sid, reason) => request("POST", `/chat/${sid}/staff`, { reason: reason || null }),
  live: (sid) => request("GET", `/chat/${sid}/live`),
  switchDeal: (sid, dealId) => request("POST", `/chat/${sid}/cart/deal/switch`, { deal_id: dealId }),
  setQty: (sid, lineId, quantity) => request("POST", `/chat/${sid}/cart/set`, { line_id: lineId, quantity }),
  clearCart: (sid) => request("DELETE", `/chat/${sid}/cart`),
  reorder: (sid, orderNo) => request("POST", `/chat/${sid}/reorder`, { order_no: orderNo }),
  review: (sid, details) => request("POST", `/chat/${sid}/checkout/review`, details),
  usePoints: (sid, use) => request("POST", `/chat/${sid}/checkout/points`, { use: !!use }),
  useCode: (sid, code) => request("POST", `/chat/${sid}/checkout/code`, { code }),                 // "" takes it off
  pushKey: () => request("GET", "/chat/push/key"),                                                  // docs/NOTIFICATIONS.md
  pushOn: (sid, orderNo, sub) => request("POST", `/chat/${sid}/orders/${encodeURIComponent(orderNo)}/push`, sub),
  place: (sid, token, newPin, remember, marketing = false) =>
    request("POST", `/chat/${sid}/checkout/place`, { token, new_pin: newPin || null, remember: !!remember, marketing: !!marketing, ...(newPin ? friend() : {}) }),
  order: (sid, orderNo) => request("GET", `/chat/${sid}/orders/${encodeURIComponent(orderNo)}`),
  receipt: (sid, orderNo) => request("GET", `/chat/${sid}/orders/${encodeURIComponent(orderNo)}/receipt`),
  scanTable: (sid, code) => request("POST", `/chat/${sid}/table`, { code }),            // at the table: docs/QR_TABLES.md
  tablePin: (sid, pin) => request("POST", `/chat/${sid}/table/pin`, { pin }),
  tableAsk: (sid, kind) => request("POST", `/chat/${sid}/table/ask`, { kind }),
  table: (sid) => request("GET", `/chat/${sid}/table`),
  // the counter stand, the stamp card, the suggestion box, the wheel (docs/HUB.md, docs/STAMP_CARD.md)
  hub: (code) => request("GET", `/club/hub${code ? `?code=${encodeURIComponent(code)}` : ""}`),
  suggest: (text, phone, code) => request("POST", "/club/suggestions", { text, phone: phone || null, code: code || null }),
  card: () => request("GET", "/club/card"),
  spin: () => request("POST", "/club/spin"),
  bookTimes: (branch, date, guests) => request("GET", `/site/tables?${new URLSearchParams({ branch, date, guests })}`),
  tableMap: (branch, date, time, guests) => request("GET", `/site/table-map?${new URLSearchParams({ branch, date, time, guests })}`),
  bookTable: (sid, booking) => request("POST", `/chat/${sid}/booking`, booking),
  leaveTable: (sid) => request("DELETE", `/chat/${sid}/table`),
  cancel: (sid, orderNo) => request("POST", `/chat/${sid}/orders/${encodeURIComponent(orderNo)}/cancel`),
  deleteChat: (sid) => request("DELETE", `/chat/${sid}`),

  register: (phone, name, pin, remember, marketing = false) =>
    request("POST", "/customer/register", { phone, name, pin, remember, marketing: !!marketing, ...friend() }),
  setOffers: (ok) => request("POST", "/customer/me/marketing", { ok: !!ok }),
  login: (phone, pin, remember) => request("POST", "/customer/login", { phone, pin, remember }),
  logout: () => request("POST", "/customer/logout"),
  me: () => request("GET", "/customer/me"),
  addAddress: (address) => request("POST", "/customer/me/addresses", address),
  removeAddress: (id) => request("DELETE", `/customer/me/addresses/${id}`),
  changePin: (oldPin, newPin) => request("POST", "/customer/me/pin", { old_pin: oldPin, new_pin: newPin }),
  forget: (pin) => request("POST", "/customer/me/forget", { pin }),
};

// Rs 1,380 - prices are whole rupees in Pakistan.
export const rs = (amount) => `Rs. ${Math.round(Number(amount) || 0).toLocaleString("en-PK")}`;
