from dataclasses import dataclass
import hashlib
import json
import logging
import os
import re
import threading
from typing import Dict, List, Optional
from urllib.parse import quote, quote_plus

import requests

from news_agent.genai_config import is_truthy
from news_agent.mailer import (
    EmailDeliveryError,
    _html_to_plaintext,
    clean_html_body,
    parse_recipients,
    send_email as legacy_send_email,
)
from news_agent.memory import NewsMemory
from news_agent.reasoning import GROUNDING_REDIRECT_HOST, NewsReasoning
from news_agent.scraper import extract_content_with_metadata
from news_agent.search import search_news as legacy_search_news

SERPAPI_TIMEOUT_SECONDS = 15
MAX_SCRAPE_CHARS = 5000
MAX_ECONOMIC_CHARS = 5000
MAX_EMAIL_ATTEMPTS = 2
MIN_VISIBLE_EMAIL_CHARS = 50

_PERMANENT_EMAIL_ERROR_MARKERS = (
    "smtp auth error",
    "smtp partial refusal",
    "smtp recipients refused",
    "smtp sender refused",
    "test_recipient_override",
    "gmail_user",
    "gmail_password",
    "invalid email",
    "invalid sender",
    "newline",
)

_FORBIDDEN_HTML_RE = re.compile(
    r"(?:<\s*script\b|<\s*iframe\b|javascript\s*:|data\s*:\s*text/html)",
    re.IGNORECASE,
)


@dataclass
class RunState:
    email_sent: bool = False
    email_error: Optional[str] = None
    permanent_send_error: bool = False
    send_attempts: int = 0
    last_sent_body: str = ""
    summary_saved: bool = False
    summary_skipped: bool = False


_RUN_LOCK = threading.Lock()
_RUN_STATE = RunState()

_CLIENT_LOCK = threading.Lock()
_MEMORY_INSTANCE: Optional[NewsMemory] = None
_REASONING_INSTANCE: Optional[NewsReasoning] = None


def reset_run_state() -> RunState:
    """Resets per-run delivery and persistence state at the start of an execution."""
    global _RUN_STATE
    with _RUN_LOCK:
        _RUN_STATE = RunState()
        return _RUN_STATE


def get_run_state() -> RunState:
    """Returns a snapshot copy of the current per-run state."""
    with _RUN_LOCK:
        return RunState(
            email_sent=_RUN_STATE.email_sent,
            email_error=_RUN_STATE.email_error,
            permanent_send_error=_RUN_STATE.permanent_send_error,
            send_attempts=_RUN_STATE.send_attempts,
            last_sent_body=_RUN_STATE.last_sent_body,
            summary_saved=_RUN_STATE.summary_saved,
            summary_skipped=_RUN_STATE.summary_skipped,
        )


def reset_clients() -> None:
    """Clears lazy singleton clients (primarily for unit tests)."""
    global _MEMORY_INSTANCE, _REASONING_INSTANCE
    with _CLIENT_LOCK:
        _MEMORY_INSTANCE = None
        _REASONING_INSTANCE = None


def _get_memory() -> Optional[NewsMemory]:
    global _MEMORY_INSTANCE
    with _CLIENT_LOCK:
        if _MEMORY_INSTANCE is None:
            try:
                _MEMORY_INSTANCE = NewsMemory()
            except Exception as e:
                logging.error("No se pudo inicializar NewsMemory: %s", e)
                return None
        return _MEMORY_INSTANCE


def _get_reasoning() -> Optional[NewsReasoning]:
    global _REASONING_INSTANCE
    with _CLIENT_LOCK:
        if _REASONING_INSTANCE is None:
            try:
                _REASONING_INSTANCE = NewsReasoning()
            except Exception as e:
                logging.error("No se pudo inicializar NewsReasoning: %s", e)
                return None
        return _REASONING_INSTANCE


def _scrub_secret(text: str, secret: str) -> str:
    cleaned = re.sub(r"(api_key=)[^&\s\"'\)]+", r"\1[REDACTED]", str(text))
    if secret:
        for variant in (secret, quote(secret, safe=""), quote_plus(secret)):
            if variant:
                cleaned = cleaned.replace(variant, "[REDACTED]")
    return cleaned


def _clamp_int(value: int, low: int, high: int, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(parsed, high))


def _visible_text_length(html_body: str) -> int:
    return len(" ".join(_html_to_plaintext(html_body).split()))


