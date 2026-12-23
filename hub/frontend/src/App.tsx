import { useCallback, useEffect, useRef, useState } from "react";
import { api, getToken, setToken, setUnauthorizedHandler, type ContentSchedule, type Device, type Folder, type Media, type Playlist } from "./api";
import { Icon } from "./icons";
import OverviewView from "./OverviewView";
import PlaylistsView from "./PlaylistsView";
import { MediaView, SchedulesView, ScreensView, SettingsView } from "./Views";

type Route =
  | { tab: "overview" }
  | { tab: "screens"; id: string | null; sub: "playlist" | "content_schedule" | "schedule" }
  | { tab: "playlists"; id: number | null }
  | { tab: "media" }
  | { tab: "schedules" }
  | { tab: "settings" };

const parse = (): Route => {
  const h = location.hash.slice(1);
  if (!h || h === "/" || h === "/overview") return { tab: "overview" };
  if (h === "/media") return { tab: "media" };
  if (h === "/schedules") return { tab: "schedules" };
  if (h === "/settings") return { tab: "settings" };
  const pm = h.match(/^\/playlists(?:\/(\d+))?$/);
  if (pm) return { tab: "playlists", id: pm[1] ? Number(pm[1]) : null };
  const m = h.match(/^\/(?:screens|device)(?:\/([^/]+)(\/schedule|\/content)?)?$/);
  if (m) {
    return {
      tab: "screens",
      id: m[1] ? decodeURIComponent(m[1]) : null,
      sub: m[2] === "/schedule" ? "schedule" : m[2] === "/content" ? "content_schedule" : "playlist",
    };
  }
  return { tab: "overview" };
};

const RAIL = [
  { k: "overview", l: "Übersicht", i: "grid", h: "#/overview" },
  { k: "screens", l: "Screens", i: "monitor", h: "#/screens" },
  { k: "playlists", l: "Playlists", i: "layers", h: "#/playlists" },
  { k: "media", l: "Medien", i: "image", h: "#/media" },
  { k: "schedules", l: "Zeitpläne", i: "clock", h: "#/schedules" },
  { k: "settings", l: "Einstellungen", i: "sliders", h: "#/settings" },
] as const;

