"""
Optional Claude API summarization.
Only runs when claude.enabled = true in config and ANTHROPIC_API_KEY is set.
Results are cached to avoid re-billing on re-renders.
"""
import json
import logging
import os
from pathlib import Path

from fetcher import Article

logger = logging.getLogger(__name__)


def summarize_articles(articles: list[Article], config: dict,
                        cache_path: Path) -> list[Article]:
    claude_cfg = config.get("claude", {})
    if not claude_cfg.get("enabled", False):
        return articles

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        logger.warning("[Claude] enabled but ANTHROPIC_API_KEY not set; skipping")
        return articles

    try:
        import anthropic
    except ImportError:
        logger.warning("[Claude] anthropic package not installed; skipping")
        return articles

    model = claude_cfg.get("model", "claude-haiku-4-5-20251001")
    max_tokens = claude_cfg.get("max_tokens", 120)
    top_n = claude_cfg.get("summarize_top_n", 30)
    output_lang = claude_cfg.get("language", "zh")

    if output_lang == "zh":
        prompt_tpl = (
            "请用中文将以下新闻文章用1-2句话概括其核心内容，语言简洁精准。\n"
            "标题：{title}\n"
            "原文摘要：{summary}\n"
            "请直接输出摘要，不要加任何前缀。"
        )
    else:
        prompt_tpl = (
            "Summarize this news article in 1-2 sentences. Be concise.\n"
            "Title: {title}\nExcerpt: {summary}\nOutput the summary only."
        )

    # Load cache
    cache: dict = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
        except Exception:
            pass

    client = anthropic.Anthropic(api_key=api_key)

    to_summarize = sorted(articles, key=lambda a: a.score, reverse=True)[:top_n]
    summarized = 0

    for article in to_summarize:
        if article.id in cache:
            article.ai_summary = cache[article.id]
            continue
        try:
            prompt = prompt_tpl.format(
                title=article.title[:300],
                summary=(article.summary or "")[:500]
            )
            msg = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                messages=[{"role": "user", "content": prompt}]
            )
            summary = msg.content[0].text.strip()
            article.ai_summary = summary
            cache[article.id] = summary
            summarized += 1
        except Exception as e:
            logger.warning(f"[Claude] Failed to summarize '{article.title[:50]}': {e}")

    # Save cache
    try:
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
    except Exception as e:
        logger.warning(f"[Claude] Could not write summary cache: {e}")

    logger.info(f"[Claude] Summarized {summarized} new articles (cached {len(cache) - summarized})")
    return articles
