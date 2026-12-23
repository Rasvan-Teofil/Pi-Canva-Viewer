import { useCallback, useEffect, useMemo, useState } from "react";
import { api, blobUrl, type Device, type Playlist } from "./api";
import { Icon } from "./icons";
import { SlideThumb, Switch } from "./ui";

type Toast = { id: number; t: string; err: boolean };

export default function RemoteView() {
  const [devices, setDevices] = useState<Device[]>([]);
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [dev, setDev] = useState<Device | null>(null);
  const [shot, setShot] = useState<string | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [busy, setBusy] = useState(false);
  const seq = { n: 1 };

  const toast = useCallback((t: string, err = false) => {
    const id = seq.n++;
    setToasts((a) => [...a, { id, t, err }]);
    setTimeout(() => setToasts((a) => a.filter((x) => x.id !== id)), err ? 5000 : 2800);
  }, []);

  const approved = useMemo(() => devices.filter((d) => d.status === "approved"), [devices]);

  const pick = useCallback((id: string) => {
    setDeviceId(id);
    try { localStorage.setItem("remote_device", id); } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    let alive = true;
    const load = () => {
      api.devices().then((ds) => { if (alive) setDevices(ds); }).catch(() => {});
      api.playlists().then((ps) => { if (alive) setPlaylists(ps); }).catch(() => {});
    };
    load();
    const t = setInterval(load, 4000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  useEffect(() => {
    if (!deviceId && approved.length) {
      let saved = "";
      try { saved = localStorage.getItem("remote_device") || ""; } catch { /* ignore */ }
      if (approved.some((d) => d.id === saved)) pick(saved);
      else pick(approved[0].id);
    }
  }, [approved, deviceId, pick]);

  useEffect(() => {
    if (!deviceId) { setDev(null); return; }
    let alive = true;
    const poll = () => api.device(deviceId).then((d) => { if (alive) setDev(d); }).catch(() => {});
    poll();
    const t = setInterval(poll, 2500);
    return () => { alive = false; clearInterval(t); };
  }, [deviceId]);

  useEffect(() => {
  let url: string | null = null;
  let alive = true;
  if (!dev?.has_screenshot) { setShot(null); return () => {}; }
  blobUrl("/api/devices/" + dev.id + "/screenshot").then((u) => {
    if (alive) { url = u; setShot(u); }
  }).catch(() => { if (alive) setShot(null); });
  return () => {
    alive = false;
    if (url) URL.revokeObjectURL(url);
  };
}, [dev?.id, dev?.has_screenshot, dev?.config_version]);

  const cmd = async (action: string, args: Record<string, unknown> = {}, ok = "Gesendet") => {
    if (!dev || busy) return;
    setBusy(true);
    try {
      await api.command(dev.id, action, args);
      toast(ok);
      setDev(await api.device(dev.id));
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };

  const patch = async (body: Parameters<typeof api.patch>[1], ok: string) => {
    if (!dev || busy) return;
    setBusy(true);
    try {
      setDev(await api.patch(dev.id, body));
      toast(ok);
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };

  const off = !dev?.online;
  const slideN = dev?.current_slide_count ?? 0;
  const slidePos = dev?.current_slide_index != null ? dev.current_slide_index + 1 : null;
  const isCanva = dev?.current_item?.type === "canva";
  const canvaPage = dev?.canva_page ?? 0;
  const canvaPages = dev?.canva_pages ?? 0;

  return (
    <div className="remote">
      <header className="remote-head">
        <div className="remote-brand">
          <span className="logo"><Icon n="monitor" size={16} /></span>
          <div>
            <b>Fernbedienung</b>
            <span className="muted small">Space Screens</span>
          </div>
        </div>
        <a className="remote-hub" href="/#/overview">Hub</a>
      </header>

      <div className="remote-body">
        <label className="fld remote-pick">
          Screen
          <select value={deviceId} onChange={(e) => pick(e.target.value)}>
            {approved.length === 0 && <option value="">Kein Screen</option>}
            {approved.map((d) => (
              <option key={d.id} value={d.id}>
                {d.room && d.room !== d.name ? `${d.name} · ${d.room}` : d.name || "Screen"}
                {d.online ? "" : " (offline)"}
              </option>
            ))}
          </select>
        </label>

        {dev && (
          <>
            <div className={"remote-status" + (dev.online ? "" : " off")}>
              <span className={"badge " + (dev.online ? "ok" : "")}><i />{dev.online ? "Online" : "Offline"}</span>
              <p className="remote-now">{dev.current_view || "Kein Inhalt"}</p>
              {slidePos != null && slideN > 0 && (
                <p className="muted small">Playlist · Slide {slidePos} / {slideN}</p>
              )}
              {dev.active_playlist_name && (
                <p className="muted small">{dev.active_playlist_name}{dev.rotation_enabled ? " · Loop an" : " · Loop aus"}</p>
              )}
              {dev.tv && <p className="muted small">TV: {dev.tv === "on" ? "An" : dev.tv === "off" ? "Aus" : dev.tv}</p>}
            </div>

            <div className="remote-preview">
              {shot ? (
                <img src={shot} alt="Live" />
              ) : dev.preview_item ? (
                <SlideThumb it={dev.preview_item} big />
              ) : (
                <div className="remote-preview-empty muted">Kein Vorschaubild</div>
              )}
            </div>

            <section className="remote-block">
              <h2>Playlist</h2>
              <div className="remote-row2">
                <button type="button" className="remote-btn" disabled={off || slideN < 2 || busy} onClick={() => cmd("goto", { delta: -1 }, "Vorheriger Slide")}>
                  <Icon n="left" size={22} />Zurück
                </button>
                <button type="button" className="remote-btn" disabled={off || slideN < 2 || busy} onClick={() => cmd("goto", { delta: 1 }, "Nächster Slide")}>
                  Weiter<Icon n="right" size={22} />
                </button>
              </div>
              <label className="fld">
                Playlist
                <select
                  disabled={busy}
                  value={dev.default_playlist_id ?? ""}
                  onChange={(e) => patch({ default_playlist_id: e.target.value ? Number(e.target.value) : null }, "Playlist gewechselt")}
                >
                  <option value="">Keine</option>
                  {playlists.map((pl) => (
                    <option key={pl.id} value={pl.id}>{pl.name}</option>
                  ))}
                </select>
              </label>
              <div className="remote-loop">
                <span>Auto-Loop</span>
                <Switch
                  on={dev.rotation_enabled}
                  label="Playlist-Loop"
                  onChange={(on) => patch({ rotation_enabled: on }, on ? "Loop an" : "Loop aus")}
                />
              </div>
            </section>

            <section className={"remote-block" + (isCanva ? "" : " dim")}>
              <h2>Canva-Folien</h2>
              {!isCanva ? (
                <p className="muted small">Aktueller Slide ist keine Canva-Präsentation.</p>
              ) : (
                <>
                  <p className="remote-canva-count">
                    Folie <b>{canvaPage || "–"}</b> {canvaPages > 0 && <>von <b>{canvaPages}</b></>}
                  </p>
                  <div className="remote-row2">
                    <button type="button" className="remote-btn" disabled={off || busy} onClick={() => cmd("canva_step", { delta: -1 }, "Vorherige Folie")}>
                      <Icon n="left" size={22} />Zurück
                    </button>
                    <button type="button" className="remote-btn" disabled={off || busy} onClick={() => cmd("canva_step", { delta: 1 }, "Nächste Folie")}>
                      Weiter<Icon n="right" size={22} />
                    </button>
                  </div>
                  <div className="remote-loop">
                    <span>Folien-Loop</span>
                    <Switch
                      on={dev.canva_autoplay !== false}
                      label="Canva-Autoplay"
                      onChange={(on) => cmd("canva_autoplay", { enabled: on }, on ? "Canva-Loop an" : "Canva-Loop aus")}
                    />
                  </div>
                </>
              )}
            </section>

            <section className="remote-block">
              <h2>TV</h2>
              <div className="remote-row2">
                <button type="button" className="remote-btn ok" disabled={off || busy} onClick={() => cmd("tv_on", {}, "TV an")}>
                  <Icon n="tvon" size={20} />An
                </button>
                <button type="button" className="remote-btn" disabled={off || busy} onClick={() => cmd("tv_off", {}, "TV aus")}>
                  <Icon n="tvoff" size={20} />Aus
                </button>
              </div>
            </section>
          </>
        )}
      </div>

      <div className="toasts remote-toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={"toast" + (t.err ? " err" : "")}>
            {t.err ? <Icon n="info" size={16} /> : <Icon n="check" size={16} />}{t.t}
          </div>
        ))}
      </div>
    </div>
  );
}