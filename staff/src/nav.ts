// The menu: groups and screens in the order of the design. `may` = the permissions of which any one opens the screen
// (the same list as SCREENS in app/dashboard/screens.py, where it is really checked).
import type { IconName } from "./icons";

export interface Item { path: string; label: string; may: string[]; badge?: string; tabs?: string[] }
export interface Group { label: string; icon: IconName; items: Item[] }

export const NAV: Group[] = [
  { label: "Orders", icon: "orders", items: [
    { path: "new-orders", label: "New orders", may: ["orders.accept"], badge: "new-orders" },
    { path: "kitchen", label: "Kitchen", may: ["kitchen.update"] },
    { path: "kitchen-display", label: "Kitchen display", may: ["kitchen.update"] },
    { path: "handover", label: "Pickup & delivery", may: ["orders.handover"] },
    { path: "riders", label: "Riders", may: ["bills.manage", "riders.manage"] },
    { path: "today", label: "Today log", may: ["orders.view"] }] },
  { label: "Front of house", icon: "chair", items: [
    { path: "floor", label: "Floor", may: ["floor.manage"], badge: "floor" },
    { path: "reservations", label: "Reservations", may: ["reservations.manage"] }] },
  { label: "Money", icon: "cash", items: [
    { path: "bills", label: "Bills", may: ["bills.manage"] },
    { path: "day", label: "Day close", may: ["day.manage"] }] },
  { label: "Customers", icon: "chat", items: [
    { path: "chats", label: "Live chats", may: ["chats.reply"], badge: "chats" },
    { path: "complaints", label: "Complaints", may: ["complaints.manage"], badge: "complaints" },
    { path: "chat-history", label: "Chat history", may: ["chats.view"] },
    { path: "customers", label: "Customer list", may: ["customers.manage"] },
    { path: "loyalty", label: "Loyalty", may: ["loyalty.view"] },
    { path: "ratings", label: "Ratings", may: ["ratings.view"] },
    { path: "leads", label: "Leads", may: ["leads.view"] }] },
  { label: "Stock", icon: "stock", items: [
    { path: "stock", label: "Stock levels", may: ["inventory.view"] },
    { path: "purchasing", label: "Purchasing", may: ["purchasing.manage", "inventory.receive"] },
    { path: "stock-count", label: "Stock count", may: ["inventory.count"] }] },
  { label: "Reports", icon: "report", items: [
    { path: "reports", label: "Sales & pairings", may: ["reports.view"], tabs: ["pairings"] },
    { path: "ask", label: "Ask AI", may: ["assistant.use"] }] },
  { label: "Store settings", icon: "shop", items: [
    { path: "menu", label: "Menu & deals", may: ["store.manage"], tabs: ["deals"] },
    { path: "hours", label: "Hours & areas", may: ["store.manage"], tabs: ["areas"] },
    { path: "printing", label: "Printing", may: ["printing.manage"] }] },
  { label: "Admin", icon: "shield", items: [
    { path: "staff", label: "Staff & PINs", may: ["staff.manage"] },
    { path: "branches", label: "Branches", may: ["branches.manage"] },
    { path: "activity", label: "Activity", may: ["activity.view"] }] },
];

export const findItem = (path: string) => NAV.flatMap((g) => g.items).find((i) => i.path === path || i.tabs?.includes(path));
export const isOn = (item: Item, path: string) => item.path === path || !!item.tabs?.includes(path);
