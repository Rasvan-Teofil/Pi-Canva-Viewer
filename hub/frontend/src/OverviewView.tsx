import { useState } from "react";
import { api, type Device, type Media, type Playlist } from "./api";
import { Icon } from "./icons";
import { ScreenSettings } from "./ScreenPanel";
import { groupByLocation } from "./locations";
import { SlideThumb, useScreenshot } from "./ui";

type Props = {
  devices: Device[]; playlists: Playlist[]; media: Media[];
  nav: (h: string) => void; refresh: () => void; refreshPlaylists: () => void;
  toast: (t: string, err?: boolean) => void;
};

export default function OverviewView({ devices, playlists, media, nav, refresh, refreshPlaylists, toast }: Props) {
  const [cfgDev, setCfgDev] = useState<Device | null>(null);
  const approved = devices.filter((d) => d.status === "approved");
  const pending = devices.filter((d) => d.status === "pending");
  const onlineCount = approved.filter((d) => d.online).length;
  const emptyCount = approved.filter((d) => d.effective_item_count === 0).length;

  const approve = async (d: Device) => {
    try { await api.patch(d.id, { approved: true }); toast((d.name || "Screen") + " freigegeben"); refresh(); }
    catch (e) { toast((e as Error).message, true); }
  };

  return (
    <div className="page">
      <div className="page-in wide">
        <div className="ov-head">
          <div>
            <h2>Alle Räume auf einen Blick</h2>
            <p className="muted">
              {approved.length} {approved.length === 1 ? "Screen" : "Screens"} · {onlineCount} online
              {emptyCount > 0 && <> · <span className="warn-t">{emptyCount} ohne Inhalt</span></>}
            </p>
          </div>
          <div className="row">
            <button className="btn" onClick={() => nav("#/playlists")}><Icon n="layers" size={16} />Playlists ({playlists.length})</button>
            <button className="btn primary" onClick={() => nav("#/schedules")}><Icon n="calendar" size={16} />Zeitpläne</button>
          </div>
        </div>

        {pending.length > 0 && (
          <div className="card ov-pending">
            <div className="card-h" style={{ marginBottom: 8 }}>
              <div>
                <h3>Neue Screens warten auf Freigabe</h3>
                <p className="muted">Ein neuer Raspberry Pi hat sich im Netzwerk gemeldet.</p>
              </div>
            </div>
            <div className="cs-list">
              {pending.map((d) => (
                <div key={d.id} className="cs-row">
                  <div className="cs-main"><b>{d.name || "Neuer Screen"}</b><span className="muted small">Wartet auf Freigabe</span></div>
                  <button className="btn primary sm" onClick={() => approve(d)}>Freigeben</button>
                </div>
              ))}
            </div>
          </div>
        )}

        {approved.length === 0 ? (
          <div className="empty" style={{ minHeight: 320 }}>
            <Icon n="monitor" size={38} />
            <h3>Noch kein Screen verbunden</h3>
            <p className="muted">Sobald ein Raspberry Pi startet, erscheint er hier zur Freigabe.</p>
          </div>
        ) : (
          <>
            {groupByLocation(approved).map((g) => (
              <section key={g.location} className="ov-loc">
                <h3 className="ov-loc-h">{g.location}</h3>
                <div className="ov-grid">
                  {g.items.map((d) => (
                    <OverviewCard
                      key={d.id} dev={d} playlists={playlists} media={media}
                      onOpen={() => nav("#/screens/" + encodeURIComponent(d.id))}
                      onSettings={() => setCfgDev(d)}
                      onSwitchPlaylist={async (pid) => {
                        try {
                          await api.patch(d.id, { default_playlist_id: pid });
                          toast("Playlist gewechselt");
                          refresh(); refreshPlaylists();
                        } catch (e) { toast((e as Error).message, true); }
                      }}
                    />
                  ))}
                </div>
              </section>
            ))}
          </>
        )}
      </div>

      {cfgDev && (
        <ScreenSettings
          dev={cfgDev} onClose={() => setCfgDev(null)} refresh={refresh} toast={toast}
          onDeleted={() => { setCfgDev(null); refresh(); }}
        />
      )}
    </div>
  );
}

function OverviewCard({
  dev, playlists, media, onOpen, onSettings, onSwitchPlaylist,
}: {
  dev: Device; playlists: Playlist[]; media: Media[];
  onOpen: () => void; onSettings: () => void; onSwitchPlaylist: (pid: number | null) => void;
}) {
  const shot = useScreenshot(dev.id, dev.has_screenshot ? dev.config_version : -1);
  const isEmpty = dev.effective_item_count === 0;
  const emptyText = !dev.active_playlist_id ? "Kein Inhalt geplant" : "Playlist leer";

  return (
    <div className={"ov-card" + (isEmpty ? " is-empty" : "")}>
      <div className="ov-prev" onClick={onOpen} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onOpen()}>
        {dev.has_screenshot && shot ? (
          <img src={shot} alt={dev.name} className="mp" />
        ) : dev.preview_item ? (
          <SlideThumb it={dev.preview_item} big media={media} />
        ) : (
          <div className="ov-empty-prev">
            <Icon n="alert" size={28} />
            <span>{emptyText}</span>
          </div>
        )}
        <div className="ov-badges-tl">
          <span className={"badge " + (dev.online ? "ok" : "off")}><i />{dev.online ? "Online" : "Offline"}</span>
        </div>
        {isEmpty && (
          <div className="ov-badges-tr">
            <span className="pill warn"><Icon n="alert" size={12} />{emptyText}</span>
          </div>
        )}
      </div>

      <div className="ov-body">
        <div className="ov-top">
          <div className="ov-title" onClick={onOpen} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onOpen()}>
            <b>{dev.name || "Screen"}</b>
            {dev.location && <span className="pill loc">{dev.location}</span>}
            {dev.room && dev.room !== dev.location && <span className="muted small">{dev.room}</span>}
          </div>
          <button className="ibtn tiny" title="Einstellungen" onClick={onSettings}><Icon n="gear" size={16} /></button>
        </div>

        <div className="ov-info">
          {dev.active_schedule_label ? (
            <span className="pill active-sched"><Icon n="clock" size={11} />Zeitplan: {dev.active_schedule_label}</span>
          ) : (
            <span className="muted small">
              {dev.active_playlist_name ? dev.active_playlist_name : "Keine Playlist"}
              {" · "}
              {dev.effective_item_count} {dev.effective_item_count === 1 ? "Slide" : "Slides"}
            </span>
          )}
          {dev.content_schedule_count > 0 && !dev.active_schedule_label && (
            <span className="pill">{dev.content_schedule_count} Zeitfenster</span>
          )}
        </div>

        <div className="ov-foot">
          <select
            aria-label="Standard-Playlist"
            value={dev.default_playlist_id ?? ""}
            onChange={(e) => onSwitchPlaylist(e.target.value ? Number(e.target.value) : null)}
          >
            <option value="">Keine Standard-Playlist</option>
            {playlists.map((p) => (
              <option key={p.id} value={p.id}>{p.name} ({p.enabled_count})</option>
            ))}
          </select>
          <button className="btn sm" onClick={onOpen}>Öffnen</button>
        </div>
      </div>
    </div>
  );
}
