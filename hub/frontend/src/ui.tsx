import { useEffect, useState, type ReactNode } from "react";
import { Icon } from "./icons";
import { blobUrl, mediaSrc, type Item, type ItemType, type Media } from "./api";

export const TYPE_META: Record<ItemType, { label: string; pill: string; icon: string; desc: string }> = {
  verse_board: { label: "ICF Board", pill: "BOARD", icon: "book", desc: "Tagesvers, Uhrzeit & Datum" },
  canva: { label: "Canva", pill: "CANVA", icon: "layers", desc: "Canva-Design per Link" },
  image: { label: "Bild", pill: "BILD", icon: "image", desc: "Aus der Mediathek" },
  video: { label: "Video", pill: "VIDEO", icon: "video", desc: "Aus der Mediathek" },
  web_embed: { label: "Web-Embed", pill: "WEB", icon: "globe", desc: "Beliebige Webseite" },
};

export function useMediaSrc(path: string | null | undefined): string | null {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let alive = true; setSrc(null);
    if (path) mediaSrc(path).then((u) => alive && setSrc(u)).catch(() => {});
    return () => { alive = false; };
  }, [path]);
  return src;
}

export function useScreenshot(id: string, version: number): string | null {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (version < 0) { setSrc(null); return; }
    let alive = true; let url = "";
    blobUrl("/api/devices/" + id + "/screenshot").then((u) => { url = u; if (alive) setSrc(u); else URL.revokeObjectURL(u); }).catch(() => alive && setSrc(null));
    return () => { alive = false; if (url) URL.revokeObjectURL(url); };
  }, [id, version]);
  return src;
}

export function MediaPreview({ m, controls = false, className = "" }: { m: Pick<Media, "url" | "mime" | "filename"> & Partial<Pick<Media, "status" | "error_message" | "thumb_url">>; controls?: boolean; className?: string }) {
  const isVideo = m.mime.startsWith("video");
  const ready = !m.status || m.status === "ready";
  // Raster: Vorschaubild statt Video-Decoder, solange kein Player (Lightbox) gebraucht wird
  const useThumb = isVideo && !controls && !!m.thumb_url;
  const src = useMediaSrc(ready ? (useThumb ? m.thumb_url : m.url) : null);
  if (!ready) {
    return (
      <div className={"mp mp-state " + (m.status === "error" ? "err" : "wait") + " " + className} title={m.status === "error" ? m.error_message || "Konvertierung fehlgeschlagen" : undefined}>
        {m.status === "error" ? <Icon n="video" size={22} /> : <span className="spin" />}
      </div>
    );
  }
  if (!src) return <div className={"mp skeleton " + className} />;
  return isVideo && !useThumb
    ? <video className={"mp " + className} src={src + (controls ? "" : "#t=0.5")} muted controls={controls} preload="metadata" playsInline />
    : <img className={"mp " + className} src={src} alt={m.filename} loading="lazy" />;
}

type ThumbItem = Pick<Item, "type" | "label" | "media" | "media_id" | "url">;
export function SlideThumb({ it, big = false, controls = false, media }: { it: ThumbItem; big?: boolean; controls?: boolean; media?: Media[] }) {
  const m = it.media ?? (it.media_id != null ? media?.find((x) => x.id === it.media_id) : undefined);
  if ((it.type === "image" || it.type === "video") && m) return <div className="th"><MediaPreview m={m} controls={controls} /></div>;
  if (it.type === "verse_board")
    return (
      <div className={"th th-board" + (big ? " big" : "")}>
        <div className="tb-top"><span className="tb-time">18:30</span><Icon n="book" size={big ? 20 : 11} /></div>
        <div className="tb-lines"><i /><i /><i className="s" /></div>
        <div className="tb-ref">Tagesvers</div>
      </div>
    );
  const meta = TYPE_META[it.type];
  let host = "";
  try { host = it.url ? new URL(it.url).hostname.replace(/^www\./, "") : ""; } catch { host = ""; }
  return (
    <div className={"th th-" + it.type}>
      <Icon n={meta.icon} size={big ? 34 : 16} />
      {big && <div className="th-host">{host || meta.label}</div>}
    </div>
  );
}

export function Switch({ on, onChange, label, disabled }: { on: boolean; onChange: (v: boolean) => void; label?: string; disabled?: boolean }) {
  return <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} className={"sw" + (on ? " on" : "")} onClick={(e) => { e.stopPropagation(); onChange(!on); }}><i /></button>;
}

export function Modal({ title, onClose, children, wide, xl, footer }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean; xl?: boolean; footer?: ReactNode }) {
  useEffect(() => { const f = (e: KeyboardEvent) => e.key === "Escape" && onClose(); addEventListener("keydown", f); return () => removeEventListener("keydown", f); }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={"modal" + (wide ? " wide" : "") + (xl ? " xl" : "")} role="dialog" aria-modal="true">
        <div className="modal-h"><h3>{title}</h3><button className="ibtn" onClick={onClose} aria-label="Schließen"><Icon n="close" /></button></div>
        <div className="modal-b">{children}</div>
        {footer && <div className="modal-f">{footer}</div>}
      </div>
    </div>
  );
}

export function Confirm({ title, text, confirm, onYes, onNo }: { title: string; text: string; confirm: string; onYes: () => void; onNo: () => void }) {
  return (
    <Modal title={title} onClose={onNo} footer={<><button className="btn" onClick={onNo}>Abbrechen</button><button className="btn danger" onClick={onYes}>{confirm}</button></>}>
      <p className="muted">{text}</p>
    </Modal>
  );
}

export const DAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
export function parseDays(s: string): Set<number> {
  const out = new Set<number>();
  for (const part of s.split(",")) {
    const [a, b] = part.split("-").map(Number);
    if (!a) continue;
    for (let i = a; i <= (b || a); i++) out.add(i);
  }
  return out;
}
export function fmtDays(set: Set<number>): string {
  const d = [...set].sort((a, b) => a - b); const parts: string[] = [];
  for (let i = 0; i < d.length;) {
    let j = i; while (j + 1 < d.length && d[j + 1] === d[j] + 1) j++;
    parts.push(j - i >= 2 ? d[i] + "-" + d[j] : d.slice(i, j + 1).join(",")); i = j + 1;
  }
  return parts.join(",");
}
export function daysLabel(s: string): string {
  const set = parseDays(s);
  if (set.size === 7) return "Täglich";
  if (s === "1-5") return "Mo–Fr";
  return [...set].sort().map((d) => DAYS[d - 1]).join(", ");
}
