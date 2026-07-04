"""
Manual entry point for running a scraping cycle.

Usage:
    python -m app.scraping.cli --source all
    python -m app.scraping.cli --source immobiliare
    python -m app.scraping.cli --source idealista

Intended to be run inside the backend container, either by hand or from cron:
    docker compose exec -T backend python -m app.scraping.cli --source all
"""

import argparse
import asyncio
import logging
import sys

from app.scraping.runner import run_scraping

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


async def _run(sources: list[str]) -> bool:
    ok = True
    for source in sources:
        try:
            summary = await run_scraping(source)
            logger.info("%s: %s", source, summary)
        except Exception:
            logger.exception("Scraping failed for %s", source)
            ok = False
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a manual scraping cycle.")
    parser.add_argument(
        "--source",
        choices=["all", "immobiliare", "idealista"],
        default="all",
        help="Which source to scrape (default: all).",
    )
    args = parser.parse_args()

    sources = ["immobiliare", "idealista"] if args.source == "all" else [args.source]
    ok = asyncio.run(_run(sources))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
