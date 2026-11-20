import { useEffect, useRef, useState } from "react";
import { api } from "@/api";
import type { Signature } from "@/api/types";

/**
 * The receiver signs with a finger on the driver's phone. The drawing is always dark ink on white, so it reads the same
 * in the office in light and dark mode. `onChange` gets a PNG data URL, or "" while the pad is empty.
 */
export function SignaturePad({ onChange }: { onChange: (png: string) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const last = useRef<{ x: number; y: number } | null>(null);
  const [empty, setEmptyState] = useState(true);
  const emptyRef = useRef(true);
  const setEmpty = (v: boolean) => { emptyRef.current = v; setEmptyState(v); };

  // Size the drawing surface to the box on screen (sharp on any phone), white background. When the box changes size
  // (the phone turns, or the keyboard opens), the drawing so far is kept and scaled to the new size.
  useEffect(() => {
    const c = canvas.current!;
    let width = 0;
    const fit = () => {
      const box = c.getBoundingClientRect();
      if (Math.round(box.width) === width) return;  // only the height of the window changed: nothing to redo
      width = Math.round(box.width);
      const before = c.width > 0 && !emptyRef.current ? c.toDataURL("image/png") : "";
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      c.width = Math.round(box.width * ratio);
      c.height = Math.round(box.height * ratio);
      const g = c.getContext("2d")!;
      g.setTransform(ratio, 0, 0, ratio, 0, 0);
      g.fillStyle = "#ffffff"; g.fillRect(0, 0, box.width, box.height);
      g.lineWidth = 2.4; g.lineCap = "round"; g.lineJoin = "round"; g.strokeStyle = "#111827";
      if (before) {
        const img = new Image();
        img.onload = () => g.drawImage(img, 0, 0, box.width, box.height);
        img.src = before;
      }
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);

  const point = (e: React.PointerEvent) => { const r = canvas.current!.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const down = (e: React.PointerEvent) => { canvas.current!.setPointerCapture(e.pointerId); drawing.current = true; last.current = point(e); };
  const move = (e: React.PointerEvent) => {
    if (!drawing.current || !last.current) return;
    const p = point(e), g = canvas.current!.getContext("2d")!;
    g.beginPath(); g.moveTo(last.current.x, last.current.y); g.lineTo(p.x, p.y); g.stroke();
    last.current = p;
    if (empty) setEmpty(false);
  };
  const up = () => {
    if (!drawing.current) return;
    drawing.current = false; last.current = null;
    if (!empty) onChange(canvas.current!.toDataURL("image/png"));
  };
  const clear = () => {
    const c = canvas.current!, box = c.getBoundingClientRect(), g = c.getContext("2d")!;
    g.fillStyle = "#ffffff"; g.fillRect(0, 0, box.width, box.height);
    setEmpty(true); onChange("");
  };

  return (
    <div className="sigpad">
      <canvas ref={canvas} className="sigpad__canvas" aria-label="Signature area: the receiver signs here with a finger" role="img"
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={up} />
      {empty && <span className="sigpad__hint" aria-hidden="true">Sign here</span>}
      <div className="row-between">
        <span className="muted small">{empty ? "The receiver signs with a finger." : "Signed."}</span>
        <button type="button" className="btn btn--ghost btn--small" onClick={clear} disabled={empty}>Clear</button>
      </div>
    </div>
  );
}

/** The office's view of a delivery's signature: a button that opens the image. */
export function SignatureLink({ truckId, orderId, receivedBy, historyId }: { truckId: string; orderId: string; receivedBy?: string | null; historyId?: string }) {
  const [open, setOpen] = useState(false);
  const [sig, setSig] = useState<Signature | null>(null);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (open) dialog.current?.showModal(); else dialog.current?.close(); }, [open]);

  async function show() {
    setOpen(true); setError("");
    if (!sig) {
      try { setSig(await (historyId ? api.getHistorySignature(historyId, truckId, orderId) : api.getSignature(truckId, orderId))); } catch (e) { setError((e as Error).message); }
    }
  }

  return (
    <>
      <button type="button" className="sig-link" onClick={() => void show()}>Signed{receivedBy ? ` by ${receivedBy}` : ""}</button>
      <dialog ref={dialog} className="sig-dialog" onClose={() => setOpen(false)} aria-label="Receiver's signature">
        {sig ? (
          <>
            <div className="strong">{sig.shop}</div>
            <div className="muted small">Received by {sig.receivedBy} at {sig.time}</div>
            <img src={sig.image} alt={`Signature of ${sig.receivedBy}`} className="sig-dialog__img" />
          </>
        ) : <p className="muted">{error || "Loading…"}</p>}
        <form method="dialog"><button className="btn btn--primary btn--block">Close</button></form>
      </dialog>
    </>
  );
}
