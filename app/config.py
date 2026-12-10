"""Settings from environment variables. No secrets in code."""
import os

try:
    from dotenv import load_dotenv

    load_dotenv(override=False)
except ImportError:
    pass

COMPILER_MODEL = os.getenv("COMPILER_MODEL", "gemini-3.5-flash-lite")
COMPILER_EFFORT = os.getenv("COMPILER_EFFORT", "minimal")
LLM_TIMEOUT_S = float(os.getenv("LLM_TIMEOUT_S", "6.0"))
COMPILE_DEADLINE_S = float(os.getenv("COMPILE_DEADLINE_S", "6.5"))
REQUEST_DEADLINE_S = float(os.getenv("REQUEST_DEADLINE_S", "7.0"))
MAX_BODY_BYTES = int(os.getenv("MAX_BODY_BYTES", str(256 * 1024)))
MAX_SESSIONS = int(os.getenv("MAX_SESSIONS", "5000"))
MAX_PENDING_PER_SESSION = int(os.getenv("MAX_PENDING_PER_SESSION", "2000"))
SESSION_TTL_AFTER_END_S = int(os.getenv("SESSION_TTL_AFTER_END_S", "1800"))
SESSION_IDLE_TTL_S = int(os.getenv("SESSION_IDLE_TTL_S", "10800"))
# GEMINI_KEY (or GEMINI_API_KEY) is read from the environment; never log it.
