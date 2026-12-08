"""Step 9 — export the fine-tuned model to Ollama.

Prerequisite (once):  git clone --depth 1 https://github.com/ggml-org/llama.cpp tools/llama.cpp
Run:  python step9_export.py --adapter checkpoints/r8_lr2e-4 --name review-extractor
Then: python step1_eval_ollama.py --model review-extractor
Done when: the Ollama model scores about the same as step 7 (small drops come from quantization).

The pipeline:
  1. Merge: W' = W + (alpha / r) * B @ A is computed once and written into the weights,
     so the result is a plain Qwen3 model with no adapter (same size and speed as the base).
  2. Convert: llama.cpp's converter turns the Hugging Face safetensors into one GGUF file,
     the format Ollama and llama.cpp run. We write it in f16 (no information lost yet).
  3. Quantize + register: `ollama create --quantize q4_K_M` stores weights in ~4.5 bits,
     the same quantization as the qwen3:0.6b baseline, so the comparison is fair.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from step4_lora import MODEL_ID

parser = argparse.ArgumentParser()
parser.add_argument("--adapter", required=True)
parser.add_argument("--name", default="review-extractor")
parser.add_argument("--quantize", default="q4_K_M")
args = parser.parse_args()

merged_dir = Path("merged") / Path(args.adapter).name
gguf_path = merged_dir / "model-f16.gguf"

# 1. Merge in float32 on CPU, so the addition W + BA is exact before saving.
print("1/3 merging LoRA into the base weights...")
base = AutoModelForCausalLM.from_pretrained(MODEL_ID, dtype=torch.float32)
model = PeftModel.from_pretrained(base, args.adapter).merge_and_unload()
model.save_pretrained(merged_dir)
AutoTokenizer.from_pretrained(MODEL_ID).save_pretrained(merged_dir)

# 2. Convert to GGUF with llama.cpp's script (it uses the gguf-py package from the clone).
print("2/3 converting to GGUF (f16)...")
subprocess.run([sys.executable, "tools/llama.cpp/convert_hf_to_gguf.py", str(merged_dir),
                "--outtype", "f16", "--outfile", str(gguf_path)], check=True)

# 3. The Modelfile's TEMPLATE must produce exactly the text we trained on:
#    system, user, then "<|im_start|>assistant\n<think>\n\n</think>\n\n".
#    Ollama's stock Qwen3 template appends " /no_think" to the user message when
#    think=false; our training data never had that, so we don't add it here.
#    The empty `if .Think` branch only marks the template as thinking-aware, so requests
#    with "think": false (as in step 1) are accepted.
modelfile = merged_dir / "Modelfile"
modelfile.write_text(f'''FROM {gguf_path.resolve()}
TEMPLATE """{{{{- if .System }}}}<|im_start|>system
{{{{ .System }}}}<|im_end|>
{{{{ end }}}}{{{{- range .Messages }}}}{{{{- if eq .Role "user" }}}}<|im_start|>user
{{{{ .Content }}}}<|im_end|>
{{{{ else if eq .Role "assistant" }}}}<|im_start|>assistant
{{{{ .Content }}}}<|im_end|>
{{{{ end }}}}{{{{- end }}}}<|im_start|>assistant
<think>

</think>

{{{{ if .Think }}}}{{{{ end }}}}"""
PARAMETER stop <|im_end|>
PARAMETER stop <|im_start|>
PARAMETER temperature 0
''')
print(f"3/3 ollama create {args.name} (quantize {args.quantize})...")
subprocess.run(["ollama", "create", args.name, "--quantize", args.quantize, "-f", str(modelfile)], check=True)
print(f"\n✅ Step 9 export done. Now run: python step1_eval_ollama.py --model {args.name}")
