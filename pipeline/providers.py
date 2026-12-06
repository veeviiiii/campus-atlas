"""Model access for the harness. One place that talks to the open-weight model.

Switch with MODEL_PROVIDER in .env:
  gemini            -> Gemma 4 via the Gemini API (MODEL_ID, GEMINI_API_KEY)
  openai_compatible -> any OpenAI-style endpoint serving an open-weight model, e.g. Ollama
                       (OPENAI_BASE_URL, OPENAI_MODEL, OPENAI_API_KEY)

Every call runs at temperature 0 (a retry at RETRY_TEMPERATURE), is logged (for the run report) and
cached on disk under data/work/cache/ so re-runs are cheap and repeatable.

A busy model (503, 429, timeouts) is tried again after a pause. With FALLBACK_MODEL_ID set, MODEL_ID gets
two tries per call before the fallback is asked. When REST_AFTER of its tries in a row have failed, the
calls that follow ask the fallback first for REST_S seconds (twice as long each time it keeps failing,
up to MAX_REST_S), so a model that is down does not hold up every call; its next answer ends that.

The quick checks (which way a page faces, its printed header, bleed-through: LIGHT_STEPS) ask the
lighter model first: LIGHT_MODEL_ID, or FALLBACK_MODEL_ID when that is not set, with MODEL_ID behind it,
and give up on a try sooner (LIGHT_TIMEOUT_S). Setting LIGHT_MODEL_ID to MODEL_ID asks MODEL_ID for
everything. Reading the questions and grouping them always ask MODEL_ID first.

The intake desk may read pages with another model (DESK_MODEL_ID in .env) to pre-fill fields the
maintainer then confirms; packs are always built with MODEL_ID (and the light model for the quick checks).
"""

import base64
import hashlib
import io
import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image

from pipeline.atomic import move_into_place, temp_name

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

CACHE_DIR = ROOT / "data" / "work" / "cache"
MAX_IMAGE_SIDE = 2048  # pages are rendered at 200 dpi; downscale only for transport
MAX_ATTEMPTS = 6  # per model
PRIMARY_ATTEMPTS_WITH_FALLBACK = 2
REST_AFTER = 4  # tries of MODEL_ID that failed in a row (two calls' worth, over all calls) before it rests
REST_S, MAX_REST_S = 120, 600  # how long the calls that follow then ask the fallback first
RETRY_TEMPERATURE = 0.5  # at temperature 0 a prompt that sends the model into endless thinking does so every time
REQUEST_TIMEOUT_S = 600  # the Gemini SDK also sends this as the server's deadline (X-Server-Timeout); the biggest
# groupings, thinking included, ran past 240 s when the API was busy and were cut off with 504 every time
LIGHT_TIMEOUT_S = 180  # a quick check answers in 10-60 s (the 31B's page reads: 9 in 10 within 153 s); a try
# that hangs gives way to the other model after 3 min, not 10
LIGHT_STEPS = ("orient", "header", "contamination")  # asked of light_provider(); recorded in the pack
RETRYABLE = ("429", "500", "502", "503", "504", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "INTERNAL", "timeout", "Timeout", "Connect", "RemoteProtocolError")  # ConnectError, ConnectionError; a stream cut off


def log(msg: str) -> None:
    print(msg, flush=True)


def short(err: str) -> str:
    """An error for the log, without the JSON body the API appends: "ServerError: 503 UNAVAILABLE."."""
    return err.split(" {", 1)[0][:120]


@dataclass
class CallRecord:
    step: str
    model: str
    seconds: float
    cached: bool
    ok: bool
    error: str = ""


@dataclass
class CallLog:
    records: list[CallRecord] = field(default_factory=list)

    def summary(self) -> dict:
        live = [r for r in self.records if not r.cached]
        ok = [r for r in self.records if r.ok]
        return {
            "calls": len(self.records),
            "live_calls": len(live),
            "cached_calls": len(self.records) - len(live),
            "failed_calls": sum(not r.ok for r in self.records),
            "live_seconds": round(sum(r.seconds for r in live), 1),
            "answers_by_model": {m: sum(r.model == m for r in ok) for m in sorted({r.model for r in ok})},
        }


CALLS = CallLog()


def _save(cache_file: Path, answer: dict) -> None:
    """Cache an answer all or nothing: a run stopped mid-write (the desk's Stop) leaves no half file. Never
    raises: the answer was received (and paid for), so the run goes on with it even if it is not cached."""
    tmp = temp_name(cache_file, ".tmp")
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(answer), encoding="utf-8")
        move_into_place(tmp, cache_file)
    except OSError as e:
        log(f"    could not cache {cache_file.name} (a re-run asks again): {short(f'{type(e).__name__}: {e}')}")
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _image_bytes(img: Path | Image.Image) -> bytes:
    """JPEG bytes of a page image, longest side capped at MAX_IMAGE_SIDE."""
    im = Image.open(img) if isinstance(img, Path) else img
    im = im.convert("RGB")
    im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


