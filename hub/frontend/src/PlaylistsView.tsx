import { useCallback, useEffect, useMemo, useState } from "react";
import { api, fmtDur, type Device, type Folder, type Item, type ItemIn, type ItemType, type Media, type Playlist, type PlaylistDetail } from "./api";
import { Icon } from "./icons";
import MediaExplorer from "./MediaExplorer";
import { AddSlideModal, type Draft } from "./ScreenPanel";
import { Confirm, Modal, SlideThumb, Switch, TYPE_META } from "./ui";

let pkseq = 10000;
const toDraft = (it: Item): Draft => ({
  k: pkseq++, type: it.type, label: it.label, media_id: it.media_id, url: it.url,
  duration_s: it.duration_s, options: it.options || {}, enabled: it.enabled, media: it.media ?? null,
});
const strip = ({ k: _k, media: _m, ...r }: Draft): ItemIn => r;
const num = (v: string) => (v === "" ? null : Number(v));
const itemDur = (it: Draft) => it.duration_s ?? it.media?.duration_s ?? 0;
const stem = (n: string) => n.replace(/\.[^.]+$/, "");

type Props = {
  playlists: Playlist[]; selectedId: number | null;
  devices: Device[]; media: Media[]; folders: Folder[];
  nav: (h: string) => void; refresh: () => void; refreshPlaylists: () => void; refreshMedia: () => void;
  toast: (t: string, err?: boolean) => void;
};

