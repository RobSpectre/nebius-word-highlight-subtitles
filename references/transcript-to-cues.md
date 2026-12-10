# From narration to corrected SRT and word timings

The renderer wants two inputs: a plain SRT and a JSON of per-word times. Build both from one
word-timestamped token stream so they can never drift apart. `scripts/build_cues.py` does the
whole pass and is the reference implementation; this page explains the decisions inside it.

## 1. Get word-level timings

`faster-whisper` on the GPU is the cheapest accurate source. Reuse an already-cached model
(`~/.cache/huggingface/hub/models--*--faster-whisper-*`) instead of downloading a fresh one.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python faster-whisper pillow
```

Hand the model an in-memory array, not a filename: read the 16 kHz mono WAV with the stdlib
`wave` module into `float32` and pass that to `model.transcribe(audio, ...)`. Going through a
path routes into the bundled `av` decoder, whose API differs across versions and rejects the
keyword arguments faster-whisper passes.

```python
with wave.open("audio.wav") as wf:
    audio = np.frombuffer(wf.readframes(wf.getnframes()), np.int16).astype(np.float32) / 32768.0
model = WhisperModel(cached_model_dir, device="cuda", compute_type="float16")
segments, info = model.transcribe(audio, language="en", beam_size=5, vad_filter=True,
                                  vad_parameters=dict(min_silence_duration_ms=250),
                                  condition_on_previous_text=False, word_timestamps=True,
                                  initial_prompt="<glossary of product names>")
```

`condition_on_previous_text=False` stops one misheard brand name repeating through the file.
Put the real product names in `initial_prompt` — it fixes most spellings up front. Clear the
session's leaked `PYTHONPATH` (`env -u PYTHONPATH .venv/bin/python ...`) when its numpy belongs
to a different interpreter.

## 2. Correct the transcript

Apply a span table over the token stream, never a find/replace over finished text, so the times
survive a rewrite:

- one token to one token: `nevious` → `Nebius`, `omarchie` → `Omarchy`;
- several tokens to one: `comfy ui` → `ComfyUI`, `nvidia smi` → `nvidia-smi`, `8 -bit` → `8-bit`
  — give the merged word the whole span's start and end;
- one token to several: `rtx pro 6k` → `RTX Pro 6000`, splitting the span proportionally;
- normalise each token (`re.sub(r"[^\w\-]", "", tok).lower()`) before matching, so `-Hanson,` and
  `Hanson` both hit, and keep the punctuation in the replacement.

Uppercase the acronyms the ASR lowercases (`H100`, `B200s`, `GPU`, `SSH`, `UK`) with a small
allow-set. Two context rules keep real words intact: `us` is the pronoun unless it follows
in/the/of/across/to (then `US`), and `pro` only takes a capital directly after `RTX`.

A brand the ASR mishears needs **every** variant the model produces — `nevious`, `nibius`,
`nevius`, `nebeous`, `nebous`, `nebios` all have to map to `Nebius`, or one cue ships with the
wrong spelling. Read the finished SRT and check that one brand name, every instance.

## 3. Cut cues

Greedy accumulation over the corrected tokens. Close a cue when any of these hits:

- sentence-final `.!?` and at least three words;
- word count or character cap (8 words / 46 chars holds one line at 69 px);
- a gap to the next word above ~0.30 s and at least three words — natural breath, not mid-phrase;
- end of stream.

Never split a name, command or price unit across two cues; close one word earlier instead. Cue
`start` = first word start − 0.05 s, `end` = last word end + 0.14 s, clamped so it never reaches
the next cue. Drop a trailing comma.

## 4. Capitalise by sentence, not by cue

The caption is set sentence case, so a cue that splits mid-phrase must not promote its first
word: `…and my machine keeps running.` / `our VMs…`, not `/ Our VMs…`. Capitalise the first token
only when the previous word ends with terminal punctuation. A long pause is a hesitation, not a
boundary — treating it as one produces exactly this class of error, where an interjection or a
verb arrives capitalised in the middle of a sentence.

Keep proper nouns and the pronoun `I` capitalised wherever they land, and leave everything else
lower case after the first pass.

## 5. Emit both files

SRT timestamps from total milliseconds, not fractional seconds:

```python
def stamp(x):
    ms = int(round(x * 1000))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
```

Formatting a rounded fraction with `%03d` emits `,1000` on some cues and the renderer rejects the
file. For the JSON, clamp every word into the cue window, then walk the list enforcing
`begin >= previous_end` and a minimum 0.08 s duration — the renderer validates ordering per cue
and fails the whole run on the first violation.

The SRT text and the JSON keys must come out of the same cue objects; regenerate both together
after any wording change.

## 6. Cost and disk

ProRes 4444 + alpha at 1920 × 1080 / 30 fps runs roughly 2.5–3 GB for seven minutes even though
most frames are blank. Check free space before rendering, and burn in with
`-filter_complex "[0:v][1:v]overlay=0:0:format=auto" -c:v libx264 -crf 18 -pix_fmt yuv420p
-c:a copy -movflags +faststart` to keep the deliverable small. Delete the intermediate WAV, venv
and MOV when the user does not need the editable track.

A full-length re-render is also the cheap way to absorb a wording fix: patch the tables, rebuild
the SRT and word JSON, re-render, re-burn. Only the text changes; the timings stay put.
