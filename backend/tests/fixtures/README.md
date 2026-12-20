# Test fixtures

## `singing_twinkle_cc0.ogg`

- **Source:** ["Twinkle Twinkle Little Star - sung with full lyrics.ogg"](https://commons.wikimedia.org/wiki/File:Twinkle_Twinkle_Little_Star_-_sung_with_full_lyrics.ogg) on Wikimedia Commons.
- **Original file:** <https://upload.wikimedia.org/wikipedia/commons/4/4f/Twinkle_Twinkle_Little_Star_-_sung_with_full_lyrics.ogg>
- **Author:** Dcoetzee (Wikimedia Commons user).
- **License:** [CC0 1.0 Universal Public Domain Dedication](https://creativecommons.org/publicdomain/zero/1.0/).
- **Modification:** 8-second excerpt (2.5 s–10.5 s of the original), converted from 96 kHz mono Vorbis to 44.1 kHz mono Vorbis at quality 4. Used only as a real a-cappella singing source in `backend/tests/test_real_demucs.py`; the instrumental accompaniment in that test is synthesized procedurally.

All other real-model test inputs (speech and instrumental music) are generated at test time by FFmpeg's built-in `flite` filter and NumPy, so they add no binary fixtures.
