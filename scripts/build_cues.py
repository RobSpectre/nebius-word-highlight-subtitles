#!/usr/bin/env python3
"""Turn a word-timestamped transcript into the two files the renderer wants.

Input is any JSON with a ``segments`` list whose entries carry ``words`` of
``{"w": text, "s": start, "e": end}`` (faster-whisper's shape). Output is a
plain SRT plus the per-word timing JSON, built from the same cue objects so
the two can never drift apart.

Corrections happen on the token stream, never on finished text, so the times
survive a rewrite. Two passes matter for readability:

* brand and command spellings are canonicalised (``nevious`` -> ``Nebius``,
  ``comfy ui`` -> ``ComfyUI``, ``8 -bit`` -> ``8-bit``);
* a cue start is only capitalised when the previous word really ended a
  sentence. A long pause is a hesitation, not a boundary, so a cue that
  splits mid-sentence keeps its lower-case first word.
"""

import argparse
import json
import re
from pathlib import Path

# One canonical spelling per product, keyed by the lower-cased token.
CANON = {
    "nebius": "Nebius", "nevious": "Nebius", "nibius": "Nebius",
    "nevius": "Nebius", "nebeous": "Nebius", "nebous": "Nebius", "nebios": "Nebius",
    "omarchy": "Omarchy", "comfyui": "ComfyUI",
    "hyperspeed": "Hyperspeed", "heinemeier": "Heinemeier", "hansson": "Hansson",
    "linux": "Linux", "opencode": "OpenCode",
}

# Acronyms the ASR lowercases, valued as the display form.
ACRONYMS = {
    "gpu": "GPU", "gpus": "GPUs", "vm": "VM", "vms": "VMs",
    "ssh": "SSH", "tui": "TUI", "ram": "RAM", "api": "API", "ai": "AI",
    "uk": "UK", "h100": "H100", "h100s": "H100s", "h200": "H200",
    "l40s": "L40S", "b200s": "B200s", "b300s": "B300s", "rtx": "RTX",
}

# Multi-token repairs: (normalised tokens) -> replacement tokens.
SPANS = [
    (("nevious",), ["Nebius"]),
    (("nibius",), ["Nebius"]),
    (("nevius",), ["Nebius"]),
    (("nebeous",), ["Nebius"]),
    (("omarchie",), ["Omarchy"]),
    (("comfy", "ui"), ["ComfyUI"]),
    (("nvidia", "smi"), ["nvidia-smi"]),
    (("rtx", "pro", "6k"), ["RTX", "Pro", "6000"]),
    (("8", "-bit"), ["8-bit"]),
    (("16", "-bit"), ["16-bit"]),
    (("-hanson,",), ["Hansson,"]),
    (("-hanson",), ["Hansson"]),
]

PROPER = set(CANON.values()) | set(ACRONYMS.values()) | {
    "I", "I'm", "I've", "I'll", "I'd", "Pro", "US", "P", "C",
}
# "us" is usually the pronoun; only these predecessors make it a country.
COUNTRY_LEADS = {"in", "the", "of", "across", "to"}

TERMINAL = re.compile(r"[.!?][\"')\]]?$")


def norm(token):
    """Comparison key: punctuation and case stripped, inner hyphen kept."""
    return re.sub(r"[^\w\-]", "", token).lower()


def split_affixes(token):
    match = re.match(r"^([^\w\-]*)([\w\-]+)([^\w\-]*)$", token)
    return match.groups() if match else ("", token, "")


def load_words(path, shift):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    words = []
    for segment in data["segments"]:
        for word in segment.get("words", []):
            words.append({"w": word["w"].strip(), "s": word["s"] + shift,
                          "e": word["e"] + shift})
    return [word for word in words if word["e"] > 0]


def repair_spans(words):
    """Apply multi-token rewrites, keeping the span's start and end."""
    out, index = [], 0
    while index < len(words):
        for pattern, replacement in SPANS:
            size = len(pattern)
            if [norm(word["w"]) for word in words[index:index + size]] == list(pattern):
                start, end = words[index]["s"], words[index + size - 1]["e"]
                step = (end - start) / len(replacement)
                for offset, text in enumerate(replacement):
                    out.append({"w": text,
                                "s": round(start + offset * step, 3),
                                "e": round(start + (offset + 1) * step, 3)})
                index += size
                break
        else:
            out.append(dict(words[index]))
            index += 1
    return out


