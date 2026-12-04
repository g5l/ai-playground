"""Step 6 — full training loop: LoRA + AdamW + warmup/cosine schedule + validation.

Run:  python step6_train.py --run-name r8_lr2e-4
      (all settings are flags so step 8 can change one at a time)
Done when: val loss goes down and the best adapter is saved in checkpoints/<run-name>/.

Same loss as step 5; what's new is:
  * mini-batches over the whole training set, shuffled every epoch
  * a learning-rate schedule (warmup, then cosine decay)
  * gradient clipping
  * validation loss every N steps, and saving only the best checkpoint
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import torch

from common import load_jsonl
from step3_tokenize import collate, tokenize_example
from step4_lora import load_model_with_lora
from step5_overfit_batch import compute_loss

parser = argparse.ArgumentParser()
parser.add_argument("--run-name", default="r8_lr2e-4")
parser.add_argument("--rank", type=int, default=8)
parser.add_argument("--lr", type=float, default=2e-4)
parser.add_argument("--epochs", type=int, default=3)
parser.add_argument("--batch-size", type=int, default=8)
parser.add_argument("--train-size", type=int, default=None, help="use only the first N training examples")
parser.add_argument("--warmup-frac", type=float, default=0.1)
parser.add_argument("--eval-every", type=int, default=20)
parser.add_argument("--seed", type=int, default=0)
args = parser.parse_args()

random.seed(args.seed)
torch.manual_seed(args.seed)
out_dir = Path("checkpoints") / args.run_name
out_dir.mkdir(parents=True, exist_ok=True)

model, tokenizer, device = load_model_with_lora(rank=args.rank, alpha=2 * args.rank)
train = [tokenize_example(tokenizer, r["messages"]) for r in load_jsonl("train.jsonl")][:args.train_size]
val = [tokenize_example(tokenizer, r["messages"]) for r in load_jsonl("val.jsonl")]

steps_per_epoch = math.ceil(len(train) / args.batch_size)
total_steps = steps_per_epoch * args.epochs
warmup_steps = int(args.warmup_frac * total_steps)
print(f"device {device} | train {len(train)} | val {len(val)} | "
      f"{steps_per_epoch} steps/epoch x {args.epochs} epochs = {total_steps} steps")

# AdamW: Adam (per-parameter adaptive step sizes from running averages of the gradient and
# its square) plus weight decay applied directly to the weights, which pulls the LoRA
# matrices gently toward zero, i.e. toward the base model.
optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],
                              lr=args.lr, weight_decay=0.01)


def lr_factor(step):
    """Multiplier on the base learning rate.

    Warmup: start near 0 and ramp up linearly. At the start AdamW's moment estimates are
    based on very few gradients, so big steps can be erratic; warmup avoids that.
    Cosine decay: then lower the rate smoothly to 0, taking big steps early and small,
    careful ones at the end so the model settles into a minimum instead of bouncing around.
    """
    if step < warmup_steps:
        return (step + 1) / warmup_steps
    progress = (step - warmup_steps) / max(1, total_steps - warmup_steps)
    return 0.5 * (1 + math.cos(math.pi * progress))


scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_factor)


@torch.no_grad()
def evaluate():
    """Average loss on the validation set. eval() turns off LoRA dropout."""
    model.eval()
    losses, weights = [], []
    for i in range(0, len(val), args.batch_size):
        batch = {k: v.to(device) for k, v in collate(val[i:i + args.batch_size], tokenizer.pad_token_id).items()}
        n_tokens = (batch["labels"][:, 1:] != -100).sum().item()
        losses.append(compute_loss(model, batch).item() * n_tokens)  # weight by tokens for a true mean
        weights.append(n_tokens)
    model.train()
    return sum(losses) / sum(weights)


history = {"args": vars(args), "train": [], "val": []}
best_val = evaluate()
print(f"step    0 | val loss {best_val:.4f}  (before training)")
history["val"].append((0, best_val))

model.train()
step, t0 = 0, time.time()
for epoch in range(args.epochs):
    random.shuffle(train)   # new order every epoch so batches differ
    for i in range(0, len(train), args.batch_size):
        batch = {k: v.to(device) for k, v in collate(train[i:i + args.batch_size], tokenizer.pad_token_id).items()}
        loss = compute_loss(model, batch)
        loss.backward()
        # Clip the overall gradient size: one weird batch can't throw the weights far off.
        torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
        optimizer.step()
        scheduler.step()
        optimizer.zero_grad()
        step += 1
        history["train"].append((step, loss.item()))

        if step % args.eval_every == 0 or step == total_steps:
            val_loss = evaluate()
            history["val"].append((step, val_loss))
            recent = [l for _, l in history["train"][-args.eval_every:]]
            mark = ""
            # Keep the checkpoint with the lowest val loss. If val loss later goes up while
            # train loss keeps falling, the model is overfitting, and we still have the best one.
            if val_loss < best_val:
                best_val = val_loss
                model.save_pretrained(out_dir)   # saves only the LoRA weights (~20 MB)
                mark = "  <- best, saved"
            print(f"step {step:4} | epoch {epoch + 1} | lr {scheduler.get_last_lr()[0]:.2e} | "
                  f"train loss {sum(recent) / len(recent):.4f} | val loss {val_loss:.4f} | "
                  f"{time.time() - t0:.0f}s{mark}")

history["best_val"] = best_val
(out_dir / "history.json").write_text(json.dumps(history, indent=1))
print(f"\nBest val loss {best_val:.4f}; adapter saved in {out_dir}/")
print("✅ Step 6 done.")
