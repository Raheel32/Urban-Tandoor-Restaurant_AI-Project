// Our own dish photos, by the dish's exact name on the menu (small letters): the same dishes as on the website
// (site/src/content.js; chatbot/imagestore.py has the names too). Any other dish shows the picture from the database, or a drawing.
// To add one: put a small file (about 560 px wide) in web/public/dishes/ and add its line here.
const FILES = ["chicken biryani", "beef seekh kabab", "mutton karahi", "chicken malai boti", "beef nihari", "garlic naan",
  "mint margarita", "gulab jamun"];

export function photoOf(name) {
  const dish = (name || "").trim().toLowerCase();
  return FILES.includes(dish) ? `/dishes/${dish.replaceAll(" ", "-")}.webp` : null;
}
