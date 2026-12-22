import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, fmtSize, type Device, type Folder, type Media } from "./api";
import { Icon } from "./icons";
import { Confirm, MediaPreview, Modal } from "./ui";

const ALL = "__all", NONE = "__none";
const DRAG = "application/x-icf-media";

/** Kleines Popover-Menü mit festen Koordinaten (wird nie vom Scroll-Container abgeschnitten). */
function Menu({ trigger, title, children }: { trigger: (open: () => void, active: boolean) => ReactNode; title?: string; children: (close: () => void) => ReactNode }) {
  const [pos, setPos] = useState<{ x: number; y: number; up: boolean } | null>(null);
  const ref = useRef<HTMLSpanElement>(null);
  const open = () => {
    const r = ref.current!.getBoundingClientRect();
    const up = r.bottom > innerHeight - 260;
    setPos({ x: Math.min(r.left, innerWidth - 250), y: up ? innerHeight - r.top + 6 : r.bottom + 6, up });
  };
  return (
    <span ref={ref} className="menu-anchor" onClick={(e) => e.stopPropagation()}>
      {trigger(open, !!pos)}
      {pos && (
        <>
          <div className="menu-back" onClick={() => setPos(null)} />
          <div className="menu" style={{ left: pos.x, ...(pos.up ? { bottom: pos.y } : { top: pos.y }) }}>
            {title && <div className="menu-t">{title}</div>}
            {children(() => setPos(null))}
          </div>
        </>
      )}
    </span>
  );
}

export type ExplorerProps = {
  media: Media[]; folders: Folder[]; devices: Device[];
  onChange: () => void; toast: (t: string, err?: boolean) => void;
  /** Auswahl-Modus (im Slide-Dialog): Klick wählt das Medium */
  pick?: { type?: "image" | "video"; onPick: (m: Media) => void };
  onAddToScreen?: (m: Media, deviceId: string) => Promise<void>;
};

function StatusBadge({ m }: { m: Media }) {
  if (m.status === "processing") return <span className="pill st wait"><span className="spin sm" />Wird konvertiert …</span>;
  if (m.status === "error") return <span className="pill st err" title={m.error_message || "Konvertierung fehlgeschlagen"}>Fehler</span>;
  return null;
}

