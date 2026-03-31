#!/usr/bin/env python3
"""
Daily News Aggregator — main entry point.

Usage:
  python3 main.py                    # fetch + score + render today
  python3 main.py --no-fetch         # re-render from today's cache
  python3 main.py --date 2026-03-15  # process a specific date (from cache)
  python3 main.py --open             # open the generated HTML in browser
"""
import argparse
import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from fetcher import fetch_all, Article
from scorer import score_all, get_ranked_by_category, get_main_board
from summarizer import summarize_articles
from renderer import render

# ─── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def load_config(path: Path) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def save_cache(articles: list[Article], path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = [a.to_dict() for a in articles]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    logger.info(f"Cache saved: {path} ({len(data)} articles)")


def load_cache(path: Path) -> list[Article]:
    data = json.loads(path.read_text())
    articles = [Article.from_dict(d) for d in data]
    logger.info(f"Cache loaded: {path} ({len(articles)} articles)")
    return articles


def main():
    parser = argparse.ArgumentParser(description="Daily News Aggregator")
    parser.add_argument("--no-fetch", action="store_true",
                        help="Skip fetching, use existing cache")
    parser.add_argument("--date", default=None,
                        help="Date to process (YYYY-MM-DD), defaults to today")
    parser.add_argument("--open", action="store_true",
                        help="Open generated HTML in browser")
    parser.add_argument("--config", default="config.yaml",
                        help="Config file path")
    args = parser.parse_args()

    # Paths
    base_dir = Path(__file__).parent
    config_path = base_dir / args.config

    if not config_path.exists():
        logger.error(f"Config not found: {config_path}")
        sys.exit(1)

    config = load_config(config_path)
    settings = config.get("settings", {})

    # Dates
    if args.date:
        run_date = datetime.strptime(args.date, "%Y-%m-%d")
    else:
        run_date = datetime.now(timezone.utc)

    date_str = run_date.strftime("%Y-%m-%d")
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    cache_dir = base_dir / settings.get("cache_dir", "cache")
    output_dir = base_dir / settings.get("output_dir", "output")
    cache_file = cache_dir / f"{date_str}.json"
    summary_cache_file = cache_dir / f"summaries-{date_str}.json"
    day_dir = output_dir / str(run_date.year) / str(run_date.month) / str(run_date.day)
    day_dir.mkdir(parents=True, exist_ok=True)
    output_file = day_dir / "index.html"
    index_file = output_dir / "index.html"

    # ── Step 1: Fetch or load cache ───────────────────────────────────────────
    if args.no_fetch and cache_file.exists():
        logger.info("Skipping fetch, using cached articles")
        articles = load_cache(cache_file)
    else:
        logger.info(f"Fetching news for {date_str}…")
        articles = fetch_all(config)
        if articles:
            save_cache(articles, cache_file)
        elif cache_file.exists():
            logger.warning("Fetch returned 0 articles; falling back to cache")
            articles = load_cache(cache_file)
        else:
            logger.warning("No articles fetched and no cache available")

    if not articles:
        logger.error("No articles to process. Exiting.")
        sys.exit(1)

    # ── Step 2: Score ─────────────────────────────────────────────────────────
    logger.info(f"Scoring {len(articles)} articles…")
    articles = score_all(articles, config)

    # ── Step 3: Optional Claude summarization ─────────────────────────────────
    logger.info("Running summarizer…")
    articles = summarize_articles(articles, config, summary_cache_file)

    # ── Step 4: Rank ──────────────────────────────────────────────────────────
    ranked_by_category = get_ranked_by_category(articles, config)
    main_board = get_main_board(articles, config)

    # ── Step 5: Render HTML ───────────────────────────────────────────────────
    logger.info("Rendering HTML…")
    categories = config.get("categories", [])
    render(
        main_board=main_board,
        ranked_by_category=ranked_by_category,
        categories=categories,
        config=config,
        output_path=output_file,
        generated_at=generated_at,
        generated_date=date_str,
    )

    # ── Step 6: Update index.html ─────────────────────────────────────────────
    try:
        import shutil
        shutil.copy2(output_file, index_file)
        logger.info(f"index.html updated → {output_file.name}")
    except Exception as e:
        logger.warning(f"Could not update index.html: {e}")

    # ── Summary ───────────────────────────────────────────────────────────────
    total = sum(len(v) for v in ranked_by_category.values())
    enabled_cats = [c for c in categories if c.get("enabled", True)]
    print(f"\n{'='*60}")
    print(f"  今日新闻聚合完成 · {date_str}")
    print(f"  共收录: {total} 条 · 覆盖 {len(enabled_cats)} 个领域")
    print(f"  总榜前5:")
    for i, a in enumerate(main_board[:5], 1):
        print(f"    {i}. [{a.source_name}] {a.title[:60]}")
    print(f"  输出文件: {output_file}")
    print(f"{'='*60}\n")

    if args.open:
        subprocess.run(["open", str(output_file)])


if __name__ == "__main__":
    main()
