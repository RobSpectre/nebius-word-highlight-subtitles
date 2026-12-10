"""Checks for the transcript -> SRT/word-timing builder."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/build_cues.py"

spec = importlib.util.spec_from_file_location("build_cues", SCRIPT)
build_cues = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_cues)


def word(text, start, end):
    return {"w": text, "s": start, "e": end}


def run(tokens, max_words=8, max_chars=46):
    words = build_cues.canonicalise(build_cues.repair_spans([dict(t) for t in tokens]))
    for position, item in enumerate(words):
        item["index"] = position
    starts = build_cues.sentence_starts(words)
    return build_cues.build_cues(words, max_words, max_chars, 0.30), starts, words


class SpanRepair(unittest.TestCase):
    def test_two_tokens_become_one_with_the_whole_span(self):
        words = build_cues.repair_spans([word("we", 0.0, 0.2), word("use", 0.2, 0.4),
                                        word("comfy", 0.4, 0.8), word("ui", 0.8, 1.0)])
        merged = [item for item in words if item["w"] == "ComfyUI"][0]
        self.assertEqual((merged["s"], merged["e"]), (0.4, 1.0))
        self.assertEqual(len(words), 3)

    def test_split_bit_keeps_hyphenated_form(self):
        words = build_cues.repair_spans([word("8", 0.0, 0.3), word("-bit", 0.3, 0.7),
                                        word("16", 0.7, 1.0), word("-bit", 1.0, 1.4)])
        self.assertEqual([item["w"] for item in words], ["8-bit", "16-bit"])

    def test_one_token_becomes_several_proportionally(self):
        words = build_cues.repair_spans([word("rtx", 1.0, 1.2), word("pro", 1.2, 1.4),
                                        word("6k", 1.4, 1.8)])
        self.assertEqual([item["w"] for item in words], ["RTX", "Pro", "6000"])
        self.assertAlmostEqual(words[0]["s"], 1.0)
        self.assertAlmostEqual(words[-1]["e"], 1.8)


class CanonicalForms(unittest.TestCase):
    def test_brand_is_always_capitalised(self):
        words = build_cues.canonicalise([word("nevious", 0, 1), word("Nebius", 1, 2),
                                        word("nebius,", 2, 3)])
        self.assertEqual([item["w"] for item in words], ["Nebius", "Nebius", "Nebius,"])

    def test_pronoun_us_is_not_a_country(self):
        words = build_cues.canonicalise([word("told", 0, 1), word("us", 1, 2),
                                        word("in", 2, 3), word("us", 3, 4)])
        self.assertEqual([item["w"] for item in words], ["told", "us", "in", "US"])

    def test_acronyms_and_brand_numeral(self):
        words = build_cues.canonicalise([word("two", 0, 1), word("gpus", 1, 2),
                                        word("rtx", 2, 3), word("pro", 3, 4)])
        self.assertEqual([item["w"] for item in words], ["two", "GPUs", "RTX", "Pro"])


class CueCasing(unittest.TestCase):
    def test_cue_split_mid_sentence_stays_lower_case(self):
        tokens = [word("And", 0.0, 0.3), word("the", 0.3, 0.5), word("machine", 0.5, 0.9),
                  word("keeps", 0.9, 1.3), word("running.", 1.3, 1.7),
                  word("Our", 1.7, 2.0), word("VMs", 2.0, 2.4)]
        cues, starts, _ = run(tokens, max_words=3)
        # second cue continues the sentence, so its opening word is not promoted
        self.assertFalse(starts[cues[1][0]["index"]])

    def test_sentence_after_period_is_capitalised(self):
        tokens = [word("we", 0.0, 0.2), word("are", 0.2, 0.35), word("done.", 0.35, 0.6),
                  word("our", 0.6, 0.9), word("VMs", 0.9, 1.2)]
        cues, starts, _ = run(tokens)
        self.assertTrue(starts[cues[1][0]["index"]])

    def test_long_pause_is_not_a_sentence_boundary(self):
        tokens = [word("and", 0.0, 0.3), word("then", 0.3, 0.6),
                  word("boom", 2.4, 2.7), word("again", 2.7, 3.0)]
        cues, starts, _ = run(tokens, max_words=2)
        self.assertFalse(starts[cues[1][0]["index"]])


class OutputFiles(unittest.TestCase):
    def test_stamps_never_emit_thousand_milliseconds(self):
        self.assertEqual(build_cues.stamp(246.9996), "00:04:07,000")
        self.assertEqual(build_cues.stamp(3661.5), "01:01:01,500")

    def test_word_times_stay_inside_the_cue_and_in_order(self):
        tokens = [word("one", 0.0, 0.4), word("two", 0.4, 0.9), word("three", 0.9, 1.5)]
        with TemporaryDirectory() as temp:
            srt = Path(temp, "out.srt")
            js = Path(temp, "out.json")
            words = build_cues.canonicalise(build_cues.repair_spans(tokens))
            for position, item in enumerate(words):
                item["index"] = position
            cues = build_cues.build_cues(words, 8, 46, 0.30)
            build_cues.emit(cues, build_cues.sentence_starts(words), srt, js)
            timings = json.loads(js.read_text())["1"]
            self.assertEqual([entry[0] for entry in timings], ["One", "two", "three"])
            for earlier, later in zip(timings, timings[1:]):
                self.assertGreaterEqual(later[1], earlier[2])
                self.assertGreater(later[2], later[1])

    def test_cli_builds_both_files_from_a_transcript(self):
        transcript = {"segments": [{"words": [
            word("hello", 0.0, 0.4), word("from", 0.4, 0.7), word("nevious", 0.7, 1.1),
            word("cloud.", 1.1, 1.5), word("comfy", 1.5, 1.8), word("ui", 1.8, 2.0),
            word("works", 2.0, 2.5),
        ]}]}
        with TemporaryDirectory() as temp:
            source = Path(temp, "transcript.json")
            source.write_text(json.dumps(transcript))
            srt = Path(temp, "captions.srt")
            js = Path(temp, "captions-words.json")
            done = subprocess.run([sys.executable, str(SCRIPT), str(source),
                                   str(srt), str(js)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            text = srt.read_text()
            self.assertIn("Nebius", text)
            self.assertIn("ComfyUI", text)
            timings = json.loads(js.read_text())
            self.assertEqual(sum(len(entries) for entries in timings.values()), 6)


if __name__ == "__main__":
    unittest.main()