export default function MediaExplorer({ media, folders, devices, onChange, toast, pick, onAddToScreen }: ExplorerProps) {
  const [sel, setSel] = useState<string>(ALL);
  const [q, setQ] = useState("");
  const [type, setType] = useState<"all" | "image" | "video">(pick?.type ?? "all");
  const [view, setView] = useState<"grid" | "list">(() => (localStorage.getItem("hub_media_view") as "grid" | "list") || "grid");
  const [newFolder, setNewFolder] = useState<string | null>(null);
  const [busy, setBusy] = useState("");
  const [dragFiles, setDragFiles] = useState(false);
  const [dropTarget, setDropTarget] = useState<string | null>(null);
  const [rename, setRename] = useState<Media | null>(null);
  const [delM, setDelM] = useState<Media | null>(null);
  const [delF, setDelF] = useState<string | null>(null);
  const [light, setLight] = useState<Media | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => { localStorage.setItem("hub_media_view", view); }, [view]);
  // Solange Videos konvertiert werden: Liste alle 2,5 s aktualisieren
  const converting = media.some((m) => m.status === "processing");
  useEffect(() => {
    if (!converting) return;
    const t = setInterval(onChange, 2500);
    return () => clearInterval(t);
  }, [converting, onChange]);

  const err = (e: unknown) => toast(e instanceof ApiError || e instanceof Error ? e.message : "Fehler", true);
  const base = pick?.type ? media.filter((m) => m.mime.startsWith(pick.type!)) : media;
  const noneCount = base.filter((m) => !m.folder).length;
  const count = (n: string) => base.filter((m) => m.folder === n).length;
  const curFolder = sel !== ALL && sel !== NONE ? sel : "";
  const list = useMemo(() => {
    const s = q.trim().toLowerCase();
    return base.filter((m) =>
      (sel === ALL || (sel === NONE ? !m.folder : m.folder === sel)) &&
      (type === "all" || m.mime.startsWith(type)) &&
      (!s || m.filename.toLowerCase().includes(s) || (m.folder || "").toLowerCase().includes(s)));
  }, [base, sel, q, type]);

  const upload = async (files: FileList | File[] | null, folder = curFolder) => {
    if (!files || !files.length) return;
    const arr = Array.from(files); let n = 0, dup = 0;
    for (const f of arr) {
      setBusy("Lade hoch: " + f.name + (arr.length > 1 ? " (" + (n + 1) + "/" + arr.length + ")" : ""));
      try { const r = await api.upload(f, folder); if (r.deduplicated) dup++; else n++; } catch (e) { err(e); }
    }
    setBusy(""); onChange();
    if (n || dup) toast((n ? n + " hochgeladen" : "") + (n && dup ? " · " : "") + (dup ? dup + " schon vorhanden" : ""));
  };
  const move = async (m: Media, folder: string) => {
    if ((m.folder || "") === folder) return;
    try { await api.patchMedia(m.id, { folder }); toast("Verschoben nach " + (folder || "Ohne Ordner")); onChange(); } catch (e) { err(e); }
  };
  const createFolder = async () => {
    const name = (newFolder || "").trim(); setNewFolder(null);
    if (!name) return;
    try { const f = await api.addFolder(name); setSel(f.name); onChange(); } catch (e) { err(e); }
  };
  const removeFolder = async (name: string) => {
    setDelF(null);
    try { await api.delFolder(name); if (sel === name) setSel(ALL); toast("Ordner gelöscht – Medien liegen jetzt unter „Ohne Ordner“"); onChange(); } catch (e) { err(e); }
  };
  const removeMedia = async (m: Media) => {
    setDelM(null);
    try { await api.delMedia(m.id); toast("Gelöscht: " + m.filename); onChange(); } catch (e) { err(e); }
  };

  const isFiles = (e: React.DragEvent) => Array.from(e.dataTransfer.types).includes("Files");
  const isMedia = (e: React.DragEvent) => Array.from(e.dataTransfer.types).includes(DRAG);
  const folderDrop = (target: string) => ({
    onDragOver: (e: React.DragEvent) => { if (isMedia(e) || isFiles(e)) { e.preventDefault(); e.stopPropagation(); setDropTarget(target); } },
    onDragLeave: () => setDropTarget((t) => (t === target ? null : t)),
    onDrop: (e: React.DragEvent) => {
      e.preventDefault(); e.stopPropagation(); setDropTarget(null); setDragFiles(false);
      const folder = target === NONE ? "" : target;
      const id = e.dataTransfer.getData(DRAG);
      if (id) { const m = media.find((x) => x.id === Number(id)); if (m) move(m, folder); }
      else if (e.dataTransfer.files.length) upload(e.dataTransfer.files, folder);
    },
  });

  const openMedia = (m: Media) => { if (!m.status || m.status === "ready") setLight(m); };
  const choose = (m: Media) => {
    if (m.status === "processing") return toast("Video wird noch konvertiert – gleich nochmal versuchen", true);
    if (m.status === "error") return toast(m.error_message || "Konvertierung fehlgeschlagen", true);
    pick?.onPick(m);
  };
  const renderActions = (m: Media) => (
    <div className="m-actions" onClick={(e) => e.stopPropagation()}>
      {!pick && onAddToScreen && (!m.status || m.status === "ready") && (
        <Menu title="Auf Screen hinzufügen" trigger={(open) => <button className="btn sm primary-soft" onClick={open}><Icon n="screenplus" size={15} />Auf Screen</button>}>
          {(close) => devices.length === 0 ? <div className="menu-empty">Noch kein Screen freigegeben</div> : devices.map((d) => (
            <button key={d.id} className="menu-i" onClick={async () => { close(); try { await onAddToScreen(m, d.id); toast("Zu „" + (d.name || "Screen") + "“ hinzugefügt"); onChange(); } catch (e) { err(e); } }}>
              <span className={"dot " + (d.online ? "on" : "")} />{d.name || "Screen"}
            </button>
          ))}
        </Menu>
      )}
      <Menu title="In Ordner verschieben" trigger={(open) => <button className="ibtn" title="In Ordner verschieben" aria-label="In Ordner verschieben" onClick={open}><Icon n="move" size={17} /></button>}>
        {(close) => <>
          <button className={"menu-i" + (!m.folder ? " cur" : "")} onClick={() => { close(); move(m, ""); }}><Icon n="folder" size={15} />Ohne Ordner</button>
          {folders.map((f) => <button key={f.name} className={"menu-i" + (m.folder === f.name ? " cur" : "")} onClick={() => { close(); move(m, f.name); }}><Icon n="folder" size={15} />{f.name}</button>)}
        </>}
      </Menu>
      <button className="ibtn" title="Umbenennen" aria-label="Umbenennen" onClick={() => setRename(m)}><Icon n="edit" size={17} /></button>
      <button className="ibtn danger" title="Löschen" aria-label="Löschen" onClick={() => setDelM(m)}><Icon n="trash" size={17} /></button>
    </div>
  );

  const heading = sel === ALL ? "Alle Medien" : sel === NONE ? "Ohne Ordner" : sel;
  const row = (id: string, label: string, n: number, icon: string, extra?: ReactNode) => (
    <div key={id} className={"fr" + (sel === id ? " on" : "") + (dropTarget === id ? " drop" : "")} onClick={() => setSel(id)} {...(id === ALL ? {} : folderDrop(id))}>
      <Icon n={icon} size={16} /><span className="fr-n">{label}</span>{extra}<span className="fr-c">{n}</span>
    </div>
  );

  return (
    <div className={"explorer" + (pick ? " pick" : "")}>
      <aside className="exp-side">
        <div className="side-h"><span>Ordner</span>
          <button className="ibtn" title="Neuer Ordner" aria-label="Neuer Ordner" onClick={() => setNewFolder("")}><Icon n="folderplus" size={17} /></button>
        </div>
        <div className="fr-list">
          {row(ALL, "Alle Medien", base.length, "grid")}
          {row(NONE, "Ohne Ordner", noneCount, "folder")}
          <div className="fr-sep" />
          {folders.map((f) => row(f.name, f.name, count(f.name), "folder",
            <button className="ibtn tiny danger fr-del" title="Ordner löschen" aria-label="Ordner löschen" onClick={(e) => { e.stopPropagation(); setDelF(f.name); }}><Icon n="trash" size={14} /></button>))}
          {folders.length === 0 && newFolder === null && <div className="fr-hint">Lege Ordner an, um z. B. nach Reihen, Events oder Gebäuden zu sortieren.</div>}
          {newFolder !== null && (
            <div className="fr new"><Icon n="folder" size={16} />
              <input autoFocus value={newFolder} placeholder="Ordnername" maxLength={60} onChange={(e) => setNewFolder(e.target.value)} onBlur={createFolder}
                onKeyDown={(e) => { if (e.key === "Enter") createFolder(); if (e.key === "Escape") setNewFolder(null); }} />
            </div>
          )}
        </div>
        <button className="side-add" onClick={() => setNewFolder("")}><Icon n="plus" size={15} />Neuer Ordner</button>
      </aside>

      <section className="exp-main"
        onDragOver={(e) => { if (isFiles(e)) { e.preventDefault(); setDragFiles(true); } }}
        onDragLeave={(e) => { if (e.currentTarget === e.target) setDragFiles(false); }}
        onDrop={(e) => { if (isFiles(e)) { e.preventDefault(); setDragFiles(false); upload(e.dataTransfer.files); } }}>
        <div className="exp-bar">
          <div className="exp-title"><h2>{heading}</h2><span className="muted">{list.length} {list.length === 1 ? "Medium" : "Medien"}</span></div>
          <div className="exp-tools">
            <label className="search"><Icon n="search" size={16} /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Medien durchsuchen…" />{q && <button className="ibtn tiny" onClick={() => setQ("")} aria-label="Suche leeren"><Icon n="close" size={14} /></button>}</label>
            {!pick?.type && (
              <div className="seg">
                {([["all", "Alle"], ["image", "Bilder"], ["video", "Videos"]] as const).map(([v, l]) => <button key={v} className={type === v ? "on" : ""} onClick={() => setType(v)}>{l}</button>)}
              </div>
            )}
            <div className="seg icons">
              <button className={view === "grid" ? "on" : ""} title="Kachelansicht" aria-label="Kachelansicht" onClick={() => setView("grid")}><Icon n="grid" size={16} /></button>
              <button className={view === "list" ? "on" : ""} title="Listenansicht" aria-label="Listenansicht" onClick={() => setView("list")}><Icon n="list" size={16} /></button>
            </div>
            <button className="btn primary" onClick={() => fileRef.current?.click()}><Icon n="upload" size={16} />Hochladen</button>
            <input ref={fileRef} type="file" hidden multiple accept="image/jpeg,image/png,image/svg+xml,image/webp,image/heic,image/heif,.heic,.heif,.jpg,.jpeg,.png,.svg,.webp,video/mp4,video/quicktime,video/webm,video/x-msvideo,.mp4,.mov,.webm,.avi" onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />
          </div>
        </div>

        <div className="exp-scroll">
          {busy && <div className="busy"><span className="spin" />{busy}</div>}
          {list.length === 0 ? (
            <div className="empty-drop" onClick={() => fileRef.current?.click()}>
              <Icon n="upload" size={30} />
              <b>{q ? "Keine Treffer" : "Hier ist noch nichts"}</b>
              <span>{q ? "Andere Suche oder anderen Ordner probieren." : "Dateien hierher ziehen oder klicken – JPG, PNG, SVG, HEIF/HEIC, WEBP, MP4, MOV, WEBM, AVI" + (curFolder ? " (landen in „" + curFolder + "“)" : "")}</span>
            </div>
          ) : view === "grid" ? (
            <div className="m-grid">
              {list.map((m) => (
                <article key={m.id} className={"m-card" + (pick ? " pickable" : "")} draggable onDragStart={(e) => { e.dataTransfer.setData(DRAG, String(m.id)); e.dataTransfer.effectAllowed = "move"; }}
                  onClick={() => (pick ? choose(m) : openMedia(m))}>
                  <div className="m-thumb">
                    <MediaPreview m={m} />
                    <span className={"pill type " + (m.mime.startsWith("video") ? "vid" : "img")}>{m.mime.startsWith("video") ? "VIDEO" : "BILD"}</span>
                    {m.status && m.status !== "ready" ? <span className="pill-st"><StatusBadge m={m} /></span> : <span className="pill size">{fmtSize(m.size_bytes)}</span>}
                    {pick && <span className="pick-cta">Auswählen</span>}
                  </div>
                  <div className="m-meta">
                    <div className="m-name" title={m.filename}>{m.filename}</div>
                    <div className="m-sub">{m.status === "error" ? <span className="err-t" title={m.error_message || ""}>{m.error_message || "Konvertierung fehlgeschlagen"}</span> : null}{m.status === "error" ? "" : m.width ? m.width + "×" + m.height : m.mime.replace("video/", "").toUpperCase()}{m.folder && sel === ALL ? " · " + m.folder : ""}{m.used_in ? " · in " + m.used_in + (m.used_in === 1 ? " Slide" : " Slides") : ""}</div>
                  </div>
                  {!pick && renderActions(m)}
                </article>
              ))}
            </div>
          ) : (
            <div className="m-list">
              <div className="ml-head"><span /><span>Name</span><span>Typ</span><span>Größe</span><span>Ordner</span><span /></div>
              {list.map((m) => (
                <div key={m.id} className="ml-row" draggable onDragStart={(e) => { e.dataTransfer.setData(DRAG, String(m.id)); e.dataTransfer.effectAllowed = "move"; }} onClick={() => (pick ? choose(m) : openMedia(m))}>
                  <div className="ml-th"><MediaPreview m={m} /></div>
                  <div className="ml-name"><b title={m.filename}>{m.filename}</b><span className="muted">{[m.width ? m.width + "×" + m.height : m.mime.replace("video/", "").toUpperCase(), m.used_in ? "in " + m.used_in + (m.used_in === 1 ? " Slide" : " Slides") : ""].filter(Boolean).join(" · ")}</span></div>
                  <span><span className={"pill type " + (m.mime.startsWith("video") ? "vid" : "img")}>{m.mime.startsWith("video") ? "VIDEO" : "BILD"}</span></span>
                  <span className="muted">{m.status && m.status !== "ready" ? <StatusBadge m={m} /> : fmtSize(m.size_bytes)}</span>
                  <span className="muted">{m.folder || "–"}</span>
                  {pick ? <span className="btn sm primary-soft">Auswählen</span> : renderActions(m)}
                </div>
              ))}
            </div>
          )}
        </div>
        {dragFiles && <div className="drop-veil"><Icon n="upload" size={34} /><b>Loslassen zum Hochladen</b><span>in „{heading === "Alle Medien" || heading === "Ohne Ordner" ? "Ohne Ordner" : heading}“</span></div>}
      </section>

      {rename && <RenameModal m={rename} onClose={() => setRename(null)} onSave={async (name) => { try { await api.patchMedia(rename.id, { filename: name }); setRename(null); onChange(); } catch (e) { err(e); } }} />}
      {delM && <Confirm title="Medium löschen?" text={"„" + delM.filename + "“ wird endgültig entfernt." + (delM.used_in ? " Es wird noch in " + delM.used_in + " Slide(s) verwendet – entferne es dort zuerst." : "")} confirm="Löschen" onYes={() => removeMedia(delM)} onNo={() => setDelM(null)} />}
      {delF && <Confirm title="Ordner löschen?" text={"Der Ordner „" + delF + "“ wird gelöscht. Die Medien darin bleiben erhalten (unter „Ohne Ordner“)."} confirm="Ordner löschen" onYes={() => removeFolder(delF)} onNo={() => setDelF(null)} />}
      {light && (
        <Modal wide title={light.filename} onClose={() => setLight(null)}>
          <div className="lightbox"><MediaPreview m={light} controls className="contain" /></div>
          <p className="muted" style={{ marginTop: 10 }}>{light.mime} · {fmtSize(light.size_bytes)}{light.width ? " · " + light.width + "×" + light.height : ""}{light.folder ? " · " + light.folder : ""}</p>
        </Modal>
      )}
    </div>
  );
}

function RenameModal({ m, onClose, onSave }: { m: Media; onClose: () => void; onSave: (n: string) => void }) {
  const [v, setV] = useState(m.filename);
  return (
    <Modal title="Medium umbenennen" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Abbrechen</button><button className="btn primary" disabled={!v.trim()} onClick={() => onSave(v.trim())}>Speichern</button></>}>
      <label className="fld">Dateiname<input autoFocus value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === "Enter" && v.trim() && onSave(v.trim())} /></label>
    </Modal>
  );
}
