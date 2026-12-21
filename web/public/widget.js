/*
  URBAN TANDOOR CHAT WIDGET for any website. Paste ONE line before </body> of the website:

      <script src="https://YOUR-APP-ADDRESS/widget.js" async></script>

  It adds the red chat bubble in the bottom-right corner. Tapping it opens the app in a panel (on a phone: full screen).
  The app runs inside an <iframe> from the app's own address, so the website's code cannot read the chat, and the
  widget needs nothing from the website.

  Options (attributes on the <script> tag):
      data-app="https://..."      the app's address (default: where widget.js was loaded from)
      data-open="true"            open the panel straight away
      data-label="Order karein"   the bubble's label for screen readers

  Buttons on the website can open the chat at a screen, with words ready in the message box (the customer still
  presses send):
      <a href="#" data-ut-open="/menu">See the menu</a>
      <button data-ut-open="/" data-ut-say="I want to book a table">Book a table</button>
  or from JavaScript:  UrbanTandoor.open({ path: "/menu/BBQ", prefill: "..." });  UrbanTandoor.close();
*/
(function () {
  if (window.__urbanTandoorWidget) return;               // pasted twice? only one bubble
  window.__urbanTandoorWidget = true;

  var script = document.currentScript || document.querySelector('script[src*="widget.js"]');
  var app = ((script && script.getAttribute("data-app")) || (script ? new URL(script.src).origin : "")).replace(/\/$/, "");
  var label = (script && script.getAttribute("data-label")) || "Chat with Urban Tandoor";
  var RED = "#8E2A1B";

  var style = document.createElement("style");
  style.textContent =
    ".ut-bubble{position:fixed;right:24px;bottom:24px;width:60px;height:60px;border-radius:30px;border:none;background:" + RED + ";" +
    "box-shadow:0 8px 24px rgba(142,42,27,.35);display:flex;align-items:center;justify-content:center;cursor:pointer;z-index:2147483000;padding:0}" +
    ".ut-bubble:focus-visible{outline:3px solid #E8A33D;outline-offset:3px}" +
    ".ut-panel{position:fixed;right:24px;bottom:100px;width:384px;height:min(640px,calc(100vh - 124px));border:none;border-radius:22px;" +
    "box-shadow:0 18px 50px rgba(31,26,23,.25);background:#fff;z-index:2147483000;display:none}" +
    ".ut-panel.open{display:block}" +
    "@media (max-width:600px){.ut-panel{right:0;bottom:0;width:100%;height:100%;border-radius:0}.ut-panel.open+.ut-bubble{display:none}}";
  document.head.appendChild(style);

  var frame = document.createElement("iframe");
  frame.className = "ut-panel";
  frame.title = "Urban Tandoor chat";
  frame.setAttribute("allow", "clipboard-write");
  var bubble = document.createElement("button");
  bubble.className = "ut-bubble";
  bubble.type = "button";
  bubble.setAttribute("aria-label", label);
  bubble.setAttribute("aria-expanded", "false");
  var CHAT = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/></svg>';
  var CLOSE = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  bubble.innerHTML = CHAT;

  function setOpen(open, path, prefill) {
    if (open && !frame.src) {                                // load the app only when first opened
      frame.src = app + "/?embed=1" + (prefill ? "&prefill=" + encodeURIComponent(prefill) : "") + (path ? "#" + path : "");
    } else if (open && (path || prefill) && frame.contentWindow) {
      frame.contentWindow.postMessage({ type: "urban-tandoor:open", path: path || null, prefill: prefill || null }, app);
    }
    frame.classList.toggle("open", open);
    bubble.innerHTML = open ? CLOSE : CHAT;
    bubble.setAttribute("aria-expanded", String(open));
    bubble.setAttribute("aria-label", open ? "Close chat" : label);
  }
  bubble.addEventListener("click", function () { setOpen(!frame.classList.contains("open")); });
  document.addEventListener("click", function (e) {         // <a data-ut-open="/menu" data-ut-say="...">
    var el = e.target.closest && e.target.closest("[data-ut-open]");
    if (!el) return;
    e.preventDefault();
    setOpen(true, el.getAttribute("data-ut-open") || "/", el.getAttribute("data-ut-say") || "");
  });
  window.UrbanTandoor = {
    open: function (opts) { opts = opts || {}; setOpen(true, opts.path || "", opts.prefill || ""); },
    close: function () { setOpen(false); }
  };
  window.addEventListener("message", function (event) {     // the app's own close button
    if (event.origin === app && event.data && event.data.type === "urban-tandoor:close") setOpen(false);
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && frame.classList.contains("open")) setOpen(false); });

  document.body.appendChild(frame);
  document.body.appendChild(bubble);
  if (script && script.getAttribute("data-open") === "true") setOpen(true);
})();
