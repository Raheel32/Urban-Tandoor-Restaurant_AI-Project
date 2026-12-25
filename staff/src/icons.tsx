// The icons of the design (Google's Material Symbols, outlined). Each one is a small picture packed into the app, so
// nothing is loaded from another website. To add one: import it here and give it a short name.
import account from "@material-symbols/svg-400/outlined/account_circle.svg?raw";
import add from "@material-symbols/svg-400/outlined/add.svg?raw";
import ai from "@material-symbols/svg-400/outlined/smart_toy.svg?raw";
import arrow from "@material-symbols/svg-400/outlined/arrow_forward.svg?raw";
import back from "@material-symbols/svg-400/outlined/undo.svg?raw";
import bell from "@material-symbols/svg-400/outlined/notifications.svg?raw";
import bike from "@material-symbols/svg-400/outlined/two_wheeler.svg?raw";
import book from "@material-symbols/svg-400/outlined/event_available.svg?raw";
import card from "@material-symbols/svg-400/outlined/credit_card.svg?raw";
import cash from "@material-symbols/svg-400/outlined/payments.svg?raw";
import chair from "@material-symbols/svg-400/outlined/table_restaurant.svg?raw";
import chat from "@material-symbols/svg-400/outlined/forum.svg?raw";
import check from "@material-symbols/svg-400/outlined/check.svg?raw";
import circle from "@material-symbols/svg-400/outlined/check_circle.svg?raw";
import clock from "@material-symbols/svg-400/outlined/schedule.svg?raw";
import close from "@material-symbols/svg-400/outlined/close.svg?raw";
import down from "@material-symbols/svg-400/outlined/keyboard_arrow_down.svg?raw";
import file from "@material-symbols/svg-400/outlined/download.svg?raw";
import fire from "@material-symbols/svg-400/outlined/local_fire_department.svg?raw";
import gift from "@material-symbols/svg-400/outlined/redeem.svg?raw";
import home from "@material-symbols/svg-400/outlined/home.svg?raw";
import info from "@material-symbols/svg-400/outlined/info.svg?raw";
import lock from "@material-symbols/svg-400/outlined/lock.svg?raw";
import menu from "@material-symbols/svg-400/outlined/menu.svg?raw";
import minus from "@material-symbols/svg-400/outlined/remove.svg?raw";
import more from "@material-symbols/svg-400/outlined/more_vert.svg?raw";
import mute from "@material-symbols/svg-400/outlined/volume_off.svg?raw";
import orders from "@material-symbols/svg-400/outlined/receipt_long.svg?raw";
import pause from "@material-symbols/svg-400/outlined/pause_circle.svg?raw";
import phone from "@material-symbols/svg-400/outlined/call.svg?raw";
import pin from "@material-symbols/svg-400/outlined/location_on.svg?raw";
import play from "@material-symbols/svg-400/outlined/play_circle.svg?raw";
import pot from "@material-symbols/svg-400/outlined/skillet.svg?raw";
import print from "@material-symbols/svg-400/outlined/print.svg?raw";
import qr from "@material-symbols/svg-400/outlined/qr_code_2.svg?raw";
import report from "@material-symbols/svg-400/outlined/analytics.svg?raw";
import search from "@material-symbols/svg-400/outlined/search.svg?raw";
import send from "@material-symbols/svg-400/outlined/send.svg?raw";
import shield from "@material-symbols/svg-400/outlined/admin_panel_settings.svg?raw";
import shop from "@material-symbols/svg-400/outlined/storefront.svg?raw";
import sound from "@material-symbols/svg-400/outlined/volume_up.svg?raw";
import star from "@material-symbols/svg-400/outlined/star.svg?raw";
import stock from "@material-symbols/svg-400/outlined/inventory_2.svg?raw";
import trash from "@material-symbols/svg-400/outlined/delete.svg?raw";
import truck from "@material-symbols/svg-400/outlined/local_shipping.svg?raw";
import up from "@material-symbols/svg-400/outlined/keyboard_arrow_up.svg?raw";
import user from "@material-symbols/svg-400/outlined/person.svg?raw";
import warn from "@material-symbols/svg-400/outlined/warning.svg?raw";
import edit from "@material-symbols/svg-400/outlined/edit.svg?raw";
import late from "@material-symbols/svg-400/outlined/error.svg?raw";
import bag from "@material-symbols/svg-400/outlined/shopping_bag.svg?raw";
import logout from "@material-symbols/svg-400/outlined/logout.svg?raw";

const ICONS = { account, add, ai, arrow, back, bell, bike, book, card, cash, chair, chat, check, circle, clock, close, down, file, fire,
  gift, home, info, lock, menu, minus, more, mute, orders, pause, phone, pin, play, pot, print, qr, report, search, send, shield, shop,
  sound, star, stock, trash, truck, up, user, warn, edit, late, bag, logout };
export type IconName = keyof typeof ICONS;

export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return <span className="icon" aria-hidden="true" style={{ width: size, height: size }} dangerouslySetInnerHTML={{ __html: ICONS[name] }} />;
}
