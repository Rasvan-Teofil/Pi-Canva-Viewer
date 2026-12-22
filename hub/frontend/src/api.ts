export type Device = {
  id: string; name: string; room: string | null; status: "pending" | "approved" | "disabled";
  approved: boolean; online: boolean; ip: string | null; last_seen: string | null;
  current_item_id: number | null; current_view: string | null; tv: string | null;
  config_version: number; agent_version: string | null; nav_hide_s: number; rotation_enabled: boolean;
  has_screenshot: boolean; playlist_count: number; created_at: string | null;
};
export type ItemType = "image" | "video" | "canva" | "web_embed" | "verse_board";
export type Item = {
  id?: number; type: ItemType; label: string; media_id: number | null; url: string | null;
  duration_s: number | null; options: Record<string, unknown>; enabled: boolean; media?: Media | null;
};
export type ItemIn = Omit<Item, "id" | "media">;
export type Folder = { name: string; count: number; created_at: string | null };
export type Schedule = { tv_on: string; tv_off: string; days: string; enabled: boolean };
export type Config = { version: number; items: Item[]; schedule: Schedule | null; nav_hide_s: number; rotation_enabled: boolean };
export type Media = { id: number; filename: string; mime: string; size_bytes: number; width: number | null; height: number | null; duration_s: number | null; url: string; used_in?: number; folder: string; created_at?: string | null; status?: "ready" | "processing" | "error"; error_message?: string | null; has_thumb?: boolean; thumb_url?: string | null };

export class ApiError extends Error { constructor(public status: number, msg: string, public data?: unknown) { super(msg); } }
const TK = "hub_admin_token";
export const getToken = () => localStorage.getItem(TK) || "";
export const setToken = (t: string) => (t ? localStorage.setItem(TK, t) : localStorage.removeItem(TK));
let onUnauthorized: () => void = () => {};
export const setUnauthorizedHandler = (f: () => void) => { onUnauthorized = f; };

function detailMsg(d: unknown): string {
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((e) => (e && typeof e === "object" && "msg" in e ? String((e as { msg: unknown }).msg) : String(e))).join("; ");
  if (d && typeof d === "object" && "detail" in d) return detailMsg((d as { detail: unknown }).detail);
  return "Fehler";
}

export async function req<T = unknown>(path: string, opts: RequestInit = {}): Promise<T> {
  const h = new Headers(opts.headers);
  const t = getToken();
  if (t) h.set("Authorization", "Bearer " + t);
  if (opts.body && !(opts.body instanceof FormData)) h.set("Content-Type", "application/json");
  const r = await fetch(path, { ...opts, headers: h });
  if (r.status === 401) { onUnauthorized(); throw new ApiError(401, "Nicht angemeldet"); }
  if (r.status === 204) return undefined as T;
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new ApiError(r.status, detailMsg(data) + " (" + r.status + ")", data);
  return data as T;
}

export async function blobUrl(path: string): Promise<string> {
  const h = new Headers(); const t = getToken();
  if (t) h.set("Authorization", "Bearer " + t);
  const r = await fetch(path + (path.includes("?") ? "&" : "?") + "_=" + Date.now(), { headers: h });
  if (!r.ok) throw new ApiError(r.status, "HTTP " + r.status);
  return URL.createObjectURL(await r.blob());
}

const bcache = new Map<string, Promise<string>>();
/** Auth-fähiger, gecachter Blob-URL (für Medien, wenn ein Admin-Token gesetzt ist). */
export function cachedBlobUrl(path: string): Promise<string> {
  let p = bcache.get(path);
  if (!p) {
    const h = new Headers(); const t = getToken();
    if (t) h.set("Authorization", "Bearer " + t);
    p = fetch(path, { headers: h }).then((r) => { if (!r.ok) throw new ApiError(r.status, "HTTP " + r.status); return r.blob(); }).then((b) => URL.createObjectURL(b));
    p.catch(() => bcache.delete(path));
    bcache.set(path, p);
  }
  return p;
}
/** Ohne Token direkt die URL (Streaming/Range), sonst Blob mit Authorization-Header. */
export const mediaSrc = (path: string): Promise<string> => (getToken() ? cachedBlobUrl(path) : Promise.resolve(path));

export const api = {
  devices: () => req<Device[]>("/api/devices"),
  device: (id: string) => req<Device>("/api/devices/" + id),
  patch: (id: string, body: Partial<Pick<Device, "name" | "room" | "status" | "approved" | "nav_hide_s" | "rotation_enabled">>) =>
    req<Device>("/api/devices/" + id, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (id: string) => req("/api/devices/" + id, { method: "DELETE" }),
  config: (id: string) => req<Config>("/api/devices/" + id + "/config"),
  saveConfig: (id: string, c: { items: ItemIn[]; schedule: Schedule | null; nav_hide_s: number; rotation_enabled: boolean }) =>
    req<Config & { pushed: boolean }>("/api/devices/" + id + "/config", { method: "PUT", body: JSON.stringify(c) }),
  command: (id: string, action: string, args: Record<string, unknown> = {}) =>
    req<{ id: string; state: string }>("/api/devices/" + id + "/command", { method: "POST", body: JSON.stringify({ action, args }) }),
  media: () => req<Media[]>("/api/media"),
  health: () => req<{ status: string; version: string; devices: number; online: number }>("/api/health"),
  upload: (f: File, folder = "") => { const fd = new FormData(); fd.append("file", f); fd.append("folder", folder); return req<Media & { deduplicated?: boolean }>("/api/media", { method: "POST", body: fd }); },
  patchMedia: (id: number, body: { filename?: string; folder?: string }) => req<Media>("/api/media/" + id, { method: "PATCH", body: JSON.stringify(body) }),
  folders: () => req<Folder[]>("/api/media/folders"),
  addFolder: (name: string) => req<Folder>("/api/media/folders", { method: "POST", body: JSON.stringify({ name }) }),
  delFolder: (name: string) => req("/api/media/folders/" + encodeURIComponent(name), { method: "DELETE" }),
  delMedia: (id: number) => req("/api/media/" + id, { method: "DELETE" }),
};

export const fmtSize = (b: number) => (b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB");
export const fmtTime = (s: string | null) => (s ? new Date(s).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" }) : "–");

export const fmtDur = (s: number) => { const m = Math.floor(s / 60), r = Math.round(s % 60); return m ? m + ":" + String(r).padStart(2, "0") + " min" : r + " s"; };
