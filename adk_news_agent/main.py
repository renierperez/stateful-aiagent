import asyncio
import logging
import os
import sys
import traceback

from dotenv import load_dotenv
from google.adk.agents.run_config import RunConfig, ToolThreadPoolConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from adk_news_agent import tools
from adk_news_agent.agents import create_agents
from news_agent.genai_config import configure_adk_environment, is_truthy, resolve_model_name

DEFAULT_MAX_LLM_CALLS = 25
DEFAULT_AGENT_TIMEOUT_SECONDS = 540
DEFAULT_TOOL_WORKERS = 4


def _parse_int_env(name: str, default: int, minimum: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        logging.warning("Valor inválido para %s=%r; usando default %d.", name, raw, default)
        return default


def _validate_required_env() -> None:
    missing = []
    if not os.environ.get("GMAIL_USER", "").strip():
        missing.append("GMAIL_USER")
    if not os.environ.get("GMAIL_PASSWORD", "").strip():
        missing.append("GMAIL_PASSWORD")
    if missing:
        raise RuntimeError(f"Faltan variables de entorno requeridas: {', '.join(missing)}")


def _log_event_summary(event) -> None:
    """Logs concise structured event telemetry without dumping raw binary thoughts or HTML bodies."""
    author = getattr(event, "author", "unknown")
    error_code = getattr(event, "error_code", None)
    error_message = getattr(event, "error_message", None)
    if error_code or error_message:
        logging.error("ADK Event error [%s]: code=%s message=%s", author, error_code, error_message)

    fn_calls = event.get_function_calls() if hasattr(event, "get_function_calls") else []
    for call in fn_calls or []:
        call_name = getattr(call, "name", "unknown")
        args = getattr(call, "args", None) or {}
        arg_summary = {
            k: (f"<{len(v)} chars>" if isinstance(v, str) and len(v) > 120 else v)
            for k, v in args.items()
        }
        logging.info("🔧 Tool call [%s]: %s(%s)", author, call_name, arg_summary)

    fn_resps = event.get_function_responses() if hasattr(event, "get_function_responses") else []
    for resp in fn_resps or []:
        resp_name = getattr(resp, "name", "unknown")
        payload = getattr(resp, "response", None)
        preview = str(payload)
        if len(preview) > 200:
            preview = preview[:200] + "..."
        logging.info("📦 Tool response [%s]: %s -> %s", author, resp_name, preview)

    is_final = event.is_final_response() if hasattr(event, "is_final_response") else False
    if is_final:
        content = getattr(event, "content", None)
        parts = (getattr(content, "parts", None) if content is not None else None) or []
        final_chunks = [
            getattr(p, "text", "")
            for p in parts
            if not getattr(p, "thought", False) and getattr(p, "text", None)
        ]
        final_preview = " ".join("".join(final_chunks).split())
        if final_preview:
            if len(final_preview) > 300:
                final_preview = final_preview[:300] + "..."
            logging.info("🏁 Final response [%s]: %s", author, final_preview)

    usage = getattr(event, "usage_metadata", None)
    if usage is not None:
        logging.info(
            "📊 Usage [%s]: prompt=%s output=%s thoughts=%s total=%s",
            author,
            getattr(usage, "prompt_token_count", None),
            getattr(usage, "candidates_token_count", None),
            getattr(usage, "thoughts_token_count", None),
            getattr(usage, "total_token_count", None),
        )


async def _consume_events(runner: Runner, run_config: RunConfig) -> None:
    async for event in runner.run_async(
        user_id="cuba_news_runner",
        session_id="daily_run",
        new_message=types.Content(
            role="user",
            parts=[types.Part(text="Genera y envía el resumen diario de noticias de Cuba de hoy.")],
        ),
        run_config=run_config,
    ):
        _log_event_summary(event)


async def run_agent() -> tools.RunState:
    tools.reset_run_state()
    model_name = resolve_model_name()
    logging.info("Iniciando agente CubaNewsAgent (model=%s)...", model_name)

    root_agent = create_agents()
    session_service = InMemorySessionService()
    await session_service.create_session(
        app_name="agents",
        user_id="cuba_news_runner",
        session_id="daily_run",
    )

    max_llm_calls = _parse_int_env("MAX_LLM_CALLS", DEFAULT_MAX_LLM_CALLS, minimum=5)
    timeout_seconds = _parse_int_env(
        "AGENT_TIMEOUT_SECONDS", DEFAULT_AGENT_TIMEOUT_SECONDS, minimum=60
    )
    tool_workers = _parse_int_env("TOOL_THREAD_POOL_WORKERS", DEFAULT_TOOL_WORKERS, minimum=1)
    run_config = RunConfig(
        max_llm_calls=max_llm_calls,
        tool_thread_pool_config=ToolThreadPoolConfig(max_workers=tool_workers),
    )

    logging.info(
        "Ejecutando ciclo ADK (max_llm_calls=%d, timeout=%ds, tool_workers=%d)...",
        max_llm_calls,
        timeout_seconds,
        tool_workers,
    )
    async with Runner(
        agent=root_agent,
        app_name="agents",
        session_service=session_service,
    ) as runner:
        await asyncio.wait_for(_consume_events(runner, run_config), timeout=timeout_seconds)

    return tools.get_run_state()


def run() -> None:
    load_dotenv()
    _validate_required_env()
    use_vertexai, project_id, location = configure_adk_environment()
    skip_memory_write = is_truthy(os.environ.get("SKIP_MEMORY_WRITE"))
    logging.info(
        "Backend GenAI: %s (project=%s, location=%s, model=%s, skip_memory_write=%s)",
        "Vertex AI" if use_vertexai else "AI Studio",
        project_id,
        location,
        resolve_model_name(),
        skip_memory_write,
    )

    state = asyncio.run(run_agent())

    if not state.email_sent:
        raise RuntimeError(
            f"El agente terminó sin enviar el correo exitosamente (detalle: {state.email_error or 'send_email no ejecutado'})."
        )

    if not skip_memory_write and not state.summary_saved:
        raise RuntimeError(
            "El correo fue enviado, pero falló o se omitió el guardado del resumen/embeddings en Firestore."
        )

    logging.info(
        "✅ Ejecución completada (email_sent=%s, summary_saved=%s, summary_skipped=%s).",
        state.email_sent,
        state.summary_saved,
        state.summary_skipped,
    )


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
    )
    print("=== Agente de Noticias de Cuba (ADK) ===")
    try:
        run()
    except Exception as e:
        logging.error("❌ Ejecución fallida del Agente de Noticias de Cuba: %s", e)
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
