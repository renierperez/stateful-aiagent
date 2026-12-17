from datetime import datetime, timedelta, timezone
import logging
import os
from typing import Any
from zoneinfo import ZoneInfo

from google.adk.agents import LlmAgent
import yaml

from adk_news_agent import tools
from news_agent.genai_config import resolve_model_name

PROMPTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")

MONTHS_ES = {
    1: "enero",
    2: "febrero",
    3: "marzo",
    4: "abril",
    5: "mayo",
    6: "junio",
    7: "julio",
    8: "agosto",
    9: "septiembre",
    10: "octubre",
    11: "noviembre",
    12: "diciembre",
}


def _current_local_datetime() -> datetime:
    tz_name = os.environ.get("REPORT_TIMEZONE", "America/Santiago").strip() or "America/Santiago"
    try:
        return datetime.now(ZoneInfo(tz_name))
    except Exception as e:
        logging.warning("Zona horaria %s no disponible (%s); usando UTC-3.", tz_name, e)
        return datetime.now(timezone(timedelta(hours=-3)))


def _load_yaml_field(filename: str, field: str) -> str:
    path = os.path.join(PROMPTS_DIR, filename)
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return str(data.get(field, "")).strip()


def _load_static_prompt_sections() -> str:
    persona = _load_yaml_field("persona.yaml", "persona")
    rules = _load_yaml_field("rules.yaml", "rules")
    instructions = _load_yaml_field("agent_instructions.yaml", "instructions")
    return "\n\n".join(section for section in (persona, rules, instructions) if section)


def build_combined_instructions(model_name: str, static_sections: str = "") -> str:
    """Combines runtime date/model header with static prompt sections."""
    base = static_sections or _load_static_prompt_sections()
    now_local = _current_local_datetime()
    date_iso = now_local.strftime("%Y-%m-%d")
    date_es = f"{now_local.day} de {MONTHS_ES[now_local.month]} de {now_local.year}"

    runtime_context = (
        f"Current Date: {date_es} ({date_iso}). "
        f"Active AI Model for email footer: Google Gemini ({model_name}). "
        f"Search strictly for recent news from {now_local.year} (today or the last 48-72 hours)."
    )
    return f"{runtime_context}\n\n{base}"


def create_agents() -> LlmAgent:
    model_name = resolve_model_name()
    static_sections = _load_static_prompt_sections()

    # Pass an InstructionProvider callable so ADK never performs `{var}` session-state interpolation
    # on CSS/HTML/JSON blocks and computes the current date freshly without re-reading YAML from disk.
    def _instruction_provider(_readonly_context: Any = None) -> str:
        return build_combined_instructions(model_name, static_sections=static_sections)

    return LlmAgent(
        name="CubaNewsAgent",
        model=model_name,
        tools=[
            tools.get_past_summaries,
            tools.search_news,
            tools.scrape_content,
            tools.get_economic_indicators,
            tools.get_google_trends,
            tools.send_email,
            tools.save_summary,
        ],
        instruction=_instruction_provider,
    )
