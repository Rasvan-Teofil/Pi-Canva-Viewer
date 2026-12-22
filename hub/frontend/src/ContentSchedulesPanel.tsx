import { useMemo, useState } from "react";
import { api, type ContentSchedule, type ContentScheduleIn, type Device, type Playlist } from "./api";
import { Icon } from "./icons";
import { Confirm, DAYS, daysLabel, fmtDays, Modal, parseDays, Switch } from "./ui";

const PRESETS = [
  { label: "Mo–Fr", days: "1-5" },
  { label: "Sa–So", days: "6-7" },
  { label: "Sonntag", days: "7" },
  { label: "Mittwoch", days: "3" },
  { label: "Alle Tage", days: "1-7" },
];

export function ContentScheduleModal({
  devices, playlists, fixedDeviceId, initial, onClose, onSaved, toast,
}: {
  devices: Device[]; playlists: Playlist[]; fixedDeviceId?: string;
  initial?: ContentSchedule | null; onClose: () => void; onSaved: () => void;
  toast: (t: string, err?: boolean) => void;
}) {
  const approved = useMemo(() => devices.filter((d) => d.status === "approved"), [devices]);
  const [deviceId, setDeviceId] = useState(fixedDeviceId || initial?.device_id || approved[0]?.id || "");
  const [playlistId, setPlaylistId] = useState<number>(initial?.playlist_id ?? playlists[0]?.id ?? 0);
  const [label, setLabel] = useState(initial?.label || "");
  const [days, setDays] = useState(initial?.days || "7");
  const [start, setStart] = useState(initial?.start_time || "09:00");
  const [end, setEnd] = useState(initial?.end_time || "13:00");
  const [priority, setPriority] = useState(initial?.priority ?? 0);
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);
  const [saving, setSaving] = useState(false);

  const daySet = parseDays(days);
  const toggleDay = (d: number) => {
    const n = new Set(daySet);
    if (n.has(d)) n.delete(d); else n.add(d);
    if (n.size) setDays(fmtDays(n));
  };

  const submit = async () => {
    if (!deviceId || !playlistId) return;
    setSaving(true);
    try {
      const body: ContentScheduleIn = {
        playlist_id: playlistId, label: label.trim(), days,
        start_time: start, end_time: end, priority, enabled,
      };
      if (initial) {
        await api.patchContentSchedule(initial.id, body);
        toast("Content-Zeitplan aktualisiert");
      } else {
        await api.createContentSchedule(deviceId, body);
        toast("Content-Zeitplan angelegt");
      }
      onSaved();
      onClose();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      title={initial ? "Zeitfenster bearbeiten" : "Zeitfenster planen"}
      onClose={onClose}
      footer={<>
        <button className="btn" onClick={onClose}>Abbrechen</button>
        <button className="btn primary" disabled={saving || !deviceId || !playlistId} onClick={submit}>
          {saving ? "Speichere…" : "Speichern"}
        </button>
      </>}
    >
      <div className="stack">
        {!fixedDeviceId && !initial && (
          <label className="fld">Screen / Raum
            <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)}>
              {approved.map((d) => <option key={d.id} value={d.id}>{d.name || "Screen"}</option>)}
            </select>
          </label>
        )}
        <label className="fld">Playlist
          <select value={playlistId} onChange={(e) => setPlaylistId(Number(e.target.value))}>
            {playlists.length === 0 && <option value={0}>Erst eine Playlist anlegen</option>}
            {playlists.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.enabled_count} Slides)</option>)}
          </select>
        </label>
        <label className="fld">Bezeichnung (optional)
          <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="z. B. Sonntags-Loop, Youth Night" />
        </label>
        <div className="fld">Wochentage
          <div className="preset-row">
            {PRESETS.map((pr) => (
              <button key={pr.days} type="button" className={"chip" + (days === pr.days ? " on" : "")} onClick={() => setDays(pr.days)}>
                {pr.label}
              </button>
            ))}
          </div>
          <div className="days">
            {DAYS.map((d, i) => (
              <button key={d} type="button" className={"day" + (daySet.has(i + 1) ? " on" : "")} onClick={() => toggleDay(i + 1)}>{d}</button>
            ))}
          </div>
        </div>
        <div className="grid2">
          <label className="fld">Von<input type="time" value={start} onChange={(e) => setStart(e.target.value)} /></label>
          <label className="fld">Bis<input type="time" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
        </div>
        <div className="grid2">
          <label className="fld">Priorität (bei Überschneidung)
            <input type="number" min={-100} max={100} value={priority} onChange={(e) => setPriority(Number(e.target.value) || 0)} />
          </label>
          <div className="fld inline" style={{ alignSelf: "end", paddingBottom: 8 }}>
            <span>Aktiv</span>
            <Switch on={enabled} label="Aktiv" onChange={setEnabled} />
          </div>
        </div>
        <p className="muted small">
          {daysLabel(days)}, {start} – {end} Uhr. Außerhalb geplanter Fenster läuft automatisch die Standard-Playlist des Screens.
        </p>
      </div>
    </Modal>
  );
}

