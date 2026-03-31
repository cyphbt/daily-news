"""
News fetcher: RSS feeds, HackerNews API, GitHub Trending scraper.
Each source is fetched independently; errors are logged but never crash the run.
"""
import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Optional

import aiohttp
import feedparser
import requests
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

logger = logging.getLogger(__name__)


@dataclass
class Article:
    id: str
    title: str
    url: str
    source_name: str
    category_id: str
    published_at: datetime
    summary: str
    language: str
    score: float = 0.0
    ai_summary: str = ""
    metadata: dict = field(default_factory=dict)

    def to_dict(self):
        d = {
            "id": self.id,
            "title": self.title,
            "url": self.url,
            "source_name": self.source_name,
            "category_id": self.category_id,
            "published_at": self.published_at.isoformat(),
            "summary": self.summary,
            "language": self.language,
            "score": self.score,
            "ai_summary": self.ai_summary,
            "metadata": self.metadata,
        }
        return d

    @classmethod
    def from_dict(cls, d):
        d = dict(d)
        d["published_at"] = datetime.fromisoformat(d["published_at"])
        return cls(**d)


def make_article_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def parse_date(entry) -> datetime:
    """Try multiple fields to get a timezone-aware UTC datetime."""
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(entry, attr, None)
        if t:
            try:
                dt = datetime(*t[:6], tzinfo=timezone.utc)
                return dt
            except Exception:
                pass
    for attr in ("published", "updated"):
        val = getattr(entry, attr, None)
        if val:
            try:
                dt = dateparser.parse(val)
                if dt:
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt.astimezone(timezone.utc)
            except Exception:
                pass
    return datetime.now(timezone.utc)


def clean_html(text: str) -> str:
    """Strip HTML tags from a summary string."""
    if not text:
        return ""
    try:
        soup = BeautifulSoup(text, "lxml")
        return soup.get_text(separator=" ", strip=True)[:600]
    except Exception:
        return text[:600]


def matches_keywords(text: str, keywords: list) -> bool:
    if not keywords:
        return True
    text_lower = text.lower()
    return any(kw.lower() in text_lower for kw in keywords)


# ─── RSS Fetcher ──────────────────────────────────────────────────────────────

def fetch_rss(source: dict, category_id: str, lookback_hours: int,
              timeout: int) -> list[Article]:
    url = source["url"]
    name = source["name"]
    language = source.get("language", "en")
    filter_keywords = source.get("filter_keywords", [])
    cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)

    articles = []
    try:
        feed = feedparser.parse(url, request_headers={
            "User-Agent": "DailyNewsBot/1.0",
            "Accept": "application/rss+xml, application/xml, text/xml"
        })
        if feed.bozo and not feed.entries:
            logger.warning(f"[RSS] {name}: parse warning (bozo={feed.bozo_exception})")

        for entry in feed.entries:
            pub = parse_date(entry)
            if pub < cutoff:
                continue

            title = getattr(entry, "title", "").strip()
            link = getattr(entry, "link", "").strip()
            if not title or not link:
                continue

            # Extract summary
            summary = ""
            if hasattr(entry, "summary"):
                summary = clean_html(entry.summary)
            elif hasattr(entry, "description"):
                summary = clean_html(entry.description)
            elif hasattr(entry, "content"):
                summary = clean_html(entry.content[0].value)

            # Apply keyword filter if specified
            combined = title + " " + summary
            if not matches_keywords(combined, filter_keywords):
                continue

            articles.append(Article(
                id=make_article_id(link),
                title=title,
                url=link,
                source_name=name,
                category_id=category_id,
                published_at=pub,
                summary=summary,
                language=language,
            ))

        logger.info(f"[RSS] {name}: fetched {len(articles)} articles")
    except Exception as e:
        logger.warning(f"[RSS] {name}: failed ({e})")

    return articles


# ─── HackerNews API ───────────────────────────────────────────────────────────

async def fetch_hackernews(category_id: str, lookback_hours: int,
                            timeout: int, max_items: int = 100) -> list[Article]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    articles = []

    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=timeout)
    ) as session:
        try:
            async with session.get(
                "https://hacker-news.firebaseio.com/v0/topstories.json"
            ) as resp:
                story_ids = (await resp.json())[:max_items]
        except Exception as e:
            logger.warning(f"[HN] Failed to fetch top stories: {e}")
            return articles

        sem = asyncio.Semaphore(20)

        async def fetch_item(item_id):
            async with sem:
                try:
                    async with session.get(
                        f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
                    ) as resp:
                        return await resp.json()
                except Exception:
                    return None

        items = await asyncio.gather(*[fetch_item(i) for i in story_ids])

        for item in items:
            if not item or item.get("type") != "story":
                continue
            ts = item.get("time", 0)
            pub = datetime.fromtimestamp(ts, tz=timezone.utc)
            if pub < cutoff:
                continue

            url = item.get("url", f"https://news.ycombinator.com/item?id={item['id']}")
            title = item.get("title", "").strip()
            if not title:
                continue

            hn_points = item.get("score", 0)
            hn_comments = item.get("descendants", 0)

            articles.append(Article(
                id=make_article_id(url),
                title=title,
                url=url,
                source_name="Hacker News",
                category_id=category_id,
                published_at=pub,
                summary=f"HN score: {hn_points} points · {hn_comments} comments",
                language="en",
                metadata={
                    "hn_points": hn_points,
                    "hn_comments": hn_comments,
                    "hn_url": f"https://news.ycombinator.com/item?id={item['id']}",
                }
            ))

    logger.info(f"[HN] fetched {len(articles)} articles")
    return articles


