"""Vision LLM client supporting Anthropic (Claude), OpenAI-compatible, and Gemini APIs."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import httpx

GEMINI_FALLBACK_MODELS = [
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite-preview",
    "gemini-3-flash-preview",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
]


class RetryableModelError(RuntimeError):
    """Raised when a model hits quota (429), is unavailable (404/503), or times out."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code

SYSTEM_PROMPT = """Ты — эксперт мирового уровня по GeoGuessr и географической разведке (OSINT).
Твоя задача — по скриншоту Google Street View максимально точно определить, где находится локация.

Внимательно анализируй все визуальные зацепки:
- Язык, алфавит, диакритические знаки, домены (.pl, .br, .jp и т.д.), телефонные коды
- Дорожные знаки, шрифт на указателях, цвет и форма щитов
- Дорожная разметка (цвет, прерывистость, края дороги), сторона движения (лево/право)
- Столбы электропередач, болларды (дорожные столбики), ограждения, гидранты
- Номерные знаки автомобилей (цвет, синяя полоса ЕС, пропорции)
- Архитектура, крыши, заборы, почтовые ящики, брусчатка
- Растительность, почва, рельеф, климат, положение солнца / тени
- Машина Google (если видна антенна, рейлинги, размытие)

Игнорируй интерфейс браузера и HUD игры GeoGuessr (компас учитывай, если он виден!).

Отвечай СТРОГО на русском языке, кратко и структурированно, в таком формате:

🌐 Континент: <континент / часть света (например: Европа, Азия, Северная Америка, Южная Америка, Африка, Океания)>
🌍 Страна: <страна> (уверенность: <0-100>%)
📍 Регион: <штат / область / префектура / часть страны>
🏙️ Город / район: <город или ориентир, либо "нет точных данных">
🧭 Координаты: <lat>, <lon>

🔎 Главные признаки:
• <признак 1>
• <признак 2>
• <признак 3>

🔀 Альтернативы: <1–2 запасных варианта, если уверенность < 85%, иначе "нет">
"""

USER_PROMPT_INITIAL = (
    "Определи локацию на этом скриншоте из GeoGuessr. "
    "Укажи континент, страну, регион, примерные координаты (lat, lon) и ключевые признаки."
)

USER_PROMPT_FOLLOWUP = (
    "Вот дополнительный скриншот из ТОГО ЖЕ раунда (игрок переместился или повернул камеру). "
    "Уточни континент, страну, регион, город и примерные координаты с учётом всех скриншотов."
)

class RequestCancelledError(RuntimeError):
    """Raised when the user cancels an in-flight API request."""


COORD_LINE_PATTERN = re.compile(r"Координаты\s*[*_`]*\s*:\s*[*_`]*\s*(.+)", re.IGNORECASE)
COORD_PAIR_PATTERN = re.compile(
    r"[~≈*`]*\s*([+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*([NSСЮnsсю]?)\s*[*`]*\s*[,;\s]+\s*"
    r"[~≈*`]*\s*([+-]?\d{1,3}(?:\.\d+)?)\s*°?\s*([EWВЗewвз]?)",
)
CONTINENT_PATTERN = re.compile(r"Континент\s*[*_`]*\s*:\s*(.+)", re.IGNORECASE)
COUNTRY_PATTERN = re.compile(r"Страна\s*[*_`]*\s*:\s*(.+)", re.IGNORECASE)
REGION_PATTERN = re.compile(r"Регион\s*[*_`]*\s*:\s*(.+)", re.IGNORECASE)
CITY_PATTERN = re.compile(r"Город(?:\s*/\s*район)?\s*[*_`]*\s*:\s*(.+)", re.IGNORECASE)
CONFIDENCE_PATTERN = re.compile(r"(\d{1,3})\s*%")

UNKNOWN_MARKERS = (
    "нет точных данных",
    "нет данных",
    "неизвест",
    "не определ",
    "неясно",
    "unknown",
    "n/a",
    "—",
    "-",
)