class Provider:
    name = "base"
    model = ""
    fallback = ""  # optional second open-weight model, used only when `model` keeps failing
    cached_first: tuple[str, ...] = ()  # models whose cached answers are read before `model`'s (see light_provider)
    _lock = threading.Lock()  # the pipeline's calls run in several threads at once
    _failures = 0  # tries of `model` that failed in a row, over all calls
    _rest_until = 0.0  # time.monotonic() until which `fallback` is asked first: `model` kept failing
    _rest_s = REST_S  # how long the next rest lasts

    def _generate(self, prompt: str, images: list[bytes], model: str, temperature: float) -> str:
        raise NotImplementedError

    def _models(self) -> list[str]:
        """The models to ask, in order: `model` then `fallback`, the other way round while `model` rests."""
        models = list(dict.fromkeys(m for m in (self.model, self.fallback) if m))
        with self._lock:
            resting = len(models) > 1 and time.monotonic() < self._rest_until
        return models[::-1] if resting else models

    def _failed(self) -> None:
        """A try of `model` failed. REST_AFTER in a row: ask the fallback first for a while (longer each time)."""
        with self._lock:
            now = time.monotonic()
            self._failures += 1
            if self._failures < REST_AFTER or now < self._rest_until:  # or another call already sent it to rest
                return
            self._failures, self._rest_until, minutes = 0, now + self._rest_s, self._rest_s / 60
            self._rest_s = min(MAX_REST_S, self._rest_s * 2)
        log(f"    {self.model} keeps failing: asking {self.fallback} first for the next {minutes:g} min")

    def _answered(self) -> None:
        """`model` answered: it is asked first again."""
        with self._lock:
            rested = self._rest_s != REST_S
            self._failures, self._rest_until, self._rest_s = 0, 0.0, REST_S
        if rested:
            log(f"    {self.model} answers again: asking it first")

    def _cache_files(self, prompt: str, imgs: list[bytes]) -> dict[str, Path]:
        """Where each model's answer to this prompt and these images is cached, in the order they are read."""
        img_digest = b"".join(hashlib.sha256(b).digest() for b in imgs)
        return {
            m: CACHE_DIR / f"{hashlib.sha256(json.dumps([self.name, m, prompt]).encode() + img_digest).hexdigest()}.json"
            for m in dict.fromkeys((*self.cached_first, self.model, self.fallback)) if m
        }

    def is_cached(self, prompt: str, images: list[Path | Image.Image] | None = None) -> bool:
        """True when generate() would answer from the cache (some model already answered this)."""
        return any(f.is_file() for f in self._cache_files(prompt, [_image_bytes(i) for i in images or []]).values())

    def generate(self, prompt: str, images: list[Path | Image.Image] | None = None, step: str = "") -> str:
        """Send a prompt (+ page images) and return the raw text reply. Cached and logged.

        Raises RuntimeError if the primary and the fallback model both keep failing.
        """
        imgs = [_image_bytes(i) for i in images or []]
        cache_files = self._cache_files(prompt, imgs)
        models = list(cache_files)
        # Any model's cached answer first, so re-runs are repeatable and need no live call.
        for model in models:
            try:
                text = json.loads(cache_files[model].read_text(encoding="utf-8"))["text"]
            except OSError:  # not there; or, on Windows, being moved into place by another thread this instant
                continue
            except (ValueError, KeyError, TypeError):  # cut short by a run stopped while writing it (before writes were whole)
                log(f"    [{step}] cached answer {cache_files[model].name} is damaged: skipped")
                continue
            CALLS.records.append(CallRecord(step, model, 0.0, cached=True, ok=True))
            return text

        last_err = ""
        order = self._models()
        for model in order:
            cache_file = cache_files[model]
            # With a fallback available, give up on the primary sooner (it is often overloaded).
            attempts = PRIMARY_ATTEMPTS_WITH_FALLBACK if model == self.model and len(order) > 1 else MAX_ATTEMPTS
            for attempt in range(attempts):
                t0 = time.time()
                temperature = 0.0 if attempt == 0 else RETRY_TEMPERATURE
                try:
                    text = self._generate(prompt, imgs, model, temperature)
                except Exception as e:  # network / quota / overload errors: back off and retry
                    last_err = f"{type(e).__name__}: {e}"
                    CALLS.records.append(CallRecord(step, model, time.time() - t0, cached=False, ok=False, error=last_err[:200]))
                    log(f"    [{step}] {model} try {attempt + 1} of {attempts} failed: {short(last_err)}")
                    if not any(s in last_err for s in RETRYABLE):
                        raise
                    if model == self.model and len(order) > 1:
                        self._failed()
                    if attempt + 1 < attempts:  # no wait before the other model, or before giving up
                        time.sleep(min(30, 5 * 2**attempt))
                    continue
                CALLS.records.append(CallRecord(step, model, time.time() - t0, cached=False, ok=True))
                log(f"    [{step}] {model} ok in {time.time() - t0:.0f}s")
                if model == self.model:
                    self._answered()
                _save(cache_file, {"model": model, "step": step, "temperature": temperature, "text": text})
                return text
        raise RuntimeError(f"model call failed after retries: {last_err}")


