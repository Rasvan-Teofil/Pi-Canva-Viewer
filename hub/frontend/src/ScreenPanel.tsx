import { useCallback, useEffect, useMemo, useState } from "react";
import { api, fmtDur, fmtTime, type ContentSchedule, type Device, type Folder, type Item, type ItemType, type Media, type Playlist, type PlaylistDetail, type Schedule } from "./api";
import { RoomContentSchedules } from "./ContentSchedulesPanel";
import { Icon } from "./icons";
import MediaExplorer from "./MediaExplorer";
import { LOCATION_OPTIONS } from "./locations";
import { Confirm, DAYS, daysLabel, fmtDays, Modal, parseDays, SlideThumb, Switch, TYPE_META, useScreenshot } from "./ui";

export type Draft = Omit<Item, "id"> & { k: number };
const defSched: Schedule = { tv_on: "07:30", tv_off: "21:00", days: "1-5", enabled: true };
const itemDur = (it: Item) => it.duration_s ?? it.media?.duration_s ?? 0;
const stem = (n: string) => n.replace(/\.[^.]+$/, "");

type Props = {
  dev: Device; media: Media[]; folders: Folder[]; devices: Device[];
  playlists: Playlist[]; contentSchedules: ContentSchedule[];
  tab: "playlist" | "content_schedule" | "schedule"; setTab: (t: "playlist" | "content_schedule" | "schedule") => void;
  nav: (h: string) => void;
  refresh: () => void; refreshPlaylists: () => void; refreshSchedules: () => void; refreshMedia: () => void;
  toast: (t: string, err?: boolean) => void; onDeleted: () => void;
  onAddToScreen: (m: Media, deviceId: string) => Promise<void>;
};

