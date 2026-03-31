"""
HTML renderer: Jinja2 template → static HTML file.
"""
import json
import logging
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from fetcher import Article

logger = logging.getLogger(__name__)


def render(
    main_board: list[Article],
    ranked_by_category: dict,
    categories: list[dict],
    config: dict,
    output_path: Path,
    generated_at: str,
    generated_date: str,
):
    templates_dir = Path(__file__).parent / "templates"
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=True,
    )

    # Count per category
    cat_counts = {cat_id: len(arts) for cat_id, arts in ranked_by_category.items()}

    # Total unique source names
    all_articles = [a for arts in ranked_by_category.values() for a in arts]
    source_names = {a.source_name for a in all_articles}

    # Build JSON data blob for client-side use
    news_data = {
        "generated_at": generated_at,
        "generated_date": generated_date,
        "main_board": [a.to_dict() for a in main_board],
        "categories": {
            cat_id: [a.to_dict() for a in arts]
            for cat_id, arts in ranked_by_category.items()
        }
    }

    enabled_cats = [c for c in categories if c.get("enabled", True)]

    def article_to_ctx(article):
        d = article.to_dict()
        # Ensure published_at is always a string in the template
        if hasattr(d["published_at"], "isoformat"):
            d["published_at"] = d["published_at"].isoformat()
        return d

    main_board_ctx = [article_to_ctx(a) for a in main_board]
    ranked_ctx = {k: [article_to_ctx(a) for a in v] for k, v in ranked_by_category.items()}

    template = env.get_template("daily.html.j2")
    html = template.render(
        generated_date=generated_date,
        generated_at=generated_at,
        total_articles=len(all_articles),
        source_count=len(source_names),
        category_count=len(enabled_cats),
        main_board=main_board_ctx,
        ranked_by_category=ranked_ctx,
        categories=enabled_cats,
        cat_counts=cat_counts,
        news_data_json=json.dumps(news_data, ensure_ascii=False, default=str),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")
    logger.info(f"HTML written to {output_path}")
    return output_path