export default function App() {
  const [route, setRoute] = useState<Route>(parse());
  const [needLogin, setNeedLogin] = useState(false);
  const [tok, setTok] = useState(""); const [loginErr, setLoginErr] = useState("");
  const [devices, setDevices] = useState<Device[]>([]);
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [contentSchedules, setContentSchedules] = useState<ContentSchedule[]>([]);
  const [media, setMedia] = useState<Media[]>([]);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [toasts, setToasts] = useState<{ id: number; t: string; err: boolean }[]>([]);
  const seq = useRef(1);

  const toast = useCallback((t: string, err = false) => {
    const id = seq.current++; setToasts((a) => [...a, { id, t, err }]);
    setTimeout(() => setToasts((a) => a.filter((x) => x.id !== id)), err ? 6000 : 3200);
  }, []);
  const refresh = useCallback(() => { api.devices().then(setDevices).catch(() => {}); }, []);
  const refreshPlaylists = useCallback(() => { api.playlists().then(setPlaylists).catch(() => {}); }, []);
  const refreshSchedules = useCallback(() => { api.contentSchedules().then(setContentSchedules).catch(() => {}); }, []);
  const refreshMedia = useCallback(() => { api.media().then(setMedia).catch(() => {}); api.folders().then(setFolders).catch(() => {}); }, []);
  const nav = useCallback((h: string) => { location.hash = h; }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => setNeedLogin(true));
    const f = () => setRoute(parse());
    addEventListener("hashchange", f);
    refresh(); refreshPlaylists(); refreshSchedules(); refreshMedia();
    const t = setInterval(() => { refresh(); refreshSchedules(); }, 5000);
    return () => { removeEventListener("hashchange", f); clearInterval(t); };
  }, [refresh, refreshPlaylists, refreshSchedules, refreshMedia]);

  const addMediaToDevice = useCallback(async (m: Media, deviceId: string) => {
    const c = await api.config(deviceId);
    const items = c.items.map(({ id: _i, media: _m, ...r }) => ({ ...r, options: r.options || {} }));
    items.push({ type: m.mime.startsWith("video") ? "video" : "image", label: m.filename.replace(/\.[^.]+$/, ""), media_id: m.id, url: null, duration_s: m.mime.startsWith("video") ? null : 30, options: {}, enabled: true });
    const d = devices.find((x) => x.id === deviceId);
    await api.saveConfig(deviceId, { items, schedule: c.schedule, nav_hide_s: d?.nav_hide_s ?? c.nav_hide_s, rotation_enabled: d?.rotation_enabled ?? c.rotation_enabled });
    refresh(); refreshPlaylists();
  }, [devices, refresh, refreshPlaylists]);

  const login = async (e: React.FormEvent) => {
    e.preventDefault(); setToken(tok.trim()); setLoginErr("");
    try { await api.devices(); location.reload(); } catch { setLoginErr("Token ungültig"); }
  };

  if (needLogin)
    return (
      <div className="login"><form className="card" onSubmit={login}>
        <div className="logo big"><Icon n="monitor" size={22} /></div>
        <h2>Space Screens</h2><p className="muted">Bitte Admin-Token eingeben</p>
        <input type="password" autoFocus value={tok} onChange={(e) => setTok(e.target.value)} placeholder="Token" />
        {loginErr && <p className="err">{loginErr}</p>}
        <button className="btn primary block">Anmelden</button>
      </form></div>
    );

  const approved = devices.filter((d) => d.status === "approved");
  const online = approved.filter((d) => d.online).length;
  const pending = devices.filter((d) => d.status === "pending").length;

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo"><Icon n="monitor" size={15} /></span>
          <b>Space Screens</b>
          <span className="brand-sub">ICF Heilbronn</span>
        </div>
        <div className="top-r">
          <span className={"online-pill" + (approved.length && online === approved.length ? " all" : online ? "" : " none")}>
            <i />{online}/{approved.length} Screens online
          </span>
          <a className="top-tok" href="/remote" title="Handy-Fernbedienung">Fernbedienung</a>
          {getToken() && (
            <button className="top-tok" title="Abmelden" onClick={() => { setToken(""); location.reload(); }}>
              <Icon n="lock" size={14} />Geschützt
            </button>
          )}
        </div>
      </header>

      <nav className="rail" aria-label="Hauptnavigation">
        {RAIL.map((r) => (
          <a key={r.k} href={r.h} className={route.tab === r.k ? "on" : ""} title={r.l} aria-label={r.l}>
            <Icon n={r.i} size={20} />
            {r.k === "overview" && pending > 0 && <span className="rail-dot" />}
            <span>{r.l}</span>
          </a>
        ))}
      </nav>

      <div className="content">
        {route.tab === "overview" && (
          <OverviewView devices={devices} playlists={playlists} media={media} nav={nav} refresh={refresh} refreshPlaylists={refreshPlaylists} toast={toast} />
        )}
        {route.tab === "screens" && (
          <ScreensView
            devices={devices} media={media} folders={folders} playlists={playlists} contentSchedules={contentSchedules}
            selectedId={route.id} sub={route.sub} nav={nav}
            refresh={refresh} refreshPlaylists={refreshPlaylists} refreshSchedules={refreshSchedules} refreshMedia={refreshMedia}
            toast={toast} onAddToScreen={addMediaToDevice}
          />
        )}
        {route.tab === "playlists" && (
          <PlaylistsView
            playlists={playlists} selectedId={route.id} devices={devices} media={media} folders={folders}
            nav={nav} refresh={refresh} refreshPlaylists={refreshPlaylists} refreshMedia={refreshMedia} toast={toast}
          />
        )}
        {route.tab === "media" && <MediaView media={media} folders={folders} devices={devices} refresh={refreshMedia} toast={toast} onAddToScreen={addMediaToDevice} />}
        {route.tab === "schedules" && (
          <SchedulesView
            devices={devices} playlists={playlists} contentSchedules={contentSchedules}
            nav={nav} refresh={refresh} refreshSchedules={refreshSchedules} toast={toast}
          />
        )}
        {route.tab === "settings" && <SettingsView toast={toast} />}
      </div>

      <div className="toasts" aria-live="polite">
        {toasts.map((t) => <div key={t.id} className={"toast" + (t.err ? " err" : "")}>{t.err ? <Icon n="info" size={16} /> : <Icon n="check" size={16} />}{t.t}</div>)}
      </div>
    </div>
  );
}
