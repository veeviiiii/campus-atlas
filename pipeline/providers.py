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

A backup on another service (BACKUP_BASE_URL, BACKUP_API_KEY, BACKUP_MODEL_ID: any OpenAI-style endpoint,
such as Gemma 4 on Cloudflare Workers AI's free plan) is asked after both: then the fallback too gets two
tries and rests when it keeps failing, and the backup gets the full six. When the backup says its free
allowance for the day is used up (USED_UP), it is not asked again until 00:00 UTC. The intake desk never
uses it. Answers are cached per service and model, so a Gemini answer is read before a backup's.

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
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from PIL import Image

from pipeline.atomic import move_into_place, temp_name

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

CACHE_DIR = ROOT / "data" / "work" / "cache"
MAX_IMAGE_SIDE = 2048  # pages are rendered at 200 dpi; downscale only for transport
MAX_ATTEMPTS = 6  # for the last model there is to ask
PRIMARY_ATTEMPTS_WITH_FALLBACK = 2  # for a model with another behind it
REST_AFTER = 4  # tries of MODEL_ID that failed in a row (two calls' worth, over all calls) before it rests
REST_S, MAX_REST_S = 120, 600  # how long the calls that follow then ask the fallback first
RETRY_TEMPERATURE = 0.5  # at temperature 0 a prompt that sends the model into endless thinking does so every time
REQUEST_TIMEOUT_S = 600  # the Gemini SDK also sends this as the server's deadline (X-Server-Timeout); the biggest
# groupings, thinking included, ran past 240 s when the API was busy and were cut off with 504 every time
LIGHT_TIMEOUT_S = 180  # a quick check answers in 10-60 s (the 31B's page reads: 9 in 10 within 153 s); a try
# that hangs gives way to the other model after 3 min, not 10
LIGHT_STEPS = ("orient", "header", "contamination")  # asked of light_provider(); recorded in the pack
RETRYABLE = ("408", "429", "500", "502", "503", "504", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "INTERNAL", "timeout", "Timeout", "Connect", "RemoteProtocolError")  # ConnectError, ConnectionError; a stream cut off
# Cloudflare Workers AI, error 3036 (HTTP 429): "You have used up your daily free allocation of 10,000 neurons."
# Retrying cannot help before the allowance comes back at 00:00 UTC.
USED_UP = ("daily free allocation", "3036")
# Gemini API, 429 RESOURCE_EXHAUSTED: "... requests per day limit exceeded on Free Tier ... Please retry in 19h7m33s."
PER_DAY = ("per day limit exceeded", "PerDay")
MAX_QUOTA_WAIT_S = 120  # a quota that comes back within this (a per-minute limit) is waited for; a longer one ends the model's day
MAX_QUOTA_WAITS = 10  # per call and model: waits for a per-minute limit, which do not count as tries
BACKUP_MAX_TOKENS = 32768  # Gemma 4 thinks before it answers; an endpoint's own default can cut a paper's questions short


def log(msg: str) -> None:
    print(msg, flush=True)


def quota_wait(err: str) -> float | None:
    """Seconds an API asks to wait before trying again ("Please retry in 1h2m3.5s", "'retryDelay': '31s'"), or None."""
    m = re.search(r"retry in ((?:\d+h)?(?:\d+m)?(?:[\d.]+s)?)", err) or re.search(r"retryDelay'?\"?:\s*'?\"?([\d.]+s)", err)
    if not m or not m.group(1):
        return None
    parts = {unit: n for n, unit in re.findall(r"([\d.]+)([hms])", m.group(1))}
    return float(parts.get("h", 0)) * 3600 + float(parts.get("m", 0)) * 60 + float(parts.get("s", 0))


def next_utc_hour(hour: int) -> float:
    """time.time() of the next hh:00 UTC."""
    now = time.time()
    t = (int(now) // 86400) * 86400 + hour * 3600
    return t if t > now else t + 86400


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
_USED_UP: dict[tuple[str, str], float] = {}  # (service, model) -> time.time() its free quota for the day comes back
_ANSWERED = threading.local()  # the model whose answer generate() returned last, in this thread


def answered_by() -> str:
    """The model that gave this thread's last answer (cached or live): MODEL_ID, its fallback or the backup."""
    return getattr(_ANSWERED, "model", "")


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
    last_attempts = 0  # tries for the last model there is to ask; 0 = MAX_ATTEMPTS
    backup: "Provider | None" = None  # a model on another service, asked after these two (see backup_provider)
    cached_first: tuple[str, ...] = ()  # models whose cached answers are read before `model`'s (see light_provider)
    reset_utc_hour = 0  # when its daily free quota comes back (Cloudflare: 00:00 UTC)
    where = ""  # the host it is reached at, for the run report
    _lock = threading.Lock()  # the pipeline's calls run in several threads at once

    def _generate(self, prompt: str, images: list[bytes], model: str, temperature: float) -> str:
        raise NotImplementedError

    def _slots(self) -> list[tuple["Provider", str]]:
        """Every model there is to ask, in the order set in .env, each with the service that serves it: `model`,
        `fallback`, then the backup; a model whose free quota for the day is used up is left out."""
        slots: list[tuple[Provider, str]] = [(self, m) for m in dict.fromkeys(m for m in (self.model, self.fallback) if m)]
        b = self.backup
        if b and b.model:
            slots.append((b, b.model))
        return [(svc, m) for svc, m in slots if not svc.used_up(m)]

    def used_up(self, model: str) -> bool:
        """True while `model`'s free quota for the day is spent (it is not asked before it comes back).
        Known to every provider of the same service: the quota belongs to the API key, not to one setting."""
        return time.time() < _USED_UP.get((self.name, model), 0.0)

    def use_up(self, model: str, until: float) -> None:
        _USED_UP[(self.name, model)] = until

    def _state(self, model: str) -> dict:
        """How one of this service's models has been doing (call with the lock held): its failed tries in a
        row over all calls, the time.monotonic() until which it rests, and how long its next rest lasts."""
        return self.__dict__.setdefault("_states", {}).setdefault(model, {"failures": 0, "until": 0.0, "rest_s": REST_S})

    def _order(self, slots: list[tuple["Provider", str]]) -> list[tuple["Provider", str]]:
        """The models to ask, in order: as set in .env, but one that rests (it kept failing) after the others.
        The last one never rests: there is no one behind it."""
        with self._lock:
            now = time.monotonic()
            resting = [s for s in slots[:-1] if now < self._state(s[1])["until"]]
        return [s for s in slots if s not in resting] + resting

    def _failed(self, model: str, slots: list[tuple["Provider", str]]) -> None:
        """A try of `model` (not the last there is) failed. REST_AFTER in a row: ask the others first for a
        while (longer each time)."""
        with self._lock:
            now, st = time.monotonic(), self._state(model)
            st["failures"] += 1
            if st["failures"] < REST_AFTER or now < st["until"]:  # or another call already sent it to rest
                return
            st["failures"], st["until"], minutes = 0, now + st["rest_s"], st["rest_s"] / 60
            st["rest_s"] = min(MAX_REST_S, st["rest_s"] * 2)
            others = [m for svc, m in slots if m != model and not (svc is self and now < self._state(m)["until"])]
        log(f"    {model} keeps failing: asking {(others or ['the others'])[0]} first for the next {minutes:g} min")

    def _answered(self, model: str) -> None:
        """`model` answered: it is asked in its place again."""
        with self._lock:
            st = self._state(model)
            rested = st["rest_s"] != REST_S
            st["failures"], st["until"], st["rest_s"] = 0, 0.0, REST_S
        if rested:
            log(f"    {model} answers again: asking it in its place")

    def _cache_files(self, prompt: str, imgs: list[bytes]) -> dict[tuple[str, str], Path]:
        """Where each model's answer to this prompt and these images is cached, by (service, model), in the
        order they are read."""
        img_digest = b"".join(hashlib.sha256(b).digest() for b in imgs)
        named = [(self.name, m) for m in (*self.cached_first, self.model, self.fallback) if m]
        if self.backup and self.backup.model:
            named.append((self.backup.name, self.backup.model))
        return {
            (svc, m): CACHE_DIR / f"{hashlib.sha256(json.dumps([svc, m, prompt]).encode() + img_digest).hexdigest()}.json"
            for svc, m in dict.fromkeys(named)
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
        # Any model's cached answer first, so re-runs are repeatable and need no live call.
        for (_, model), cache_file in cache_files.items():
            try:
                text = json.loads(cache_file.read_text(encoding="utf-8"))["text"]
            except OSError:  # not there; or, on Windows, being moved into place by another thread this instant
                continue
            except (ValueError, KeyError, TypeError):  # cut short by a run stopped while writing it (before writes were whole)
                log(f"    [{step}] cached answer {cache_file.name} is damaged: skipped")
                continue
            CALLS.records.append(CallRecord(step, model, 0.0, cached=True, ok=True))
            _ANSWERED.model = model
            return text

        last_err = ""
        slots = self._slots()
        if not slots:
            raise RuntimeError("every model's free quota for today is used up: run again once one is back")
        for svc, model in self._order(slots):
            cache_file = cache_files[(svc.name, model)]
            # A model with another behind it gets two tries (the Gemma models on the Gemini API are often
            # overloaded); the last there is to ask gets six. Waiting out a per-minute limit is not a try.
            last = (svc, model) == slots[-1]
            attempts = (self.last_attempts or MAX_ATTEMPTS) if last else PRIMARY_ATTEMPTS_WITH_FALLBACK
            attempt = waits = 0
            while attempt < attempts:
                t0 = time.time()
                temperature = 0.0 if attempt == 0 else RETRY_TEMPERATURE
                try:
                    text = svc._generate(prompt, imgs, model, temperature)
                except Exception as e:  # network / quota / overload errors: back off and retry
                    last_err = f"{type(e).__name__}: {e}"
                    CALLS.records.append(CallRecord(step, model, time.time() - t0, cached=False, ok=False, error=last_err[:200]))
                    log(f"    [{step}] {model} try {attempt + 1} of {attempts} failed: {short(last_err)}")
                    wait = quota_wait(last_err) if "429" in last_err or "RESOURCE_EXHAUSTED" in last_err else None
                    day_over = any(s in last_err for s in PER_DAY) or (wait is not None and wait > MAX_QUOTA_WAIT_S)
                    if (svc is not self and any(s in last_err for s in USED_UP)) or day_over:
                        until = time.time() + wait if wait and wait > MAX_QUOTA_WAIT_S else next_utc_hour(svc.reset_utc_hour)
                        svc.use_up(model, until)
                        log(f"    {model}: its free quota for today is used up; not asked again before {time.strftime('%H:%M', time.localtime(until))}")
                        break
                    if wait is not None and waits < MAX_QUOTA_WAITS:  # a per-minute limit: wait as asked, then the same model
                        waits += 1
                        log(f"    [{step}] {model}: rate limit, waiting {wait:.0f} s as the API asks")
                        time.sleep(wait + 1)
                        continue
                    if not any(s in last_err for s in RETRYABLE):
                        raise
                    if not last:
                        self._failed(model, slots)
                    attempt += 1
                    if attempt < attempts:  # no wait before the other model, or before giving up
                        time.sleep(min(30, 5 * 2 ** (attempt - 1)))
                    continue
                CALLS.records.append(CallRecord(step, model, time.time() - t0, cached=False, ok=True))
                log(f"    [{step}] {model} ok in {time.time() - t0:.0f}s")
                if not last:
                    self._answered(model)
                _save(cache_file, {"model": model, "step": step, "temperature": temperature, "text": text})
                _ANSWERED.model = model
                return text
        raise RuntimeError(f"model call failed after retries: {last_err}")


class GeminiProvider(Provider):
    name = "gemini"
    reset_utc_hour = 8  # free-tier daily quotas come back at midnight Pacific time (08:00 UTC in winter)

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

    def __init__(self, timeout_s: int = REQUEST_TIMEOUT_S, base_url: str = "", api_key: str = "", model: str = "",
                 max_tokens: int | None = None, sdk_retries: int = 2) -> None:
        """OPENAI_BASE_URL, OPENAI_API_KEY and OPENAI_MODEL from .env, unless given (the backup gives its own)."""
        from openai import OpenAI

        self.model = model or os.environ.get("OPENAI_MODEL", "gemma4:e4b")
        self.max_tokens = max_tokens
        base_url = base_url or os.environ.get("OPENAI_BASE_URL", "http://localhost:11434/v1")
        self.where = urlparse(base_url).netloc
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key or os.environ.get("OPENAI_API_KEY", "ollama"),
            timeout=timeout_s,
            max_retries=sdk_retries,
        )

    def _generate(self, prompt: str, images: list[bytes], model: str, temperature: float) -> str:
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}}
            for b in images
        ] + [{"type": "text", "text": prompt}]
        extra = {"max_tokens": self.max_tokens} if self.max_tokens else {}
        resp = self.client.chat.completions.create(
            model=model, temperature=temperature, messages=[{"role": "user", "content": content}], **extra
        )
        choice = resp.choices[0]
        if self.max_tokens and choice.finish_reason == "length":  # half an answer would only fail as JSON
            raise RuntimeError(f"answer cut off at max_tokens={self.max_tokens}")
        return choice.message.content or ""


