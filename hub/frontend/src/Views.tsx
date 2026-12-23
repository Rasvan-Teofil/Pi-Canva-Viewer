import { useEffect, useState } from "react";
import { api, getToken, setToken, type ContentSchedule, type Device, type Folder, type Media, type Playlist, type Schedule } from "./api";
import { WeeklyCalendarView } from "./ContentSchedulesPanel";
import { Icon } from "./icons";
import MediaExplorer from "./MediaExplorer";
import ScreenPanel from "./ScreenPanel";
import { groupByLocation } from "./locations";
import { daysLabel } from "./ui";

export function ScreensView({
  devices, media, folders, playlists, contentSchedules, selectedId, sub, nav, refresh, refreshPlaylists, refreshSchedules, refreshMedia, toast, onAddToScreen,
}: {
  devices: Device[]; media: Media[]; folders: Folder[]; playlists: Playlist[]; contentSchedules: ContentSchedule[];
  selectedId: string | null; sub: "playlist" | "content_schedule" | "schedule";
  nav: (h: string) => void; refresh: () => void; refreshPlaylists: () => void; refreshSchedules: () => void; refreshMedia: () => void;
  toast: (t: string, err?: boolean) => void; onAddToScreen: (m: Media, deviceId: string) => Promise<void>;
}) {
  const [q, setQ] = useState("");
  const list = devices.filter((d) => {
    if (!q) return true;
    const hay = `${d.name} ${d.location || ""} ${d.room || ""}`.toLowerCase();
    return hay.includes(q.toLowerCase());
  });
  const active = list.filter((d) => d.status === "approved");
  const other = list.filter((d) => d.status !== "approved");
  const dev = devices.find((d) => d.id === selectedId) ?? devices.find((d) => d.status === "approved") ?? devices[0] ?? null;

  const Row = ({ d }: { d: Device }) => (
    <button className={"srow" + (dev?.id === d.id ? " on" : "")} onClick={() => nav("#/screens/" + encodeURIComponent(d.id))}>
      <span className={"dot " + (d.status !== "approved" ? "pend" : d.online ? "ok" : "off")} />
      <span className="srow-t">
        <b>{d.name || "Screen"}</b>
        <span>
          {d.status === "pending" ? "Wartet auf Freigabe" : d.status === "disabled" ? "Deaktiviert" : (
            d.effective_item_count === 0 ? "Kein Inhalt" : (d.active_schedule_label ? "Zeitplan: " + d.active_schedule_label : (d.active_playlist_name || (d.effective_item_count + " Slides")))
          )}
        </span>
      </span>
      {d.status === "approved" && d.effective_item_count === 0 && <span className="dot warn" title="Kein Inhalt" />}
    </button>
  );

  return (
    <div className="screens room-mode">
      <aside className="sidebar">
        <div className="search"><Icon n="search" size={16} /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Screens suchen …" /></div>
        <div className="side-scroll">
          {active.length > 0 && groupByLocation(active).map((g) => (
            <div key={g.location} className="side-group">
              <div className="side-sec">{g.location} ({g.items.length})</div>
              {g.items.map((d) => <Row key={d.id} d={d} />)}
            </div>
          ))}
          {other.length > 0 && <><div className="side-sec">Wartend / Inaktiv</div>{other.map((d) => <Row key={d.id} d={d} />)}</>}
          {devices.length === 0 && <p className="muted pad">Noch kein Screen verbunden.</p>}
        </div>
      </aside>
      {dev ? (
        <ScreenPanel
          key={dev.id} dev={dev} media={media} folders={folders} devices={devices}
          playlists={playlists} contentSchedules={contentSchedules}
          tab={sub}
          nav={nav}
          setTab={(t) => nav("#/screens/" + encodeURIComponent(dev.id) + (t === "schedule" ? "/schedule" : t === "content_schedule" ? "/content" : ""))}
          refresh={refresh} refreshPlaylists={refreshPlaylists} refreshSchedules={refreshSchedules} refreshMedia={refreshMedia}
          toast={toast} onDeleted={() => { refresh(); nav("#/screens"); }} onAddToScreen={onAddToScreen}
        />
      ) : (
        <main className="sc-main span2"><div className="callout"><Icon n="monitor" size={38} /><h2>Willkommen bei Space Screens</h2>
          <p className="muted">Sobald ein Raspberry Pi startet, taucht er hier auf und kann freigegeben werden.</p></div></main>
      )}
    </div>
  );
}

