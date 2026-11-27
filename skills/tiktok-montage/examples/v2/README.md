# v2 example: «1.mov» (two speakers, raw 5:53 source → 1:28)

- `one_keep.json` – meaning-based phrase ranges (source seconds). Every boundary was checked with `scripts/boundary_profile.py`.
- `one_text.txt` – the proofread text that appears as subtitles (checked with `scripts/proof.py`).
- `one_plan.py` – builds the edit plan with `scripts/plan_builder.py` (hook, headers, picture cards with placeholders,
  stamps, Telegram screens). Paths inside are from the original session; adapt them.

Pipeline:
```
CUT_PAD_OUT=0.05 CUT_GAP=0.16 CUT_THR=0.4 python3 scripts/cut.py SRC.mov one_keep.json cut.mp4 1.2
python3 scripts/transcribe.py cut.mp4 cut_words.json medium
python3 scripts/faces.py cut.mp4 blaze_face.tflite faces.json 0.2
python3 scripts/make_soft_sfx.py sfxsoft
python3 one_plan.py                      # -> plan.json (+ list of missing images)
python3 scripts/proof.py --plan plan.json --text one_text.txt
python3 scripts/render.py cut.mp4 out.mp4 plan.json sfxsoft
```