def get_past_summaries(days: int = 3) -> str:
    """Retrieves compact recent news summaries (topics and timestamps) to avoid duplicate coverage."""
    clamped_days = _clamp_int(days, 1, 30, 3)
    mem = _get_memory()
    if mem is None:
        return "No memory component available."
    summaries = mem.get_recent_summaries_compact(days=clamped_days)
    return json.dumps(summaries, ensure_ascii=False)


def search_news(query: str) -> List[Dict[str, str]]:
    """Searches for recent news articles based on a query using grounded search with DuckDuckGo fallback."""
    clean_query = (query or "").strip()
    if not clean_query:
        return []
    reasoner = _get_reasoning()
    if reasoner is not None:
        results = reasoner.grounded_search([clean_query])
        if results:
            return results
    return legacy_search_news(clean_query)


def scrape_content(url: str) -> str:
    """Extracts readable text content from a public HTTP(S) article URL and reports its canonical Final URL."""
    text, final_url = extract_content_with_metadata(url)
    if not final_url and not text:
        return "Error: URL blocked or unreachable."
    if not text:
        return f"Could not extract article text (Final URL: {final_url})."
    truncated = (
        text[:MAX_SCRAPE_CHARS] + "... (truncated)"
        if len(text) > MAX_SCRAPE_CHARS
        else text
    )
    return f"Final URL: {final_url}\n\n{truncated}"


