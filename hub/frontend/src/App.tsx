import { useEffect, useState } from "react";
import { getToken, setToken, setUnauthorizedHandler, api } from "./api";
import Dashboard from "./Dashboard";
import DeviceDetail from "./DeviceDetail";
import MediaLibrary from "./MediaLibrary";

type Route = { tab: "devices" } | { tab: "media" } | { tab: "device"; id: string };
const parse = (): Route => {
  const h = location.hash.slice(1);
  if (h.startsWith("/device/")) return { tab: "device", id: decodeURIComponent(h.slice(8)) };
  if (h === "/media") return { tab: "media" };
  return { tab: "devices" };
};

export default function App() {
  const [route, setRoute] = useState<Route>(parse());
  const [needLogin, setNeedLogin] = useState(false);
  const [tok, setTok] = useState("");
  const [loginErr, setLoginErr] = useState("");
  useEffect(() => {
    setUnauthorizedHandler(() => setNeedLogin(true));
    const f = () => setRoute(parse());
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);

  const login = async (e: React.FormEvent) => {
    e.preventDefault(); setToken(tok.trim()); setLoginErr("");
    try { await api.devices(); setNeedLogin(false); setTok(""); location.reload(); }
    catch { setLoginErr("Token ungültig"); }
  };

  if (needLogin)
    return (
      <div className="login"><form className="card" onSubmit={login}>
        <h2>ICF Screen Hub</h2><p className="muted">Admin-Token eingeben</p>
        <input type="password" autoFocus value={tok} onChange={(e) => setTok(e.target.value)} placeholder="Token" />
        {loginErr && <p className="err">{loginErr}</p>}
        <button className="primary">Anmelden</button>
      </form></div>
    );

  return (
    <div className="app">
      <header>
        <b>ICF Screen Hub</b>
        <nav>
          <a href="#/" className={route.tab !== "media" ? "on" : ""}>Geräte</a>
          <a href="#/media" className={route.tab === "media" ? "on" : ""}>Mediathek</a>
        </nav>
        {getToken() && <button className="ghost" onClick={() => { setToken(""); location.reload(); }}>Abmelden</button>}
      </header>
      <main>
        {route.tab === "devices" && <Dashboard />}
        {route.tab === "media" && <MediaLibrary />}
        {route.tab === "device" && <DeviceDetail id={route.id} />}
      </main>
    </div>
  );
}
