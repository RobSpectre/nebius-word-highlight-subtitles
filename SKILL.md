---
name: nebius-word-highlight-subtitles
description: Use when reproducing the animated lime word-highlight subtitles used in Nebius DevRel's square social demos, including the OpenCode demo. Style timed dialogue in sentence case or all caps, make a transparent caption track, or give an editor the settings to match the look.
---

# Nebius word-highlight subtitles

Use the square OpenCode demo as the reference. Show the whole spoken phrase on a dark rounded card and highlight one spoken word at a time in lime. Other words stay white and the phrase stays in place. Read the [editor guide](references/style-guide.md) for exact settings, timing, and how to run the renderer.

Use sentence case by default, keeping the capitalization in the corrected transcript. If the user asks for **ALL CAPS**, pass `--all-caps` to the renderer. Use the same SRT and word timing file for either style. The [sentence-case preview](assets/Subtitle-style-preview.mp4) and [all-caps preview](assets/Subtitle-style-preview-all-caps.mp4) show the same timing and colors.

1. Work from the final cut or its final narration. Use a corrected, timed transcript and align the words to the audio. Check the spelling and timing of product names, numbers, commands, and reveal words. `scripts/build_cues.py` turns a word-timestamped transcript into both files at once, applying the brand corrections and sentence-case rules — see [narration to cues](references/transcript-to-cues.md) for the workflow and the traps it encodes.
2. Break the transcript into short phrases that fit one or two lines. Keep names and price units together. Where a phrase would reveal information early, start a new cue on the spoken or visual reveal.
3. Use the included Inter SemiBold and `scripts/render_subtitles.py` for the transparent track. Match the editing timeline with `--resolution WIDTHxHEIGHT` and `--fps`. Use the exact fractional rate when applicable. When only SRT is available, the renderer estimates highlight timing for a preview. Supply aligned word times for a final track.
4. Put the transparent track above the picture at timeline zero. Export a burned-in version when requested and supply the plain SRT separately when the platform or editor needs a selectable subtitle track.
5. Watch a sample of the actual export at phone size with sound. Check that the lime follows the voice, the final word remains readable, cards stay steady at adjacent cue cuts, and the card clears faces, controls, and other on-screen text. If completing a whole clip, check every cue transition and the ending.