_PROVIDERS: dict[tuple, Provider] = {}
_PROVIDERS_LOCK = threading.Lock()
_BACKUP: list[Provider | None] = []  # made once: every call learns when its allowance is used up
_BACKUP_LOCK = threading.Lock()


def backup_provider() -> Provider | None:
    """The model on another service asked after MODEL_ID and FALLBACK_MODEL_ID: BACKUP_MODEL_ID at
    BACKUP_BASE_URL with BACKUP_API_KEY (an OpenAI-style endpoint, e.g. Gemma 4 on Cloudflare Workers AI).
    None unless all three are set."""
    with _BACKUP_LOCK:
        if not _BACKUP:
            url, key, model = (os.environ.get(k, "").strip() for k in ("BACKUP_BASE_URL", "BACKUP_API_KEY", "BACKUP_MODEL_ID"))
            # retries are counted here, not in the SDK: a used-up allowance (429) must not be asked three times
            _BACKUP.append(OpenAICompatibleProvider(REQUEST_TIMEOUT_S, url, key, model, BACKUP_MAX_TOKENS, sdk_retries=0)
                           if url and key and model else None)
        return _BACKUP[0]


def get_provider(model: str = "", fallback: str | None = None, timeout_s: int = REQUEST_TIMEOUT_S,
                 backup: bool = True, attempts: int = 0) -> Provider:
    """The provider set in .env. With `model`: one that asks that model first, then FALLBACK_MODEL_ID
    (the intake desk's DESK_MODEL_ID), or `fallback` when given; then the backup (backup_provider), unless
    `backup` is False. `attempts` caps the tries of the last model there is to ask (0 = MAX_ATTEMPTS). One
    per setting, even when threads ask at once: it counts the model's failed tries over all calls."""
    key = (model, fallback, timeout_s, backup, attempts)
    with _PROVIDERS_LOCK:
        if key not in _PROVIDERS:
            kind = os.environ.get("MODEL_PROVIDER", "gemini")
            p = {"gemini": GeminiProvider, "openai_compatible": OpenAICompatibleProvider}[kind](timeout_s)
            if model:
                p.model = model
            if fallback is not None:
                p.fallback = fallback
            if backup:
                p.backup = backup_provider()
            p.last_attempts = attempts
            _PROVIDERS[key] = p
        return _PROVIDERS[key]


