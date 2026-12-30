// Sound, printing and downloads: the things this computer or tablet does itself.
let audio: AudioContext | null = null;

/** Browsers only play sound after the first tap on the page; App calls this on every tap. */
export function unlockSound() {
  try {
    audio ??= new AudioContext();
    if (audio.state === "suspended") void audio.resume();
  } catch { /* no sound on this device */ }
}
export const soundReady = () => audio?.state === "running";

function tone(freq: number, at: number, length: number, volume = 0.4) {
  if (!audio) return;
  const o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime + at;
  o.frequency.value = freq;
  g.gain.setValueAtTime(volume, t);
  g.gain.exponentialRampToValueAtTime(0.001, t + length);     // fades out like a bell
  o.connect(g).connect(audio.destination);
  o.start(t);
  o.stop(t + length);
}

/** order = ding-dong twice, chat = two quick notes, booking = one soft note (the same as the old staff app). */
export function ring(kind: string) {
  unlockSound();
  if (kind === "booking") return tone(660, 0, 0.6, 0.3);
  if (kind === "chat") { tone(880, 0, 0.18, 0.3); return tone(1175, 0.23, 0.3, 0.3); }
  for (const start of [0, 1.1]) { tone(988, start, 0.32); tone(784, start + 0.4, 0.45); }
}

/** Prints a ready page from the API (tickets, bills) through a hidden frame, one after the other. */
let queue: Promise<void> = Promise.resolve();
export function printPage(html: string) {
  queue = queue.then(() => new Promise<void>((done) => {
    const f = document.createElement("iframe");
    f.setAttribute("aria-hidden", "true");
    f.style.cssText = "position:fixed;width:0;height:0;border:0;right:0;bottom:0";
    f.srcdoc = html;
    f.onload = () => {
      f.contentWindow?.focus();
      f.contentWindow?.print();
      setTimeout(() => { f.remove(); done(); }, 1500);
    };
    document.body.append(f);
  }));
}

export function download(name: string, text: string, type = "text/csv") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\ufeff" + text], { type: `${type};charset=utf-8` }));   // \ufeff: Excel then reads Urdu correctly
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

export function remember(key: string, value?: string): string | null {
  try {
    if (value !== undefined) localStorage.setItem(`ut_staff_${key}`, value);
    return localStorage.getItem(`ut_staff_${key}`);
  } catch { return null; }
}

/** A photo from a phone is often bigger than the server takes: make it at most 1600 px wide, as a JPEG "data:" text. */
export async function smallPhoto(file: File): Promise<string> {
  const picture = await createImageBitmap(file), scale = Math.min(1, 1600 / Math.max(picture.width, picture.height));
  const c = document.createElement("canvas");
  c.width = Math.round(picture.width * scale); c.height = Math.round(picture.height * scale);
  const pen = c.getContext("2d")!;
  pen.fillStyle = "#fff"; pen.fillRect(0, 0, c.width, c.height);
  pen.drawImage(picture, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.88);
}
