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

export const nav = [                           // the menu at the top
  { href: "/", label: "Home" },
  { href: "/menu/", label: "Menu" },
  { href: "/deals/", label: "Deals" },
  { href: "/locations/", label: "Branches" },
  { href: "/track/", label: "Track order" },
];
export const footerNav = [...nav.slice(1), { href: "/about/", label: "About" }, { href: "/contact/", label: "Contact" }];

export const home = {
  eyebrow: "Karachi · PECHS · Gulshan-e-Iqbal",
  title: { before: "Fire, smoke and ", em: "proper Karachi", after: " flavour." },
  intro: "Order from our full menu or book a table in one simple chat. Type in English or Roman Urdu, or send a voice note.",
  prompts: ["2 chicken biryani aur ek mint margarita", "Mutton Karahi available hai?"],   // tap one: the chat opens with these words
  chat: [                                      // the little EXAMPLE conversation at the top
    { who: "you", text: "2 chicken biryani aur ek mint margarita" },
    { who: "bot", text: "Done! 2 × Chicken Biryani and 1 × Mint Margarita are in your cart. Delivery or pickup?" },
    { who: "you", text: "Delivery, PECHS Block 6" },
  ],
  preview: { label: "Order preview · PECHS delivery", text: "3 items, total shown before you confirm" },
  steps: [
    { step: "Chat or tap", title: "Tell the assistant what you'd like", text: "Write in English or Roman Urdu, or tap any dish on the menu. It knows every price, deal and what each branch has in stock." },
    { step: "Check and confirm", title: "Review your total", text: "See every dish, the delivery fee and the total in rupees. Nothing is sent to the kitchen until you confirm." },
    { step: "Track it live", title: "Kitchen to door, or talk to staff", text: "Follow your order here or in the chat, and ask for a real person at your branch any time." },
  ],
  features: [
    { title: "English or Urdu", text: "Write the way you text: English, Roman Urdu or اردو." },
    { title: "Voice notes", text: "Signed in? Just say your order. You check the words before they're sent." },
    { title: "Book a table", text: "Pick the branch, day, time and number of guests, in the chat or on this website." },
    { title: "Real people too", text: "Ask for staff any time and someone from the branch takes over the chat." },
  ],
};

// Our own photos, by the dish's exact name on the menu (small letters). A dish that is not here shows the picture from the
// database, or a drawing. To add one: put the file in site/public/dishes/ and add a line.
export const photos = {
  "chicken biryani": "/dishes/chicken-biryani.webp",
  "beef seekh kabab": "/dishes/beef-seekh-kabab.webp",
  "mutton karahi": "/dishes/mutton-karahi.webp",
  "chicken malai boti": "/dishes/chicken-malai-boti.webp",
  "beef nihari": "/dishes/beef-nihari.webp",
  "garlic naan": "/dishes/garlic-naan.webp",
  "mint margarita": "/dishes/mint-margarita.webp",
  "gulab jamun": "/dishes/gulab-jamun.webp",
};

// ⚠️ DUMMY CONTENT: the About page below is sample text for now (Peter, 2026-12). Replace it with the restaurant's real
//    story, people and dates before the site is used by real customers.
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
  kitchen: {
    title: "What comes out of our kitchen",
    items: [
      { title: "Off the coals", text: "Tikka, seekh kebab and malai boti, marinated overnight and grilled over charcoal." },
      { title: "Slow and sealed", text: "Biryani cooked dum-style: rice and meat sealed in the pot so every grain takes the flavour." },
      { title: "Straight from the tandoor", text: "Naan, roghni and garlic naan slapped onto the clay walls and served hot." },
    ],
  },
  journey: {
    title: "Our story so far",
    steps: [
      { title: "The first tandoor", text: "It started with one clay oven, a handful of family recipes and a small takeaway counter." },
      { title: "PECHS opens", text: "Our first proper dining room, with tables for families and late-night regulars." },
      { title: "Gulshan-e-Iqbal opens", text: "A second branch, so more of Karachi can get its food hot." },
      { title: "Ordering goes AI", text: "Our assistant takes orders and bookings in English and Urdu, on the website and WhatsApp." },
    ],
  },
  team: {
    title: "The people behind the fire",
    people: [
      { role: "Head chef", text: "Looks after every recipe and every pot of biryani that leaves the kitchen." },
      { role: "Pitmaster", text: "Runs the coals, the skewers and the timing of every BBQ order." },
      { role: "Front of house", text: "Welcomes you in, books your table and makes sure nobody waits too long." },
    ],
    note: "Names and photos coming soon.",
  },
};

export const contact = {
  title: "We'd love to hear from you.",
  intro: "Questions about an order, a big party booking or catering? Chat with us, call the branch or send a WhatsApp.",
};
