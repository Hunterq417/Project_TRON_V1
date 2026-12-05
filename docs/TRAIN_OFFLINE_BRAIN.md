# Training TRON's offline brain on Google Colab

When the internet is down, TRON thinks with a small model on this PC (Ollama, `qwen3.5:4b` today). It knows
nothing about TRON: every request, it reads ~12,000 characters of rules and ~90 tool descriptions and guesses.
This procedure teaches a small model to decide **the way online TRON (Gemini) decides**, from your own
conversations, so offline TRON picks the right tool more often, especially for the way *you* talk.

**What training improves:** choosing the right tool and filling in the details ("15 minutes" -> 900 seconds),
Hinglish requests, your habits (which app you mean by "the mini tray"), short spoken replies.
**What it can't do:** give a 4B model Gemini's general knowledge or reasoning. Facts it doesn't know stay unknown.

```
 1 export your conversations  ->  2 (optional) Gemini writes more examples  ->  3 upload to Google Drive
 4 train on Colab (free T4 GPU) ->  5 download the model  ->  6 install in Ollama  ->  7 compare  ->  8 switch
```

| | |
|---|---|
| Cost | Free (Colab free T4, Gemini free key) |
| Your time | ~15 minutes of clicks; the rest runs by itself |
| Total time | Step 2: a few hours (rate limits). Step 4: ~30-60 min |
| Disk | ~2.5 GB for the trained model on this PC |
| Privacy | Your conversations go to **your** Google Drive and a Colab machine you control. Emails and phone numbers are masked first. Nothing is published. |

---

## Step 1 - Export your conversations (on this PC, 1 minute)

```powershell
cd S:\Claude\tron
.venv\Scripts\python training\export_dataset.py
```

It reads `dist\logs\conversation_log.txt` and writes `training\data\train.jsonl` and `eval.jsonl`. On
2026-12-05 that was **290 training + 45 held-out examples** using 50 different tools.

What it does to the data:
- Each of your requests becomes one example: TRON's real rules, the tools Gemini used plus 20 others (so the
  model learns to *choose*), what you said, and what TRON did and said.
- Turns you corrected straight after ("you're wrong", "I meant", "galat") are **left out**: those were mistakes.
- Emails and phone numbers become `<email>` / `<phone>`.
- Whole conversations go either to training or to the held-out test set, never both, so the test is fair.
- `training\data\` is in `.gitignore`: your conversations never go to GitHub.

**More data = better.** Every week you use TRON online adds examples. Re-run this step before each training.

## Step 2 - Let Gemini write more examples (optional, recommended; a few hours, unattended)

Your log is mostly "open X", clicks and music. For the other ~40 tools there are no examples at all. Gemini
(online TRON's brain) writes realistic requests for every tool - short, misheard, English, Hinglish, Hindi in
Latin letters - and then decides each one with TRON's real tools. Nothing is executed.

```powershell
.venv\Scripts\python training\synthesize.py --per-tool 12
```

~1,100 examples into `training\data\synth.jsonl`. On the free key it paces itself (a request every ~4 s), so
it takes a few hours. Stop it any time (Ctrl+C); running it again continues where it stopped. The 30 eval
commands in `tests\eval_commands.py` are never generated, so Step 7's test stays fair.

## Step 3 - Upload to Google Drive (2 minutes)

1. Open drive.google.com, create a folder named exactly **`TRON_training`** in My Drive.
2. Upload `train.jsonl`, `eval.jsonl` and (if you made it) `synth.jsonl` from `S:\Claude\tron\training\data\`.

## Step 4 - Train on Colab (30-60 minutes)

1. Open colab.research.google.com > **File > Upload notebook** > `S:\Claude\tron\training\TRON_offline_brain.ipynb`.
2. **Runtime > Change runtime type > T4 GPU > Save.**
3. Run the cells top to bottom (Shift+Enter). The first cell asks to connect Google Drive: allow it.

What the notebook does:
- Loads **Qwen3-4B-Instruct-2507** (text-only, no slow "thinking" mode, strong at tool calls, runs in Ollama).
- Trains a **LoRA** (a small add-on to the model, rank 16, 4-bit) for 2 passes over the data. Only TRON's side of
  each conversation is learned - its tool calls and replies - not your words or the tool results.
- Prints the held-out score **before and after** training. It should go up clearly. If "after" is not better than
  "before", don't install it: get more data (Step 2) or set `EPOCHS = 1` and train again.
- Saves the LoRA and a **`.gguf`** file (~2.5 GB) into `TRON_training` on your Drive.

If Colab stops with "CUDA out of memory": set `MAX_LEN = 6144` in the Settings cell and run from there again.
If the free GPU isn't available, try again later or use Colab Pro (an L4 GPU trains about 3x faster).

## Step 5 - Download the model

From Drive > `TRON_training`, download the `.gguf` file (e.g. `tron-brain.Q4_K_M.gguf`) to this PC,
for example to `S:\Claude\tron\dist\models\`.

## Step 6 - Install it in Ollama (2 minutes)

```powershell
.venv\Scripts\python training\install_model.py S:\Claude\tron\dist\models\tron-brain.Q4_K_M.gguf
```

It downloads Ollama's official `qwen3:4b-instruct` once (~2.5 GB) only to copy its chat template - the part that
makes tool calls work - and creates the model **`tron-brain`** from your file.

## Step 7 - Compare it with the current brain (10-20 minutes)

```powershell
.venv\Scripts\python training\evaluate_local.py qwen3.5:4b tron-brain
```

Both models get the same 30 eval commands (right tool **and** right details) and your held-out conversations,
with the exact prompt TRON sends offline. Nothing is executed. You get a table:

```
model                     commands      your conversations   median decision
qwen3.5:4b                 ../30   ..%     ../45   ..%          .. s
tron-brain                 ../30   ..%     ../45   ..%          .. s
```

**Switch only if `tron-brain` is better on both scores and not much slower.**

## Step 8 - Switch TRON to it

Control panel > **Intelligence** > Local model > **tron-brain** (or set `"local_model": "tron-brain"` in
`dist\config.json`) and restart TRON. To go back, pick `qwen3.5:4b` again - nothing else changes.

## Retraining later

Every month or so: Step 1 again (your new conversations), optionally Step 2, then Steps 3-7. Keep the previous
`.gguf` until the new one wins Step 7.

## Files

| File | What it is |
|---|---|
| `training/export_dataset.py` | Step 1: conversation log -> examples |
| `training/synthesize.py` | Step 2: Gemini writes and answers more examples |
| `training/TRON_offline_brain.ipynb` | Step 4: the Colab notebook |
| `training/install_model.py` | Step 6: GGUF -> Ollama model `tron-brain` |
| `training/evaluate_local.py` | Step 7: base vs trained, same tests |
| `tests/eval_commands.py` | the 30 eval commands (also used online for Gemini) |

## Known limits

- **Prompt length.** Training shows each example with ~20 tools (a free T4 can't hold all ~90); offline TRON
  offers all ~90. The model still learns which tool fits, but Step 7 is what tells you if it carried over.
- **Teacher mistakes.** Gemini isn't always right; corrected turns are dropped, but uncorrected mistakes are learned
  too. That's why Step 7 compares against the current model before switching.
- **Model choice.** The current offline model is `qwen3.5:4b`. Unsloth advises against 4-bit training of Qwen3.5
  and its fine-tuned GGUFs don't load in Ollama yet, so this trains Qwen3-4B-Instruct-2507 instead; Step 7 makes
  the comparison fair.