export default function ScreenPanel(p: Props) {
  const { dev, media, playlists, contentSchedules, toast, refresh, refreshPlaylists, refreshSchedules, nav } = p;
  const [sched, setSched] = useState<Schedule>(defSched);
  const [schedBase, setSchedBase] = useState("");
  const [activePl, setActivePl] = useState<PlaylistDetail | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [shotV, setShotV] = useState(0);
  const [cfgOpen, setCfgOpen] = useState(false);
  const [savingSched, setSavingSched] = useState(false);

  const effectivePlId = dev.active_playlist_id ?? dev.default_playlist_id;

  useEffect(() => {
    let alive = true;
    setLoaded(false);
    Promise.all([
      api.config(dev.id),
      effectivePlId ? api.playlist(effectivePlId).catch(() => null) : Promise.resolve(null),
    ]).then(([c, pl]) => {
      if (!alive) return;
      const s = c.schedule || defSched;
      setSched(s);
      setSchedBase(JSON.stringify(s));
      setActivePl(pl);
      setLoaded(true);
    }).catch((e) => toast(e.message, true));
    return () => { alive = false; };
  }, [dev.id, effectivePlId, dev.config_version, toast]);

  const schedDirty = loaded && JSON.stringify(sched) !== schedBase;
  const activeRule = useMemo(
    () => (dev.active_schedule_id ? contentSchedules.find((s) => s.id === dev.active_schedule_id) || null : null),
    [contentSchedules, dev.active_schedule_id],
  );
  const total = useMemo(
    () => (activePl?.items || []).filter((i) => i.enabled).reduce((a, i) => a + itemDur(i), 0),
    [activePl],
  );

  const saveTvSchedule = useCallback(async () => {
    setSavingSched(true);
    try {
      const c = await api.config(dev.id);
      const items = c.items.map(({ id: _i, media: _m, ...r }) => ({ ...r, options: r.options || {} }));
      const r = await api.saveConfig(dev.id, { items, schedule: sched, nav_hide_s: dev.nav_hide_s, rotation_enabled: dev.rotation_enabled });
      const s = r.schedule || sched;
      setSched(s); setSchedBase(JSON.stringify(s));
      toast(r.pushed ? "TV-Zeitplan gespeichert & gesendet" : "TV-Zeitplan gespeichert");
      refresh();
    } catch (e) { toast((e as Error).message, true); }
    finally { setSavingSched(false); }
  }, [dev.id, dev.nav_hide_s, dev.rotation_enabled, sched, refresh, toast]);

  const switchDefaultPlaylist = async (val: string) => {
    try {
      const pid = val ? Number(val) : null;
      await api.patch(dev.id, { default_playlist_id: pid });
      toast("Standard-Playlist aktualisiert");
      refresh(); refreshPlaylists();
    } catch (e) { toast((e as Error).message, true); }
  };

  const toggleRotation = async (on: boolean) => {
    try {
      await api.patch(dev.id, { rotation_enabled: on });
      toast(on ? "Auto-Rotation aktiviert" : "Auto-Rotation pausiert");
      refresh();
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
          <div className="row">
            <button className="btn primary" onClick={() => api.patch(dev.id, { status: "approved" }).then(() => { toast("Screen freigegeben"); refresh(); }).catch((e) => toast(e.message, true))}>{pending ? "Freigeben" : "Aktivieren"}</button>
            <button className="ibtn" title="Einstellungen" onClick={() => setCfgOpen(true)}><Icon n="gear" /></button>
          </div>
        </div>
        {cfgOpen && <ScreenSettings dev={dev} onClose={() => setCfgOpen(false)} refresh={refresh} toast={toast} onDeleted={p.onDeleted} />}
      </main>
    );
  }

  const off = !dev.online;
  const enabledSlides = (activePl?.items || []).filter((i) => i.enabled);
  const shot = useScreenshot(dev.id, dev.has_screenshot ? shotV + dev.config_version : -1);

  return (
    <main className="sc-main">
      <header className="sc-head">
        <div className="sc-title">
          <h1>{dev.name || "Screen"}</h1>
          {dev.location && <span className="pill loc">{dev.location}</span>}
          {dev.room && dev.room !== dev.name && dev.room !== dev.location && <span className="pill room">{dev.room}</span>}
          <span className={"badge " + (dev.online ? "ok" : "off")}><i />{dev.online ? "Online" : "Offline"}</span>
          {dev.active_schedule_label && (
            <span className="pill active-sched"><Icon n="clock" size={11} />Zeitplan aktiv: {dev.active_schedule_label}</span>
          )}
        </div>
        <div className="sc-actions">
          <button className="btn sm" disabled={off} onClick={() => cmd("tv_on", {}, "TV wird eingeschaltet")}><Icon n="tvon" size={15} />TV An</button>
          <button className="btn sm" disabled={off} onClick={() => cmd("tv_off", {}, "TV wird ausgeschaltet")}><Icon n="tvoff" size={15} />TV Aus</button>
          <button className="ibtn" title="Screen neu laden" aria-label="Screen neu laden" disabled={off} onClick={() => cmd("reload", {}, "Screen lädt neu")}><Icon n="refresh" /></button>
          <button className="ibtn" title="Einstellungen" aria-label="Einstellungen" onClick={() => setCfgOpen(true)}><Icon n="gear" /></button>
        </div>
      </header>

      <div className="subbar">
        <div className="seg">
          <button className={p.tab === "playlist" ? "on" : ""} onClick={() => p.setTab("playlist")}>Übersicht &amp; Inhalt</button>
          <button className={p.tab === "content_schedule" ? "on" : ""} onClick={() => p.setTab("content_schedule")}>
            Content-Zeitpläne{dev.content_schedule_count > 0 ? " (" + dev.content_schedule_count + ")" : ""}
          </button>
          <button className={p.tab === "schedule" ? "on" : ""} onClick={() => p.setTab("schedule")}>TV Ein/Aus</button>
        </div>
        {sched.enabled && <span className="chip"><Icon n="tvon" size={14} />{daysLabel(sched.days)} · {sched.tv_on}–{sched.tv_off}</span>}
        {p.tab === "schedule" && schedDirty && (
          <button className="btn primary sm" disabled={savingSched} onClick={saveTvSchedule}>
            {savingSched ? "Speichere…" : "TV-Zeitplan speichern"}
          </button>
        )}
      </div>

      {p.tab === "content_schedule" ? (
        <RoomContentSchedules
          dev={dev} devices={p.devices} playlists={playlists} schedules={contentSchedules}
          onChanged={() => { refreshSchedules(); refresh(); }} toast={toast}
        />
      ) : p.tab === "schedule" ? (
        <SchedulePanel sched={sched} setSched={setSched} dirty={schedDirty} saving={savingSched} onSave={saveTvSchedule} />
      ) : (
        <div className="room-body">
          {activeRule && (
            <div className="sched-banner">
              <div>
                <b>Content-Zeitplan aktiv: {activeRule.label || activeRule.playlist_name}</b>
                <span className="muted small">
                  Spielt bis {activeRule.end_time} Uhr die Playlist „{activeRule.playlist_name}“. Danach läuft automatisch wieder die Standard-Playlist.
                </span>
              </div>
              <button className="btn sm" onClick={() => p.setTab("content_schedule")}>Zeitpläne öffnen</button>
            </div>
          )}

          <div className="room-grid">
            {/* Links: Live-Vorschau & Wiedergabe-Steuerung */}
            <div className="card room-card">
              <div className="card-h">
                <div>
                  <h3>Live-Vorschau</h3>
                  <p className="muted small">Aktuelles Bild vom angeschlossenen Fernseher</p>
                </div>
                <button className="btn sm" disabled={off} onClick={() => cmd("screenshot", {}, "Live-Bild wird aktualisiert …")}>
                  <Icon n="camera" size={14} />Screenshot
                </button>
              </div>
              <div className="room-live">
                {dev.has_screenshot && shot ? (
                  <img src={shot} alt="Live-Bild" className="mp contain" />
                ) : dev.preview_item ? (
                  <SlideThumb it={dev.preview_item} big media={media} />
                ) : (
                  <div className="ov-empty-prev">
                    <Icon n="alert" size={28} />
                    <span>Kein Inhalt zugewiesen</span>
                  </div>
                )}
              </div>
              <div className="room-ctrl">
                <div className="row">
                  <button className="btn sm" disabled={off || enabledSlides.length < 2} onClick={() => cmd("goto", { delta: -1 }, "Vorherige Folie")}><Icon n="left" size={14} />Zurück</button>
                  <button className="btn sm" disabled={off || enabledSlides.length < 2} onClick={() => cmd("goto", { delta: 1 }, "Nächste Folie")}>Weiter<Icon n="right" size={14} /></button>
                </div>
                <div className="row">
                  <span className="muted small">Auto-Loop</span>
                  <Switch on={dev.rotation_enabled} label="Auto-Loop" onChange={toggleRotation} />
                </div>
              </div>
            </div>

            {/* Rechts: Zugewiesene Playlist (Read-only Vorschau + Link zum Editor) */}
            <div className="card room-card">
              <div className="card-h">
                <div>
                  <h3>Zugewiesene Playlist</h3>
                  <p className="muted small">Inhalte werden zentral unter „Playlists“ gepflegt.</p>
                </div>
                {effectivePlId && (
                  <button className="btn primary sm" onClick={() => nav("#/playlists/" + effectivePlId)}>
                    <Icon n="edit" size={14} />Playlist bearbeiten →
                  </button>
                )}
              </div>

              <label className="fld">
                Standard-Playlist für diesen Raum
                <select value={dev.default_playlist_id ?? ""} onChange={(e) => switchDefaultPlaylist(e.target.value)}>
                  <option value="">Keine Playlist zugewiesen</option>
                  {playlists.map((pl) => (
                    <option key={pl.id} value={pl.id}>{pl.name} ({pl.enabled_count} Slides)</option>
                  ))}
                </select>
              </label>

              {!loaded ? (
                <p className="muted small">Lade Inhalt …</p>
              ) : !activePl || activePl.items.length === 0 ? (
                <div className="empty-inline muted">
                  Dieser Screen hat aktuell keine Slides.
                  {playlists.length > 0 ? " Wähle oben eine Playlist aus oder bearbeite sie im Tab „Playlists“." : " Erstelle zuerst eine Playlist im Tab „Playlists“."}
                </div>
              ) : (
                <>
                  <div className="ro-meta">
                    <span className="muted small">
                      Aktiv: <b>{activePl.name}</b> · {enabledSlides.length} {enabledSlides.length === 1 ? "Slide" : "Slides"}
                      {total > 0 && " · " + fmtDur(total) + " Loop"}
                    </span>
                    {activePl.assigned_devices.length > 1 && (
                      <span className="pill"><Icon n="layers" size={11} />{activePl.assigned_devices.length} Screens</span>
                    )}
                  </div>
                  <div className="ro-slides">
                    {activePl.items.map((it, idx) => (
                      <div key={it.id ?? idx} className={"ro-slide" + (it.enabled ? "" : " off")}>
                        <span className="ro-idx">{idx + 1}</span>
                        <div className="ro-th"><SlideThumb it={it} media={media} /></div>
                        <div className="ro-name">
                          <b>{it.label || TYPE_META[it.type].label}</b>
                          <span className="muted small">{TYPE_META[it.type].label}{itemDur(it) ? " · " + fmtDur(itemDur(it)) : ""}</span>
                        </div>
                        <span className={"pill t-" + it.type}>{TYPE_META[it.type].pill}</span>
                        {it.enabled && (
                          <button className="ibtn tiny" disabled={off} title="Jetzt auf diesem Screen zeigen" onClick={() => cmd("goto", { index: idx }, "Slide wird angezeigt")}>
                            <Icon n="play" size={13} />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {cfgOpen && <ScreenSettings dev={dev} onClose={() => setCfgOpen(false)} refresh={refresh} toast={toast} onDeleted={p.onDeleted} />}
    </main>
  );
}

function SchedulePanel({ sched, setSched, dirty, saving, onSave }: { sched: Schedule; setSched: (s: Schedule) => void; dirty: boolean; saving: boolean; onSave: () => void }) {
  const set = parseDays(sched.days);
  const toggle = (d: number) => { const n = new Set(set); if (n.has(d)) n.delete(d); else n.add(d); if (n.size) setSched({ ...sched, days: fmtDays(n) }); };
  return (
    <div className="sched">
      <div className="card">
        <div className="card-h">
          <div><h3>TV automatisch ein- und ausschalten</h3><p className="muted">Über HDMI-CEC – der Fernseher geht zu diesen Zeiten an und aus.</p></div>
          <Switch on={sched.enabled} label="Zeitplan aktiv" onChange={(v) => setSched({ ...sched, enabled: v })} />
        </div>
        <div className={"sched-body" + (sched.enabled ? "" : " dim")}>
          <div className="days">{DAYS.map((d, i) => <button key={d} className={"day" + (set.has(i + 1) ? " on" : "")} onClick={() => toggle(i + 1)}>{d}</button>)}</div>
          <div className="times">
            <label className="fld">TV an<input type="time" value={sched.tv_on} onChange={(e) => setSched({ ...sched, tv_on: e.target.value })} /></label>
            <label className="fld">TV aus<input type="time" value={sched.tv_off} onChange={(e) => setSched({ ...sched, tv_off: e.target.value })} /></label>
          </div>
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
            <p className="muted">{sched.enabled ? daysLabel(sched.days) + ": an um " + sched.tv_on + " Uhr, aus um " + sched.tv_off + " Uhr." : "Zeitplan ist aus – der TV wird nicht automatisch geschaltet."}</p>
            <button className="btn primary sm" disabled={!dirty || saving} onClick={onSave}>{saving ? "Speichere…" : dirty ? "Speichern" : "Gespeichert"}</button>
          </div>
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
      {t === null && <p className="muted center pad">Wähle oben, was die Playlist zeigen soll.</p>}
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
  const [name, setName] = useState(dev.name || "");
  const [room, setRoom] = useState(dev.room || "");
  const [location, setLocation] = useState(dev.location || "");
  const [rot, setRot] = useState(dev.rotation_enabled); const [nav, setNav] = useState(dev.nav_hide_s);
  const [del, setDel] = useState(false);
  const save = async () => {
    try {
      await api.patch(dev.id, {
        name: name.trim() || dev.name,
        room: room.trim(),
        location: location || null,
        rotation_enabled: rot,
        nav_hide_s: nav,
      });
      toast("Einstellungen gespeichert");
      refresh();
      onClose();
    }
    catch (e) { toast((e as Error).message, true); }
  };
  const status = async (s: "approved" | "disabled") => { try { await api.patch(dev.id, { status: s }); toast(s === "approved" ? "Screen aktiviert" : "Screen deaktiviert"); refresh(); onClose(); } catch (e) { toast((e as Error).message, true); } };
  return (
    <Modal title={<><Icon n="gear" size={18} />Screen-Einstellungen</>} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Abbrechen</button><button className="btn primary" onClick={save}>Speichern</button></>}>
      <div className="stack">
        <div className="grid2">
          <label className="fld">Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="fld">Standort
            <select value={location} onChange={(e) => setLocation(e.target.value)}>
              {LOCATION_OPTIONS.map((o) => <option key={o.value || "_"} value={o.value}>{o.label}</option>)}
            </select>
          </label>
        </div>
        <label className="fld">Raum / Bereich<small className="muted">Optional, z. B. Foyer</small>
          <input value={room} onChange={(e) => setRoom(e.target.value)} placeholder="Optional" />
        </label>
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
      {del && <Confirm title="Screen löschen?" text={"„" + (dev.name || "Screen") + "“ wird entfernt. Der Pi muss danach neu freigegeben werden."} confirm="Endgültig löschen" onNo={() => setDel(false)} onYes={async () => { try { await api.remove(dev.id); toast("Screen gelöscht"); onDeleted(); onClose(); } catch (e) { toast((e as Error).message, true); } }} />}
    </Modal>
  );
}
