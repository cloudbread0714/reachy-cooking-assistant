""".env 읽기. 키는 코드에 직접 쓰지 않기."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

load_dotenv(ROOT / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "")
# 대화 LLM: ollama(로컬 gemma3:4b, 기본) 또는 gemini. ollama 가 안 켜져 있거나 실패하면 자동으로 gemini
LLM_BACKEND = os.getenv("LLM_BACKEND", "ollama").strip().lower()
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma3:4b")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
TTS_VOICE = os.getenv("TTS_VOICE", "ko-KR-SunHiNeural")
TTS_PITCH = os.getenv("TTS_PITCH", "+15Hz")  # 조금 높여야 로봇이 더 친근하게 들림
