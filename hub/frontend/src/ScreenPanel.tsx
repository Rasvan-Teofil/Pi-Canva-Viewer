import { useCallback, useEffect, useMemo, useState } from "react";
import { api, fmtDur, fmtTime, type ContentSchedule, type Device, type Folder, type Item, type ItemIn, type ItemType, type Media, type Playlist, type Schedule } from "./api";
import { RoomContentSchedules } from "./ContentSchedulesPanel";
import { Icon } from "./icons";
import MediaExplorer from "./MediaExplorer";
import { Confirm, DAYS, daysLabel, fmtDays, Modal, parseDays, SlideThumb, Switch, TYPE_META, useScreenshot } from "./ui";

export type Draft = Omit<Item, "id"> & { k: number };
let kseq = 1;
const toDraft = (it: Item): Draft => ({ k: kseq++, type: it.type, label: it.label, media_id: it.media_id, url: it.url, duration_s: it.duration_s, options: it.options || {}, enabled: it.enabled, media: it.media ?? null });
const strip = ({ k: _k, media: _m, ...r }: Draft): ItemIn => r;
const defSched: Schedule = { tv_on: "07:30", tv_off: "21:00", days: "1-5", enabled: true };
const serial = (items: Draft[], s: Schedule) => JSON.stringify([items.map(strip), s]);
const num = (v: string) => (v === "" ? null : Number(v));
const itemDur = (it: Draft) => it.duration_s ?? it.media?.duration_s ?? 0;
const stem = (n: string) => n.replace(/\.[^.]+$/, "");

type Props = {
  dev: Device; media: Media[]; folders: Folder[]; devices: Device[];
  playlists: Playlist[]; contentSchedules: ContentSchedule[];
  tab: "playlist" | "content_schedule" | "schedule"; setTab: (t: "playlist" | "content_schedule" | "schedule") => void;
  refresh: () => void; refreshPlaylists: () => void; refreshSchedules: () => void; refreshMedia: () => void;
  toast: (t: string, err?: boolean) => void; onDeleted: () => void;
  onAddToScreen: (m: Media, deviceId: string) => Promise<void>;
};

