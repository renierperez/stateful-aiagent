import logging
from typing import Dict, List
from urllib.parse import urlparse

try:
    from ddgs import DDGS
except ImportError:
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        DDGS = None


def _extract_results(news_iter) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []
    for item in news_iter or []:
        if not isinstance(item, dict):
            continue
        url = (item.get("url") or item.get("href") or "").strip()
        if not url or urlparse(url).scheme not in {"http", "https"}:
            continue
        results.append(
            {
                "title": (item.get("title") or "").strip(),
                "url": url,
                "snippet": (item.get("body") or "").strip(),
            }
        )
    return results


def search_news(query: str = "actualidad en Cuba", max_results: int = 5) -> List[Dict[str, str]]:
    """Searches for recent news via ddgs (v9+) or legacy duckduckgo_search with explicit timeout."""
    logging.info("Searching for: %s", query)
    if DDGS is None:
        logging.warning("ddgs/duckduckgo_search module not found. Returning empty results.")
        return []

    try:
        try:
            client = DDGS(timeout=15)
        except TypeError:
            client = DDGS()

        # ddgs v9+ is NOT a context manager; legacy duckduckgo_search IS a context manager.
        if hasattr(client, "__enter__") and hasattr(client, "__exit__"):
            with client as ddgs:
                raw_items = ddgs.news(
                    query, region="wt-wt", safesearch="off", max_results=max_results
                )
                return _extract_results(raw_items)
        raw_items = client.news(
            query, region="wt-wt", safesearch="off", max_results=max_results
        )
        return _extract_results(raw_items)
    except Exception as e:
        logging.error("Error during DuckDuckGo search: %s", e)
        return []


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(search_news())
