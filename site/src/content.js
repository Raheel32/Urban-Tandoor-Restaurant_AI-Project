// ALL the website's own words live here, so you can change them without touching the pages.
// The menu, prices, deals, branches and opening hours are NOT here: they come live from the API (your database),
// so the website always matches what the restaurant really sells.
//
// ✏️  Peter: the About story below is a starting point. Replace it with the restaurant's real story
//     (when it opened, who started it, what makes it special). Don't publish facts that aren't true.

export const brand = {
  name: "Urban Tandoor",
  urdu: "اربن تندور",
  city: "Karachi",
  tagline: "Straight from the tandoor to your table.",
};

export const nav = [
  { href: "/", label: "Home" },
  { href: "/menu/", label: "Menu" },
  { href: "/deals/", label: "Deals" },
  { href: "/locations/", label: "Branches" },
  { href: "/about/", label: "About" },
  { href: "/contact/", label: "Contact" },
];

export const home = {
  eyebrow: "BBQ · Biryani · Karahi",
  title: ["Fire, smoke and", "proper Karachi flavour."],
  intro: "Order from our full menu or book a table in a simple chat. Type in English or Roman Urdu, or send a voice note. Our assistant does the rest.",
  chat: [                                      // the little example conversation in the hero
    { who: "you", text: "2 chicken biryani aur ek mint margarita" },
    { who: "bot", text: "Done! 2 × Chicken Biryani and 1 × Mint Margarita are in your cart. Delivery or pickup?" },
    { who: "you", text: "Delivery, PECHS" },
  ],
  steps: [
    { title: "Chat or tap", text: "Tell the assistant what you'd like, or tap + on the menu. It knows every dish, price and deal." },
    { title: "Check and confirm", text: "You see the full order with the total before anything is sent. Nothing is ordered until you confirm." },
    { title: "Track it live", text: "Follow your order from the kitchen to your door, and talk to a real person if you need one." },
  ],
  features: [
    { title: "English or Urdu", text: "Write the way you text: English, Roman Urdu or اردو." },
    { title: "Voice notes", text: "Signed in? Just say your order. You check the words before they're sent." },
    { title: "Book a table", text: "Pick the branch, day, time and number of guests, all in the chat." },
    { title: "Real people too", text: "Ask for staff any time and someone from the branch takes over the chat." },
  ],
};

export const about = {
  title: "Charcoal, clay ovens and a city that eats late.",
  paragraphs: [
    "Urban Tandoor brings the flavours Karachi grew up on to one table: smoky BBQ off the coals, dum biryani, karahi made to order, naan straight from the tandoor, and the fast food and desserts everyone in the family asks for.",
    "We cook in two branches, PECHS and Gulshan-e-Iqbal, and each one keeps its own live stock. When a dish runs out, the website and the chat know at once, so you never order something we can't make.",
    "Ordering should feel as easy as messaging a friend. That's why our menu comes with an AI assistant that understands English and Urdu, keeps track of deals, and hands you to a real person whenever you want.",
  ],
  values: [
    { title: "Live menu", text: "Each branch's stock is live: when a dish runs out, it shows as sold out straight away." },
    { title: "Honest prices", text: "The price you see is the price you pay. The total is shown before you confirm." },
    { title: "Your data stays yours", text: "We only use your number for your orders. Offers only if you ask for them." },
  ],
};

export const contact = {
  title: "We'd love to hear from you.",
  intro: "Questions about an order, a big party booking or catering? Chat with us, call the branch or send a WhatsApp.",
};
