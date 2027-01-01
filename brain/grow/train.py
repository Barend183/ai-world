"""Grows Sprout's own brain a little, from his own lessons. Runs on Kaggle's free GPU (started by grow.yml).

Input:  /kaggle/input/sprout-lessons/lessons.jsonl  (chat examples: what he took in -> what he decided)
Output: /kaggle/working/sprout.gguf + Modelfile + meta.json  (his brain, ready for Ollama, and its test results)

A small open model (Qwen3 1.7B, Apache-2.0) learns from the lessons with LoRA (a light layer of new learning
on top), is tested on lessons it never saw, then merged and packed into one file Ollama can run on a CPU.
"""
import glob
import json
import os
import random
import re
import subprocess
import sys
from brain.grow.training_contract import dataset_contract, score_reply
from brain.grow.shadow_preview import CONTRACT

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "peft>=0.13", "sentencepiece", "protobuf"], check=True)

import torch  # noqa: E402
from peft import LoraConfig, get_peft_model  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

if not torch.cuda.is_available():
    import urllib.request
    try:
        with urllib.request.urlopen("https://huggingface.co", timeout=15) as response:
            probe = f"Hugging Face returned HTTP {response.status}"
    except Exception as exc:
        probe = f"Hugging Face probe failed ({type(exc).__name__})"
    sys.exit(f"CUDA is unavailable in this Kaggle session; {probe}. "
             "GPU quota and this probe do not establish account eligibility. "
             "Check the private GPU/network preflight before retrying training.")

BASE = os.environ.get("SPROUT_BASE", "Qwen/Qwen3-1.7B")
OUT = "/kaggle/working"
MAX_LEN = 3072
random.seed(7)

def _lesson_input(ex):
    """Exact chat input; alternative answers must not cross the split."""
    return tuple((m["role"], m["content"]) for m in ex["messages"][:2])


def _split_lessons(examples, seed=7):
    """Preserve training weights and give each held input one vote."""
    groups = {}
    for ex in examples:
        groups.setdefault(_lesson_input(ex), []).append(ex)
    keys = list(groups)
    random.Random(seed).shuffle(keys)
    n_held = max(20, len(keys) // 20)
    if len(keys) - n_held < 20:
        raise ValueError("Need at least 20 distinct inputs on each side of the Grow split")
    held = [groups[key][0] for key in keys[:n_held]]
    train = [ex for key in keys[n_held:] for ex in groups[key]]
    return train, held, len(keys) - n_held


src = glob.glob("/kaggle/input/**/lessons.jsonl", recursive=True)[0]
with open(src, encoding="utf-8") as lessons:
    examples = [json.loads(line) for line in lessons if line.strip()]
contract = dataset_contract(examples)
train, held, unique_train = _split_lessons(examples)
print(f"{len(train)} training rows ({unique_train} distinct inputs), "
      f"{len(held)} distinct held-out inputs", flush=True)

tok = AutoTokenizer.from_pretrained(BASE)
model = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float16, device_map="cuda")
model.gradient_checkpointing_enable()
model.enable_input_require_grads()
model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
                                         target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
# The model itself stays in half precision to fit the GPU, but what's being learned must be full precision:
# the gradient scaler refuses to work on half-precision weights ("Attempting to unscale FP16 gradients").
for p in model.parameters():
    if p.requires_grad:
        p.data = p.data.float()


def prompt_of(msgs):
    return tok.apply_chat_template(msgs[:2], tokenize=False, add_generation_prompt=True, enable_thinking=False)


def encode(ex):
    """Learn only the answer: the prompt tokens are there for context but don't count towards the loss."""
    p = tok(prompt_of(ex["messages"]), add_special_tokens=False)["input_ids"]
    a = tok(ex["messages"][2]["content"] + "<|im_end|>", add_special_tokens=False)["input_ids"]
    p = p[-(MAX_LEN - len(a)):] if len(p) + len(a) > MAX_LEN else p
    return p + a, [-100] * len(p) + a


