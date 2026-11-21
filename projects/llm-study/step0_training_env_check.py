"""Step 0b — confirm the *training* stack works with the original Qwen3-0.6B weights.

Why not use the Ollama model? Ollama stores a compressed GGUF copy for inference.
Training needs the original weights from Hugging Face (Qwen/Qwen3-0.6B, ~1.2 GB download).

Run:  python step0_training_env_check.py
Done when: it prints the device, ~600M parameters, the chat template text and a reply.
"""
import time

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from common import SYSTEM_PROMPT

MODEL_ID = "Qwen/Qwen3-0.6B"

if torch.cuda.is_available():
    device, dtype = "cuda", torch.bfloat16
elif torch.backends.mps.is_available():
    device, dtype = "mps", torch.float32   # Apple Silicon
else:
    device, dtype = "cpu", torch.float32
print(f"torch {torch.__version__} | device: {device}")

t0 = time.time()
tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
model = AutoModelForCausalLM.from_pretrained(MODEL_ID)
model.to(device, dtype=dtype)
model.eval()
n_params = sum(p.numel() for p in model.parameters())
print(f"Loaded {MODEL_ID}: {n_params / 1e6:.0f}M parameters in {time.time() - t0:.0f}s")

messages = [
    {"role": "system", "content": SYSTEM_PROMPT},
    {"role": "user", "content": "The blender is great but it was very expensive."},
]
# This string is exactly what the model sees. In step 3 you'll mask everything
# except the assistant's answer so the loss only trains on the JSON.
prompt = tokenizer.apply_chat_template(messages, tokenize=False,
                                       add_generation_prompt=True, enable_thinking=False)
print("\n--- What the model actually sees (chat template) ---")
print(prompt)
print("--- end ---")

inputs = tokenizer(prompt, return_tensors="pt").to(device)
with torch.no_grad():
    out = model.generate(**inputs, max_new_tokens=100, do_sample=False)
reply = tokenizer.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
print(f"\nReply: {reply.strip()}")
print(f"Prompt length: {inputs['input_ids'].shape[1]} tokens")
print("\n✅ Step 0b done — the training stack works.")
