// Scan a guest's stamp card with the camera, or type the code under it (a USB scanner types it too). docs/STAMP_CARD.md
import jsQR from "jsqr";
import { useEffect, useRef, useState } from "react";
import { useAct } from "../state";
import { Button, Dialog, Note, Text } from "../ui";

const CARD = /^UT-?[2-9A-HJKMNP-Z]{8}$/i;                // the same letters as LETTERS in app/rewards.py
const EVERY_MS = 180;

/** Looks through the camera until a stamp card is in the picture. Other QR codes are ignored. */
function Camera({ found, failed }: { found: (code: string) => void; failed: (why: string) => void }) {
  const video = useRef<HTMLVideoElement>(null), tell = useRef({ found, failed });
  tell.current = { found, failed };
  useEffect(() => {
    let stream: MediaStream | null = null, timer = 0, over = false;
    const canvas = document.createElement("canvas"), draw = canvas.getContext("2d", { willReadFrequently: true });
    const look = () => {
      const v = video.current;
      if (over || !draw || !v || v.readyState < 2) return;
      const shrink = Math.min(1, 640 / Math.max(v.videoWidth, v.videoHeight));       // small enough for an old tablet
      canvas.width = Math.round(v.videoWidth * shrink); canvas.height = Math.round(v.videoHeight * shrink);
      draw.drawImage(v, 0, 0, canvas.width, canvas.height);
      const text = jsQR(draw.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height, { inversionAttempts: "dontInvert" })?.data.trim();
      if (text && CARD.test(text)) { over = true; tell.current.found(text); }
    };
    if (!navigator.mediaDevices?.getUserMedia) { tell.current.failed("This device has no camera the browser can use. Type the code instead."); return; }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false }).then((s) => {
      if (over) { s.getTracks().forEach((t) => t.stop()); return; }                  // closed before the camera was ready
      stream = s;
      if (video.current) { video.current.srcObject = s; void video.current.play().catch(() => {}); }
      timer = window.setInterval(look, EVERY_MS);
    }).catch((e: Error) => tell.current.failed(e.name === "NotAllowedError" ? "The camera is not allowed for this page. Allow it in the browser, or type the code." : "The camera could not be opened. Type the code instead."));
    return () => { over = true; window.clearInterval(timer); stream?.getTracks().forEach((t) => t.stop()); };
  }, []);
  return <video ref={video} className="scan" muted playsInline aria-label="Camera: hold the guest's stamp card in front of it" />;
}

export function ScanCard({ no, onClose }: { no: string; onClose: () => void }) {
  const { act, busy } = useAct(), [code, setCode] = useState(""), [problem, setProblem] = useState<string | null>(null), [again, setAgain] = useState(0), [read, setRead] = useState(false);
  const send = async (text: string) => {
    setRead(true);
    if (await act("bill.points", { bill_no: no, what: "add", code: text })) onClose();
    else { setCode(""); setRead(false); setAgain((n) => n + 1); }                    // refused: the message says why, look again
  };
  return (
    <Dialog title="Scan the stamp card" onClose={onClose}>
      <p className="muted">The guest opens their stamp card in the app. This bill then earns their stamp and points.</p>
      {problem ? <Note tone="warn">{problem}</Note> : read ? <Note>Code read. One moment…</Note> : <Camera key={again} found={(t) => void send(t)} failed={setProblem} />}
      <form className="row end" onSubmit={(e) => { e.preventDefault(); if (CARD.test(code.trim())) void send(code.trim()); }}>
        <Text label="Or type the code under the picture" value={code} onChange={(v) => setCode(v.toUpperCase())} placeholder="UT-K7PQ2MXD" maxLength={12} autoComplete="off" autoCapitalize="characters" />
        <Button type="submit" busy={!!busy} disabled={!CARD.test(code.trim())}>Add</Button></form>
    </Dialog>
  );
}
