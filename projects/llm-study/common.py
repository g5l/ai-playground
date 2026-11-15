"""Shared pieces for every step: the task definition, output parsing and scoring.

Every script imports from here, so the base model and the fine-tuned model are
always judged by exactly the same prompt and the same rules.

Task: turn a product review (English or Portuguese) into JSON:
    {"product": "...", "sentiment": "positive|negative|mixed", "issues": [...]}
"""
import json
import re

ISSUE_CATEGORIES = [
    "price", "quality", "delivery", "battery",
    "size_fit", "customer_service", "performance", "packaging",
]
SENTIMENTS = ["positive", "negative", "mixed"]
EXPECTED_KEYS = {"product", "sentiment", "issues"}

SYSTEM_PROMPT = f"""You extract structured data from product reviews.
Reply with ONLY a JSON object, no other text, with exactly these keys:
- "product": the product name as written in the review, lowercase
- "sentiment": one of {json.dumps(SENTIMENTS)}
- "issues": list of complaint categories, chosen only from {json.dumps(ISSUE_CATEGORIES)}; use [] if there are no complaints
The review may be in English or Portuguese. Always use the English values above for sentiment and issues."""


def parse_output(text):
    """Extract a JSON object from raw model output. Returns (obj or None, error or None)."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)  # Qwen3 thinking block
    text = re.sub(r"```(?:json)?", "", text)                          # markdown fences
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None, "no JSON object found"
    try:
        obj = json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        return None, f"invalid JSON: {e.msg}"
    if not isinstance(obj, dict):
        return None, "JSON is not an object"
    return obj, None


def schema_errors(obj):
    """List what is wrong with a parsed object's shape (empty list = valid)."""
    errors = []
    if set(obj) != EXPECTED_KEYS:
        errors.append(f"keys {sorted(obj)} != {sorted(EXPECTED_KEYS)}")
    if not isinstance(obj.get("product"), str):
        errors.append("product is not a string")
    if obj.get("sentiment") not in SENTIMENTS:
        errors.append(f"bad sentiment {obj.get('sentiment')!r}")
    issues = obj.get("issues")
    if not isinstance(issues, list) or any(i not in ISSUE_CATEGORIES for i in issues):
        errors.append(f"bad issues {issues!r}")
    return errors


def _norm(s):
    return " ".join(str(s).lower().split())


def score(raw_output, expected):
    """Score one model output against the expected dict."""
    obj, err = parse_output(raw_output)
    result = {"valid_json": obj is not None, "valid_schema": False,
              "product": False, "sentiment": False, "issues_exact": False,
              "issues_tp": 0, "issues_fp": 0, "issues_fn": 0, "error": err}
    if obj is None:
        result["issues_fn"] = len(expected["issues"])
        return result

    errs = schema_errors(obj)
    result["valid_schema"] = not errs
    if errs:
        result["error"] = "; ".join(errs)

    p, e = _norm(obj.get("product", "")), _norm(expected["product"])
    result["product"] = bool(p) and (p == e or e in p or p in e)
    result["sentiment"] = obj.get("sentiment") == expected["sentiment"]

    pred = set(obj["issues"]) if isinstance(obj.get("issues"), list) else set()
    pred = {i for i in pred if isinstance(i, str)}
    gold = set(expected["issues"])
    result["issues_exact"] = pred == gold
    result["issues_tp"] = len(pred & gold)
    result["issues_fp"] = len(pred - gold)
    result["issues_fn"] = len(gold - pred)
    return result


def summarize(results):
    """Aggregate per-example scores into percentages."""
    n = len(results)
    pct = lambda key: 100 * sum(r[key] for r in results) / n
    tp = sum(r["issues_tp"] for r in results)
    fp = sum(r["issues_fp"] for r in results)
    fn = sum(r["issues_fn"] for r in results)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    all_correct = 100 * sum(r["valid_schema"] and r["product"] and r["sentiment"] and r["issues_exact"]
                            for r in results) / n
    return {
        "examples": n,
        "valid_json_%": round(pct("valid_json"), 1),
        "valid_schema_%": round(pct("valid_schema"), 1),
        "product_%": round(pct("product"), 1),
        "sentiment_%": round(pct("sentiment"), 1),
        "issues_exact_%": round(pct("issues_exact"), 1),
        "issues_f1": round(f1, 3),
        "fully_correct_%": round(all_correct, 1),
    }


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
