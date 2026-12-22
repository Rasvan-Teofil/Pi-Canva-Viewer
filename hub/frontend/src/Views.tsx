import { useEffect, useState } from "react";
import { api, getToken, setToken, type Device, type Folder, type Media, type Schedule } from "./api";
import { Icon } from "./icons";
import MediaExplorer from "./MediaExplorer";
import ScreenPanel from "./ScreenPanel";
import { daysLabel, Switch } from "./ui";

type Common = { devices: Device[]; media: Media[]; folders: Folder[]; refresh: () => void; refreshMedia: () => void; toast: (t: string, err?: boolean) => void; nav: (h: string) => void };

export function ScreensView({ devices, media, folders, refresh, refreshMedia, toast, nav, id, tab, onAddToScreen }: Common & { id: string | null; tab: "playlist" | "schedule"; onAddToScreen: (m: Media, d: string) => Promise<void> }) {
  const [q, setQ] = useState("");
  const pending = devices.filter((d) => d.status === "pending");
  const rest = devices.filter((d) => d.status !== "pending");
  const approved = rest.filter((d) => d.status === "approved");
  const dev = devices.find((d) => d.id === id) ?? approved[0] ?? rest[0] ?? pending[0];
  const match = (d: Device) => !q.trim() || (d.name + " " + (d.room || "")).toLowerCase().includes(q.trim().toLowerCase());
  const approve = (d: Device) => api.patch(d.id, { status: "approved" }).then(() => { toast("„" + (d.name || "Screen") + "“ freigegeben"); refresh(); nav("#/screens/" + encodeURIComponent(d.id)); }).catch((e) => toast(e.message, true));
  return (
    <div className="screens">
      <aside className="sidebar">
        <label className="search"><Icon n="search" size={16} /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Screen suchen…" /></label>
        <div className="side-scroll">
          {pending.filter(match).length > 0 && <div className="side-sec">Wartet auf Freigabe</div>}
          {pending.filter(match).map((d) => (
            <div key={d.id} className={"srow pend" + (dev?.id === d.id ? " on" : "")} onClick={() => nav("#/screens/" + encodeURIComponent(d.id))}>
              <span className="dot warn" /><div className="srow-t"><b>{d.name || "Neuer Screen"}</b><span>Neues Gerät</span></div>
              <button className="btn sm ok" onClick={(e) => { e.stopPropagation(); approve(d); }}>Freigeben</button>
            </div>
          ))}
          <div className="side-sec">Screens</div>
          {rest.filter(match).map((d) => (
            <div key={d.id} className={"srow" + (dev?.id === d.id ? " on" : "")} onClick={() => nav("#/screens/" + encodeURIComponent(d.id))}>
              <span className={"dot " + (d.status !== "approved" ? "" : d.online ? "on" : "")} />
              <div className="srow-t"><b>{d.name || "Screen"}</b><span>{d.status === "disabled" ? "Deaktiviert" : d.playlist_count + (d.playlist_count === 1 ? " Slide" : " Slides") + (d.room && d.room !== d.name ? " · " + d.room : "")}</span></div>
            </div>
          ))}
          {rest.length === 0 && pending.length === 0 && <div className="side-hint">Noch keine Screens. Sobald sich ein Pi meldet, erscheint er hier zur Freigabe.</div>}
        </div>
      </aside>
      {dev ? (
        <ScreenPanel key={dev.id} dev={dev} media={media} folders={folders} devices={approved} tab={tab} setTab={(t) => nav("#/screens/" + encodeURIComponent(dev.id) + (t === "schedule" ? "/schedule" : ""))}
          refresh={refresh} refreshMedia={refreshMedia} toast={toast} onDeleted={() => nav("#/screens")} onAddToScreen={onAddToScreen} />
      ) : <main className="sc-main span2"><div className="callout"><Icon n="monitor" size={34} /><h2>Willkommen</h2><p className="muted">Hier erscheinen deine Screens.</p></div></main>}
    </div>
  );
}

