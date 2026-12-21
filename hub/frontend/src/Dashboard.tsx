import { useEffect, useState } from "react";
import { api, Device, fmtTime } from "./api";

export default function Dashboard() {
  const [devs, setDevs] = useState<Device[] | null>(null);
  const [err, setErr] = useState("");
  const load = () => api.devices().then((d) => { setDevs(d); setErr(""); }).catch((e) => setErr(e.message));
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, []);
  const act = (p: Promise<unknown>) => p.then(load).catch((e) => alert(e.message));

  const edit = (d: Device) => {
    const name = prompt("Name", d.name); if (name === null) return;
    const room = prompt("Raum", d.room || ""); if (room === null) return;
    act(api.patch(d.id, { name, room }));
  };

  return (
    <section>
      <h1>Geräte</h1>
      {err && <p className="err">{err}</p>}
      {devs && devs.length === 0 && <p className="muted">Noch keine Geräte registriert. Client auf einem Pi installieren – er erscheint hier als „Pending“.</p>}
      <div className="grid">
        {devs?.map((d) => (
          <div className="card device" key={d.id}>
            <div className="row between">
              <a href={"#/device/" + encodeURIComponent(d.id)} className="title">{d.name || d.id}</a>
              <span className={"badge " + (d.online ? "ok" : "off")}>{d.online ? "Online" : "Offline"}</span>
            </div>
            <span className={"badge " + d.status}>{d.status}</span>
            <dl>
              <dt>ID</dt><dd>{d.id}</dd>
              <dt>Raum</dt><dd>{d.room || "–"}</dd>
              <dt>IP</dt><dd>{d.ip || "–"}</dd>
              <dt>Heartbeat</dt><dd>{fmtTime(d.last_seen)}</dd>
              <dt>View</dt><dd>{d.current_view || "–"}</dd>
              <dt>Playlist</dt><dd>{d.playlist_count} Items</dd>
            </dl>
            <div className="row wrap">
              {d.status !== "approved" && <button className="primary" onClick={() => act(api.patch(d.id, { status: "approved" }))}>Freischalten</button>}
              <a className="btn" href={"#/device/" + encodeURIComponent(d.id)}>Konfigurieren</a>
              <button onClick={() => edit(d)}>Umbenennen</button>
              <button className="danger" onClick={() => confirm("Gerät " + (d.name || d.id) + " löschen?") && act(api.remove(d.id))}>Löschen</button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
