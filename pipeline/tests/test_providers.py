import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from pipeline import providers

REAL_SLEEP = time.sleep  # the tests below patch time.sleep (providers.time is the time module)


class Flaky(providers.Provider):
    """Fails each model's first try with an overload error, then answers; remembers the temperatures."""

    name = "test"
    model = "primary"

    def __init__(self, failures: int):
        self.failures = failures
        self.temperatures = []

    def _generate(self, prompt, images, model, temperature):
        self.temperatures.append(temperature)
        if len(self.temperatures) <= self.failures:
            raise RuntimeError("ServerError: 504 DEADLINE_EXCEEDED")
        return '{"ok": true}'


class Retries(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        patches = [mock.patch.object(providers, "CACHE_DIR", Path(self.cache.name)), mock.patch.object(providers.time, "sleep")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.cache.cleanup)

    def test_first_try_at_temperature_0_retries_with_some_randomness(self):
        p = Flaky(failures=1)
        self.assertEqual(p.generate("group these"), '{"ok": true}')
        self.assertEqual(p.temperatures, [0.0, providers.RETRY_TEMPERATURE])
        cached = [json.loads(f.read_text(encoding="utf-8")) for f in Path(self.cache.name).glob("*.json")]
        self.assertEqual([c["temperature"] for c in cached], [providers.RETRY_TEMPERATURE])

    def test_a_cached_answer_needs_no_call(self):
        Flaky(failures=0).generate("group these")
        again = Flaky(failures=0)
        self.assertEqual(again.generate("group these"), '{"ok": true}')
        self.assertEqual(again.temperatures, [])

    def test_an_answer_is_cached_whole_and_a_damaged_one_is_asked_again(self):
        Flaky(failures=0).generate("group these")
        cache = Path(self.cache.name)
        (f,) = cache.iterdir()  # no temporary file left beside it
        self.assertEqual(f.suffix, ".json")
        f.write_text('{"model": "primary", "te', encoding="utf-8")  # what a run stopped mid-write used to leave
        again = Flaky(failures=0)
        self.assertEqual(again.generate("group these"), '{"ok": true}')
        self.assertEqual(again.temperatures, [0.0])  # asked again, not crashed
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["text"], '{"ok": true}')

    def test_an_answer_that_cannot_be_cached_is_still_returned(self):
        # Windows: a virus scanner holding the new file makes the rename fail; the answer was paid for.
        busy = PermissionError(32, "The process cannot access the file because it is being used by another process")
        with mock.patch.object(providers.os, "replace", side_effect=busy) as replace:
            self.assertEqual(Flaky(failures=0).generate("group these"), '{"ok": true}')
        self.assertEqual(replace.call_count, 5)  # tried again before giving up
        self.assertEqual(list(Path(self.cache.name).iterdir()), [])  # no answer, and no temporary file left
        real, calls = os.replace, []

        def held_twice(src, dst):  # a short hold: the third try goes through
            calls.append(src)
            if len(calls) < 3:
                raise busy
            real(src, dst)

        with mock.patch.object(providers.os, "replace", held_twice):
            Flaky(failures=0).generate("group these")
        self.assertEqual([f.suffix for f in Path(self.cache.name).iterdir()], [".json"])
        self.assertEqual(len(calls), 3)

    def test_an_error_for_the_log_leaves_out_the_api_body(self):
        err = "ServerError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high demand.'}}"
        self.assertEqual(providers.short(err), "ServerError: 503 UNAVAILABLE.")
        self.assertEqual(providers.short("ReadTimeout: The read operation timed out"), "ReadTimeout: The read operation timed out")


class Busy(providers.Provider):
    """A main model and a fallback; `down` holds the models that answer 503. Remembers who was asked."""

    name = "test"

    def __init__(self, down: set[str], model: str = "main", fallback: str = "spare"):
        self.model, self.fallback, self.down, self.asked = model, fallback, down, []

    def _generate(self, prompt, images, model, temperature):
        self.asked.append(model)
        if model in self.down:
            raise RuntimeError("ServerError: 503 UNAVAILABLE. {'error': {'code': 503}}")
        return f'{{"from": "{model}"}}'


