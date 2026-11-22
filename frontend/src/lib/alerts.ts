/**
 * Alerts on this computer when a driver reports a problem: a short sound, and a system notification that shows even when
 * the app is in another tab. Off until someone turns them on (Your account), because browsers only allow sound and
 * notifications after the user asks for them.
 */
const KEY = "coldchain-problem-alerts";
let audio: AudioContext | null = null;

export function alertsOn(): boolean {
  try { return localStorage.getItem(KEY) === "1"; } catch { return false; }
}

/** Turns alerts on (asks the browser for notifications) or off. Resolves with whether notifications are allowed. */
export async function setAlerts(on: boolean): Promise<boolean> {
  try { if (on) localStorage.setItem(KEY, "1"); else localStorage.removeItem(KEY); } catch { /* storage blocked */ }
  if (!on) return false;
  audio ??= new AudioContext();  // made during the click, so the browser lets it play later
  if (!("Notification" in window)) return false;
  if (Notification.permission === "default") await Notification.requestPermission();
  return Notification.permission === "granted";
}

function beep() {
  try {
    audio ??= new AudioContext();
    const ctx = audio;
    for (const [i, hz] of [880, 660].entries()) {  // two short tones, high then low
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.frequency.value = hz;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.22);
      gain.gain.exponentialRampToValueAtTime(0.25, ctx.currentTime + i * 0.22 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.22 + 0.2);
      osc.connect(gain).connect(ctx.destination);
      osc.start(ctx.currentTime + i * 0.22);
      osc.stop(ctx.currentTime + i * 0.22 + 0.21);
    }
  } catch { /* no sound on this browser */ }
}

/** Tells the office about something new, if alerts are on here. */
export function announce(title: string, body: string) {
  if (!alertsOn()) return;
  beep();
  if ("Notification" in window && Notification.permission === "granted") {
    try { new Notification(title, { body, tag: title }); } catch { /* some browsers only allow it from a service worker */ }
  }
}
