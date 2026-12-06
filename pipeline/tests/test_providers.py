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
        self.assertEqual(p._rest_s, providers.REST_S)  # its answer resets the rest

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
        self.assertEqual(p._rest_until, 0.0)

    def test_rests_grow_to_a_limit(self):
        p = Busy(down={"main"})
        for k in range(8):
            p.generate(f"a{k}")
            p.generate(f"b{k}")
            self.clock[0] += providers.MAX_REST_S + 1
        self.assertEqual(p._rest_s, providers.MAX_REST_S)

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
                mock.patch.dict(os.environ, {"MODEL_PROVIDER": "gemini"}):
            with ThreadPoolExecutor(max_workers=4) as pool:
                got = list(pool.map(lambda _: providers.get_provider(), range(4)))
        self.assertEqual(len(made), 1)
        self.assertTrue(all(p is made[0] for p in got))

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


if __name__ == "__main__":
    unittest.main()
