// Store settings > QR stand: the card for the counter, and what its page shows (docs/HUB.md).
import qrcode from "qrcode-generator";
import { useState } from "react";
import type { Row } from "../api";
import { printPage } from "../device";
import { useAct, useScreen } from "../state";
import { Button, Card, Loaded, Note, Page, Tabs, Text, Toggle, useForm } from "../ui";

const svg = (text: string) => { const q = qrcode(0, "M"); q.addData(text); q.make(); return q.createSvgTag({ cellSize: 4, margin: 0, scalable: true }); };
const safe = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
/** The text phones understand as "join this network". These five characters need a backslash. */
const wifiText = (name: string, password: string) => { const e = (s: string) => s.replace(/([\\;,:"])/g, "\\$1"); return `WIFI:T:${password ? "WPA" : "nopass"};S:${e(name)};${password ? `P:${e(password)};` : ""};`; };

// The sizes in mm: browsers know "A5" but not "A6" by name.
const page = (d: Row, size: "A5" | "A6") => `<!doctype html><html lang="en"><meta charset="utf-8"><title>QR stand</title><style>
@page{size:${size === "A5" ? "148mm 210mm" : "105mm 148mm"};margin:0}*{box-sizing:border-box}html{font-size:${size === "A5" ? 16 : 11.3}px;-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{margin:0;height:100vh;padding:2.4rem 2rem;font-family:Georgia,"Times New Roman",serif;color:#1b1c19;display:flex;flex-direction:column;align-items:center;justify-content:space-between;text-align:center;border:.7rem solid #5e1700}
h1{margin:0;font-size:3rem;line-height:1.05;color:#5e1700}h2{margin:0;font-size:1.7rem;line-height:1.25}p{margin:0;font-family:system-ui,"Segoe UI",sans-serif;font-size:1.05rem;line-height:1.45}
.code svg{width:15rem;height:15rem;display:block;margin:0 auto .8rem}.wifi{display:flex;align-items:center;gap:1rem;text-align:left}.wifi svg{width:5.4rem;height:5.4rem;display:block}small{font-size:.9rem;color:#55423d}</style>
<body><div><h1>Urban Tandoor</h1><p><small>${safe(d.branch)}</small></p></div>
<h2>${d.loyalty_on && d.bonus_every > 0 && d.bonus_points > 0 ? `${safe(d.bonus_every)} orders, phir<br>Rs. ${safe(d.bonus_points)} ke points` : "Menu, order<br>aur table booking"}</h2>
<div class="code">${svg(d.url)}<p><b>Phone ka camera kholein aur scan karein</b><br>Koi app download nahi karni</p></div>
<p>Stamp card, menu, table booking${d.wifi_on ? ", Wi-Fi" : ""}, suggestion box</p>
${d.wifi_on && d.wifi_name ? `<div class="wifi">${svg(wifiText(d.wifi_name, d.wifi_password))}<p><b>Free Wi-Fi: ${safe(d.wifi_name)}</b><br>Yeh chhota code scan karein,<br>phone khud connect ho jaye ga.</p></div>` : ""}</body></html>`;

export function Stand() {
  const screen = useScreen("stand");
  return <Page sub="One QR code for the counter. It opens a page with the stamp card, menu, booking, Wi-Fi and suggestion box."><Loaded of={screen}>{(d) => <Form key={d.url} d={d} />}</Loaded></Page>;
}
function Form({ d }: { d: Row }) {
  const { act, busy } = useAct(), [size, setSize] = useState<"A5" | "A6">("A5");
  const [f, set] = useForm<Row>(Object.fromEntries(["wifi_on", "wifi_name", "wifi_password", "instagram", "google_review"].map((k) => [k, d[k]])));
  const changed = Object.keys(f).some((k) => f[k] !== d[k]), wifiChanged = ["wifi_on", "wifi_name", "wifi_password"].some((k) => f[k] !== d[k]);
  return (
    <div className="grid two">
      <Card><h2>What the page shows</h2>
        <Toggle label="Show the guest Wi-Fi" hint="Only people who scan the stand see the password." on={!!f.wifi_on} onChange={set("wifi_on")} />
        {f.wifi_on && <><Note tone="warn">Use a guest network, never the one with your till, printers or cameras.</Note>
          <div className="row two"><Text label="Wi-Fi name" value={f.wifi_name} onChange={set("wifi_name")} maxLength={32} autoComplete="off" /><Text label="Wi-Fi password" value={f.wifi_password} onChange={set("wifi_password")} maxLength={63} autoComplete="off" /></div></>}
        <Text label="Instagram (optional)" value={f.instagram} onChange={set("instagram")} placeholder="@urbantandoor" autoComplete="off" />
        <Text label="Google review link (optional)" type="url" value={f.google_review} onChange={set("google_review")} placeholder="https://g.page/r/…/review" autoComplete="off" hint='Google Business Profile > "Ask for reviews". Every guest sees it. Never promise a reward for a review: Google does not allow it.' />
        <Button kind="main" busy={busy === "stand.save"} disabled={!changed} onClick={() => act("stand.save", f)}>Save</Button></Card>
      <Card><h2>The stand for {d.branch}</h2>
        <div className="qr-card"><div aria-hidden="true" dangerouslySetInnerHTML={{ __html: svg(d.url) }} /><a href={d.url} target="_blank" rel="noreferrer">Open the page</a></div>
        <p className="muted small">The code never changes. Print again only when the Wi-Fi changes, because its code is on the paper too.</p>
        <Tabs label="Paper" value={size} onChange={setSize} options={[["A5", "A5, for a stand"], ["A6", "A6, small"]]} />
        <Button kind="main" icon="print" disabled={wifiChanged} onClick={() => printPage(page(d, size))}>Print the stand</Button>
        {wifiChanged && <p className="muted small">Save the Wi-Fi first.</p>}</Card>
    </div>
  );
}