export function MediaView({ media, folders, devices, refresh, toast, onAddToScreen }: { media: Media[]; folders: Folder[]; devices: Device[]; refresh: () => void; toast: (t: string, err?: boolean) => void; onAddToScreen: (m: Media, deviceId: string) => Promise<void> }) {
  return (
    <div className="media-page">
      <MediaExplorer media={media} folders={folders} devices={devices} onChange={refresh} toast={toast} onAddToScreen={onAddToScreen} />
    </div>
  );
}

export function SchedulesView({
  devices, playlists, contentSchedules, nav, refresh, refreshSchedules, toast,
}: {
  devices: Device[]; playlists: Playlist[]; contentSchedules: ContentSchedule[];
  nav: (h: string) => void; refresh: () => void; refreshSchedules: () => void;
  toast: (t: string, err?: boolean) => void;
}) {
  const [sub, setSub] = useState<"content" | "tv">("content");
  const [map, setMap] = useState<Record<string, Schedule | null>>({});
  const active = devices.filter((d) => d.status === "approved");
  useEffect(() => {
    if (sub !== "tv") return;
    let alive = true;
    Promise.all(active.map((d) => api.config(d.id).then((c) => [d.id, c.schedule] as const).catch(() => [d.id, null] as const)))
      .then((r) => alive && setMap(Object.fromEntries(r)));
    return () => { alive = false; };
  }, [sub, active.map((d) => d.id + d.config_version).join(",")]);

  return (
    <div className="page">
      <div className="page-in wide">
        <div className="ov-head">
          <div>
            <h2>Zeitpläne</h2>
            <p className="muted">Wöchentliche Content-Zeitpläne pro Raum und automatisches TV Ein/Aus über HDMI-CEC.</p>
          </div>
          <div className="seg">
            <button className={sub === "content" ? "on" : ""} onClick={() => setSub("content")}>Content-Zeitpläne</button>
            <button className={sub === "tv" ? "on" : ""} onClick={() => setSub("tv")}>TV Ein/Aus (HDMI-CEC)</button>
          </div>
        </div>

        {sub === "content" ? (
          <WeeklyCalendarView
            devices={devices} playlists={playlists} schedules={contentSchedules}
            onChanged={() => { refreshSchedules(); refresh(); }} toast={toast}
          />
        ) : (
          <div className="card list">
            {active.length === 0 ? <p className="muted pad">Keine aktiven Screens.</p> : active.map((d) => {
              const s = map[d.id];
              return (
                <div key={d.id} className="lrow">
                  <span className={"dot " + (d.online ? "ok" : "off")} />
                  <div className="lrow-t"><b>{d.name || "Screen"}</b>
                    <span className="muted">{s ? (s.enabled ? daysLabel(s.days) + " · " + s.tv_on + " – " + s.tv_off + " Uhr" : "Aus") : "Lade …"}</span></div>
                  <button className="btn sm" onClick={() => nav("#/screens/" + encodeURIComponent(d.id) + "/schedule")}>Bearbeiten</button>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

export function SettingsView({ toast }: { toast: (t: string, err?: boolean) => void }) {
  const [h, setH] = useState<{ version: string; devices: number; online: number } | null>(null);
  const [tok, setTok] = useState("");
  useEffect(() => { api.health().then(setH).catch(() => {}); }, []);
  const mcp = location.origin + "/mcp";
  const snippet = JSON.stringify({ mcpServers: { "icf-space-screens": { url: mcp } } }, null, 2);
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
