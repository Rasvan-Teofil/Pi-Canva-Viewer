import { useEffect, useState } from "react";
import { api, blobUrl, Device, Item, ItemType, Media, Schedule } from "./api";

const TYPES: { v: ItemType; l: string }[] = [
  { v: "image", l: "Bild" }, { v: "video", l: "Video" }, { v: "canva", l: "Canva" },
  { v: "web_embed", l: "Web-Embed" }, { v: "verse_board", l: "Vers-Dashboard" },
];
const defSched: Schedule = { tv_on: "07:30", tv_off: "21:00", days: "1-5", enabled: true };
const num = (v: string) => (v === "" ? null : Number(v));

export default function DeviceDetail({ id }: { id: string }) {
  const [dev, setDev] = useState<Device | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [sched, setSched] = useState<Schedule>(defSched);
  const [rot, setRot] = useState(true);
  const [navHide, setNavHide] = useState(3);
  const [media, setMedia] = useState<Media[]>([]);
  const [msg, setMsg] = useState<{ t: string; err?: boolean } | null>(null);
  const [shot, setShot] = useState<string | null>(null);
  const [newType, setNewType] = useState<ItemType>("canva");

  const flash = (t: string, err = false) => { setMsg({ t, err }); setTimeout(() => setMsg(null), 4000); };
  const loadShot = () => blobUrl("/api/devices/" + id + "/screenshot").then((u) => setShot((o) => { if (o) URL.revokeObjectURL(o); return u; })).catch(() => setShot(null));

  useEffect(() => {
    api.device(id).then(setDev).catch((e) => flash(e.message, true));
    api.config(id).then((c) => {
      setItems(c.items.map(({ id: _i, ...r }) => ({ ...r, options: r.options || {} })));
      setSched(c.schedule || defSched); setRot(c.rotation_enabled); setNavHide(c.nav_hide_s);
    }).catch((e) => flash(e.message, true));
    api.media().then(setMedia).catch(() => {});
    loadShot();
    const t = setInterval(() => api.device(id).then(setDev).catch(() => {}), 5000);
    return () => clearInterval(t);
  }, [id]);

  const upd = (i: number, p: Partial<Item>) => setItems((a) => a.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const opt = (i: number, k: string, v: number | null) => setItems((a) => a.map((x, j) => {
    if (j !== i) return x; const o = { ...x.options }; if (v === null) delete o[k]; else o[k] = v; return { ...x, options: o };
  }));
  const move = (i: number, d: number) => setItems((a) => { const b = [...a]; const j = i + d; if (j < 0 || j >= b.length) return a; [b[i], b[j]] = [b[j], b[i]]; return b; });
  const add = () => setItems((a) => [...a, { type: newType, label: TYPES.find((t) => t.v === newType)!.l, media_id: null, url: null, duration_s: newType === "video" ? null : 30, options: {}, enabled: true }]);

  const save = async () => {
    try {
      const r = await api.saveConfig(id, { items, schedule: sched, nav_hide_s: navHide, rotation_enabled: rot });
      flash(r.pushed ? "Gespeichert & an Pi gepusht" : "Gespeichert (Pi offline/nicht freigeschaltet – wird beim Verbinden übernommen)");
    } catch (e) { flash((e as Error).message, true); }
  };
  const cmd = async (action: string, args: Record<string, unknown> = {}) => {
    try { await api.command(id, action, args); flash("Befehl gesendet: " + action); if (action === "screenshot") setTimeout(loadShot, 3000); }
    catch (e) { flash((e as Error).message, true); }
  };

  if (!dev) return <p className="muted">Lade …</p>;
  return (
    <section>
      <a href="#/" className="muted">← Geräte</a>
      <div className="row between wrap">
        <h1>{dev.name || dev.id}</h1>
        <div className="row">
          <span className={"badge " + (dev.online ? "ok" : "off")}>{dev.online ? "Online" : "Offline"}</span>
          <span className={"badge " + dev.status}>{dev.status}</span>
          {dev.status !== "approved" && <button className="primary" onClick={() => api.patch(id, { status: "approved" }).then(setDev).catch((e) => flash(e.message, true))}>Freischalten</button>}
        </div>
      </div>
      {msg && <div className={"toast " + (msg.err ? "err" : "")}>{msg.t}</div>}

      <div className="cols">
        <div>
          <div className="card">
            <div className="row between"><h2>Playlist</h2>
              <div className="row"><select value={newType} onChange={(e) => setNewType(e.target.value as ItemType)}>{TYPES.map((t) => <option key={t.v} value={t.v}>{t.l}</option>)}</select><button onClick={add}>+ Hinzufügen</button></div>
            </div>
            {items.length === 0 && <p className="muted">Keine Items.</p>}
            {items.map((it, i) => (
              <div className={"item " + (it.enabled ? "" : "disabled")} key={i}>
                <div className="row between">
                  <div className="row"><span className="tag">{i + 1}. {TYPES.find((t) => t.v === it.type)?.l}</span>
                    <input value={it.label} onChange={(e) => upd(i, { label: e.target.value })} placeholder="Label" /></div>
                  <div className="row">
                    <button className="icon" onClick={() => move(i, -1)} disabled={i === 0}>↑</button>
                    <button className="icon" onClick={() => move(i, 1)} disabled={i === items.length - 1}>↓</button>
                    <label className="chk"><input type="checkbox" checked={it.enabled} onChange={(e) => upd(i, { enabled: e.target.checked })} />aktiv</label>
                    <button className="icon danger" onClick={() => setItems((a) => a.filter((_, j) => j !== i))}>✕</button>
                    <button className="icon" title="Jetzt anzeigen" onClick={() => cmd("goto", { index: i })}>▶</button>
                  </div>
                </div>
                <div className="fields">
                  {(it.type === "image" || it.type === "video") && (
                    <label>Medium<select value={it.media_id ?? ""} onChange={(e) => upd(i, { media_id: num(e.target.value) })}>
                      <option value="">– wählen –</option>
                      {media.filter((m) => m.mime.startsWith(it.type)).map((m) => <option key={m.id} value={m.id}>{m.filename}</option>)}
                    </select></label>
                  )}
                  {(it.type === "canva" || it.type === "web_embed") && (
                    <label className="grow">URL<input value={it.url ?? ""} onChange={(e) => upd(i, { url: e.target.value || null })} placeholder="https://…" /></label>
                  )}
                  <label>Dauer (s)<input type="number" min={1} value={it.duration_s ?? ""} onChange={(e) => upd(i, { duration_s: num(e.target.value) })} placeholder={it.type === "video" ? "Videolänge" : ""} /></label>
                  {it.type === "web_embed" && <>
                    <label>Zoom<input type="number" step={0.1} min={0.3} value={(it.options.zoom as number) ?? ""} onChange={(e) => opt(i, "zoom", num(e.target.value))} placeholder="1.0" /></label>
                    <label>Reload (min)<input type="number" min={0} value={(it.options.reload_minutes as number) ?? ""} onChange={(e) => opt(i, "reload_minutes", num(e.target.value))} /></label>
                  </>}
                </div>
              </div>
            ))}
          </div>

          <div className="card">
            <h2>Screen-Optionen</h2>
            <div className="fields">
              <label className="chk"><input type="checkbox" checked={rot} onChange={(e) => setRot(e.target.checked)} />Auto-Rotation</label>
              <label>Navigation ausblenden nach (s)<input type="number" min={0} max={3600} value={navHide} onChange={(e) => setNavHide(Number(e.target.value))} /></label>
            </div>
            <h2>TV-Zeitplan (HDMI-CEC)</h2>
            <div className="fields">
              <label className="chk"><input type="checkbox" checked={sched.enabled} onChange={(e) => setSched({ ...sched, enabled: e.target.checked })} />aktiv</label>
              <label>An<input type="time" value={sched.tv_on} onChange={(e) => setSched({ ...sched, tv_on: e.target.value })} /></label>
              <label>Aus<input type="time" value={sched.tv_off} onChange={(e) => setSched({ ...sched, tv_off: e.target.value })} /></label>
              <label>Wochentage<input value={sched.days} onChange={(e) => setSched({ ...sched, days: e.target.value })} placeholder="1-5 (Mo=1)" /></label>
            </div>
          </div>
          <button className="primary big" onClick={save}>Speichern</button>
        </div>

        <div>
          <div className="card">
            <h2>Live-Steuerung</h2>
            <div className="row wrap">
              <button onClick={() => cmd("tv_on")}>TV an</button>
              <button onClick={() => cmd("tv_off")}>TV aus</button>
              <button onClick={() => cmd("reload")}>Reload</button>
              <button onClick={() => cmd("screenshot")}>Screenshot</button>
              <button className="danger" onClick={() => confirm("Pi neu starten?") && cmd("reboot")}>Reboot</button>
            </div>
            <p className="muted">View: {dev.current_view || "–"} · TV: {dev.tv || "–"} · Agent: {dev.agent_version || "–"}</p>
          </div>
          <div className="card">
            <div className="row between"><h2>Vorschau</h2><button onClick={() => cmd("screenshot")}>Aktualisieren</button></div>
            {shot ? <img className="shot" src={shot} alt="Screenshot" /> : <p className="muted">Kein Screenshot vorhanden.</p>}
          </div>
        </div>
      </div>
    </section>
  );
}