data = [encode(e) for e in train]
epochs = 2 if len(data) < 800 else 1
opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=1.5e-4)
scaler = torch.amp.GradScaler("cuda")
accum, step = 8, 0
model.train()
for epoch in range(epochs):
    random.shuffle(data)
    for i, (ids, labels) in enumerate(data):
        x = torch.tensor([ids], device="cuda")
        y = torch.tensor([labels], device="cuda")
        with torch.autocast("cuda", dtype=torch.float16):
            loss = model(input_ids=x, labels=y).loss / accum
        scaler.scale(loss).backward()
        if (i + 1) % accum == 0 or i + 1 == len(data):
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            opt.zero_grad()
            step += 1
            if step % 20 == 0:
                print(f"epoch {epoch + 1}, step {step}, loss {loss.item() * accum:.3f}", flush=True)

# The test: on lessons it never saw, does it answer with a usable thought (valid JSON, a real action)?
model.eval()
actions = set(re.findall(r"[a-z_]+", held[0]["messages"][0]["content"].split("My actions:")[-1]))
valid = same = 0
for ex in held:
    ids = tok(prompt_of(ex["messages"]), return_tensors="pt", add_special_tokens=False).input_ids[:, -MAX_LEN:].to("cuda")
    with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16):
        out = model.generate(ids, max_new_tokens=400, do_sample=False, pad_token_id=tok.eos_token_id)
    text = tok.decode(out[0, ids.shape[1]:], skip_special_tokens=True)
    try:
        reply = json.loads(text[text.index("{"): text.rindex("}") + 1])
        legal, exact = score_reply(reply, json.loads(ex["messages"][2]["content"]),
                                   contract=contract, actions=actions)
        valid += legal
        same += exact
    except (ValueError, AttributeError):
        pass
meta = {"base": BASE, "lessons": len(train), "tested": len(held), "valid": round(valid / len(held), 3),
        "same_choice": round(same / len(held), 3), "epochs": epochs,
        "style": 2 if "hand_over" in actions else 1}   # which way of thinking it was taught (see apprentice.style)
if contract == CONTRACT:
    meta.update(input_contract=contract, style=2)
print("test:", meta, flush=True)
with open(f"{OUT}/meta.json", "w") as f:   # kept even if the packing below fails
    json.dump(meta, f)

# Pack it: merge the new learning into the model, then one GGUF file for Ollama.
merged = model.merge_and_unload()
merged.save_pretrained(f"{OUT}/merged", safe_serialization=True)
tok.save_pretrained(f"{OUT}/merged")
subprocess.run(["git", "clone", "-q", "--depth", "1", "https://github.com/ggml-org/llama.cpp", "/tmp/llama.cpp"], check=True)
# the converter needs the gguf library that ships with it, not whichever version pip happens to have
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "/tmp/llama.cpp/gguf-py"], check=True)
subprocess.run([sys.executable, "/tmp/llama.cpp/convert_hf_to_gguf.py", f"{OUT}/merged", "--outtype", "q8_0",
                "--outfile", f"{OUT}/sprout.gguf"], check=True)
subprocess.run(["rm", "-rf", f"{OUT}/merged"], check=True)
with open(f"{OUT}/Modelfile", "w") as f:
    f.write('FROM ./sprout.gguf\n'
            'TEMPLATE """{{ if .System }}<|im_start|>system\n{{ .System }}<|im_end|>\n{{ end }}'
            '{{ if .Prompt }}<|im_start|>user\n{{ .Prompt }}<|im_end|>\n{{ end }}'
            '<|im_start|>assistant\n<think>\n\n</think>\n\n{{ .Response }}<|im_end|>\n"""\n'
            'PARAMETER stop "<|im_end|>"\nPARAMETER temperature 0.7\n')
print("done")

