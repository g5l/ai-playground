"""Step 5 — overfit one batch.

Run:  python step5_overfit_batch.py
Done when: the loss on that one batch gets close to 0.

Why? It's the cheapest bug test for a training loop. A model with 5M trainable parameters
can memorize 4 short answers easily. If the loss does NOT go to ~0, something is broken
(wrong labels, mask covering the answer, frozen adapters, learning rate wrong) and a long
training run would only hide the bug. This file also writes the core of the training
loop by hand, so step 6 is this plus data loading and scheduling.
"""
import torch
import torch.nn.functional as F

from common import load_jsonl
from step3_tokenize import IGNORE, collate, tokenize_example
from step4_lora import load_model_with_lora


def compute_loss(model, batch):
    """Next-token cross-entropy, written out instead of using model(labels=...).

    The logits at position t are the model's prediction for token t+1, so we compare
    logits[:, :-1] with labels[:, 1:]. Positions labeled -100 (prompt, padding) are ignored,
    and the loss is the mean over the remaining answer tokens.
    """
    logits = model(input_ids=batch["input_ids"], attention_mask=batch["attention_mask"]).logits
    pred = logits[:, :-1, :]
    target = batch["labels"][:, 1:]
    return F.cross_entropy(pred.reshape(-1, pred.size(-1)).float(), target.reshape(-1), ignore_index=IGNORE)


if __name__ == "__main__":
    torch.manual_seed(0)
    model, tokenizer, device = load_model_with_lora(rank=8, dropout=0.0)  # no dropout: we *want* to memorize
    rows = load_jsonl("train.jsonl")[:4]
    batch = collate([tokenize_example(tokenizer, r["messages"]) for r in rows], tokenizer.pad_token_id)
    batch = {k: v.to(device) for k, v in batch.items()}

    # Only parameters with requires_grad (the LoRA A and B matrices) go to the optimizer.
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=1e-3)
    model.train()
    for step in range(1, 61):
        loss = compute_loss(model, batch)
        loss.backward()        # gradients flow only into LoRA weights; the base is frozen
        optimizer.step()       # update A and B
        optimizer.zero_grad()  # gradients accumulate by default, so clear them every step
        if step == 1 or step % 5 == 0:
            # exp(loss) = perplexity: roughly "how many tokens the model is choosing between".
            print(f"step {step:3}  loss {loss.item():.4f}  (perplexity {loss.exp().item():.2f})")

    # Did it really memorize? Generate the answer for the first example from its prompt only.
    model.eval()
    prompt = tokenizer.apply_chat_template(rows[0]["messages"][:-1], tokenize=False,
                                           add_generation_prompt=True, enable_thinking=False)
    ids = tokenizer(prompt, return_tensors="pt").to(device)
    with torch.no_grad():
        out = model.generate(**ids, max_new_tokens=60, do_sample=False)
    print("\nExpected: ", rows[0]["messages"][-1]["content"])
    print("Generated:", tokenizer.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True))
    print("\n✅ Step 5 done." if loss.item() < 0.05 else "\n❌ Loss did not reach ~0, check the loop.")