class GeminiProvider(Provider):
    name = "gemini"

    def __init__(self, timeout_s: int = REQUEST_TIMEOUT_S) -> None:
        from google import genai

        from google.genai import types

        self.model = os.environ.get("MODEL_ID", "")
        self.fallback = os.environ.get("FALLBACK_MODEL_ID", "")
        if not self.model:
            raise RuntimeError("MODEL_ID is not set in .env (pick it from the Google AI Studio model list)")
        self.client = genai.Client(
            api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=timeout_s * 1000)
        )

    def _generate(self, prompt: str, images: list[bytes], model: str, temperature: float) -> str:
        from google.genai import types

        parts = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in images] + [prompt]
        # Streamed: Gemma 4 thinks for up to two minutes before it writes anything, and a plain request
        # that long often ends in 504 DEADLINE_EXCEEDED or a read timeout. The stream keeps the line busy.
        stream = self.client.models.generate_content_stream(
            model=model,
            contents=parts,
            config=types.GenerateContentConfig(temperature=temperature),
        )
        return "".join(chunk.text or "" for chunk in stream)


class OpenAICompatibleProvider(Provider):
    name = "openai_compatible"

    def __init__(self, timeout_s: int = REQUEST_TIMEOUT_S) -> None:
        from openai import OpenAI

        self.model = os.environ.get("OPENAI_MODEL", "gemma4:e4b")
        self.client = OpenAI(
            base_url=os.environ.get("OPENAI_BASE_URL", "http://localhost:11434/v1"),
            api_key=os.environ.get("OPENAI_API_KEY", "ollama"),
            timeout=timeout_s,
        )

    def _generate(self, prompt: str, images: list[bytes], model: str, temperature: float) -> str:
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}}
            for b in images
        ] + [{"type": "text", "text": prompt}]
        resp = self.client.chat.completions.create(
            model=model, temperature=temperature, messages=[{"role": "user", "content": content}]
        )
        return resp.choices[0].message.content or ""


_PROVIDERS: dict[tuple, Provider] = {}
_PROVIDERS_LOCK = threading.Lock()


def get_provider(model: str = "", fallback: str | None = None, timeout_s: int = REQUEST_TIMEOUT_S) -> Provider:
    """The provider set in .env. With `model`: one that asks that model first, then FALLBACK_MODEL_ID
    (the intake desk's DESK_MODEL_ID), or `fallback` when given. One per setting, even when threads ask
    at once: it counts the model's failed tries over all calls."""
    key = (model, fallback, timeout_s)
    with _PROVIDERS_LOCK:
        if key not in _PROVIDERS:
            kind = os.environ.get("MODEL_PROVIDER", "gemini")
            p = {"gemini": GeminiProvider, "openai_compatible": OpenAICompatibleProvider}[kind](timeout_s)
            if model:
                p.model = model
            if fallback is not None:
                p.fallback = fallback
            _PROVIDERS[key] = p
        return _PROVIDERS[key]


def light_provider() -> Provider:
    """For the quick checks (LIGHT_STEPS): LIGHT_MODEL_ID first (FALLBACK_MODEL_ID when not set), then
    MODEL_ID, LIGHT_TIMEOUT_S a try. The main provider when there is no lighter model to ask.

    Why: on the Gemini API the 31B failed 4 of 5 tries for weeks while the 26B MoE answered 3x faster
    and rarely failed; most calls of a run are these checks (5 Dec: 37 of 44 answers).

    Cached answers are still read in the main provider's order (MODEL_ID's, then FALLBACK_MODEL_ID's), as
    before these checks had a model of their own: where both models answered, a pack built again from the
    cache keeps the answer it was built with."""
    main = get_provider()
    light = os.environ.get("LIGHT_MODEL_ID")
    light = main.fallback if light is None else light.strip()
    if not light or light == main.model:
        return main
    p = get_provider(light, fallback=main.model, timeout_s=LIGHT_TIMEOUT_S)
    p.cached_first = (main.model, main.fallback)
    return p


if __name__ == "__main__":
    # Smoke test: python -m pipeline.providers [page.png]
    import sys

    p = get_provider()
    imgs = [Path(sys.argv[1])] if len(sys.argv) > 1 else []
    ask = 'Reply with JSON only: {"ok": true, "what_i_see": "<one short sentence>"}'
    print(p.name, p.model)
    print(p.generate(ask, imgs, step="smoke"))
    print(CALLS.summary())
