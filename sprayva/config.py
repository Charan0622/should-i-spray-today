"""Central configuration: paths, model names, provider settings (all from .env)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
DOCS_DIR = DATA_DIR / "docs"
FIXTURES_DIR = DATA_DIR / "fixtures"
PRODUCTS_FILE = DATA_DIR / "products.json"
EVAL_DIR = ROOT / "eval"
RESULTS_DIR = EVAL_DIR / "results"

LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
MODEL_SMALL = os.getenv("MODEL_SMALL", "openai/gpt-oss-20b")
MODEL_LARGE = os.getenv("MODEL_LARGE", "openai/gpt-oss-120b")
MODEL_JUDGE = os.getenv("MODEL_JUDGE", "qwen/qwen3.8-27b")
REASONING_EFFORT = os.getenv("REASONING_EFFORT", "low")

MODELS = {"small": MODEL_SMALL, "large": MODEL_LARGE}

# Optional per-role provider override, e.g. run the large model on Cerebras (same gpt-oss-120b weights, bigger free
# daily quota):  LARGE_BASE_URL=https://api.cerebras.ai/v1  LARGE_API_KEY=...  MODEL_LARGE=gpt-oss-120b
CEREBRAS_API_KEY = os.getenv("CEREBRAS_API_KEY", "")


def provider_for(model: str) -> tuple[str, str]:
    """Return (base_url, api_key) for a model, honouring <ROLE>_BASE_URL / <ROLE>_API_KEY overrides."""
    for role, name in (("SMALL", MODEL_SMALL), ("LARGE", MODEL_LARGE), ("JUDGE", MODEL_JUDGE)):
        if model == name and os.getenv(f"{role}_BASE_URL"):
            key = os.getenv(f"{role}_API_KEY") or (CEREBRAS_API_KEY if "cerebras" in os.getenv(f"{role}_BASE_URL") else "")
            return os.getenv(f"{role}_BASE_URL"), key
    return LLM_BASE_URL, LLM_API_KEY

TEMPERATURE = float(os.getenv("TEMPERATURE", "0.2"))
MAX_TOOL_ROUNDS = int(os.getenv("MAX_TOOL_ROUNDS", "6"))

DECISIONS = ["SAFE", "CAUTION", "WAIT", "INSUFFICIENT_INFO", "DECLINE", "INFO"]
