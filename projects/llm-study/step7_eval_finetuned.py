"""Step 7 — evaluate the fine-tuned model on the held-out test set.

Run:  python step7_eval_finetuned.py --adapter checkpoints/r8_lr2e-4
Done when: fully_correct_% and issues_f1 beat the baseline from step 1.

Same prompt, same test set, same score() and summarize() from common.py as step 1, so the
numbers are directly comparable. The only differences: the model runs in PyTorch (base
weights + LoRA adapter) instead of Ollama, and decoding is greedy (= temperature 0).
"""
import argparse
import json
import time
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from common import SYSTEM_PROMPT, load_jsonl, score, summarize
from step4_lora import MODEL_ID, pick_device

parser = argparse.ArgumentParser()
parser.add_argument("--adapter", required=True)
parser.add_argument("--test", default="test_set.jsonl")
args = parser.parse_args()

device = pick_device()
tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
tokenizer.padding_side = "left"   # for batched generation, new tokens must follow the prompt directly
base = AutoModelForCausalLM.from_pretrained(MODEL_ID, dtype=torch.float32 if device != "cuda" else torch.bfloat16)
model = PeftModel.from_pretrained(base, args.adapter).to(device).eval()

examples = load_jsonl(args.test)
prompts = [tokenizer.apply_chat_template([{"role": "system", "content": SYSTEM_PROMPT},
                                          {"role": "user", "content": ex["text"]}],
                                         tokenize=False, add_generation_prompt=True, enable_thinking=False)
           for ex in examples]

t0 = time.time()
outputs = []
for i in range(0, len(prompts), 10):
    enc = tokenizer(prompts[i:i + 10], return_tensors="pt", padding=True).to(device)
    with torch.no_grad():
        gen = model.generate(**enc, max_new_tokens=200, do_sample=False, pad_token_id=tokenizer.pad_token_id)
    outputs += tokenizer.batch_decode(gen[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)

results = [score(raw, ex["expected"]) for raw, ex in zip(outputs, examples)]
name = Path(args.adapter).name
with open(f"results_finetuned_{name}.jsonl", "w", encoding="utf-8") as f:
    for ex, raw, r in zip(examples, outputs, results):
        f.write(json.dumps({"text": ex["text"], "expected": ex["expected"], "raw_output": raw, **r},
                           ensure_ascii=False) + "\n")

summary = summarize(results)
print(f"=== {name} on {len(examples)} examples ({time.time() - t0:.0f}s) ===")
baseline = json.load(open("summary_qwen3_0.6b.json"))
for k, v in summary.items():
    print(f"  {k:18} {v:<8} (baseline {baseline.get(k)})")

print("\nWrong answers (full details in results_finetuned_" + name + ".jsonl):")
for ex, raw, r in zip(examples, outputs, results):
    if not (r["valid_schema"] and r["product"] and r["sentiment"] and r["issues_exact"]):
        print(f"  - {ex['text'][:60]}\n      expected {json.dumps(ex['expected'], ensure_ascii=False)}\n      got      {raw.strip()}")

with open(f"summary_finetuned_{name}.json", "w") as f:
    json.dump({"model": name, **summary}, f, indent=2)
beat = summary["fully_correct_%"] > baseline["fully_correct_%"] and summary["issues_f1"] > baseline["issues_f1"]
print("\n✅ Step 7 done: beats the baseline." if beat else "\n❌ Does not beat the baseline yet.")
