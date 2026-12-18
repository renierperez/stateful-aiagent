import logging
import os
import threading
from typing import Any, List, Optional, Tuple

DEFAULT_MODEL_NAME = "gemini-4-hydrogen"
DEFAULT_EMBEDDING_MODEL_NAME = "gemini-embedding-001"
DEFAULT_EMBEDDING_DIM = 768
DEFAULT_LOCATION = "global"
DEFAULT_EMBEDDING_LOCATION = "us-central1"

_TRUTHY = {"true", "1", "yes", "on"}
_FALSY = {"false", "0", "no", "off"}
_ENV_LOCK = threading.Lock()


def is_truthy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in _TRUTHY


def is_falsy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in _FALSY


def resolve_model_name(explicit_model: Optional[str] = None) -> str:
    for candidate in (
        explicit_model,
        os.environ.get("MODEL_NAME"),
        os.environ.get("GOOGLE_MODEL_NAME"),
        DEFAULT_MODEL_NAME,
    ):
        cleaned = (candidate or "").strip()
        if cleaned:
            return cleaned
    return DEFAULT_MODEL_NAME


def resolve_embedding_model_name(explicit_model: Optional[str] = None) -> str:
    for candidate in (
        explicit_model,
        os.environ.get("EMBEDDING_MODEL_NAME"),
        DEFAULT_EMBEDDING_MODEL_NAME,
    ):
        cleaned = (candidate or "").strip()
        if cleaned:
            return cleaned
    return DEFAULT_EMBEDDING_MODEL_NAME


def resolve_embedding_location(explicit_location: Optional[str] = None) -> str:
    """Resolves a Vertex AI location suitable for embedContent (regional fallback when LLM uses global)."""
    for candidate in (explicit_location, os.environ.get("EMBEDDING_LOCATION")):
        cleaned = (candidate or "").strip()
        if cleaned:
            return cleaned
    llm_location = (os.environ.get("GOOGLE_CLOUD_LOCATION") or "").strip()
    if llm_location and llm_location.lower() != "global":
        return llm_location
    return DEFAULT_EMBEDDING_LOCATION


def resolve_genai_mode(
    api_key: Optional[str] = None,
    project_id: Optional[str] = None,
    location: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[str], str]:
    """Resolves (use_vertexai, effective_api_key, effective_project_id, effective_location)."""
    use_vertex_env = os.environ.get("GOOGLE_GENAI_USE_VERTEXAI")
    effective_project = (project_id or os.environ.get("GOOGLE_CLOUD_PROJECT") or "").strip() or None
    effective_location = (
        (location or os.environ.get("GOOGLE_CLOUD_LOCATION") or DEFAULT_LOCATION).strip()
        or DEFAULT_LOCATION
    )
    explicit_key = (api_key or "").strip() or None
    env_key = (os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip() or None

    if is_truthy(use_vertex_env):
        return True, None, effective_project, effective_location

    if is_falsy(use_vertex_env):
        return False, explicit_key or env_key, effective_project, effective_location

    if explicit_key:
        return False, explicit_key, effective_project, effective_location

    if effective_project and not env_key:
        return True, None, effective_project, effective_location

    if env_key:
        return False, env_key, effective_project, effective_location

    return True, None, effective_project, effective_location


def configure_adk_environment() -> Tuple[bool, Optional[str], str]:
    """Normalizes os.environ for google-adk + google-genai 3.x without conflicting credentials."""
    with _ENV_LOCK:
        use_vertexai, effective_api_key, project_id, location = resolve_genai_mode()
        if use_vertexai:
            if not project_id:
                raise RuntimeError(
                    "GOOGLE_CLOUD_PROJECT must be set when running in Vertex AI mode."
                )
            os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "TRUE"
            os.environ["GOOGLE_CLOUD_PROJECT"] = project_id
            os.environ["GOOGLE_CLOUD_LOCATION"] = location
            for conflicting_key in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
                if conflicting_key in os.environ:
                    logging.warning(
                        "Removiendo %s del entorno en modo Vertex AI para evitar conflicto con google-genai.",
                        conflicting_key,
                    )
                    os.environ.pop(conflicting_key, None)
            return True, project_id, location

        if not effective_api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY must be set when GOOGLE_GENAI_USE_VERTEXAI is disabled."
            )
        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "FALSE"
        return False, project_id, location


def create_genai_client(
    api_key: Optional[str] = None,
    project_id: Optional[str] = None,
    location: Optional[str] = None,
    timeout_ms: int = 90_000,
) -> Tuple[Any, bool, Optional[str], str]:
    """Creates a google.genai.Client configured for Vertex AI or AI Studio with explicit HTTP timeout.

    Shields genai.Client(...) from conflicting GOOGLE_API_KEY / GEMINI_API_KEY env vars in Vertex AI
    mode so direct callers (such as root main.py) do not raise ValueError.
    """
    from google import genai
    from google.genai import types

    http_options = types.HttpOptions(timeout=timeout_ms)

    with _ENV_LOCK:
        use_vertexai, effective_api_key, effective_project, effective_location = resolve_genai_mode(
            api_key=api_key,
            project_id=project_id,
            location=location,
        )

        if use_vertexai:
            if not effective_project:
                raise RuntimeError(
                    "GOOGLE_CLOUD_PROJECT no está configurada para inicializar Vertex AI."
                )
            saved_keys = {}
            for conflicting_key in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
                if conflicting_key in os.environ:
                    saved_keys[conflicting_key] = os.environ.pop(conflicting_key)
            try:
                client = genai.Client(
                    vertexai=True,
                    project=effective_project,
                    location=effective_location,
                    http_options=http_options,
                )
            finally:
                for key, val in saved_keys.items():
                    os.environ[key] = val
            return client, True, effective_project, effective_location

        if not effective_api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY no está configurada para inicializar Google AI Studio."
            )
        client = genai.Client(
            vertexai=False,
            api_key=effective_api_key,
            http_options=http_options,
        )
        return client, False, effective_project, effective_location


def extract_response_text(response: Any) -> str:
    """Safely extracts non-thought text parts from a google-genai GenerateContentResponse."""
    candidates = getattr(response, "candidates", None) or []
    candidate = candidates[0] if candidates else None
    content = getattr(candidate, "content", None) if candidate is not None else None
    parts = (getattr(content, "parts", None) if content is not None else None) or []

    if parts:
        chunks: List[str] = []
        for part in parts:
            if getattr(part, "thought", False):
                continue
            text = getattr(part, "text", None)
            if text:
                chunks.append(text)
        return "".join(chunks).strip()

    try:
        fallback_text = getattr(response, "text", None)
    except Exception:
        fallback_text = None
    return (fallback_text or "").strip()
