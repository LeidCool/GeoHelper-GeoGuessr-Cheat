"""CLI diagnostic tool: verifies that the configured API endpoint supports Vision (images)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from ai_client import GeoVisionClient


def main() -> int:
    app_dir = Path(__file__).resolve().parent
    load_dotenv(app_dir / ".env", override=True)

    api_format = os.getenv("API_FORMAT", "gemini")
    api_key = os.getenv("API_KEY", "")
    base_url = os.getenv("API_BASE_URL", "")
    model = os.getenv("MODEL", "gemini-3.5-flash")
    max_tokens = int(os.getenv("MAX_TOKENS", "4096"))

    if not api_key or "your-" in api_key.lower():
        print("⚠️ Сначала вставьте ваш API_KEY в файл .env!")
        return 1

    print(f"API_FORMAT  : {api_format}")
    print(f"API_BASE_URL: {base_url or '(default)'}")
    print(f"MODEL       : {model}")
    print("Отправляем тестовое изображение...")

    client = GeoVisionClient(
        api_format=api_format,
        api_key=api_key,
        base_url=base_url,
        model=model,
        max_tokens=max_tokens,
    )
    ok, msg = client.test_vision()
    print("\n" + ("✅ " if ok else "⚠️ ") + msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
