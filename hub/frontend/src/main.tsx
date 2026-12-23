import { createRoot } from "react-dom/client";
import App from "./App";
import RemoteView from "./RemoteView";
import "./style.css";

const path = location.pathname.replace(/\/$/, "") || "/";
createRoot(document.getElementById("root")!).render(path === "/remote" ? <RemoteView /> : <App />);