def get_google_trends(region: str = "US", limit: int = 5) -> str:
    """Gets top trending terms related to 'cuba' from Google Trends via SerpApi."""
    clamped_limit = _clamp_int(limit, 1, 20, 5)
    logging.info("Calling get_google_trends with region=%s, limit=%d", region, clamped_limit)

    api_key = os.environ.get("CUBA_NEWS_SERPAPI_KEY", "").strip()
    if not api_key:
        return "Error: CUBA_NEWS_SERPAPI_KEY not set."

    params = {
        "engine": "google_trends",
        "q": "cuba",
        "data_type": "RELATED_QUERIES",
        "api_key": api_key,
    }
    clean_region = (region or "").strip().upper()
    if re.fullmatch(r"[A-Z]{2}", clean_region):
        params["geo"] = clean_region

    try:
        response = requests.get(
            "https://serpapi.com/search",
            params=params,
            timeout=SERPAPI_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        safe_err = _scrub_secret(f"{type(e).__name__}: {e}", api_key)
        logging.error("SerpApi Google Trends failed: %s", safe_err)
        return f"Error fetching Google Trends via SerpApi: {safe_err}"

    if not isinstance(data, dict):
        return "Error: unexpected response format from SerpApi Google Trends."

    if "error" in data:
        safe_api_err = _scrub_secret(str(data["error"]), api_key)
        return f"Error: SerpApi returned: {safe_api_err}"

    results_parts: List[str] = []
    related = data.get("related_queries") or {}
    if isinstance(related, dict):
        rising_items = related.get("rising") or []
        rising_queries = [
            str(item.get("query")).strip()
            for item in rising_items[:clamped_limit]
            if isinstance(item, dict) and item.get("query")
        ]
        if rising_queries:
            results_parts.append(f"Rising queries: {', '.join(rising_queries)}")

        top_items = related.get("top") or []
        top_terms = [
            str(item.get("query")).strip()
            for item in top_items[:clamped_limit]
            if isinstance(item, dict) and item.get("query")
        ]
        if top_terms:
            results_parts.append(f"Top queries: {', '.join(top_terms)}")

    if results_parts:
        result = " | ".join(results_parts)
        logging.info("get_google_trends result: %s", result)
        return f"Google Trends for Cuba: {result}"

    return "No trending data found for 'cuba'."


def get_economic_indicators() -> str:
    """Gets current economic exchange-rate indicators for Cuba (or official reference chart URL)."""
    for candidate_url in (
        "https://www.martinoticias.com/tasa-de-cambio-de-moneda-cuba-hoy",
        "https://eltoque.com/tasas-de-cambio-de-moneda-en-cuba-hoy",
    ):
        text, _ = extract_content_with_metadata(candidate_url)
        if text and ("USD" in text or "EUR" in text):
            return (
                text[:MAX_ECONOMIC_CHARS] + "... (truncated)"
                if len(text) > MAX_ECONOMIC_CHARS
                else text
            )

    return (
        "Direct text rates unavailable today. Include this official visual chart link "
        "WITHOUT inventing numerical exchange rates: https://wa.cambiocuba.money/trmi.png"
    )


def send_email(subject: str, body: str) -> str:
    """Sends the final HTML newsletter email to the configured recipients.

    Recipients are strictly controlled by runtime environment variables (never by LLM arguments).
    """
    clean_subject = (subject or "").strip()
    if not clean_subject or "\r" in clean_subject or "\n" in clean_subject:
        return "Error: subject must be a non-empty single-line string."

    cleaned_body = clean_html_body(body)
    if _visible_text_length(cleaned_body) < MIN_VISIBLE_EMAIL_CHARS:
        return "Error: email HTML body is too short or empty; provide the full HTML newsletter."

    if _FORBIDDEN_HTML_RE.search(cleaned_body):
        return (
            "Error: email HTML contains forbidden active content (<script>, <iframe>, or javascript:). "
            "Remove unsafe tags/links and retry."
        )

    if GROUNDING_REDIRECT_HOST in cleaned_body.lower():
        return (
            "Error: email body contains an internal grounding redirect URL "
            f"({GROUNDING_REDIRECT_HOST}). Replace it with the direct canonical source URL "
            "from search_news or scrape_content and retry."
        )

    user_email = os.environ.get("GMAIL_USER", "").strip()
    password = os.environ.get("GMAIL_PASSWORD", "").strip()
    bcc_raw = os.environ.get("BCC_EMAILS", "")
    bcc_list = parse_recipients(bcc_raw, strict=False) if bcc_raw.strip() else None

    with _RUN_LOCK:
        if _RUN_STATE.email_sent:
            return "Email already sent in this run; skipping duplicate send."
        if _RUN_STATE.permanent_send_error:
            return (
                f"Error: permanent email delivery failure ({_RUN_STATE.email_error}); "
                "do not retry."
            )
        if _RUN_STATE.send_attempts >= MAX_EMAIL_ATTEMPTS:
            return (
                f"Error: maximum email delivery attempts ({MAX_EMAIL_ATTEMPTS}) reached "
                f"({_RUN_STATE.email_error}); aborting."
            )

        if not user_email or not password:
            _RUN_STATE.email_error = "GMAIL_USER or GMAIL_PASSWORD not set."
            _RUN_STATE.permanent_send_error = True
            return f"Error: {_RUN_STATE.email_error}"

        _RUN_STATE.send_attempts += 1
        try:
            legacy_send_email(
                user_email=user_email,
                user_password=password,
                subject=clean_subject,
                body=cleaned_body,
                to_email=user_email,
                bcc_emails=bcc_list,
                is_html=True,
                raise_on_error=True,
            )
            _RUN_STATE.email_sent = True
            _RUN_STATE.email_error = None
            _RUN_STATE.last_sent_body = cleaned_body
            return "Email sent successfully."
        except EmailDeliveryError as e:
            detail = str(e)
            _RUN_STATE.email_error = detail
            if any(marker in detail.lower() for marker in _PERMANENT_EMAIL_ERROR_MARKERS):
                _RUN_STATE.permanent_send_error = True
            return f"Failed to send email: {detail}"


def save_summary(topics: List[str]) -> str:
    """Persists the covered topics and the exact delivered email summary in Firestore.

    Must be called ONLY after `send_email` succeeds; automatically computes the SHA-256 hash
    and persists the verified delivered HTML body.
    """
    clean_topics = [str(t).strip() for t in (topics or []) if str(t).strip()]
    if not clean_topics:
        return "Error: topics must be a non-empty list of covered news topics."

    with _RUN_LOCK:
        if not _RUN_STATE.email_sent:
            return "Error: cannot save summary because email has not been sent successfully yet."
        if _RUN_STATE.summary_saved:
            return "Summary already saved in this run; skipping duplicate write."
        if is_truthy(os.environ.get("SKIP_MEMORY_WRITE")):
            _RUN_STATE.summary_skipped = True
            logging.warning("SKIP_MEMORY_WRITE activo: omitiendo escritura en Firestore.")
            return "SKIP_MEMORY_WRITE is active; skipped Firestore write."

        effective_summary = _RUN_STATE.last_sent_body
        digest_input = "|".join(sorted(clean_topics)) + "\n" + effective_summary
        effective_hash = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()

        mem = _get_memory()
        if mem is None:
            return "Error: no memory component available."

        ok = mem.save_summary(clean_topics, effective_summary, effective_hash)
        if not ok:
            return "Error: failed to persist summary or topic embeddings to Firestore."

        _RUN_STATE.summary_saved = True
        return "Summary saved to memory."
