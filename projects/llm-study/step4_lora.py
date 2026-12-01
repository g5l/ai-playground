"""Step 4 — add LoRA adapters to Qwen3-0.6B.

Run:  python step4_lora.py
Done when: about 1% of the parameters are trainable.

Later steps import load_model_with_lora() and pick_device() from this file.

What LoRA does
--------------
Full fine-tuning updates every weight matrix W (here 596M numbers), which needs memory for
the weights, their gradients and two AdamW moment buffers per weight. LoRA freezes W and
learns a low-rank correction instead:

    W' = W + (alpha / r) * B @ A        A: r x d_in,  B: d_out x r,  r << d_in, d_out

With r = 8, a 1024 -> 3072 MLP projection gets 8 * (1024 + 3072) = 32,768 trainable
numbers instead of 3.1M. The bet is that the change needed to learn a narrow task lives
in a small subspace, which works well in practice.

B starts at zero, so at step 0 the adapted model is *exactly* the base model; training
then moves it away only as far as the data asks. We check that below.

We adapt both attention (q, k, v, o projections: how tokens look at each other) and the
MLP (gate, up, down: per-token computation, where much of the "knowledge" lives).
"""
import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL_ID = "Qwen/Qwen3-0.6B"
TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def pick_device():
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def load_model_with_lora(rank=8, alpha=16, dropout=0.05, device=None):
    """Load the base model, freeze it and wrap the target layers with LoRA adapters.

    alpha / rank scales the update; keeping alpha = 2 * rank is a common default so the
    effective step size doesn't change much when you change the rank.
    dropout on the adapter input is light regularization for a small dataset.
    """
    device = device or pick_device()
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    # float32 on MPS/CPU: bf16 training on MPS is less reliable, and 0.6B fits easily.
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    model = AutoModelForCausalLM.from_pretrained(MODEL_ID, dtype=dtype).to(device)
    config = LoraConfig(r=rank, lora_alpha=alpha, lora_dropout=dropout,
                        target_modules=TARGET_MODULES, task_type="CAUSAL_LM")
    model = get_peft_model(model, config)   # freezes the base weights, adds A and B matrices
    return model, tokenizer, device


if __name__ == "__main__":
    model, tokenizer, device = load_model_with_lora(rank=8)
    print(f"device: {device}\n")

    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())
    print(f"Trainable: {trainable:,} / {total:,} = {100 * trainable / total:.2f}%")

    # Where do the trainable parameters live? One layer as an example.
    print("\nTrainable tensors in layer 0:")
    for name, p in model.named_parameters():
        if p.requires_grad and ".layers.0." in name:
            print(f"  {name.split('layers.0.')[1]:40} {tuple(p.shape)}")
    n_layers = model.config.num_hidden_layers
    print(f"  ... same in all {n_layers} layers")

    # B = 0 at init, so the LoRA model must give the same output as the base model.
    ids = tokenizer("The blender is great but expensive.", return_tensors="pt").to(device)
    with torch.no_grad():
        with_lora = model(**ids).logits
        with model.disable_adapter():
            base = model(**ids).logits
    print(f"\nMax difference base vs LoRA output before training: {(with_lora - base).abs().max().item():.2e}")

    ok = 0.5 <= 100 * trainable / total <= 2
    print("\n✅ Step 4 done." if ok else "\n❌ Trainable fraction is not ~1%.")