export default function ScreenPanel(p: Props) {
  const { dev, media, playlists, toast, refresh, refreshPlaylists, refreshSchedules } = p;
  const [items, setItems] = useState<Draft[]>([]);
  const [sched, setSched] = useState<Schedule>(defSched);
  const [base, setBase] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [sel, setSel] = useState(0);
  const [insp, setInsp] = useState<"slide" | "live">("slide");
  const [shotV, setShotV] = useState(0);
  const [addOpen, setAddOpen] = useState(false);
  const [cfgOpen, setCfgOpen] = useState(false);
  const [pickFor, setPickFor] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);

  const loadConfig = useCallback(() => {
    let alive = true; setLoaded(false);
    const loadDefault = dev.default_playlist_id
      ? Promise.all([api.playlist(dev.default_playlist_id), api.config(dev.id)]).then(([pl, c]) => ({ items: pl.items, schedule: c.schedule }))
      : api.config(dev.id).then((c) => ({ items: c.items, schedule: c.schedule }));
    loadDefault.then(({ items: rawItems, schedule }) => {
      if (!alive) return;
      const it = rawItems.map(toDraft); const s = schedule || defSched;
      setItems(it); setSched(s); setBase(serial(it, s)); setSel(0); setLoaded(true);
    }).catch((e) => toast(e.message, true));
    return () => { alive = false; };
  }, [dev.id, dev.default_playlist_id, toast]);

  useEffect(() => loadConfig(), [loadConfig]);

  const dirty = loaded && serial(items, sched) !== base;
  const cur = items[Math.min(sel, items.length - 1)] as Draft | undefined;
  const curIdx = cur ? Math.min(sel, items.length - 1) : -1;
  const total = useMemo(() => items.filter((i) => i.enabled).reduce((a, i) => a + itemDur(i), 0), [items]);
  const defaultPl = useMemo(() => playlists.find((pl) => pl.id === dev.default_playlist_id) || null, [playlists, dev.default_playlist_id]);
  const sharedCount = defaultPl?.assigned_devices.length ?? 0;

  const upd = (i: number, patch: Partial<Draft>) => setItems((a) => a.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const setOpt = (i: number, k: string, v: number | boolean | null) => setItems((a) => a.map((x, j) => { if (j !== i) return x; const o = { ...x.options }; if (v === null) delete o[k]; else o[k] = v; return { ...x, options: o }; }));
  const move = (i: number, d: number) => { const j = i + d; if (j < 0 || j >= items.length) return; setItems((a) => { const b = [...a]; [b[i], b[j]] = [b[j], b[i]]; return b; }); setSel(j); };
  const remove = (i: number) => { setItems((a) => a.filter((_, j) => j !== i)); setSel((s) => Math.max(0, Math.min(s, items.length - 2))); };
  const addItem = (d: Omit<Draft, "k">) => { setItems((a) => [...a, { ...d, k: kseq++ }]); setSel(items.length); setInsp("slide"); setAddOpen(false); p.setTab("playlist"); };

  const save = useCallback(async () => {
    setSaving(true);
    try {
      const r = await api.saveConfig(dev.id, { items: items.map(strip), schedule: sched, nav_hide_s: dev.nav_hide_s, rotation_enabled: dev.rotation_enabled });
      const latestItems = dev.default_playlist_id ? (await api.playlist(dev.default_playlist_id)).items : r.items;
      const it = latestItems.map(toDraft); const s = r.schedule || sched;
      setItems(it); setSched(s); setBase(serial(it, s));
      toast(r.pushed ? "Gespeichert & an Screen gesendet" : "Gespeichert (Screen offline – holt sich Update beim Start)");
      refresh(); refreshPlaylists();
    } catch (e) { toast((e as Error).message, true); }
    finally { setSaving(false); }
  }, [dev.id, dev.default_playlist_id, dev.nav_hide_s, dev.rotation_enabled, items, sched, refresh, refreshPlaylists, toast]);

  const switchDefaultPlaylist = async (val: string) => {
    try {
      const pid = val ? Number(val) : null;
      await api.patch(dev.id, { default_playlist_id: pid });
      toast("Standard-Playlist aktualisiert");
      refresh(); refreshPlaylists();
    } catch (e) { toast((e as Error).message, true); }
  };

  const cmd = async (action: string, args: Record<string, unknown>, ok: string) => {
    try {
      await api.command(dev.id, action, args);
      toast(ok);
      if (action === "screenshot") setTimeout(() => setShotV((v) => v + 1), 2500);
    } catch (e) { toast((e as Error).message, true); }
  };

  if (dev.status !== "approved") {
    const pending = dev.status === "pending";
    return (
      <main className="sc-main span2">
        <div className="callout">
          <Icon n="monitor" size={34} />
          <h2>{dev.name || "Neuer Screen"}</h2>
          <p className="muted">{pending ? "Dieser Screen wartet auf Freigabe." : "Dieser Screen ist deaktiviert."}</p>
          <div className="row"><button className="btn primary" onClick={() => api.patch(dev.id, { status: "approved" }).then(() => { toast("Screen freigegeben"); refresh(); }).catch((e) => toast(e.message, true))}>{pending ? "Freigeben" : "Aktivieren"}</button>
            <button className="ibtn" title="Einstellungen" onClick={() => setCfgOpen(true)}><Icon n="gear" /></button></div>
        </div>
        {cfgOpen && <ScreenSettings dev={dev} onClose={() => setCfgOpen(false)} refresh={refresh} toast={toast} onDeleted={p.onDeleted} />}
      </main>
    );
  }

  const off = !dev.online;
  return (
    <>
      <main className="sc-main">
        <header className="sc-head">
          <div className="sc-title">
            <h1>{dev.name || "Screen"}</h1>
            {dev.room && dev.room !== dev.name && <span className="pill room">{dev.room}</span>}
            <span className={"badge " + (dev.online ? "ok" : "off")}><i />{dev.online ? "Online" : "Offline"}</span>
            {dev.active_schedule_label && <span className="pill active-sched"><Icon n="clock" size={11} />Zeitplan aktiv: {dev.active_schedule_label}</span>}
          </div>
          <div className="sc-actions">
            <button className="ibtn" title="TV einschalten" aria-label="TV einschalten" disabled={off} onClick={() => cmd("tv_on", {}, "TV wird eingeschaltet")}><Icon n="tvon" /></button>
            <button className="ibtn" title="TV ausschalten" aria-label="TV ausschalten" disabled={off} onClick={() => cmd("tv_off", {}, "TV wird ausgeschaltet")}><Icon n="tvoff" /></button>
            <button className="ibtn" title="Screen neu laden" aria-label="Screen neu laden" disabled={off} onClick={() => cmd("reload", {}, "Screen lädt neu")}><Icon n="refresh" /></button>
            <button className="ibtn" title="Einstellungen" aria-label="Einstellungen" onClick={() => setCfgOpen(true)}><Icon n="gear" /></button>
            <span className="vsep" />
            {dirty && <button className="btn" onClick={save} disabled={saving}>{saving ? "Speichere…" : "Änderungen speichern"}</button>}
            <button className="btn primary" onClick={() => setAddOpen(true)}><Icon n="plus" size={16} />Slide hinzufügen</button>
          </div>
        </header>

        <div className="subbar">
          <div className="seg">
            <button className={p.tab === "playlist" ? "on" : ""} onClick={() => p.setTab("playlist")}>Playlist</button>
            <button className={p.tab === "content_schedule" ? "on" : ""} onClick={() => p.setTab("content_schedule")}>
              Content-Zeitpläne{dev.content_schedule_count > 0 ? " (" + dev.content_schedule_count + ")" : ""}
            </button>
            <button className={p.tab === "schedule" ? "on" : ""} onClick={() => p.setTab("schedule")}>TV Ein/Aus</button>
          </div>
          <select className="pl-sel" aria-label="Standard-Playlist" value={dev.default_playlist_id ?? ""} onChange={(e) => switchDefaultPlaylist(e.target.value)}>
            <option value="">Standard-Playlist wählen…</option>
            {playlists.map((pl) => <option key={pl.id} value={pl.id}>{pl.name}</option>)}
          </select>
          {sharedCount > 1 && <span className="chip"><Icon n="layers" size={13} />Geteilt auf {sharedCount} Screens</span>}
          <span className="chip"><Icon n="clock" size={14} />Loop {total ? fmtDur(total) : "–"}</span>
          {dirty && <span className="chip warn">Ungespeichert</span>}
        </div>

        {p.tab === "content_schedule" ? (
          <RoomContentSchedules
            dev={dev} devices={p.devices} playlists={playlists} schedules={p.contentSchedules}
            onChanged={() => { refreshSchedules(); refresh(); }} toast={toast}
          />
        ) : p.tab === "schedule" ? (
          <SchedulePanel sched={sched} setSched={setSched} />
        ) : !loaded ? <div className="muted pad">Lade …</div> : items.length === 0 ? (
          <div className="empty-drop big" onClick={() => setAddOpen(true)}>
            <Icon n="screenplus" size={34} /><b>Noch keine Slides</b><span>Klicke auf „Slide hinzufügen“, um ein Bild, Video, Board oder eine Webseite einzufügen.</span>
          </div>
        ) : (
          <div className="ptable">
            <div className="pt-head"><span>#</span><span>Vorschau</span><span>Name</span><span>Dauer</span><span>Typ</span><span>Aktiv</span><span /></div>
            {items.map((it, i) => (
              <div key={it.k} className={"pt-row" + (i === curIdx ? " on" : "") + (it.enabled ? "" : " off")} onClick={() => { setSel(i); setInsp("slide"); }}>
                <span className="pt-n">{i + 1}</span>
                <div className="pt-th"><SlideThumb it={it} media={media} /></div>
                <div className="pt-name"><b>{it.label || TYPE_META[it.type].label}</b><span className="muted">{it.type === "image" || it.type === "video" ? it.media?.filename ?? "Kein Medium gewählt" : it.url ? it.url.replace(/^https?:\/\/(www\.)?/, "") : TYPE_META[it.type].desc}</span></div>
                <span className="pt-dur">{itemDur(it) ? fmtDur(itemDur(it)) : "–"}</span>
                <span><span className={"pill t-" + it.type}>{TYPE_META[it.type].pill}</span></span>
                <span><Switch on={it.enabled} label="Aktiv" onChange={(v) => upd(i, { enabled: v })} /></span>
                <span className="pt-act" onClick={(e) => e.stopPropagation()}>
                  <button className="ibtn tiny" title="Nach oben" aria-label="Nach oben" disabled={i === 0} onClick={() => move(i, -1)}><Icon n="up" size={16} /></button>
                  <button className="ibtn tiny" title="Nach unten" aria-label="Nach unten" disabled={i === items.length - 1} onClick={() => move(i, 1)}><Icon n="down" size={16} /></button>
                  <button className="ibtn tiny danger" title="Entfernen" aria-label="Entfernen" onClick={() => remove(i)}><Icon n="trash" size={16} /></button>
                </span>
              </div>
            ))}
          </div>
        )}
      </main>

      <aside className="inspector">
        <div className="insp-tabs">
          <button className={insp === "slide" ? "on" : ""} onClick={() => setInsp("slide")}>Slide</button>
          <button className={insp === "live" ? "on" : ""} onClick={() => setInsp("live")}>Live-Screen</button>
        </div>
        {insp === "live" ? (
          <LiveView dev={dev} v={shotV} onRefresh={() => cmd("screenshot", {}, "Live-Bild wird aktualisiert …")} />
        ) : cur ? (
          <>
            <div className="prev"><SlideThumb it={cur} big controls media={media} /></div>
            <div className="prev-nav">
              <button className="btn sm" disabled={curIdx <= 0} onClick={() => setSel(curIdx - 1)}><Icon n="left" size={15} />Vorherige</button>
              <span className="muted">{curIdx + 1} / {items.length}</span>
              <button className="btn sm" disabled={curIdx >= items.length - 1} onClick={() => setSel(curIdx + 1)}>Nächste<Icon n="right" size={15} /></button>
            </div>
            <div className="insp-form">
              <label className="fld">Titel<input value={cur.label} onChange={(e) => upd(curIdx, { label: e.target.value })} placeholder={TYPE_META[cur.type].label} /></label>
              <label className="fld">Typ
                <select value={cur.type} onChange={(e) => { const t = e.target.value as ItemType; const was = TYPE_META[cur.type].label; upd(curIdx, { type: t, media_id: null, media: null, url: null, label: !cur.label || cur.label === was ? TYPE_META[t].label : cur.label, duration_s: t === "video" ? null : cur.duration_s ?? 30 }); }}>
                  {(Object.keys(TYPE_META) as ItemType[]).map((t) => <option key={t} value={t}>{TYPE_META[t].label}</option>)}
                </select>
              </label>
              {(cur.type === "image" || cur.type === "video") && (
                <div className="fld">Medium
                  <button className="media-pick" onClick={() => setPickFor(curIdx)}>
                    <span className="mp-th">{cur.media ? <SlideThumb it={cur} /> : <Icon n={cur.type} size={18} />}</span>
                    <span className="mp-n">{cur.media?.filename ?? "Aus Mediathek wählen …"}</span>
                    <span className="mp-c">{cur.media ? "Ändern" : "Wählen"}</span>
                  </button>
                </div>
              )}
              {(cur.type === "canva" || cur.type === "web_embed") && (
                <label className="fld">URL<input value={cur.url ?? ""} onChange={(e) => upd(curIdx, { url: e.target.value || null })} placeholder="https://…" /></label>
              )}
              <label className="fld">Dauer (Sek.)<input type="number" min={1} value={cur.duration_s ?? ""} onChange={(e) => upd(curIdx, { duration_s: num(e.target.value) })} placeholder={cur.type === "video" ? "Videolänge" : "30"} /></label>
              {cur.type === "web_embed" && (
                <>
                  <label className="fld">Zoom <b className="zoomv">{((cur.options.zoom as number) ?? 1).toFixed(1)}×</b>
                    <input type="range" min={0.3} max={3} step={0.1} value={(cur.options.zoom as number) ?? 1} onChange={(e) => setOpt(curIdx, "zoom", Number(e.target.value))} />
                  </label>
                  <label className="fld">Auto-Reload (Min., 0 = aus)<input type="number" min={0} value={(cur.options.reload_minutes as number) ?? ""} onChange={(e) => setOpt(curIdx, "reload_minutes", num(e.target.value))} /></label>
                </>
              )}
              {cur.type === "verse_board" && (
                <div className="fld inline"><span>YouVersion-Tagesbild als Hintergrund<small className="muted">Foto des Tages hinter Uhr &amp; Vers, sonst Schwarz</small></span>
                  <Switch on={cur.options.background_image === true} label="YouVersion-Tagesbild als Hintergrund" onChange={(v) => setOpt(curIdx, "background_image", v || null)} /></div>
              )}
              <div className="fld inline"><span>Aktiv</span><Switch on={cur.enabled} label="Aktiv" onChange={(v) => upd(curIdx, { enabled: v })} /></div>
            </div>
            <div className="insp-foot">
              <button className="btn primary block" disabled={saving || !dirty} onClick={save}>{saving ? "Speichere…" : dirty ? "Speichern" : "Gespeichert"}</button>
              <button className="btn block" disabled={dirty || off} title={dirty ? "Erst speichern" : ""} onClick={() => cmd("goto", { index: curIdx }, "Slide wird angezeigt")}><Icon n="play" size={13} />Jetzt auf Screen zeigen</button>
            </div>
          </>
        ) : (
          <div className="insp-empty muted">Wähle links einen Slide aus oder füge einen neuen hinzu.</div>
        )}
      </aside>

      {addOpen && <AddSlideModal media={media} folders={p.folders} devices={p.devices} onClose={() => setAddOpen(false)} onAdd={addItem} onChange={p.refreshMedia} toast={toast} />}
      {cfgOpen && <ScreenSettings dev={dev} onClose={() => setCfgOpen(false)} refresh={refresh} toast={toast} onDeleted={p.onDeleted} />}
      {pickFor !== null && items[pickFor] && (
        <Modal wide xl title={"Medium wählen – " + (items[pickFor].type === "video" ? "Videos" : "Bilder")} onClose={() => setPickFor(null)}>
          <MediaExplorer media={media} folders={p.folders} devices={p.devices} onChange={p.refreshMedia} toast={toast}
            pick={{ type: items[pickFor].type === "video" ? "video" : "image", onPick: (m) => { const i = pickFor; setPickFor(null); upd(i, { media_id: m.id, media: m, label: !items[i].label || items[i].label === TYPE_META[items[i].type].label ? stem(m.filename) : items[i].label, duration_s: items[i].type === "video" ? null : items[i].duration_s ?? 30 }); } }} />
        </Modal>
      )}
    </>
  );
}