export default function PlaylistsView(p: Props) {
  const { playlists, devices, media, toast, refresh, refreshPlaylists } = p;
  const approved = useMemo(() => devices.filter((d) => d.status === "approved"), [devices]);
  const activeId = (p.selectedId && playlists.some((x) => x.id === p.selectedId)) ? p.selectedId : (playlists[0]?.id ?? null);

  const [detail, setDetail] = useState<PlaylistDetail | null>(null);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [items, setItems] = useState<Draft[]>([]);
  const [base, setBase] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [sel, setSel] = useState(0);
  const [saving, setSaving] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [newOpen, setNewOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [delOpen, setDelOpen] = useState(false);
  const [pickFor, setPickFor] = useState<number | null>(null);

  const serial = (n: string, d: string, it: Draft[]) => JSON.stringify([n.trim(), d.trim(), it.map(strip)]);

  const loadDetail = useCallback((id: number) => {
    let alive = true;
    setLoaded(false);
    api.playlist(id).then((pl) => {
      if (!alive) return;
      const it = pl.items.map(toDraft);
      setDetail(pl); setName(pl.name); setDesc(pl.description || "");
      setItems(it); setBase(serial(pl.name, pl.description || "", it));
      setSel(0); setLoaded(true);
    }).catch((e) => toast(e.message, true));
    return () => { alive = false; };
  }, [toast]);

  useEffect(() => {
    if (activeId !== null) return loadDetail(activeId);
    setDetail(null); setLoaded(false);
  }, [activeId, loadDetail]);

  const dirty = loaded && detail !== null && serial(name, desc, items) !== base;
  const cur = items[Math.min(sel, items.length - 1)] as Draft | undefined;
  const curIdx = cur ? Math.min(sel, items.length - 1) : -1;
  const total = useMemo(() => items.filter((i) => i.enabled).reduce((a, i) => a + itemDur(i), 0), [items]);
  const assignedIds = useMemo(() => new Set((detail?.assigned_devices || []).map((d) => d.id)), [detail]);

  const upd = (i: number, patch: Partial<Draft>) => setItems((a) => a.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const setOpt = (i: number, k: string, v: number | boolean | null) => setItems((a) => a.map((x, j) => {
    if (j !== i) return x;
    const o = { ...x.options };
    if (v === null) delete o[k]; else o[k] = v;
    return { ...x, options: o };
  }));
  const move = (i: number, d: number) => {
    const j = i + d; if (j < 0 || j >= items.length) return;
    setItems((a) => { const b = [...a]; [b[i], b[j]] = [b[j], b[i]]; return b; });
    setSel(j);
  };
  const remove = (i: number) => { setItems((a) => a.filter((_, j) => j !== i)); setSel((s) => Math.max(0, Math.min(s, items.length - 2))); };
  const addItem = (d: Omit<Draft, "k">) => { setItems((a) => [...a, { ...d, k: pkseq++ }]); setSel(items.length); setAddOpen(false); };

  const save = async () => {
    if (!detail || !name.trim()) return;
    setSaving(true);
    try {
      const r = await api.updatePlaylist(detail.id, { name: name.trim(), description: desc.trim(), items: items.map(strip) });
      const it = r.items.map(toDraft);
      setDetail(r); setName(r.name); setDesc(r.description || "");
      setItems(it); setBase(serial(r.name, r.description || "", it));
      const n = r.pushed_devices?.length || 0;
      toast(n > 0 ? "Gespeichert & an " + n + (n === 1 ? " Screen" : " Screens") + " gesendet" : "Playlist gespeichert");
      refreshPlaylists(); refresh();
    } catch (e) { toast((e as Error).message, true); }
    finally { setSaving(false); }
  };

  const toggleAssign = async (devId: string) => {
    if (!detail) return;
    const next = new Set(assignedIds);
    if (next.has(devId)) next.delete(devId); else next.add(devId);
    try {
      const r = await api.assignPlaylist(detail.id, [...next]);
      setDetail(r);
      toast("Screen-Zuweisung aktualisiert");
      refreshPlaylists(); refresh();
    } catch (e) { toast((e as Error).message, true); }
  };

  const createNew = async () => {
    if (!newName.trim()) return;
    try {
      const pl = await api.createPlaylist({ name: newName.trim(), description: "", items: [] });
      setNewName(""); setNewOpen(false);
      toast("Playlist „" + pl.name + "“ erstellt");
      refreshPlaylists();
      p.nav("#/playlists/" + pl.id);
    } catch (e) { toast((e as Error).message, true); }
  };

  const duplicate = async () => {
    if (!detail) return;
    try {
      const dup = await api.duplicatePlaylist(detail.id);
      toast("Kopiert als „" + dup.name + "“");
      refreshPlaylists();
      p.nav("#/playlists/" + dup.id);
    } catch (e) { toast((e as Error).message, true); }
  };

  return (
    <div className="screens">
      <aside className="sidebar">
        <div className="side-head">
          <span className="side-sec" style={{ padding: 0 }}>Playlists ({playlists.length})</span>
          <button className="btn sm primary" onClick={() => setNewOpen(true)}><Icon n="plus" size={14} />Neu</button>
        </div>
        <div className="side-scroll">
          {playlists.length === 0 ? (
            <p className="muted pad">Noch keine Playlists.</p>
          ) : (
            playlists.map((pl) => (
              <div key={pl.id} className={"srow" + (pl.id === activeId ? " on" : "")} onClick={() => p.nav("#/playlists/" + pl.id)}>
                <Icon n="layers" size={16} />
                <div className="srow-t">
                  <b>{pl.name}</b>
                  <span>
                    {pl.enabled_count} {pl.enabled_count === 1 ? "Slide" : "Slides"}
                    {pl.assigned_devices.length > 0 && " · " + pl.assigned_devices.length + (pl.assigned_devices.length === 1 ? " Screen" : " Screens")}
                  </span>
                </div>
              </div>
            ))
          )}
        </div>
      </aside>

      {detail ? (
        <>
          <main className="sc-main">
            <header className="sc-head">
              <div className="sc-title" style={{ flex: 1 }}>
                <input className="pl-title-in" value={name} onChange={(e) => setName(e.target.value)} aria-label="Playlist-Name" />
                {dirty && <span className="chip warn">Ungespeichert</span>}
              </div>
              <div className="sc-actions">
                <button className="ibtn" title="Playlist duplizieren" onClick={duplicate}><Icon n="copy" /></button>
                <button className="ibtn danger" title="Playlist löschen" onClick={() => setDelOpen(true)}><Icon n="trash" /></button>
                <span className="vsep" />
                {dirty && <button className="btn" disabled={saving} onClick={save}>{saving ? "Speichere…" : "Änderungen speichern"}</button>}
                <button className="btn primary" onClick={() => setAddOpen(true)}><Icon n="plus" size={16} />Slide hinzufügen</button>
              </div>
            </header>

            <div className="subbar">
              <span className="muted small" style={{ marginRight: 2 }}>Auf Screens ausspielen:</span>
              {approved.length === 0 ? (
                <span className="muted small">Keine Screens</span>
              ) : (
                approved.map((d) => {
                  const on = assignedIds.has(d.id);
                  return (
                    <button key={d.id} className={"chip clickable" + (on ? " on" : "")} onClick={() => toggleAssign(d.id)}>
                      <i className={"dot sm " + (d.online ? "ok" : "off")} />{d.name || "Screen"}
                    </button>
                  );
                })
              )}
              <span className="chip" style={{ marginLeft: "auto" }}><Icon n="clock" size={14} />Loop {total ? fmtDur(total) : "–"}</span>
              <span className="chip">{items.filter((i) => i.enabled).length}/{items.length} aktiv</span>
            </div>

            {!loaded ? <div className="muted pad">Lade …</div> : items.length === 0 ? (
              <div className="empty-drop big" onClick={() => setAddOpen(true)}>
                <Icon n="screenplus" size={34} /><b>Noch keine Slides</b><span>Klicke auf „Slide hinzufügen“, um Inhalte für diese Playlist anzulegen.</span>
              </div>
            ) : (
              <div className="ptable">
                <div className="pt-head"><span>#</span><span>Vorschau</span><span>Name</span><span>Dauer</span><span>Typ</span><span>Aktiv</span><span /></div>
                {items.map((it, i) => (
                  <div key={it.k} className={"pt-row" + (i === curIdx ? " on" : "") + (it.enabled ? "" : " off")} onClick={() => setSel(i)}>
                    <span className="pt-n">{i + 1}</span>
                    <div className="pt-th"><SlideThumb it={it} media={media} /></div>
                    <div className="pt-name"><b>{it.label || TYPE_META[it.type].label}</b><span className="muted">{it.type === "image" || it.type === "video" ? it.media?.filename ?? "Kein Medium gewählt" : it.url ? (it.url.startsWith("data:") ? "HTML-Widget (eingebettet)" : it.url.replace(/^https?:\/\/(www\.)?/, "")) : TYPE_META[it.type].desc}</span></div>
                    <span className="pt-dur">{itemDur(it) ? fmtDur(itemDur(it)) : "–"}</span>
                    <span><span className={"pill t-" + it.type}>{TYPE_META[it.type].pill}</span></span>
                    <span onClick={(e) => e.stopPropagation()}><Switch on={it.enabled} label="Aktiv" onChange={(v) => upd(i, { enabled: v })} /></span>
                    <span className="pt-act" onClick={(e) => e.stopPropagation()}>
                      <button className="ibtn tiny" disabled={i === 0} title="Nach oben" onClick={() => move(i, -1)}><Icon n="up" size={16} /></button>
                      <button className="ibtn tiny" disabled={i === items.length - 1} title="Nach unten" onClick={() => move(i, 1)}><Icon n="down" size={16} /></button>
                      <button className="ibtn tiny danger" title="Entfernen" onClick={() => remove(i)}><Icon n="trash" size={16} /></button>
                    </span>
                  </div>
                ))}
              </div>
            )}
          </main>

          <aside className="inspector">
            <div className="insp-tabs"><button className="on">Slide</button></div>
            {cur ? (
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
                </div>
              </>
            ) : (
              <div className="insp-empty muted">Wähle links einen Slide aus oder füge einen neuen hinzu.</div>
            )}
          </aside>
        </>
      ) : (
        <main className="sc-main span2">
          <div className="callout">
            <Icon n="layers" size={38} />
            <h2>Keine Playlist ausgewählt</h2>
            <p className="muted">Erstelle eine Playlist, um sie einem oder mehreren Screens zuzuweisen.</p>
            <button className="btn primary" onClick={() => setNewOpen(true)}><Icon n="plus" size={16} />Neue Playlist</button>
          </div>
        </main>
      )}

      {addOpen && <AddSlideModal media={media} folders={p.folders} devices={devices} onClose={() => setAddOpen(false)} onAdd={addItem} onChange={p.refreshMedia} toast={toast} />}
      {newOpen && (
        <Modal
          title="Neue Playlist"
          onClose={() => setNewOpen(false)}
          footer={<><button className="btn" onClick={() => setNewOpen(false)}>Abbrechen</button><button className="btn primary" disabled={!newName.trim()} onClick={createNew}>Erstellen</button></>}
        >
          <label className="fld">Name
            <input autoFocus value={newName} onChange={(e) => setNewName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && createNew()} placeholder="z. B. Sonntag Lobby, Youth Night" />
          </label>
        </Modal>
      )}
      {delOpen && detail && (
        <Confirm
          title="Playlist löschen?"
          text={"„" + detail.name + "“ wird entfernt. Zugewiesene Screens und zugehörige Content-Zeitpläne werden geleert."}
          confirm="Löschen" onNo={() => setDelOpen(false)}
          onYes={async () => {
            try { await api.deletePlaylist(detail.id); toast("Playlist gelöscht"); refreshPlaylists(); refresh(); p.nav("#/playlists"); }
            catch (e) { toast((e as Error).message, true); }
            finally { setDelOpen(false); }
          }}
        />
      )}
      {pickFor !== null && items[pickFor] && (
        <Modal wide xl title={"Medium wählen – " + (items[pickFor].type === "video" ? "Videos" : "Bilder")} onClose={() => setPickFor(null)}>
          <MediaExplorer media={media} folders={p.folders} devices={devices} onChange={p.refreshMedia} toast={toast}
            pick={{ type: items[pickFor].type === "video" ? "video" : "image", onPick: (m) => { const i = pickFor; setPickFor(null); upd(i, { media_id: m.id, media: m, label: !items[i].label || items[i].label === TYPE_META[items[i].type].label ? stem(m.filename) : items[i].label, duration_s: items[i].type === "video" ? null : items[i].duration_s ?? 30 }); } }} />
        </Modal>
      )}
    </div>
  );
}
