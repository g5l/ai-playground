"""Step 1 — baseline evaluation of a model served by Ollama.

Run now on the base model:
    python step1_eval_ollama.py --model qwen3:0.6b
Run again in step 9 on your fine-tuned model:
    python step1_eval_ollama.py --model my-review-extractor

Writes every output to results_<model>.jsonl so you can read the failures.
Done when: you have a summary table. That number is the baseline everything is compared to.
Uses only the Python standard library.
"""
import argparse
import json
import time
import urllib.request

from common import SYSTEM_PROMPT, load_jsonl, score, summarize

parser = argparse.ArgumentParser()
parser.add_argument("--model", default="qwen3:0.6b")
parser.add_argument("--test", default="test_set.jsonl")
parser.add_argument("--host", default="http://localhost:11434")
args = parser.parse_args()


def chat(review):
    body = {
        "model": args.model,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": review}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 200},  # deterministic + capped length
    }
    req = urllib.request.Request(f"{args.host}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)["message"]["content"]


examples = load_jsonl(args.test)
out_path = f"results_{args.model.replace(':', '_').replace('/', '_')}.jsonl"
results = []
t0 = time.time()

with open(out_path, "w", encoding="utf-8") as f:
    for i, ex in enumerate(examples, 1):
        raw = chat(ex["text"])
        r = score(raw, ex["expected"])
        results.append(r)
        f.write(json.dumps({"text": ex["text"], "expected": ex["expected"],
                            "raw_output": raw, **r}, ensure_ascii=False) + "\n")
        mark = "✓" if (r["valid_schema"] and r["product"] and r["sentiment"] and r["issues_exact"]) else "✗"
        print(f"[{i:2}/{len(examples)}] {mark} {ex['text'][:60]}")

summary = summarize(results)
print(f"\n=== {args.model} on {len(examples)} examples ({time.time() - t0:.0f}s) ===")
for k, v in summary.items():
    print(f"  {k:18} {v}")

failures = [(ex, r) for ex, r in zip(examples, results) if r["error"]][:3]
if failures:
    print("\nFirst format failures (full details in", out_path + "):")
    for ex, r in failures:
        print(f"  - {ex['text'][:50]}...  -> {r['error']}")

with open(f"summary_{out_path[len('results_'):-len('.jsonl')]}.json", "w") as f:
    json.dump({"model": args.model, **summary}, f, indent=2)
print("\n✅ Step 1 done — write these numbers down.")
