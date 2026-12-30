// The monthly report for the owner: the same page that is sent by email (app/ownerreport.py).
import { useState } from "react";
import { printPage } from "../device";
import { today } from "../format";
import { useScreen } from "../state";
import { Button, Loaded, Note, Page } from "../ui";
import { Month } from "./books";

export function OwnerReport() {
  const last = new Date(Date.UTC(Number(today().slice(0, 4)), Number(today().slice(5, 7)) - 2, 15)).toISOString().slice(0, 7);
  const [month, setMonth] = useState(last), [tall, setTall] = useState(1300), screen = useScreen("monthly-report", { month });
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub="All branches together. Only admins see this page." actions={<Button icon="print" onClick={() => printPage(d.html)}>Print or save as PDF</Button>}>
        <Month value={month} onChange={setMonth} />
        <iframe title="Monthly report" className="card" sandbox="allow-same-origin" srcDoc={d.html} style={{ width: "100%", maxWidth: 660, height: tall, padding: 0 }}
          onLoad={(e) => setTall((e.currentTarget.contentDocument?.documentElement.scrollHeight ?? 1300) + 4)} />
        <Note>The owner can also get this by email on the 1st of every month. The set-up is in the project, docs/MONTHLY_REPORT.md.</Note>
      </Page>)}</Loaded>
  );
}