def canonicalise(words):
    """Fix single-token spellings without touching real words."""
    for position, word in enumerate(words):
        pre, core, post = split_affixes(word["w"])
        key = core.lower()
        if key in CANON:
            core = CANON[key]
        elif key in ACRONYMS:
            core = ACRONYMS[key]
        elif key == "us":
            before = norm(words[position - 1]["w"]) if position else ""
            core = "US" if before in COUNTRY_LEADS else "us"
        elif key == "pro" and position and words[position - 1]["w"].startswith("RTX"):
            core = "Pro"
        word["w"] = pre + core + post
    return words


def sentence_starts(words):
    """True only after real terminal punctuation; a pause is not a boundary."""
    marks = []
    for position, word in enumerate(words):
        marks.append(position == 0 or bool(TERMINAL.search(words[position - 1]["w"])))
    return marks


def build_cues(words, max_words, max_chars, gap_split):
    cues, current = [], []
    for position, word in enumerate(words):
        current.append(word)
        following = words[position + 1] if position + 1 < len(words) else None
        text = " ".join(item["w"] for item in current)
        if (following is None
                or (word["w"].endswith((".", "!", "?")) and len(current) >= 3)
                or len(current) >= max_words or len(text) >= max_chars
                or (following["s"] - word["e"] > gap_split and len(current) >= 3)):
            cues.append(current)
            current = []
    if current:
        cues.append(current)
    return cues


def stamp(seconds):
    """SRT time from whole milliseconds; fractional rounding emits ,1000."""
    millis = int(round(seconds * 1000))
    hours, millis = divmod(millis, 3600000)
    minutes, millis = divmod(millis, 60000)
    seconds, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def emit(cues, starts, srt_path, words_path):
    srt, timings, previous_end = [], {}, 0.0
    for number, cue in enumerate(cues, 1):
        start = cue[0]["s"] - 0.05
        end = cue[-1]["e"] + 0.14
        start = max(start, previous_end if number > 1 else start)
        following = cues[number][0]["s"] - 0.05 if number < len(cues) else float("inf")
        end = min(end, following - 0.02)
        if end <= start:
            end = start + 0.4
        previous_end = end

        tokens = [item["w"] for item in cue]
        first_index = cue[0].get("index", 0)
        if starts[first_index]:
            tokens[0] = tokens[0][:1].upper() + tokens[0][1:]
        elif tokens[0][:1].isupper() and split_affixes(tokens[0])[1] not in PROPER:
            tokens[0] = tokens[0][:1].lower() + tokens[0][1:]
        tokens[-1] = re.sub(r",$", "", tokens[-1])

        entries, cursor = [], start
        for item, token in zip(cue, tokens):
            begin, stop = max(item["s"], start), min(item["e"], end)
            if begin >= stop:
                begin, stop = start, min(start + 0.12, end)
            begin = max(begin, cursor)
            if stop <= begin:
                stop = min(begin + 0.08, end)
            entries.append([token, round(begin, 3), round(stop, 3)])
            cursor = stop

        srt.append(f"{number}\n{stamp(start)} --> {stamp(end)}\n{' '.join(tokens)}\n")
        timings[str(number)] = entries
    Path(srt_path).write_text("\n".join(srt), encoding="utf-8")
    Path(words_path).write_text(json.dumps(timings, ensure_ascii=False), encoding="utf-8")
    return srt, timings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path, help="word-timestamped JSON transcript")
    parser.add_argument("srt", type=Path, help="SRT file to write")
    parser.add_argument("words", type=Path, help="word timing JSON to write")
    parser.add_argument("--shift", type=float, default=0.0,
                        help="seconds to add to every word time (negative = head trimmed)")
    parser.add_argument("--max-words", type=int, default=8)
    parser.add_argument("--max-chars", type=int, default=46)
    parser.add_argument("--gap-split", type=float, default=0.30)
    args = parser.parse_args()

    words = canonicalise(repair_spans(load_words(args.transcript, args.shift)))
    for position, word in enumerate(words):
        word["index"] = position
    starts = sentence_starts(words)
    cues = build_cues(words, args.max_words, args.max_chars, args.gap_split)
    srt, timings = emit(cues, starts, args.srt, args.words)
    print(f"{len(cues)} cues, {len(words)} words -> {args.srt} and {args.words}")
    longest = max((len(line.split("\n")[2]) for line in srt), default=0)
    print(f"longest cue line: {longest} characters; last cue ends {srt[-1].splitlines()[1]}")


if __name__ == "__main__":
    main()
