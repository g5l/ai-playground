"""Step 3 — tokenize the data and mask the prompt out of the loss.

Run:  python step3_tokenize.py
Done when: decoding the unmasked tokens shows only the JSON answers.

Later steps import tokenize_example() and collate() from this file.

Why masking?
------------
A causal language model is trained to predict the next token at every position. The loss
is the average cross-entropy over all positions that have a label. If we left the labels
on the system prompt and the review, the model would spend most of its learning on
predicting text it is *given* at inference time (the prompt is ~150 of ~180 tokens).
Setting those labels to -100 (PyTorch's ignore_index for cross_entropy) means the
gradient only comes from the answer: "given this prompt, write this JSON".

We keep the label on the final <|im_end|> token: that is how the model learns to stop.
"""
import json

import torch
from transformers import AutoTokenizer

from common import load_jsonl

MODEL_ID = "Qwen/Qwen3-0.6B"
IGNORE = -100   # labels with this value are skipped by torch.nn.functional.cross_entropy


def tokenize_example(tokenizer, messages):
    """Return input_ids and labels for one chat, with the prompt masked."""
    # The prompt: system + user + "<|im_start|>assistant\n<think>\n\n</think>\n\n".
    # This is exactly what the model sees at inference time before it starts answering.
    prompt_text = tokenizer.apply_chat_template(messages[:-1], tokenize=False,
                                                add_generation_prompt=True, enable_thinking=False)
    # The full conversation = prompt + answer + "<|im_end|>\n". Drop the trailing newline
    # so the last label is <|im_end|> (the stop token).
    full_text = tokenizer.apply_chat_template(messages, tokenize=False,
                                              enable_thinking=False).rstrip("\n")
    assert full_text.startswith(prompt_text), "chat template changed the prompt part"

    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    input_ids = tokenizer(full_text, add_special_tokens=False)["input_ids"]
    # Tokenizing the two strings separately must agree on the shared prefix; otherwise
    # the mask boundary would be off by a token or two.
    assert input_ids[:len(prompt_ids)] == prompt_ids, "token boundary mismatch"

    labels = [IGNORE] * len(prompt_ids) + input_ids[len(prompt_ids):]
    return {"input_ids": input_ids, "labels": labels}


def collate(batch, pad_id):
    """Pad a list of examples to the same length so they stack into one tensor.

    attention_mask = 0 tells the model to ignore padding; labels = -100 keeps padding
    out of the loss. Padding goes on the right, which is fine for training.
    """
    max_len = max(len(ex["input_ids"]) for ex in batch)
    ids, labels, mask = [], [], []
    for ex in batch:
        pad = max_len - len(ex["input_ids"])
        ids.append(ex["input_ids"] + [pad_id] * pad)
        labels.append(ex["labels"] + [IGNORE] * pad)
        mask.append([1] * len(ex["input_ids"]) + [0] * pad)
    return {"input_ids": torch.tensor(ids), "labels": torch.tensor(labels),
            "attention_mask": torch.tensor(mask)}


if __name__ == "__main__":
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    data = {name: [tokenize_example(tokenizer, row["messages"]) for row in load_jsonl(f"{name}.jsonl")]
            for name in ["train", "val"]}

    for name, rows in data.items():
        lengths = [len(r["input_ids"]) for r in rows]
        trained = [sum(l != IGNORE for l in r["labels"]) for r in rows]
        print(f"[{name}] {len(rows)} examples | tokens per example: min {min(lengths)}, "
              f"mean {sum(lengths) / len(rows):.0f}, max {max(lengths)} | "
              f"tokens with a label: mean {sum(trained) / len(rows):.0f} "
              f"({100 * sum(trained) / sum(lengths):.0f}% of all tokens)")

    # The real check: decode only the tokens that have labels. It must be JSON + <|im_end|>.
    print("\n=== Unmasked tokens (what the loss trains on) for 3 examples ===")
    for ex in data["train"][:3]:
        kept = [t for t, l in zip(ex["input_ids"], ex["labels"]) if l != IGNORE]
        print(repr(tokenizer.decode(kept)))

    # And the same check over every example, automatically.
    bad = 0
    for rows in data.values():
        for ex in rows:
            text = tokenizer.decode([t for t, l in zip(ex["input_ids"], ex["labels"]) if l != IGNORE])
            answer = text.removesuffix("<|im_end|>")
            try:
                ok = text.endswith("<|im_end|>") and set(json.loads(answer)) == {"product", "sentiment", "issues"}
            except json.JSONDecodeError:
                ok = False
            bad += not ok
    print(f"\nExamples whose unmasked part is NOT exactly JSON + <|im_end|>: {bad}")

    batch = collate(data["train"][:4], tokenizer.pad_token_id)
    print("Collated batch shapes:", {k: tuple(v.shape) for k, v in batch.items()})
    print("\n✅ Step 3 done." if bad == 0 else "\n❌ Masking is wrong, fix before training.")