function LiveView({ dev, v, onRefresh }: { dev: Device; v: number; onRefresh: () => void }) {
  const src = useScreenshot(dev.id, v);
  return (
    <>
      <div className="prev live">{src ? <img src={src} alt="Live-Bild" className="mp contain" /> : <div className="live-empty muted"><Icon n="camera" size={28} />Noch kein Live-Bild</div>}</div>
      <div className="prev-nav"><span className="muted">Letzter Screenshot vom TV</span>
        <button className="btn sm" disabled={!dev.online} onClick={onRefresh}><Icon n="refresh" size={15} />Aktualisieren</button></div>
      <div className="insp-form"><p className="muted small">Der Screen schickt auf Knopfdruck ein aktuelles Bild. Es erscheint nach ein paar Sekunden hier.</p></div>
    </>
  );
}

function SchedulePanel({ sched, setSched }: { sched: Schedule; setSched: (s: Schedule) => void }) {
  const set = parseDays(sched.days);
  const toggle = (d: number) => { const n = new Set(set); if (n.has(d)) n.delete(d); else n.add(d); if (n.size) setSched({ ...sched, days: fmtDays(n) }); };
  return (
    <div className="sched">
      <div className="card">
        <div className="card-h"><div><h3>TV automatisch ein- und ausschalten</h3><p className="muted">Über HDMI-CEC – der Fernseher geht zu diesen Zeiten an und aus.</p></div><Switch on={sched.enabled} label="Zeitplan aktiv" onChange={(v) => setSched({ ...sched, enabled: v })} /></div>
        <div className={"sched-body" + (sched.enabled ? "" : " dim")}>
          <div className="days">{DAYS.map((d, i) => <button key={d} className={"day" + (set.has(i + 1) ? " on" : "")} onClick={() => toggle(i + 1)}>{d}</button>)}</div>
          <div className="times">
            <label className="fld">TV an<input type="time" value={sched.tv_on} onChange={(e) => setSched({ ...sched, tv_on: e.target.value })} /></label>
            <label className="fld">TV aus<input type="time" value={sched.tv_off} onChange={(e) => setSched({ ...sched, tv_off: e.target.value })} /></label>
          </div>
          <p className="muted">{sched.enabled ? daysLabel(sched.days) + ": an um " + sched.tv_on + " Uhr, aus um " + sched.tv_off + " Uhr." : "Zeitplan ist aus – der TV wird nicht automatisch geschaltet."}</p>
        </div>
      </div>
    </div>
  );
}