class BusyModel(unittest.TestCase):
    """A model that keeps answering 503 must not hold up every call (it made one semester take hours)."""

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        self.clock, self.slept = [1000.0], []
        patches = [
            mock.patch.object(providers, "CACHE_DIR", Path(self.cache.name)),
            mock.patch.object(providers.time, "sleep", self.slept.append),
            mock.patch.object(providers.time, "monotonic", lambda: self.clock[0]),
            mock.patch.object(providers, "log"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_two_tries_then_the_fallback_with_no_wait_in_between(self):
        p = Busy(down={"main"})
        self.assertEqual(p.generate("q1"), '{"from": "spare"}')
        self.assertEqual(p.asked, ["main", "main", "spare"])
        self.assertEqual(self.slept, [5])  # before: 5 + 10 s, and 20 s more before asking the fallback

    def test_a_main_model_that_keeps_failing_waits_while_the_fallback_answers(self):
        p = Busy(down={"main"})
        p.generate("q1")
        p.generate("q2")  # its fourth failed try in a row: it rests
        self.assertEqual(providers.REST_AFTER, 4)
        p.asked.clear()
        p.generate("q3")
        self.assertEqual(p.asked, ["spare"])  # not asked at all while it rests
        self.clock[0] += providers.REST_S + 1
        p.asked.clear()
        p.generate("q4")
        p.generate("q5")
        self.assertEqual(p.asked, ["main", "main", "spare"] * 2)  # rested: asked first again; still down, so it rests again
        self.clock[0] += providers.REST_S + 1  # the second rest is twice as long
        p.asked.clear()
        p.generate("q6")
        self.assertEqual(p.asked, ["spare"])
        self.clock[0] += providers.REST_S
        p.down.clear()  # it is back
        p.asked.clear()
        self.assertEqual(p.generate("q7"), '{"from": "main"}')
        self.assertEqual(p.asked, ["main"])
        self.assertEqual(p._state("main")["rest_s"], providers.REST_S)  # its answer resets the rest

    def test_a_main_model_that_fails_now_and_then_is_not_rested(self):
        class FirstTryBusy(Busy):  # every call: the first try is refused, the second answered
            def _generate(self, prompt, images, model, temperature):
                if temperature == 0.0:
                    self.asked.append(model)
                    raise RuntimeError("ServerError: 503 UNAVAILABLE.")
                return super()._generate(prompt, images, model, temperature)

        p = FirstTryBusy(down=set())
        for k in range(6):
            self.assertEqual(p.generate(f"q{k}"), '{"from": "main"}')
        self.assertEqual(p.asked, ["main", "main"] * 6)
        self.assertEqual(p._state("main")["until"], 0.0)

    def test_rests_grow_to_a_limit(self):
        p = Busy(down={"main"})
        for k in range(8):
            p.generate(f"a{k}")
            p.generate(f"b{k}")
            self.clock[0] += providers.MAX_REST_S + 1
        self.assertEqual(p._state("main")["rest_s"], providers.MAX_REST_S)

    def test_a_resting_main_model_is_still_the_last_resort(self):
        p = Busy(down={"main"})
        p.generate("q1")
        p.generate("q2")
        p.down = {"spare"}
        p.asked.clear()
        self.slept.clear()
        self.assertEqual(p.generate("q3"), '{"from": "main"}')
        self.assertEqual(p.asked, ["spare"] * providers.MAX_ATTEMPTS + ["main"])
        self.assertEqual(self.slept, [5, 10, 20, 30, 30])
        p.asked.clear()
        p.generate("q4")
        self.assertEqual(p.asked, ["main"])  # its answer ended the rest

    def test_with_no_fallback_six_tries_and_no_wait_after_the_last(self):
        for fallback in ("", "main"):  # the same model twice is one model
            p = Busy(down={"main"}, fallback=fallback)
            self.slept.clear()
            with self.assertRaises(RuntimeError):
                p.generate(f"q-{fallback}")
            self.assertEqual(p.asked, ["main"] * providers.MAX_ATTEMPTS)
            self.assertEqual(self.slept, [5, 10, 20, 30, 30])
            p.asked.clear()
            with self.assertRaises(RuntimeError):
                p.generate(f"q2-{fallback}")
            self.assertEqual(p.asked, ["main"] * providers.MAX_ATTEMPTS)  # nothing to rest it for

    def test_threads_that_ask_at_once_share_one_provider(self):
        # The pack stage's first calls come from several threads; separate instances would each count
        # only their own failed tries, and the busy model would never rest.
        made = []

        class Slow(Busy):
            def __init__(self, timeout_s=providers.REQUEST_TIMEOUT_S):
                REAL_SLEEP(0.05)  # the real one imports google.genai first
                super().__init__(down=set())
                made.append(self)

        with mock.patch.object(providers, "GeminiProvider", Slow), mock.patch.dict(providers._PROVIDERS, clear=True), \
                mock.patch.object(providers, "_BACKUP", [None]), mock.patch.dict(os.environ, {"MODEL_PROVIDER": "gemini"}):
            with ThreadPoolExecutor(max_workers=4) as pool:
                got = list(pool.map(lambda _: providers.get_provider(), range(4)))
        self.assertEqual(len(made), 1)
        self.assertTrue(all(p is made[0] for p in got))

    def test_a_cap_on_tries_for_a_model_that_has_none_behind_it(self):
        p = Busy(down={"main"}, fallback="")
        p.last_attempts = 1  # the arbiter: a failed try counts against its free daily quota too
        with self.assertRaises(RuntimeError):
            p.generate("q-capped")
        self.assertEqual((p.asked, self.slept), (["main"], []))

    def test_an_error_that_retrying_cannot_fix_is_raised_at_once(self):
        class Refused(Busy):
            def _generate(self, prompt, images, model, temperature):
                self.asked.append(model)
                raise ValueError("400 INVALID_ARGUMENT")

        p = Refused(down=set())
        with self.assertRaises(ValueError):
            p.generate("q1")
        self.assertEqual(p.asked, ["main"])
        self.assertEqual(self.slept, [])


class FakeGemini(providers.Provider):
    """GeminiProvider without the SDK: the models from .env and the timeout it was made with."""

    name = "gemini"

    def __init__(self, timeout_s=providers.REQUEST_TIMEOUT_S):
        self.model, self.fallback = os.environ.get("MODEL_ID", ""), os.environ.get("FALLBACK_MODEL_ID", "")
        self.timeout_s = timeout_s


class LightChecks(unittest.TestCase):
    """The quick checks ask the lighter model first, the main model behind it, with a shorter deadline."""

    def env(self, **values):
        patches = [mock.patch.object(providers, "GeminiProvider", FakeGemini), mock.patch.dict(providers._PROVIDERS, clear=True),
                   mock.patch.object(providers, "_BACKUP", [None]),  # none unless a test sets one
                   mock.patch.dict(os.environ, {"MODEL_PROVIDER": "gemini", "MODEL_ID": "main", "FALLBACK_MODEL_ID": "spare"})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("LIGHT_MODEL_ID", None)  # patch.dict puts it back afterwards
        os.environ.update(values)

    def test_the_fallback_is_asked_first_with_the_main_model_behind_it(self):
        self.env()
        main, light = providers.get_provider(), providers.light_provider()
        self.assertEqual((main.model, main.fallback, main.timeout_s), ("main", "spare", providers.REQUEST_TIMEOUT_S))
        self.assertEqual((light.model, light.fallback, light.timeout_s), ("spare", "main", providers.LIGHT_TIMEOUT_S))
        self.assertEqual(light.cached_first, ("main", "spare"))  # cached answers read as the main provider reads them
        self.assertIs(providers.light_provider(), light)  # one, so its failed tries are counted over all calls
        self.assertEqual(providers.LIGHT_STEPS, ("orient", "header", "contamination"))

    def test_light_model_id_picks_another_model(self):
        self.env(LIGHT_MODEL_ID="quick")
        light = providers.light_provider()
        self.assertEqual((light.model, light.fallback), ("quick", "main"))

    def test_the_main_model_for_everything_when_asked_or_when_there_is_no_other(self):
        for values in ({"LIGHT_MODEL_ID": "main"}, {"LIGHT_MODEL_ID": ""}, {"FALLBACK_MODEL_ID": ""}):
            with self.subTest(values):
                self.env(**values)
                self.assertIs(providers.light_provider(), providers.get_provider())

    def test_the_desks_model_keeps_its_own_provider(self):
        self.env()
        desk = providers.get_provider("flash")
        self.assertEqual((desk.model, desk.fallback, desk.timeout_s), ("flash", "spare", providers.REQUEST_TIMEOUT_S))
        self.assertIsNot(desk, providers.light_provider())


class Cached(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        for p in (mock.patch.object(providers, "CACHE_DIR", Path(self.cache.name)), mock.patch.object(providers, "log")):
            p.start()
            self.addCleanup(p.stop)

    def test_is_cached_sees_an_answer_of_either_model(self):
        main = Busy(down=set())
        self.assertFalse(main.is_cached("q1"))
        main.generate("q1")
        self.assertTrue(main.is_cached("q1"))
        self.assertFalse(main.is_cached("q2"))
        light = Busy(down=set(), model="spare", fallback="main")  # the light provider: models the other way round
        self.assertTrue(light.is_cached("q1"))
        light.generate("q1")
        self.assertEqual(light.asked, [])  # answered from the main model's cached answer
        self.assertFalse(Busy(down=set(), model="other", fallback="").is_cached("q1"))

    def test_the_quick_checks_keep_the_answer_a_pack_was_built_with(self):
        Busy(down=set()).generate("q1")  # the main model's answer, which the pack on the site used
        Busy(down=set(), model="spare", fallback="").generate("q1")  # and an answer of the other model too
        Busy(down=set(), model="spare", fallback="").generate("q2")  # only the other model answered this one
        light = Busy(down=set(), model="spare", fallback="main")
        self.assertEqual(light.generate("q1"), '{"from": "spare"}')  # read in the order models are asked: the pack would change
        light.cached_first = ("main", "spare")  # as light_provider() sets it
        self.assertEqual((light.generate("q1"), light.generate("q2")), ('{"from": "main"}', '{"from": "spare"}'))
        self.assertEqual(light.asked, [])
        quick = Busy(down=set(), model="quick", fallback="main")  # LIGHT_MODEL_ID set to a third model
        quick.cached_first = ("main", "spare")
        self.assertTrue(quick.is_cached("q2"))
        self.assertEqual((quick.generate("q2"), quick.generate("q3"), quick.asked), ('{"from": "spare"}', '{"from": "quick"}', ["quick"]))


class Cloud(providers.Provider):
    """The backup on another service: answers, or raises `error`. Writes who was asked into `asked`."""

    name = "cloud"

    def __init__(self, asked: list, error: str = ""):
        self.model, self.asked, self.error = "backup", asked, error

    def _generate(self, prompt, images, model, temperature):
        self.asked.append(model)
        if self.error:
            raise RuntimeError(self.error)
        return '{"from": "backup"}'


USED_UP_ERROR = ("RateLimitError: Error code: 429 - {'errors': [{'message': 'AiError: 3036: You have used up your daily free "
                 "allocation of 10,000 neurons. Please upgrade to Cloudflare\\'s Workers Paid plan', 'code': 3036}]}")


class BackupService(unittest.TestCase):
    """BACKUP_* in .env: a model on another service, asked when both Gemini models refuse."""

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        self.clock, self.slept, self.logged = [1000.0], [], []
        patches = [
            mock.patch.dict(providers._USED_UP, clear=True),
            mock.patch.object(providers, "CACHE_DIR", Path(self.cache.name)),
            mock.patch.object(providers.time, "sleep", self.slept.append),
            mock.patch.object(providers.time, "monotonic", lambda: self.clock[0]),
            mock.patch.object(providers, "log", self.logged.append),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def busy(self, down=("main", "spare"), error=""):
        p = Busy(down=set(down))
        p.backup = Cloud(p.asked, error)
        return p

    def test_two_tries_each_then_the_backup(self):
        p = self.busy()
        self.assertEqual(p.generate("q1"), '{"from": "backup"}')
        self.assertEqual(p.asked, ["main", "main", "spare", "spare", "backup"])
        self.assertEqual(self.slept, [5, 5])  # no wait before the next model

    def test_the_backup_is_not_asked_while_a_gemini_model_answers(self):
        p = self.busy(down=("main",))
        self.assertEqual(p.generate("q1"), '{"from": "spare"}')
        self.assertEqual(p.asked, ["main", "main", "spare"])

    def test_two_gemini_models_that_keep_failing_both_rest(self):
        p = self.busy()
        p.generate("q1")
        p.generate("q2")  # four failed tries in a row each: both rest
        p.asked.clear()
        p.generate("q3")
        self.assertEqual(p.asked, ["backup"])
        self.assertTrue(any("main keeps failing: asking spare first" in m for m in self.logged))
        self.assertTrue(any("spare keeps failing: asking backup first" in m for m in self.logged))
        self.clock[0] += providers.REST_S + 1
        p.down.clear()  # Google answers again
        p.asked.clear()
        self.assertEqual(p.generate("q4"), '{"from": "main"}')
        self.assertEqual(p.asked, ["main"])

    def test_the_backup_is_the_last_resort_with_six_tries(self):
        p = self.busy(error="ServerError: 503 UNAVAILABLE.")
        with self.assertRaises(RuntimeError):
            p.generate("q1")
        self.assertEqual(p.asked, ["main", "main", "spare", "spare"] + ["backup"] * providers.MAX_ATTEMPTS)

    def test_an_allowance_used_up_for_the_day_is_not_asked_again(self):
        p = self.busy(error=USED_UP_ERROR)
        with self.assertRaises(RuntimeError):
            p.generate("q1")
        self.assertEqual(p.asked, ["main", "main", "spare", "spare", "backup"])  # once, not six times
        until = providers._USED_UP[("cloud", "backup")]
        self.assertEqual(until % 86400, 0)  # 00:00 UTC
        self.assertTrue(0 < until - time.time() <= 86400)
        self.assertTrue(any("free quota for today is used up" in m for m in self.logged))
        p.asked.clear()
        p.down = {"main"}
        self.assertEqual(p.generate("q2"), '{"from": "spare"}')  # as before there was a backup
        self.assertNotIn("backup", p.asked)
        p.down = {"main", "spare"}
        p.asked.clear()
        with self.assertRaises(RuntimeError):
            p.generate("q3")
        self.assertEqual(p.asked.count("spare"), providers.MAX_ATTEMPTS)  # the last there is to ask again
        self.assertNotIn("backup", p.asked)

    def test_a_used_up_error_from_gemini_is_only_a_busy_model(self):
        class Quota(Busy):
            def _generate(self, prompt, images, model, temperature):
                self.asked.append(model)
                raise RuntimeError("ClientError: 429 RESOURCE_EXHAUSTED. daily free allocation")

        p = Quota(down=set())
        p.backup = Cloud(p.asked)
        self.assertEqual(p.generate("q1"), '{"from": "backup"}')
        self.assertFalse(p.used_up("main"))

    def test_answers_are_cached_per_service_and_a_gemini_answer_is_read_first(self):
        self.busy(down=()).generate("q1")  # Gemini's answer, which a pack may already use
        p = self.busy()
        self.assertEqual(p.generate("q1"), '{"from": "main"}')
        self.assertEqual(p.asked, [])
        self.assertEqual(p.generate("q2"), '{"from": "backup"}')
        again = self.busy()
        self.assertTrue(again.is_cached("q2"))
        self.assertEqual(again.generate("q2"), '{"from": "backup"}')
        self.assertEqual(again.asked, [])
        self.assertFalse(Busy(down=set()).is_cached("q2"))  # no backup set: its answers are not read
        name = again._cache_files("q2", [])[("cloud", "backup")].name
        self.assertIn(name, {f.name for f in Path(self.cache.name).iterdir()})


class FakeCloudflare(providers.Provider):
    """OpenAICompatibleProvider without the SDK: what it was made with."""

    name = "openai_compatible"

    def __init__(self, timeout_s, base_url="", api_key="", model="", max_tokens=None, sdk_retries=2):
        self.model, self.made_with = model, (timeout_s, base_url, api_key, max_tokens, sdk_retries)


class BackupFromEnv(unittest.TestCase):
    CLOUD = {"BACKUP_BASE_URL": "https://api.cloudflare.com/client/v4/accounts/abc/ai/v1", "BACKUP_API_KEY": "token",
             "BACKUP_MODEL_ID": "@cf/google/gemma-4-26b-a4b-it"}

    def env(self, **values):
        patches = [mock.patch.object(providers, "GeminiProvider", FakeGemini), mock.patch.object(providers, "OpenAICompatibleProvider", FakeCloudflare),
                   mock.patch.dict(providers._PROVIDERS, clear=True), mock.patch.object(providers, "_BACKUP", []),
                   mock.patch.dict(os.environ, {"MODEL_PROVIDER": "gemini", "MODEL_ID": "main", "FALLBACK_MODEL_ID": "spare"})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for k in (*self.CLOUD, "LIGHT_MODEL_ID"):
            os.environ.pop(k, None)
        os.environ.update(values)

    def test_the_pipeline_asks_the_backup_and_the_desk_never_does(self):
        self.env(**self.CLOUD)
        main, light = providers.get_provider(), providers.light_provider()
        self.assertEqual(main.backup.model, "@cf/google/gemma-4-26b-a4b-it")
        self.assertIs(light.backup, main.backup)  # one: both learn when its allowance is used up
        self.assertEqual(main.backup.made_with, (providers.REQUEST_TIMEOUT_S, self.CLOUD["BACKUP_BASE_URL"], "token",
                                                 providers.BACKUP_MAX_TOKENS, 0))
        self.assertIsNone(providers.get_provider("flash", backup=False).backup)

    def test_no_backup_unless_all_three_are_set(self):
        for missing in self.CLOUD:
            with self.subTest(missing=missing):
                self.env(**{k: v for k, v in self.CLOUD.items() if k != missing})
                self.assertIsNone(providers.get_provider().backup)


class OpenAIStyleAnswer(unittest.TestCase):
    """What OpenAICompatibleProvider makes of the endpoint's reply."""

    def provider(self, finish_reason, max_tokens):
        reply = mock.Mock(choices=[mock.Mock(finish_reason=finish_reason, message=mock.Mock(content='{"ok": true}'))])
        p = object.__new__(providers.OpenAICompatibleProvider)
        p.max_tokens, p.client = max_tokens, mock.Mock()
        p.client.chat.completions.create.return_value = reply
        return p

    def test_an_answer_cut_off_at_max_tokens_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "cut off"):
            self.provider("length", 100)._generate("p", [b"jpeg"], "m", 0.0)
        p = self.provider("stop", 100)
        self.assertEqual(p._generate("p", [b"jpeg"], "m", 0.0), '{"ok": true}')
        sent = p.client.chat.completions.create.call_args.kwargs
        self.assertEqual(sent["max_tokens"], 100)
        self.assertEqual(sent["messages"][0]["content"][0]["image_url"]["url"], "data:image/jpeg;base64,anBlZw==")

    def test_no_max_tokens_sent_unless_set(self):
        p = self.provider("length", None)  # Ollama as MODEL_PROVIDER: as before
        self.assertEqual(p._generate("p", [], "m", 0.0), '{"ok": true}')
        self.assertNotIn("max_tokens", p.client.chat.completions.create.call_args.kwargs)


PER_DAY_429 = ("ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': '* Quota exceeded for metric: "
               "generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 250, model: gemini-3.8-flash, "
               "description: Generate content requests per day limit exceeded on Free Tier.\\nPlease retry in 9h2m5.5s.'}}")
PER_MINUTE_429 = ("ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': '* Quota exceeded for metric: "
                  "generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 10, model: gemini-3.8-flash, "
                  "description: Generate content requests per minute limit exceeded on Free Tier.\\nPlease retry in 31.2s.'}}")


class Quotas(unittest.TestCase):
    """The Gemini free tier's limits: a per-minute limit is waited out, a used-up day ends the model's day."""

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        self.slept, self.logged = [], []
        for p in (mock.patch.dict(providers._USED_UP, clear=True), mock.patch.object(providers, "CACHE_DIR", Path(self.cache.name)), mock.patch.object(providers.time, "sleep", self.slept.append),
                  mock.patch.object(providers, "log", self.logged.append)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_wait_the_api_asks_for_is_read(self):
        self.assertAlmostEqual(providers.quota_wait("Please retry in 19h7m33.5s."), 19 * 3600 + 7 * 60 + 33.5)
        self.assertEqual(providers.quota_wait("Please retry in 42.1s."), 42.1)
        self.assertEqual(providers.quota_wait("'retryDelay': '31s'"), 31.0)
        self.assertIsNone(providers.quota_wait("ServerError: 503 UNAVAILABLE."))

    def test_a_per_minute_limit_is_waited_out_on_the_same_model_without_using_a_try(self):
        class Limited(Busy):
            def _generate(self, prompt, images, model, temperature):
                self.asked.append((model, temperature))
                if len(self.asked) <= 3:
                    raise RuntimeError(PER_MINUTE_429)
                return '{"from": "main"}'

        p = Limited(down=set())
        self.assertEqual(p.generate("q1"), '{"from": "main"}')
        self.assertEqual(p.asked, [("main", 0.0)] * 4)  # still its first try, at temperature 0
        self.assertEqual(self.slept, [32.2] * 3)
        self.assertEqual(p._state("main")["failures"], 0)  # a rate limit is not a busy model

    def test_a_used_up_day_moves_on_at_once_and_skips_the_model_until_it_comes_back(self):
        class DayOver(Busy):
            def _generate(self, prompt, images, model, temperature):
                self.asked.append(model)
                if model == "main":
                    raise RuntimeError(PER_DAY_429)
                return '{"from": "spare"}'

        p = DayOver(down=set())
        self.assertEqual(p.generate("q1"), '{"from": "spare"}')
        self.assertEqual(p.asked, ["main", "spare"])  # asked once, not twice
        self.assertTrue(p.used_up("main"))
        self.assertAlmostEqual(providers._USED_UP[("test", "main")] - time.time(), 9 * 3600 + 2 * 60 + 5.5, delta=5)
        p.asked.clear()
        self.assertEqual(p.generate("q2"), '{"from": "spare"}')
        self.assertEqual(p.asked, ["spare"])
        self.assertTrue(any("main: its free quota for today is used up" in m for m in self.logged))

    def test_with_every_model_used_up_a_call_fails_at_once(self):
        p = Busy(down=set())
        p.use_up("main", time.time() + 3600)
        p.use_up("spare", time.time() + 3600)
        with self.assertRaisesRegex(RuntimeError, "used up"):
            p.generate("q1")
        self.assertEqual(p.asked, [])

    def test_a_request_timeout_is_tried_again(self):
        class Slow408(Busy):
            def _generate(self, prompt, images, model, temperature):
                self.asked.append(model)
                if len(self.asked) == 1:
                    raise RuntimeError("APIStatusError: Error code: 408 - Request Timeout")
                return '{"from": "main"}'

        p = Slow408(down=set(), fallback="")
        self.assertEqual(p.generate("q1"), '{"from": "main"}')
        self.assertEqual(p.asked, ["main", "main"])


class PinModels(unittest.TestCase):
    """A manifest's models: papers read and checked with Gemma are rebuilt with Gemma, whatever .env says."""

    def setUp(self):
        for p in (mock.patch.object(providers, "GeminiProvider", FakeGemini), mock.patch.dict(providers._PROVIDERS, clear=True),
                  mock.patch.object(providers, "_BACKUP", [None]), mock.patch.object(providers, "log"),
                  mock.patch.dict(os.environ, {"MODEL_PROVIDER": "gemini", "MODEL_ID": "flash", "FALLBACK_MODEL_ID": "spare", "LIGHT_MODEL_ID": "flash"})):
            p.start()
            self.addCleanup(p.stop)

    def test_the_manifests_models_replace_the_env(self):
        self.assertEqual(providers.get_provider().model, "flash")  # built before the pin: forgotten
        providers.pin_models({"models": {"MODEL_ID": "gemma-4-31b-it", "FALLBACK_MODEL_ID": "gemma-4-26b-a4b-it", "LIGHT_MODEL_ID": "gemma-4-31b-it"}})
        main = providers.get_provider()
        self.assertEqual((main.model, main.fallback), ("gemma-4-31b-it", "gemma-4-26b-a4b-it"))
        self.assertIs(providers.light_provider(), main)

    def test_no_models_key_changes_nothing(self):
        providers.pin_models({})
        self.assertEqual(providers.get_provider().model, "flash")

    def test_an_unknown_key_is_refused(self):
        with self.assertRaisesRegex(ValueError, "unknown keys"):
            providers.pin_models({"models": {"MODEL": "x"}})


class AnsweredBy(unittest.TestCase):
    """Which model answered: the second reading must be another one."""

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        for p in (mock.patch.object(providers, "CACHE_DIR", Path(self.cache.name)), mock.patch.object(providers, "log"),
                  mock.patch.object(providers.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def test_live_then_cached(self):
        p = Busy(down={"main"})
        p.generate("q1")
        self.assertEqual(providers.answered_by(), "spare")
        Busy(down=set()).generate("q1")  # cached: still the spare's answer
        self.assertEqual(providers.answered_by(), "spare")
        Busy(down=set()).generate("q2")
        self.assertEqual(providers.answered_by(), "main")


if __name__ == "__main__":
    unittest.main()
