// The menu: groups and screens in the order of the design. `may` = the permissions of which any one opens the screen
// (the same list as SCREENS in app/dashboard/screens.py, where it is really checked).
import type { IconName } from "./icons";

// Each group is one line in the menu; its screens are the tabs at the top of the page.
export interface Item { path: string; label: string; may: string[]; badge?: string; hidden?: boolean }
export interface Group { label: string; icon: IconName; items: Item[] }

export const NAV: Group[] = [
  { label: "Orders", icon: "orders", items: [
    { path: "board", label: "Order board", may: ["orders.accept", "kitchen.update", "orders.handover", "orders.create"], badge: "new-orders" },
    { path: "new-order", label: "New order", may: ["orders.create"], hidden: true },
    { path: "kitchen-display", label: "Kitchen screen", may: ["kitchen.update"], hidden: true },            // a button on the board opens it
    { path: "riders", label: "Riders", may: ["payments.take", "riders.manage"] },
    { path: "today", label: "Today log", may: ["orders.view"] }] },
  { label: "Front of house", icon: "chair", items: [
    { path: "floor", label: "Floor", may: ["floor.manage"], badge: "floor" },
    { path: "reservations", label: "Reservations", may: ["reservations.manage"] }] },
  { label: "Money", icon: "cash", items: [
    { path: "bills", label: "Bills", may: ["bills.manage"] },
    { path: "day", label: "Day close", may: ["day.manage"] },
    { path: "gift-cards", label: "Gift cards", may: ["giftcards.sell"] },
    { path: "expenses", label: "Expenses", may: ["expenses.manage"] },
    { path: "tax", label: "Tax invoices", may: ["tax.manage"] }] },
  { label: "Customers", icon: "chat", items: [
    { path: "chats", label: "Live chats", may: ["chats.reply"], badge: "chats" },
    { path: "complaints", label: "Complaints", may: ["complaints.manage"], badge: "complaints" },
    { path: "suggestions", label: "Suggestions", may: ["complaints.manage"], badge: "suggestions" },
    { path: "chat-history", label: "Chat history", may: ["chats.view"] },
    { path: "customers", label: "Customer list", may: ["customers.manage"] },
    { path: "loyalty", label: "Loyalty", may: ["loyalty.view"] },
    { path: "ratings", label: "Ratings", may: ["ratings.view"] },
    { path: "leads", label: "Leads", may: ["leads.view"] }] },
  { label: "Stock", icon: "stock", items: [
    { path: "stock", label: "Stock levels", may: ["inventory.view"] },
    { path: "purchasing", label: "Purchasing", may: ["purchasing.manage", "inventory.receive"] },
    { path: "suppliers", label: "Supplier payments", may: ["suppliers.pay"] },
    { path: "stock-count", label: "Stock count", may: ["inventory.count"] }] },
  { label: "Reports", icon: "report", items: [
    { path: "reports", label: "All reports", may: ["reports.view"] },
    { path: "profit", label: "Profit", may: ["profit.view"] },
    { path: "monthly-report", label: "Monthly report", may: ["owner.report"] },
    { path: "pairings", label: "Pairings", may: ["reports.view"] },
    { path: "ask", label: "Ask AI", may: ["assistant.use"] }] },
  { label: "Store settings", icon: "shop", items: [
    { path: "menu", label: "Menu", may: ["store.manage"] },
    { path: "deals", label: "Deals", may: ["store.manage"] },
    { path: "banners", label: "Banners", may: ["store.manage"] },
    { path: "promos", label: "Promo codes", may: ["store.manage"] },
    { path: "stand", label: "QR stand", may: ["store.manage"] },
    { path: "hours", label: "Opening hours", may: ["store.manage"] },
    { path: "areas", label: "Delivery areas", may: ["store.manage"] },
    { path: "printing", label: "Printing", may: ["printing.manage"] },
    { path: "charges", label: "Extra charges", may: ["charges.manage"] },
    { path: "rooms", label: "Room prices", may: ["charges.manage"] },
    { path: "payment-qr", label: "Payment QR", may: ["raast.manage"] }] },
  { label: "Admin", icon: "shield", items: [
    { path: "schedule", label: "Schedule", may: ["schedule.manage", "attendance.manage"] },
    { path: "attendance", label: "Attendance", may: ["attendance.manage"] },
    { path: "salaries", label: "Salaries", may: ["payroll.manage"] },
    { path: "staff", label: "Staff & PINs", may: ["staff.manage"] },
    { path: "branches", label: "Branches", may: ["branches.manage"] },
    { path: "activity", label: "Activity", may: ["activity.view"] }] },
];

/** Addresses from before the order board. Old bookmarks and tablets keep working. */
export const MOVED: Record<string, string> = { "new-orders": "board", kitchen: "board", handover: "board" };
export const findItem = (path: string) => NAV.flatMap((g) => g.items).find((i) => i.path === path);
