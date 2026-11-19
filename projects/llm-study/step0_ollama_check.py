"""Step 0a — confirm Ollama is running and qwen3:0.6b answers through the API.

Run:  python step0_ollama_check.py
Done when: you see the model in the list and a reply with a response time.
Uses only the Python standard library.
"""
import json
import sys
import time
import urllib.request

HOST = "http://localhost:11434"
MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen3:0.6b"


def post(path, body):
    req = urllib.request.Request(f"{HOST}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


try:
    with urllib.request.urlopen(f"{HOST}/api/tags", timeout=5) as r:
        names = [m["name"] for m in json.load(r)["models"]]
except OSError as e:
    sys.exit(f"Can't reach Ollama at {HOST} ({e}). Is the Ollama app running?")

print("Installed models:", names)
if MODEL not in names:
    sys.exit(f"{MODEL} not found. Run: ollama pull {MODEL}")

t0 = time.time()
reply = post("/api/chat", {
    "model": MODEL,
    "messages": [{"role": "user", "content": "In one sentence: what is a language model?"}],
    "stream": False,
    "think": False,                  # Qwen3 has a 'thinking' mode; we want direct answers
    "options": {"temperature": 0},
})
print(f"\nReply ({time.time() - t0:.1f}s):\n{reply['message']['content'].strip()}")
print("\n✅ Step 0a done — Ollama works.")