export function RoomContentSchedules({
  dev, devices, playlists, schedules, onChanged, toast,
}: {
  dev: Device; devices: Device[]; playlists: Playlist[]; schedules: ContentSchedule[];
  onChanged: () => void; toast: (t: string, err?: boolean) => void;
}) {
  const [modal, setModal] = useState<ContentSchedule | "new" | null>(null);
  const [del, setDel] = useState<ContentSchedule | null>(null);
  const mine = useMemo(() => schedules.filter((s) => s.device_id === dev.id), [schedules, dev.id]);

  const toggle = async (cs: ContentSchedule, on: boolean) => {
    try { await api.patchContentSchedule(cs.id, { enabled: on }); onChanged(); }
    catch (e) { toast((e as Error).message, true); }
  };

  return (
    <div className="sched">
      <div className="card">
        <div className="card-h">
          <div>
            <h3>Content-Zeitpläne</h3>
            <p className="muted">Wechselt zu geplanten Zeiten automatisch auf eine andere Playlist (z. B. Sonntagmorgen oder Youth).</p>
          </div>
          <button className="btn primary sm" disabled={playlists.length === 0} onClick={() => setModal("new")}>
            <Icon n="plus" size={15} />Zeitfenster planen
          </button>
        </div>

        {mine.length === 0 ? (
          <div className="empty-inline muted">
            Keine Zeitfenster für diesen Screen geplant. Es läuft dauerhaft die Standard-Playlist
            {dev.default_playlist_name ? " „" + dev.default_playlist_name + "“" : ""}.
          </div>
        ) : (
          <div className="cs-list">
            {mine.map((cs) => (
              <div key={cs.id} className={"cs-row" + (cs.enabled ? "" : " dim") + (cs.is_active ? " active" : "")}>
                <div className="cs-main">
                  <div className="cs-title">
                    <b>{cs.label || cs.playlist_name}</b>
                    {cs.is_active && <span className="pill active-sched">Aktiv</span>}
                    {cs.priority > 0 && <span className="pill">Prio {cs.priority}</span>}
                  </div>
                  <span className="muted small">
                    {daysLabel(cs.days)} · {cs.start_time} – {cs.end_time} Uhr · Playlist: <b>{cs.playlist_name}</b>
                  </span>
                </div>
                <div className="cs-acts">
                  <Switch on={cs.enabled} label="Aktiv" onChange={(v) => toggle(cs, v)} />
                  <button className="ibtn tiny" title="Bearbeiten" onClick={() => setModal(cs)}><Icon n="edit" size={15} /></button>
                  <button className="ibtn tiny" title="Löschen" onClick={() => setDel(cs)}><Icon n="trash" size={15} /></button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {modal && (
        <ContentScheduleModal
          devices={devices} playlists={playlists} fixedDeviceId={dev.id}
          initial={modal === "new" ? null : modal}
          onClose={() => setModal(null)} onSaved={onChanged} toast={toast}
        />
      )}
      {del && (
        <Confirm
          title="Zeitfenster löschen?"
          text={"„" + (del.label || del.playlist_name) + "“ (" + daysLabel(del.days) + ", " + del.start_time + "–" + del.end_time + ") wird entfernt."}
          confirm="Löschen" onNo={() => setDel(null)}
          onYes={async () => {
            try { await api.deleteContentSchedule(del.id); toast("Zeitfenster gelöscht"); onChanged(); }
            catch (e) { toast((e as Error).message, true); }
            finally { setDel(null); }
          }}
        />
      )}
    </div>
  );
}

export function WeeklyCalendarView({
  devices, playlists, schedules, onChanged, toast,
}: {
  devices: Device[]; playlists: Playlist[]; schedules: ContentSchedule[];
  onChanged: () => void; toast: (t: string, err?: boolean) => void;
}) {
  const [roomFilter, setRoomFilter] = useState<string>("all");
  const [modal, setModal] = useState<ContentSchedule | "new" | null>(null);
  const [del, setDel] = useState<ContentSchedule | null>(null);
  const approved = useMemo(() => devices.filter((d) => d.status === "approved"), [devices]);

  const filtered = useMemo(
    () => (roomFilter === "all" ? schedules : schedules.filter((s) => s.device_id === roomFilter)),
    [schedules, roomFilter],
  );

  const byDay = useMemo(() => {
    const map: Record<number, ContentSchedule[]> = { 1: [], 2: [], 3: [], 4: [], 5: [], 6: [], 7: [] };
    for (const cs of filtered) {
      for (const d of parseDays(cs.days)) {
        if (map[d]) map[d].push(cs);
      }
    }
    for (const d of [1, 2, 3, 4, 5, 6, 7]) {
      map[d].sort((a, b) => a.start_time.localeCompare(b.start_time) || b.priority - a.priority);
    }
    return map;
  }, [filtered]);

  const todayIso = ((new Date().getDay() + 6) % 7) + 1;

  return (
    <div className="cal-wrap">
      <div className="cal-bar">
        <div className="preset-row">
          <button className={"chip" + (roomFilter === "all" ? " on" : "")} onClick={() => setRoomFilter("all")}>Alle Screens</button>
          {approved.map((d) => (
            <button key={d.id} className={"chip" + (roomFilter === d.id ? " on" : "")} onClick={() => setRoomFilter(d.id)}>
              {d.name || "Screen"}
            </button>
          ))}
        </div>
        <button className="btn primary" disabled={approved.length === 0 || playlists.length === 0} onClick={() => setModal("new")}>
          <Icon n="plus" size={16} />Zeitfenster planen
        </button>
      </div>

      <div className="cal-grid">
        {DAYS.map((dayName, idx) => {
          const dNum = idx + 1;
          const slots = byDay[dNum];
          return (
            <div key={dayName} className={"cal-col" + (dNum === todayIso ? " today" : "")}>
              <div className="cal-col-h">
                <b>{dayName}</b>
                {dNum === todayIso && <span className="pill active-sched">Heute</span>}
              </div>
              <div className="cal-slots">
                {slots.length === 0 ? (
                  <div className="cal-empty muted">Standard</div>
                ) : (
                  slots.map((cs) => (
                    <button
                      key={cs.id + "-" + dNum}
                      className={"cal-slot" + (cs.enabled ? "" : " dim") + (cs.is_active ? " active" : "")}
                      onClick={() => setModal(cs)}
                    >
                      <span className="cal-time">{cs.start_time} – {cs.end_time}</span>
                      <b>{cs.label || cs.playlist_name}</b>
                      <span className="cal-meta">{cs.device_name} · {cs.playlist_name}</span>
                    </button>
                  ))
                )}
              </div>
            </div>
          );
        })}
      </div>

      <div className="card">
        <div className="card-h">
          <div>
            <h3>Alle Regeln</h3>
            <p className="muted">Außerhalb dieser Zeiten zeigt jeder Screen seine Standard-Playlist.</p>
          </div>
        </div>
        {filtered.length === 0 ? (
          <div className="empty-inline muted">Noch keine Content-Zeitpläne angelegt.</div>
        ) : (
          <div className="cs-list">
            {filtered.map((cs) => (
              <div key={cs.id} className={"cs-row" + (cs.enabled ? "" : " dim") + (cs.is_active ? " active" : "")}>
                <div className="cs-main">
                  <div className="cs-title">
                    <b>{cs.label || cs.playlist_name}</b>
                    <span className="pill">{cs.device_name}</span>
                    {cs.is_active && <span className="pill active-sched">Aktiv</span>}
                  </div>
                  <span className="muted small">
                    {daysLabel(cs.days)} · {cs.start_time} – {cs.end_time} Uhr · Playlist: <b>{cs.playlist_name}</b>
                  </span>
                </div>
                <div className="cs-acts">
                  <Switch on={cs.enabled} label="Aktiv" onChange={async (v) => {
                    try { await api.patchContentSchedule(cs.id, { enabled: v }); onChanged(); }
                    catch (e) { toast((e as Error).message, true); }
                  }} />
                  <button className="ibtn tiny" title="Bearbeiten" onClick={() => setModal(cs)}><Icon n="edit" size={15} /></button>
                  <button className="ibtn tiny" title="Löschen" onClick={() => setDel(cs)}><Icon n="trash" size={15} /></button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {modal && (
        <ContentScheduleModal
          devices={devices} playlists={playlists}
          fixedDeviceId={roomFilter !== "all" && modal === "new" ? roomFilter : undefined}
          initial={modal === "new" ? null : modal}
          onClose={() => setModal(null)} onSaved={onChanged} toast={toast}
        />
      )}
      {del && (
        <Confirm
          title="Zeitfenster löschen?"
          text={"„" + (del.label || del.playlist_name) + "“ für " + del.device_name + " wird entfernt."}
          confirm="Löschen" onNo={() => setDel(null)}
          onYes={async () => {
            try { await api.deleteContentSchedule(del.id); toast("Zeitfenster gelöscht"); onChanged(); }
            catch (e) { toast((e as Error).message, true); }
            finally { setDel(null); }
          }}
        />
      )}
    </div>
  );
}
