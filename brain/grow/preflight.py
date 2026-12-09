"""Small private Kaggle smoke test, with no Sprout data and no training."""
import json
import urllib.request
from pathlib import Path

checks = {"cuda": False, "huggingface": False, "pypi": False, "github": False}
try:
    import torch
    try:
        if torch.cuda.is_available():
            checks["cuda"] = torch.ones(1, device="cuda").item() == 1
    except Exception as exc:
        print(f"CUDA allocation: {type(exc).__name__}", flush=True)
except ImportError:
    print("PyTorch is unavailable.", flush=True)

for label, url in {
    "huggingface": "https://huggingface.co/",
    "pypi": "https://pypi.org/",
    "github": "https://github.com/",
}.items():
    try:
        with urllib.request.urlopen(url, timeout=12) as response:
            checks[label] = 200 <= response.status < 400
    except Exception as exc:
        print(f"{label}: {type(exc).__name__}", flush=True)

print(json.dumps(checks, sort_keys=True), flush=True)
Path("/kaggle/working/preflight.json").write_text(json.dumps(checks, sort_keys=True), encoding="utf-8")
raise SystemExit(0 if all(checks.values()) else 1)
