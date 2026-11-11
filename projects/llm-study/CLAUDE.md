# LLM fine-tuning study project

This is a **learning project**. The goal is to understand how LLM training works by fine-tuning
Qwen3-0.6B, not just to get a working model. Explain the *why* of each change, in accessible but
technically precise language.

## Task
Fine-tune Qwen3-0.6B (LoRA) to turn product reviews (English or Portuguese) into JSON:
`{"product": "...", "sentiment": "positive|negative|mixed", "issues": [...]}`.
Allowed issue categories and the prompt live in `common.py`.

## How we work
- **One step at a time.** Don't start the next step until the current step's "done when" check passes
  and I've confirmed it.
- Each step is **one runnable file** (`stepN_<name>.py`) that I can read top to bottom. Prefer clear,
  explicit code over clever abstractions. Comment the ML concepts, not the obvious Python.
- After running something, show me the key output and explain what it means before moving on.
- Write the training loop by hand (PyTorch + `peft`). **Don't use Unsloth, TRL's `SFTTrainer` or the
  HF `Trainer`**: seeing the loop is the point of this project.
- For long jobs (downloads, training), tell me the command so I can run and watch it in my own terminal.

## Rules that must never be broken
- `test_set.jsonl` is the held-out test set. **Never** use it, or examples copied from it, for training
  or validation data.
- `common.py` (SYSTEM_PROMPT, parse_output, score, summarize) is the single source of truth for the
  prompt and scoring. Don't change scoring rules between runs, or results stop being comparable.
  If a change is truly needed, ask first and re-run the baseline.
- Training uses the original Hugging Face weights (`Qwen/Qwen3-0.6B`), not the Ollama GGUF copy.
- Always use `enable_thinking=False` with the chat template.

## Environment
- Ollama runs locally at http://localhost:11434 with `qwen3:0.6b` (used for baseline and final eval).
- Python venv in `.venv` (`source .venv/bin/activate`), deps in `requirements.txt`.

## Roadmap
0. Setup: `step0_ollama_check.py`, `step0_training_env_check.py`
1. Baseline eval: `step1_eval_ollama.py --model qwen3:0.6b`
2. Build dataset: ~500–1000 examples in `messages` JSONL, split into train/val. Spot-check 20 by hand.
3. Tokenize + loss masking: labels = -100 on all prompt tokens. Done when decoding the unmasked
   tokens shows only the JSON answers.
4. Add LoRA (rank 8–16, attention + MLP). Done when ~1% of parameters are trainable.
5. Overfit one batch. Done when loss is close to 0.
6. Full training loop: AdamW ~2e-4, warmup + cosine, 2–3 epochs, val loss every N steps, save best checkpoint.
7. Evaluate the fine-tuned model on `test_set.jsonl` with the same scoring. Must beat the baseline.
8. Tune one setting at a time (lr, rank, epochs, data size); keep a results table below.
9. Export: merge LoRA, convert to GGUF (llama.cpp), `ollama create`, re-run step 1 against it.

## Progress
<!-- Update this after each step: date, step, key result. -->
- 2026-12-07, step 0a: Ollama check passed (qwen3:0.6b replies in ~2s).
- 2026-12-07, step 0b: training stack OK (torch 2.15, transformers 5.27, peft 0.22, device mps). Qwen/Qwen3-0.6B loads, 596M params, prompt = 149 tokens.
- 2026-12-07, step 1: baseline on 50 test examples: fully_correct 32%, issues_f1 0.456 (precision 0.34, recall 0.68).

## Results
| Run | Model / settings | fully_correct_% | issues_f1 | Notes |
|-----|------------------|-----------------|-----------|-------|
| baseline | qwen3:0.6b (Ollama), temp 0, think off | 32.0 | 0.456 | 100% valid JSON; over-predicts issues (69 FP vs 36 TP); calls 8/18 mixed reviews negative |