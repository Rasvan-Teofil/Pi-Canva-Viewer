import { useCallback, useEffect, useRef, useState } from "react";
import { api, getToken, setToken, setUnauthorizedHandler, type Device, type Folder, type Media } from "./api";
import { Icon } from "./icons";
import { MediaView, SchedulesView, ScreensView, SettingsView } from "./Views";

type Route = { tab: "screens"; id: string | null; sub: "playlist" | "schedule" } | { tab: "media" } | { tab: "schedules" } | { tab: "settings" };
const parse = (): Route => {
  const h = location.hash.slice(1);
  if (h === "/media") return { tab: "media" };
  if (h === "/schedules") return { tab: "schedules" };
  if (h === "/settings") return { tab: "settings" };
  const m = h.match(/^\/(?:screens|device)\/([^/]+)(\/schedule)?$/);
  return { tab: "screens", id: m ? decodeURIComponent(m[1]) : null, sub: m && m[2] ? "schedule" : "playlist" };
};
const RAIL = [
  { k: "screens", l: "Screens", i: "monitor", h: "#/screens" }, { k: "media", l: "Medien", i: "image", h: "#/media" },
  { k: "schedules", l: "Zeitpläne", i: "clock", h: "#/schedules" }, { k: "settings", l: "Einstellungen", i: "sliders", h: "#/settings" },
] as const;

export default function App() {
  const [route, setRoute] = useState<Route>(parse());
  const [needLogin, setNeedLogin] = useState(false);
  const [tok, setTok] = useState(""); const [loginErr, setLoginErr] = useState("");
  const [devices, setDevices] = useState<Device[]>([]);
  const [media, setMedia] = useState<Media[]>([]);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [toasts, setToasts] = useState<{ id: number; t: string; err: boolean }[]>([]);
  const seq = useRef(1);

  const toast = useCallback((t: string, err = false) => {
    const id = seq.current++; setToasts((a) => [...a, { id, t, err }]);
    setTimeout(() => setToasts((a) => a.filter((x) => x.id !== id)), err ? 6000 : 3200);
  }, []);
  const refresh = useCallback(() => { api.devices().then(setDevices).catch(() => {}); }, []);
  const refreshMedia = useCallback(() => { api.media().then(setMedia).catch(() => {}); api.folders().then(setFolders).catch(() => {}); }, []);
  const nav = useCallback((h: string) => { location.hash = h; }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => setNeedLogin(true));
    const f = () => setRoute(parse());
    addEventListener("hashchange", f);
    refresh(); refreshMedia();
    const t = setInterval(refresh, 5000);
    return () => { removeEventListener("hashchange", f); clearInterval(t); };
  }, [refresh, refreshMedia]);

  const addMediaToDevice = useCallback(async (m: Media, deviceId: string) => {
    const c = await api.config(deviceId);
    const items = c.items.map(({ id: _i, media: _m, ...r }) => ({ ...r, options: r.options || {} }));
    items.push({ type: m.mime.startsWith("video") ? "video" : "image", label: m.filename.replace(/\.[^.]+$/, ""), media_id: m.id, url: null, duration_s: m.mime.startsWith("video") ? null : 30, options: {}, enabled: true });
    const d = devices.find((x) => x.id === deviceId);
    await api.saveConfig(deviceId, { items, schedule: c.schedule, nav_hide_s: d?.nav_hide_s ?? c.nav_hide_s, rotation_enabled: d?.rotation_enabled ?? c.rotation_enabled });
    refresh();
  }, [devices, refresh]);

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
  const common = { devices, media, folders, refresh, refreshMedia, toast, nav };
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><span className="logo"><Icon n="monitor" size={15} /></span><b>Space Screens</b><span className="brand-sub">ICF Heilbronn</span></div>
        <div className="top-r">
          <span className={"online-pill" + (approved.length && online === approved.length ? " all" : online ? "" : " none")}><i />{online}/{approved.length} Screens online</span>
          {getToken() && <button className="top-tok" title="Abmelden" onClick={() => { setToken(""); location.reload(); }}><Icon n="lock" size={14} />Geschützt</button>}
        </div>
      </header>
      <nav className="rail">
        {RAIL.map((r) => (
          <a key={r.k} href={r.h} className={route.tab === r.k ? "on" : ""}><Icon n={r.i} size={22} /><span>{r.l}</span></a>
        ))}
      </nav>
      <div className="content">
        {route.tab === "screens" && <ScreensView {...common} id={route.id} tab={route.sub} onAddToScreen={addMediaToDevice} />}
        {route.tab === "media" && <MediaView {...common} onAddToScreen={addMediaToDevice} />}
        {route.tab === "schedules" && <SchedulesView {...common} />}
        {route.tab === "settings" && <SettingsView toast={toast} />}
      </div>
      <div className="toasts">{toasts.map((t) => <div key={t.id} className={"toast" + (t.err ? " err" : "")}>{t.err ? <Icon n="info" size={16} /> : <Icon n="check" size={16} />}{t.t}</div>)}</div>
    </div>
  );
}
