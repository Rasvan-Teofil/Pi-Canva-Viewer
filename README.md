# ICF Space Screen Hub (v2)

Zentrales Screen-Management für die Raspberry-Pi-Screens im ICF Heilbronn.

- Spezifikation: [SPEC.md](SPEC.md)
- Hub: `hub/` (Docker, FastAPI + React)
- Client: `client/` (Pi-Agent + Kiosk-Player)
- v1 (Standalone Pi-Canva-Viewer) archiviert: Tag `v1-legacy`, Branch `legacy/v1`

## MCP-Server für KI-Clients

- Endpunkt: `POST /mcp` (MCP Streamable HTTP, stateless, im Hub-Container)
- Auth: `Authorization: Bearer <MCP_TOKEN>` (Fallback `ADMIN_TOKEN`; beide leer = offen, nur LAN/Tailscale)
- Tools: `list_devices`, `get_device`, `get_playlist`, `add_playlist_item`, `update_playlist_item`, `remove_playlist_item`, `set_playlist`, `list_media`, `upload_media_from_url`, `get_schedule`, `set_schedule`, `send_device_command`
- Bewusst nicht: Geräte löschen / freischalten
- Screens per ID oder Name (z. B. "Lead-Team Space")

Cursor (`~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "icf-screens": {
      "url": "http://192.168.178.141:8080/mcp",
      "headers": { "Authorization": "Bearer <MCP_TOKEN>" }
    }
  }
}
```

Claude Desktop (`claude_desktop_config.json`, via `mcp-remote`):

```json
{
  "mcpServers": {
    "icf-screens": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://192.168.178.141:8080/mcp", "--allow-http",
               "--header", "Authorization: Bearer <MCP_TOKEN>"]
    }
  }
}
```