export function MediaView({ devices, media, folders, refreshMedia, toast, onAddToScreen }: Common & { onAddToScreen: (m: Media, d: string) => Promise<void> }) {
  return <MediaExplorer media={media} folders={folders} devices={devices.filter((d) => d.status === "approved")} onChange={refreshMedia} toast={toast} onAddToScreen={onAddToScreen} />;
}

export function SchedulesView({ devices, nav }: Common) {
  const ap = devices.filter((d) => d.status === "approved");
  const [sch, setSch] = useState<Record<string, Schedule | null>>({});
  const key = ap.map((d) => d.id + ":" + d.config_version).join(",");
  useEffect(() => { ap.forEach((d) => api.config(d.id).then((c) => setSch((s) => ({ ...s, [d.id]: c.schedule }))).catch(() => {})); }, [key]);
  return (
    <div className="page"><div className="page-in">
      <h2>Zeitpläne</h2><p className="muted">Wann sich die Fernseher automatisch ein- und ausschalten.</p>
      <div className="card list">
        {ap.length === 0 && <div className="muted pad">Noch keine Screens.</div>}
        {ap.map((d) => { const s = sch[d.id]; return (
          <div className="lrow" key={d.id}>
            <span className={"dot " + (d.online ? "on" : "")} />
            <div className="lrow-t"><b>{d.name || "Screen"}</b><span className="muted">{s ? (s.enabled ? daysLabel(s.days) + " · " + s.tv_on + " – " + s.tv_off + " Uhr" : "Zeitplan aus") : "Lade …"}</span></div>
            <button className="btn sm" onClick={() => nav("#/screens/" + encodeURIComponent(d.id) + "/schedule")}>Bearbeiten</button>
          </div>); })}
      </div>
    </div></div>
  );
}

export function SettingsView({ toast }: { toast: (t: string, err?: boolean) => void }) {
  const [h, setH] = useState<{ version: string; devices: number; online: number } | null>(null);
  const [tok, setTok] = useState("");
  useEffect(() => { api.health().then(setH).catch(() => {}); }, []);
  const mcp = location.origin + "/mcp";
  const snippet = JSON.stringify({ mcpServers: { "icf-screens": { url: mcp } } }, null, 2);
  const copy = (t: string) => navigator.clipboard?.writeText(t).then(() => toast("Kopiert"), () => toast("Kopieren nicht möglich", true));
  return (
    <div className="page"><div className="page-in">
      <h2>Einstellungen</h2>
      <div className="card"><div className="card-h"><div><h3>Hub</h3><p className="muted">ICF Space Screen Hub{h ? " · Version " + h.version : ""}</p></div></div>
        {h && <p className="muted">{h.devices} Screens registriert, {h.online} online.</p>}</div>
      <div className="card"><div className="card-h"><div><h3>KI-Zugriff (MCP)</h3><p className="muted">Damit eine lokale KI (z. B. Cursor, Claude Desktop) Slides pflegen kann.</p></div></div>
        <div className="copyrow"><code>{mcp}</code><button className="btn sm" onClick={() => copy(mcp)}><Icon n="copy" size={15} />Kopieren</button></div>
        <pre className="code">{snippet}</pre><button className="btn sm" onClick={() => copy(snippet)}><Icon n="copy" size={15} />Config kopieren</button></div>
      <div className="card"><div className="card-h"><div><h3>Admin-Token</h3>
        <p className="muted">{getToken() ? "Dieser Browser ist mit einem Admin-Token angemeldet." : "Kein Token in diesem Browser. Falls der Hub einen Admin-Token verlangt, wirst du automatisch danach gefragt."}</p></div>
        <span className={"badge " + (getToken() ? "ok" : "off")}><i />{getToken() ? "Angemeldet" : "Offen"}</span></div>
        <div className="row"><input type="password" value={tok} onChange={(e) => setTok(e.target.value)} placeholder="Token eingeben" />
          <button className="btn primary" disabled={!tok.trim()} onClick={() => { setToken(tok.trim()); location.reload(); }}>Speichern</button>
          {getToken() && <button className="btn" onClick={() => { setToken(""); location.reload(); }}>Abmelden</button>}</div></div>
    </div></div>
  );
}