MODEL_KEYS = ("MODEL_ID", "FALLBACK_MODEL_ID", "LIGHT_MODEL_ID")


def pin_models(m: dict) -> None:
    """A manifest's `models:` (MODEL_ID, FALLBACK_MODEL_ID, LIGHT_MODEL_ID) take the place of .env's for this
    run. For papers read with other models and checked by hand since: built again, they keep the answers
    the checks were made on (cached), and the pack still names the models that read them."""
    pinned = m.get("models") or {}
    unknown = set(pinned) - set(MODEL_KEYS)
    if unknown:
        raise ValueError(f"manifest models: unknown keys {sorted(unknown)} (allowed: {', '.join(MODEL_KEYS)})")
    for k, v in pinned.items():
        os.environ[k] = str(v)
    if pinned:
        _PROVIDERS.clear()
        log(f"models pinned by the manifest: {', '.join(f'{k}={v}' for k, v in pinned.items())}")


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
    # Smoke test: python -m pipeline.providers [--backup] [page.png]   (--backup: ask only the backup)
    import sys

    args = sys.argv[1:]
    p = backup_provider() if "--backup" in args else get_provider()
    if p is None:
        sys.exit("no backup: set BACKUP_BASE_URL, BACKUP_API_KEY and BACKUP_MODEL_ID in .env")
    imgs = [Path(a) for a in args if a != "--backup"][:1]
    ask = 'Reply with JSON only: {"ok": true, "what_i_see": "<one short sentence>"}'
    print(p.name, p.model)
    print(p.generate(ask, imgs, step="smoke"))
    print(CALLS.summary())
