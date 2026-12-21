import { useEffect, useState } from "react";
import { api, ApiError, blobUrl, fmtSize, Media } from "./api";

function Thumb({ m }: { m: Media }) {
  const [u, setU] = useState<string | null>(null);
  useEffect(() => { let url = ""; blobUrl(m.url).then((x) => { url = x; setU(x); }).catch(() => {}); return () => { if (url) URL.revokeObjectURL(url); }; }, [m.url]);
  if (!u) return <div className="thumb" />;
  return m.mime.startsWith("video") ? <video className="thumb" src={u} muted controls preload="metadata" /> : <img className="thumb" src={u} alt={m.filename} />;
}

export default function MediaLibrary() {
  const [list, setList] = useState<Media[]>([]);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [drag, setDrag] = useState(false);
  const load = () => api.media().then(setList).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);

  const upload = async (files: FileList | null) => {
    if (!files) return; setErr("");
    for (const f of Array.from(files)) {
      setBusy("Lade hoch: " + f.name);
      try { await api.upload(f); } catch (e) { setErr(f.name + ": " + (e as Error).message); }
    }
    setBusy(""); load();
  };
  const del = async (m: Media) => {
    if (!confirm(m.filename + " löschen?")) return;
    try { await api.delMedia(m.id); load(); }
    catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const d = (e.data as { detail?: { devices?: string[] } })?.detail;
        setErr("„" + m.filename + "“ wird noch in Playlists verwendet" + (d?.devices?.length ? " (Geräte: " + d.devices.join(", ") + ")" : "") + ". Erst dort entfernen.");
      } else setErr((e as Error).message);
    }
  };

  return (
    <section>
      <h1>Mediathek</h1>
      <label className={"drop " + (drag ? "over" : "")}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files); }}>
        <input type="file" multiple hidden accept=".jpg,.jpeg,.png,.webp,.mp4,.webm,image/jpeg,image/png,image/webp,video/mp4,video/webm" onChange={(e) => { upload(e.target.files); e.target.value = ""; }} />
        {busy || "Dateien hierher ziehen oder klicken (JPG, PNG, WebP, MP4, WebM)"}
      </label>
      {err && <p className="err">{err}</p>}
      <div className="grid media">
        {list.map((m) => (
          <div className="card" key={m.id}>
            <Thumb m={m} />
            <div className="title small" title={m.filename}>{m.filename}</div>
            <p className="muted">{m.mime} · {fmtSize(m.size_bytes)}{m.width ? " · " + m.width + "×" + m.height : ""}{m.used_in ? " · in " + m.used_in + " Playlist(s)" : ""}</p>
            <button className="danger" onClick={() => del(m)}>Löschen</button>
          </div>
        ))}
      </div>
      {list.length === 0 && <p className="muted">Noch keine Medien.</p>}
    </section>
  );
}
