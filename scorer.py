"""
Scoring: time-decay + source tier weight + API signals (HN points, GitHub stars).
Pure functions, no I/O.
"""
import math
from datetime import datetime, timezone

from fetcher import Article


def recency_score(published_at: datetime, half_life_hours: float) -> float:
    """Score decays by half every half_life_hours. Score = 1.0 at t=0."""
    now = datetime.now(timezone.utc)
    age_hours = max(0, (now - published_at).total_seconds() / 3600)
    return math.pow(0.5, age_hours / half_life_hours)


def score_article(article: Article, config: dict,
                  source_tier_map: dict) -> float:
    scoring = config.get("scoring", {})
    half_life = scoring.get("recency_half_life_hours", 12)
    tier_weights = scoring.get("source_tiers", {"tier1": 2.0, "tier2": 1.5, "tier3": 1.0})
    hn_weight = scoring.get("hn_points_weight", 0.008)
    gh_weight = scoring.get("github_stars_weight", 0.003)

    tier = source_tier_map.get(article.source_name, "tier3")
    tier_weight = tier_weights.get(tier, 1.0)

    base = tier_weight * recency_score(article.published_at, half_life)

    hn_pts = article.metadata.get("hn_points", 0)
    gh_stars = article.metadata.get("github_stars_today", 0)
    bonus = hn_pts * hn_weight + gh_stars * gh_weight

    return round(base + bonus, 4)


def build_tier_map(config: dict) -> dict:
    """Build {source_name: tier} lookup from config."""
    tier_map = {}
    for category in config.get("categories", []):
        for source in category.get("sources", []):
            name = source.get("name", "")
            tier = source.get("tier", "tier3")
            tier_map[name] = tier
    return tier_map


def score_all(articles: list[Article], config: dict) -> list[Article]:
    tier_map = build_tier_map(config)
    for article in articles:
        article.score = score_article(article, config, tier_map)
    return articles


def get_ranked_by_category(articles: list[Article], config: dict) -> dict:
    """Returns {category_id: [top articles sorted by score]}."""
    max_per_cat = config.get("settings", {}).get("max_articles_per_category", 30)
    by_cat: dict[str, list[Article]] = {}

    for article in articles:
        by_cat.setdefault(article.category_id, []).append(article)

    result = {}
    for cat_id, cat_articles in by_cat.items():
        result[cat_id] = sorted(cat_articles, key=lambda a: a.score, reverse=True)[:max_per_cat]

    return result


def get_main_board(articles: list[Article], config: dict) -> list[Article]:
    """Top-N articles across all categories, deduplicated by URL."""
    max_main = config.get("settings", {}).get("max_articles_main_board", 50)
    seen_urls = set()
    deduplicated = []
    for article in sorted(articles, key=lambda a: a.score, reverse=True):
        if article.url not in seen_urls:
            seen_urls.add(article.url)
            deduplicated.append(article)
        if len(deduplicated) >= max_main:
            break
    return deduplicated
