"""
llm.py — multi-provider LLM client.

Supports two API shapes transparently:
  - OpenAI-compatible  (NVIDIA NIM, OpenRouter, OpenAI, Together, etc.)
  - Anthropic native   (api.anthropic.com — different auth + body shape)

Detection is automatic: if base_url contains "anthropic.com" -> Anthropic format.
No code changes when switching a role between providers — only .env changes.

Roles:
  ARCHITECT -> Hermes   (planning)      CODER/FIXER -> Claude (code)
  REVIEWER/AUDITOR/VERIFIER/APPROVER -> Nemotron (critic)
"""

import json, os, re
import requests

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
except Exception:
    pass

ANTHROPIC_VERSION = "2023-06-01"


def _cfg(role):
    base  = os.environ.get(f"{role}_BASE_URL")  or os.environ.get("DEFAULT_BASE_URL")
    model = os.environ.get(f"{role}_MODEL")      or os.environ.get("DEFAULT_MODEL")
    key   = os.environ.get(f"{role}_API_KEY")    or os.environ.get("DEFAULT_API_KEY") or "EMPTY"
    if not base or not model:
        raise RuntimeError(f"Role {role} not configured: set {role}_MODEL/{role}_BASE_URL "
                           f"or DEFAULT_MODEL/DEFAULT_BASE_URL in .env")
    return base.rstrip("/"), model, key


def _is_anthropic(base_url):
    return "anthropic.com" in base_url


def _call_anthropic(base, model, key, messages, temperature, max_tokens):
    """Anthropic /v1/messages — system prompt lives at top level, not in messages."""
    system = ""
    user_msgs = []
    for m in messages:
        if m["role"] == "system":
            system = m["content"]
        else:
            user_msgs.append(m)
    headers = {"x-api-key": key,
               "anthropic-version": ANTHROPIC_VERSION,
               "content-type": "application/json"}
    body = {"model": model, "max_tokens": max_tokens,
            "temperature": temperature, "messages": user_msgs}
    if system:
        body["system"] = system
    r = requests.post(f"{base}/messages", headers=headers, json=body, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"Anthropic call failed [{r.status_code}]: {r.text[:300]}")
    return r.json()["content"][0]["text"]


def _call_openai_compat(base, model, key, messages, temperature, max_tokens):
    """Standard OpenAI-compatible /chat/completions."""
    headers = {"Content-Type": "application/json"}
    if key and key != "EMPTY":
        headers["Authorization"] = f"Bearer {key}"
    body = {"model": model, "messages": messages,
            "temperature": temperature, "max_tokens": max_tokens}
    r = requests.post(f"{base}/chat/completions", headers=headers, json=body, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"API call failed [{r.status_code}]: {r.text[:300]}")
    msg = r.json()["choices"][0]["message"]
    return msg.get("content") or msg.get("reasoning_content") or ""


def strip_thinking(text):
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def chat(role, messages, temperature=0.2, max_tokens=2000):
    """One completion for a ROLE — picks provider automatically from base_url."""
    base, model, key = _cfg(role)
    raw = (_call_anthropic(base, model, key, messages, temperature, max_tokens)
           if _is_anthropic(base)
           else _call_openai_compat(base, model, key, messages, temperature, max_tokens))
    return strip_thinking(raw)


def extract_json(text):
    """Extract JSON from a model reply, handling fences and bare arrays correctly.

    Strategy:
      1. Strip fences, try json.loads on the whole text — this correctly handles
         bare arrays like [{...}] that a greedy {.*} regex would mangle.
      2. Fallback: try pulling the first [...] block, then first {...} block.
    """
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?|```", "", text).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for pat in (r"\[.*\]", r"\{.*\}"):
        m = re.search(pat, cleaned, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                continue
    return None


def extract_code(text):
    if not text:
        return ""
    m = re.search(r"```(?:python|py)?\s*(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip()


def model_label(role):
    try:
        _, model, _ = _cfg(role)
        return f"{role}={model}"
    except RuntimeError:
        return f"{role}=<unconfigured>"


def preflight(roles):
    print("Model roles:")
    for r in roles:
        print(f"  {model_label(r)}")
    print()