export function AddSlideModal({ media, folders, devices, onClose, onAdd, onChange, toast }: { media: Media[]; folders: Folder[]; devices: Device[]; onClose: () => void; onAdd: (d: Omit<Draft, "k">) => void; onChange: () => void; toast: (t: string, err?: boolean) => void }) {
  const [t, setT] = useState<ItemType | null>(null);
  const [label, setLabel] = useState(""); const [url, setUrl] = useState(""); const [dur, setDur] = useState("30"); const [bgImg, setBgImg] = useState(false);
  const mk = (type: ItemType, extra: Partial<Draft> = {}): Omit<Draft, "k"> => ({ type, label: label || TYPE_META[type].label, media_id: null, media: null, url: null, duration_s: type === "video" ? null : Number(dur) || 30, options: {}, enabled: true, ...extra });
  return (
    <Modal wide xl title="Slide hinzufügen" onClose={onClose}>
      <div className="tiles">
        {(["verse_board", "canva", "image", "video", "web_embed"] as ItemType[]).map((k) => (
          <button key={k} className={"tile" + (t === k ? " on" : "")} onClick={() => { setT(k); setLabel(""); setUrl(""); }}>
            <span className="tile-i"><Icon n={TYPE_META[k].icon} size={24} /></span><b>{TYPE_META[k].label}</b><span>{TYPE_META[k].desc}</span>
          </button>
        ))}
      </div>
      {t === null && <p className="muted center pad">Wähle oben, was der Screen zeigen soll.</p>}
      {t === "verse_board" && (
        <div className="add-form"><p className="muted">Zeigt Uhrzeit, Datum und den aktuellen Tagesvers im ICF-Design.</p>
          <div className="fld inline"><span>YouVersion-Tagesbild als Hintergrund</span><Switch on={bgImg} label="YouVersion-Tagesbild als Hintergrund" onChange={setBgImg} /></div>
          <button className="btn primary" onClick={() => onAdd(mk("verse_board", { label: "Board", options: bgImg ? { background_image: true } : {} }))}><Icon n="plus" size={16} />Board hinzufügen</button></div>
      )}
      {(t === "canva" || t === "web_embed") && (
        <div className="add-form">
          <label className="fld">{t === "canva" ? "Canva-Link" : "Webadresse"}<input autoFocus value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://…" /></label>
          <div className="grid2">
            <label className="fld">Titel<input value={label} onChange={(e) => setLabel(e.target.value)} placeholder={TYPE_META[t].label} /></label>
            <label className="fld">Dauer (Sek.)<input type="number" min={1} value={dur} onChange={(e) => setDur(e.target.value)} /></label>
          </div>
          <button className="btn primary" disabled={!/^https?:\/\//i.test(url.trim())} onClick={() => onAdd(mk(t, { url: url.trim() }))}><Icon n="plus" size={16} />Hinzufügen</button>
        </div>
      )}
      {(t === "image" || t === "video") && (
        <div className="add-pick">
          <MediaExplorer key={t} media={media} folders={folders} devices={devices} onChange={onChange} toast={toast}
            pick={{ type: t, onPick: (m) => onAdd(mk(t, { media_id: m.id, media: m, label: stem(m.filename) })) }} />
        </div>
      )}
    </Modal>
  );
}

export function ScreenSettings({ dev, onClose, refresh, toast, onDeleted }: { dev: Device; onClose: () => void; refresh: () => void; toast: (t: string, err?: boolean) => void; onDeleted: () => void }) {
  const [name, setName] = useState(dev.name || ""); const [room, setRoom] = useState(dev.room || "");
  const [rot, setRot] = useState(dev.rotation_enabled); const [nav, setNav] = useState(dev.nav_hide_s);
  const [del, setDel] = useState(false);
  const save = async () => {
    try { await api.patch(dev.id, { name: name.trim() || dev.name, room: room.trim(), rotation_enabled: rot, nav_hide_s: nav }); toast("Einstellungen gespeichert"); refresh(); onClose(); }
    catch (e) { toast((e as Error).message, true); }
  };
  const status = async (s: "approved" | "disabled") => { try { await api.patch(dev.id, { status: s }); toast(s === "approved" ? "Screen aktiviert" : "Screen deaktiviert"); refresh(); onClose(); } catch (e) { toast((e as Error).message, true); } };
  return (
    <Modal title={<><Icon n="gear" size={18} />Screen-Einstellungen</>} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Abbrechen</button><button className="btn primary" onClick={save}>Speichern</button></>}>
      <div className="stack">
        <div className="grid2">
          <label className="fld">Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="fld">Raum<input value={room} onChange={(e) => setRoom(e.target.value)} placeholder="z. B. Church Space" /></label>
        </div>
        <div className="fld inline"><span>Automatisch durchwechseln<small className="muted">Slides laufen als Loop</small></span><Switch on={rot} label="Auto-Rotation" onChange={setRot} /></div>
        <label className="fld">Navigation ausblenden nach (Sek.)<input type="number" min={0} max={3600} value={nav} onChange={(e) => setNav(Number(e.target.value))} /></label>
        <div className="danger-zone">
          {dev.status === "approved" ? <button className="btn" onClick={() => status("disabled")}>Screen deaktivieren</button> : <button className="btn" onClick={() => status("approved")}>Screen aktivieren</button>}
          <button className="btn danger" onClick={() => setDel(true)}><Icon n="trash" size={15} />Screen löschen</button>
        </div>
        <details className="tech">
          <summary>Technische Details</summary>
          <dl>
            <dt>Geräte-ID</dt><dd className="mono">{dev.id}</dd>
            <dt>IP-Adresse</dt><dd className="mono">{dev.ip || "–"}</dd>
            <dt>Letzter Heartbeat</dt><dd>{fmtTime(dev.last_seen)}</dd>
            <dt>Agent-Version</dt><dd>{dev.agent_version || "–"}</dd>
            <dt>Config-Version</dt><dd>{dev.config_version}</dd>
            <dt>Aktuelle Ansicht</dt><dd>{dev.current_view || "–"}</dd>
            <dt>Status</dt><dd>{dev.status}</dd>
          </dl>
        </details>
      </div>
      {del && <Confirm title="Screen löschen?" text={"„" + (dev.name || "Screen") + "“ wird mit allen Slides entfernt. Der Pi muss danach neu freigegeben werden."} confirm="Endgültig löschen" onNo={() => setDel(false)} onYes={async () => { try { await api.remove(dev.id); toast("Screen gelöscht"); onDeleted(); onClose(); } catch (e) { toast((e as Error).message, true); } }} />}
    </Modal>
  );
}