# ─── GitHub Trending ──────────────────────────────────────────────────────────

def fetch_github_trending(category_id: str, timeout: int) -> list[Article]:
    articles = []
    now = datetime.now(timezone.utc)
    url = "https://github.com/trending?since=daily"

    try:
        resp = requests.get(url, timeout=timeout, headers={
            "User-Agent": "Mozilla/5.0 (compatible; DailyNewsBot/1.0)"
        })
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")

        repos = soup.select("article.Box-row")
        for repo in repos[:30]:
            # Repo name
            h2 = repo.select_one("h2.h3 a")
            if not h2:
                continue
            href = h2.get("href", "").strip("/")
            if not href:
                continue
            repo_url = f"https://github.com/{href}"
            repo_name = href

            # Description
            desc_tag = repo.select_one("p")
            description = desc_tag.get_text(strip=True) if desc_tag else ""

            # Stars today
            stars_today = 0
            star_tag = repo.select_one("span.d-inline-block.float-sm-right")
            if star_tag:
                txt = star_tag.get_text(strip=True).replace(",", "")
                try:
                    stars_today = int("".join(filter(str.isdigit, txt.split()[0])))
                except Exception:
                    pass

            # Language
            lang_tag = repo.select_one("[itemprop='programmingLanguage']")
            lang = lang_tag.get_text(strip=True) if lang_tag else ""

            title = f"[GitHub Trending] {repo_name}"
            if lang:
                title += f" ({lang})"
            summary = description or f"Trending repository: {repo_name}"
            if stars_today:
                summary += f" · ★ {stars_today} today"

            articles.append(Article(
                id=make_article_id(repo_url),
                title=title,
                url=repo_url,
                source_name="GitHub Trending",
                category_id=category_id,
                published_at=now,
                summary=summary,
                language="en",
                metadata={"github_stars_today": stars_today, "github_lang": lang}
            ))

        logger.info(f"[GitHub] fetched {len(articles)} trending repos")
    except Exception as e:
        logger.warning(f"[GitHub] trending fetch failed: {e}")

    return articles


# ─── Main orchestrator ────────────────────────────────────────────────────────

async def fetch_source_async(source: dict, category_id: str,
                              lookback_hours: int, timeout: int,
                              semaphore: asyncio.Semaphore) -> list[Article]:
    async with semaphore:
        source_type = source.get("type", "rss")
        if source_type == "rss":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(
                None, fetch_rss, source, category_id, lookback_hours, timeout
            )
        elif source_type == "api":
            provider = source.get("provider", "")
            if provider == "hackernews":
                return await fetch_hackernews(category_id, lookback_hours, timeout)
            elif provider == "github_trending":
                loop = asyncio.get_event_loop()
                return await loop.run_in_executor(
                    None, fetch_github_trending, category_id, timeout
                )
            else:
                logger.warning(f"Unknown API provider: {provider}")
                return []
        return []


async def fetch_all_async(config: dict) -> list[Article]:
    settings = config.get("settings", {})
    lookback = settings.get("lookback_hours", 24)
    timeout = settings.get("request_timeout_seconds", 12)
    max_per_source = settings.get("max_articles_per_source", 15)
    concurrent = settings.get("concurrent_fetches", 8)

    semaphore = asyncio.Semaphore(concurrent)
    tasks = []

    for category in config.get("categories", []):
        if not category.get("enabled", True):
            continue
        cat_id = category["id"]
        seen_providers = set()  # avoid duplicate API providers across categories

        for source in category.get("sources", []):
            if not source.get("enabled", True):
                continue
            provider = source.get("provider", source.get("url", ""))
            if provider in seen_providers:
                continue
            seen_providers.add(provider)
            tasks.append(fetch_source_async(source, cat_id, lookback, timeout, semaphore))

    results = await asyncio.gather(*tasks, return_exceptions=True)

    all_articles = []
    seen_ids = set()

    for result in results:
        if isinstance(result, Exception):
            logger.warning(f"Source fetch raised exception: {result}")
            continue
        for article in result[:max_per_source]:
            if article.id not in seen_ids:
                seen_ids.add(article.id)
                all_articles.append(article)

    logger.info(f"Total unique articles fetched: {len(all_articles)}")
    return all_articles


def fetch_all(config: dict) -> list[Article]:
    """Synchronous entry point."""
    return asyncio.run(fetch_all_async(config))