def _clean_field(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    val = raw.strip().strip("*_`").strip()
    if not val:
        return None
    low = val.lower()
    if any(low == m or low.startswith(m) for m in UNKNOWN_MARKERS):
        return None
    return val


def parse_geo_metadata(text: str) -> dict[str, Optional[object]]:
    """Extract continent, country, confidence %, region, city, summary line, and smart map zoom."""
    continent_m = CONTINENT_PATTERN.search(text)
    country_m = COUNTRY_PATTERN.search(text)
    region_m = REGION_PATTERN.search(text)
    city_m = CITY_PATTERN.search(text)

    continent = _clean_field(continent_m.group(1)) if continent_m else None
    country_raw = country_m.group(1).strip() if country_m else ""
    confidence: Optional[int] = None
    conf_m = CONFIDENCE_PATTERN.search(country_raw) or CONFIDENCE_PATTERN.search(text)
    if conf_m:
        try:
            confidence = max(0, min(100, int(conf_m.group(1))))
        except ValueError:
            confidence = None

    # Strip "(уверенность: 90%)" from country label for concise display
    country_clean = re.sub(r"\([^)]*уверенност[^)]*\)", "", country_raw, flags=re.IGNORECASE)
    country_clean = re.sub(r"\(\s*\d{1,3}\s*%\s*\)", "", country_clean)
    country = _clean_field(country_clean)

    region = _clean_field(region_m.group(1)) if region_m else None
    city = _clean_field(city_m.group(1)) if city_m else None

    # Smart auto-zoom based on specificity and model confidence
    conf_val = confidence if confidence is not None else 60
    if city and conf_val >= 85:
        smart_zoom = 9
    elif (city and conf_val >= 65) or (region and conf_val >= 85):
        smart_zoom = 7
    elif region and conf_val >= 65:
        smart_zoom = 6
    elif conf_val >= 70:
        smart_zoom = 5
    else:
        smart_zoom = 4

    parts: list[str] = []
    if continent:
        parts.append(continent)
    if country:
        parts.append(f"{country} ({confidence}%)" if confidence is not None else country)
    if city:
        parts.append(city)
    elif region:
        parts.append(region)
    summary_line = " • ".join(parts) if parts else "Локация определена"

    return {
        "continent": continent,
        "country": country,
        "confidence": confidence,
        "region": region,
        "city": city,
        "summary_line": summary_line,
        "suggested_zoom": smart_zoom,
    }


@dataclass
class AnalysisResult:
    text: str
    latitude: Optional[float]
    longitude: Optional[float]
    elapsed_sec: float
    model: str
    switched_from: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    summary_line: str = ""
    suggested_zoom: int = 5
    confidence: Optional[int] = None


def extract_coordinates(text: str) -> tuple[Optional[float], Optional[float]]:
    """Extract (lat, lon) from structured assistant text (supports ±, °N/S/E/W, ~, and Markdown bold)."""
    line_m = COORD_LINE_PATTERN.search(text)
    if not line_m:
        return None, None
    pair_m = COORD_PAIR_PATTERN.search(line_m.group(1))
    if not pair_m:
        return None, None
    try:
        lat = float(pair_m.group(1))
        lat_hemi = pair_m.group(2).upper()
        lon = float(pair_m.group(3))
        lon_hemi = pair_m.group(4).upper()
        if lat_hemi in ("S", "Ю") and lat > 0:
            lat = -lat
        if lon_hemi in ("W", "З") and lon > 0:
            lon = -lon
        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            return lat, lon
    except ValueError:
        pass
    return None, None


class GeoVisionClient:
    """Unified vision client for Anthropic (/v1/messages), OpenAI-compatible, and Gemini APIs."""

    def __init__(
        self,
        api_format: str,
        api_key: str,
        base_url: str,
        model: str,
        max_tokens: int = 2048,
        timeout: float = 45.0,
        fallback_models: Optional[list[str]] = None,
    ) -> None:
        self.api_format = api_format.strip().lower()
        self.api_key = api_key.strip()
        self.base_url = base_url.strip().rstrip("/")
        self.model = model.strip()
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.fallback_models = fallback_models or (
            list(GEMINI_FALLBACK_MODELS) if self.api_format == "gemini" else []
        )
        # Models that returned 429/404 during this session (skipped automatically on next calls)
        self._exhausted_models: set[str] = set()
        # Store current round's base64 screenshots for follow-up refinement
        self._round_images: list[str] = []
        self._cancel_lock = threading.Lock()
        self._active_http: Optional[httpx.Client] = None
        self._cancel_event = threading.Event()

    def cancel_active_request(self) -> None:
        """Immediately abort any in-flight HTTP request."""
        self._cancel_event.set()
        with self._cancel_lock:
            client = self._active_http
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    def _post_cancellable(self, url: str, *, headers: Optional[dict] = None, json: Optional[dict] = None, model: str = "") -> httpx.Response:
        if self._cancel_event.is_set():
            raise RequestCancelledError("Запрос отменён пользователем.")
        client = httpx.Client(timeout=self.timeout)
        with self._cancel_lock:
            self._active_http = client
        try:
            resp = client.post(url, headers=headers, json=json)
            if self._cancel_event.is_set():
                raise RequestCancelledError("Запрос отменён пользователем.")
            return resp
        except httpx.TimeoutException as exc:
            if self._cancel_event.is_set():
                raise RequestCancelledError("Запрос отменён пользователем.") from exc
            raise RetryableModelError(408, f"Таймаут модели {model}: {exc}") from exc
        except Exception as exc:
            if self._cancel_event.is_set():
                raise RequestCancelledError("Запрос отменён пользователем.") from exc
            raise
        finally:
            with self._cancel_lock:
                if self._active_http is client:
                    self._active_http = None
            try:
                client.close()
            except Exception:
                pass

    def reset_round(self) -> None:
        self._round_images.clear()

    def clear_exhausted(self, model: Optional[str] = None) -> None:
        if model is None:
            self._exhausted_models.clear()
        else:
            self._exhausted_models.discard(model.strip())

    def _build_candidate_models(self, primary: str) -> list[str]:
        """Return ordered list of models to try: primary first, then non-exhausted fallbacks."""
        candidates: list[str] = [primary]
        for m in self.fallback_models:
            if m and m not in candidates and m not in self._exhausted_models:
                candidates.append(m)
        return candidates

    def list_models(self) -> list[str]:
        """Try fetching available models; fall back to known defaults."""
        if self.api_format == "gemini":
            defaults = list(GEMINI_FALLBACK_MODELS)
            if not self.api_key or "your-" in self.api_key.lower():
                return defaults
            base = self.base_url or "https://generativelanguage.googleapis.com/v1beta"
            skip_tokens = ("embedding", "-tts", "-image", "transcribe", "robotics", "computer-use", "banana")
            try:
                with httpx.Client(timeout=10.0) as client:
                    resp = client.get(f"{base}/models?key={self.api_key}")
                    resp.raise_for_status()
                    items = resp.json().get("models", [])
                    ids = [
                        m["name"].removeprefix("models/")
                        for m in items
                        if isinstance(m, dict)
                        and "generateContent" in (m.get("supportedGenerationMethods") or [])
                        and "gemini" in m.get("name", "").lower()
                        and not any(tok in m.get("name", "").lower() for tok in skip_tokens)
                    ]
                    if ids:
                        preferred = [m for m in defaults if m in ids]
                        rest = [m for m in ids if m not in preferred]
                        return preferred + rest
            except Exception:
                pass
            return defaults
        if self.api_format == "deepseek":
            base = self.base_url or "https://api.deepseek.com"
        else:
            base = self.base_url
        if not base:
            return []
        url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }
        try:
            with httpx.Client(timeout=8.0) as client:
                resp = client.get(url, headers=headers)
                resp.raise_for_status()
                data = resp.json()
                items = data.get("data", [])
                ids = [item["id"] for item in items if isinstance(item, dict) and "id" in item]
                if self.api_format == "deepseek":
                    # Prioritize vision-capable flash models first
                    flash_ids = [m for m in ids if "flash" in m.lower() or "vl" in m.lower()]
                    other_ids = [m for m in ids if m not in flash_ids]
                    return flash_ids + other_ids
                if self.api_format == "anthropic":
                    claude_ids = [m for m in ids if "claude" in m.lower()]
                    other_ids = [m for m in ids if "claude" not in m.lower()]
                    return claude_ids + other_ids
                return ids
        except Exception:
            if self.api_format == "deepseek":
                return ["deepseek-flash"]
            return []

    def _invoke_once(
        self, images_b64: list[str], prompt: str, model: str
    ) -> tuple[str, Optional[int], Optional[int]]:
        if self.api_format == "anthropic":
            return self._call_anthropic(images_b64, prompt, model)
        if self.api_format in ("openai", "deepseek"):
            return self._call_openai(images_b64, prompt, model)
        if self.api_format == "gemini":
            return self._call_gemini(images_b64, prompt, model)
        raise ValueError(
            f"Неподдерживаемый API_FORMAT='{self.api_format}'. "
            "Используйте: gemini, deepseek, anthropic или openai."
        )

    def analyze_screenshot(
        self,
        base64_jpeg: str,
        followup: bool = False,
        model_override: Optional[str] = None,
        on_fallback: Optional[Callable[[str, str, str], None]] = None,
    ) -> AnalysisResult:
        """Send one or more screenshots from the round to the configured vision model.

        Automatically falls back to the next available model on HTTP 429 / 404 / 503 or timeout.
        """
        if not followup:
            self._round_images = [base64_jpeg]
            prompt = USER_PROMPT_INITIAL
        else:
            # Keep up to 3 most recent frames to avoid blowing up request size
            self._round_images.append(base64_jpeg)
            self._round_images = self._round_images[-3:]
            prompt = USER_PROMPT_FOLLOWUP if len(self._round_images) > 1 else USER_PROMPT_INITIAL

        self._cancel_event.clear()
        requested_model = (model_override or self.model).strip()
        candidates = self._build_candidate_models(requested_model)
        started = time.perf_counter()

        last_error: Optional[Exception] = None
        for idx, model in enumerate(candidates):
            if self._cancel_event.is_set():
                raise RequestCancelledError("Запрос отменён пользователем.")
            try:
                text, in_tok, out_tok = self._invoke_once(self._round_images, prompt, model)
                if not text.strip():
                    raise RetryableModelError(
                        204,
                        f"Модель {model} вернула пустой текст (не хватило MAX_TOKENS).",
                    )
                elapsed = time.perf_counter() - started
                lat, lon = extract_coordinates(text)
                meta = parse_geo_metadata(text)
                switched_from = requested_model if model != requested_model else None
                self.model = model
                return AnalysisResult(
                    text=text.strip(),
                    latitude=lat,
                    longitude=lon,
                    elapsed_sec=elapsed,
                    model=model,
                    switched_from=switched_from,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    summary_line=str(meta["summary_line"]),
                    suggested_zoom=int(meta["suggested_zoom"]),
                    confidence=meta["confidence"],  # type: ignore[arg-type]
                )
            except RetryableModelError as exc:
                last_error = exc
                if exc.status_code in (429, 404):
                    self._exhausted_models.add(model)
                if idx + 1 < len(candidates):
                    next_model = candidates[idx + 1]
                    reason = (
                        "лимит 429"
                        if exc.status_code == 429
                        else ("недоступна" if exc.status_code == 404 else f"ошибка {exc.status_code}")
                    )
                    if on_fallback is not None:
                        on_fallback(model, next_model, reason)
                    continue
                break

        raise RuntimeError(
            "Все модели из резервного списка исчерпали лимит или недоступны.\n"
            f"Пробовали: {', '.join(candidates)}\n\n"
            f"Последняя ошибка:\n{last_error}"
        )

    def _call_anthropic(
        self, images_b64: list[str], prompt: str, model: str
    ) -> tuple[str, Optional[int], Optional[int]]:
        base = self.base_url or "https://api.anthropic.com"
        url = f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"

        content: list[dict] = []
        for b64 in images_b64:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": b64,
                    },
                }
            )
        content.append({"type": "text", "text": prompt})

        payload = {
            "model": model,
            "max_tokens": self.max_tokens,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": content}],
        }
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "anthropic-version": "2023-06-01",
        }

        resp = self._post_cancellable(url, headers=headers, json=payload, model=model)
        if resp.status_code in (429, 404, 500, 502, 503, 504):
            raise RetryableModelError(
                resp.status_code, f"HTTP {resp.status_code}: {resp.text[:400]}"
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:400]}")
        data = resp.json()

        parts = [
            block.get("text", "")
            for block in data.get("content", [])
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        usage = data.get("usage") or {}
        return "\n".join(parts).strip(), usage.get("input_tokens"), usage.get("output_tokens")

    def _call_openai(
        self, images_b64: list[str], prompt: str, model: str
    ) -> tuple[str, Optional[int], Optional[int]]:
        default_base = (
            "https://api.deepseek.com"
            if self.api_format == "deepseek"
            else "https://api.openai.com/v1"
        )
        base = self.base_url or default_base
        url = (
            f"{base}/chat/completions"
            if base.endswith("/v1")
            else f"{base}/v1/chat/completions"
        )

        content: list[dict] = []
        for b64 in images_b64:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{b64}",
                    },
                }
            )
        content.append({"type": "text", "text": prompt})

        payload = {
            "model": model,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": content},
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        resp = self._post_cancellable(url, headers=headers, json=payload, model=model)
        if resp.status_code in (429, 404, 500, 502, 503, 504):
            raise RetryableModelError(
                resp.status_code, f"HTTP {resp.status_code}: {resp.text[:400]}"
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:400]}")
        data = resp.json()

        choices = data.get("choices") or []
        text = ""
        if choices:
            msg = choices[0].get("message") or {}
            text = msg.get("content") or ""
        usage = data.get("usage") or {}
        return text.strip(), usage.get("prompt_tokens"), usage.get("completion_tokens")

    def _call_gemini(
        self, images_b64: list[str], prompt: str, model: str
    ) -> tuple[str, Optional[int], Optional[int]]:
        base = self.base_url or "https://generativelanguage.googleapis.com/v1beta"
        url = f"{base}/models/{model}:generateContent?key={self.api_key}"

        parts: list[dict] = []
        for b64 in images_b64:
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64}})
        parts.append({"text": prompt})

        payload = {
            "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"maxOutputTokens": self.max_tokens},
        }

        resp = self._post_cancellable(url, json=payload, model=model)
        if resp.status_code in (429, 404, 500, 502, 503, 504):
            raise RetryableModelError(
                resp.status_code, f"HTTP {resp.status_code}: {resp.text[:400]}"
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:400]}")
        data = resp.json()

        candidates = data.get("candidates") or []
        texts: list[str] = []
        if candidates:
            for part in (candidates[0].get("content") or {}).get("parts") or []:
                if isinstance(part, dict) and "text" in part and not part.get("thought"):
                    texts.append(part["text"])
        usage = data.get("usageMetadata") or {}
        return (
            "\n".join(texts).strip(),
            usage.get("promptTokenCount"),
            usage.get("candidatesTokenCount"),
        )

    def test_vision(self, model_override: Optional[str] = None) -> tuple[bool, str]:
        """
        Send a synthetic JPEG containing the word 'TOKYO' to verify that the API
        actually forwards images (many text-only proxies silently drop image blocks).
        """
        import base64
        import io
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (320, 140), (20, 70, 150))
        draw = ImageDraw.Draw(img)
        draw.rectangle([10, 10, 310, 130], outline=(255, 255, 255), width=3)
        draw.text((85, 60), "TOKYO JAPAN 2026", fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        self._cancel_event.clear()
        requested = (model_override or self.model).strip()
        prompt = "Read the exact text written inside this image. Reply with ONLY that text."
        candidates = self._build_candidate_models(requested)

        last_err: Optional[Exception] = None
        for model in candidates:
            try:
                text, in_tok, _ = self._invoke_once([b64], prompt, model)
                if not text.strip():
                    raise RetryableModelError(204, f"Пустой ответ от {model}")
                ok = "tokyo" in text.lower() or "japan" in text.lower()
                if ok:
                    note = f" (автопереключение с {requested})" if model != requested else ""
                    self.model = model
                    return (
                        True,
                        f"Vision работает на {model}{note}!\n"
                        f"Модель прочитала с картинки: «{text}» (input_tokens={in_tok})",
                    )
                return (
                    False,
                    f"API НЕ передаёт картинки в модель (input_tokens={in_tok}).\n"
                    f"Ответ модели: «{text[:220]}»\n\n"
                    "Ваш прокси поддерживает только текст и вырезает изображения. "
                    "Для работы помощника нужен API с поддержкой Vision (официальный Anthropic, "
                    "Google Gemini AI Studio, OpenRouter, OpenAI или локальный Ollama с vision-моделью).",
                )
            except RetryableModelError as exc:
                last_err = exc
                if exc.status_code in (429, 404):
                    self._exhausted_models.add(model)
                continue

        return False, f"Все модели недоступны или исчерпали лимит:\n{last_err}"
