import asyncio
import logging

from .agent import Agent
from .config import ClientConfig, Paths


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    paths = Paths()
    cfg = ClientConfig.load(paths)
    if not cfg.hub_url:
        raise SystemExit(f"hub_url missing: set HUB_URL or edit {paths.client_json}")
    cfg.save(paths)
    try:
        asyncio.run(Agent(cfg, paths).run())
    except KeyboardInterrupt:
        pass


main()
