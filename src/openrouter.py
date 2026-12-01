# openrouter.py
"""OpenRouter as a backup for Gemini, using free models only.

Where it helps: identify_object, when Gemini is out of quota, overloaded, or has no key. It can't replace Gemini
Live, which hears and speaks in one connection; OpenRouter has nothing like that.

Two promises: every model here ends in ":free", so this can never spend money; and data_collection "deny" keeps
camera and screen pictures away from providers that store or train on them. When no free model meets that, it
fails and says so.
"""
import base64

import requests

URL = "https://openrouter.ai/api/v1"
# Free models that can see, best first (OpenRouter tries the next when one is busy; three is its limit).
VISION_MODELS = ["google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free", "google/gemma-4-26b-a4b-it:free"]


def key_problem(key: str) -> str:
    """"" when OpenRouter accepts the key (or can't be reached to ask), else what's wrong with it."""
    try:
        reply = requests.get(URL + "/key", headers={"Authorization": f"Bearer {key}"}, timeout=10)
    except requests.RequestException:
        return ""
    if reply.status_code in (401, 403):
        return "OpenRouter rejects this key. Make a new one at openrouter.ai/settings/keys"
    return ""


def describe_image(jpeg: bytes, prompt: str, key: str) -> str:
    """What a free vision model says about a picture. Raises RuntimeError with the reason when none can."""
    picture = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    try:
        reply = requests.post(URL + "/chat/completions", headers={"Authorization": f"Bearer {key}"}, timeout=45, json={
            "models": VISION_MODELS,
            "provider": {"data_collection": "deny"},
            "messages": [{"role": "user", "content": [{"type": "text", "text": prompt},
                                                      {"type": "image_url", "image_url": {"url": picture}}]}]})
    except requests.RequestException as exc:
        raise RuntimeError(f"OpenRouter couldn't be reached ({type(exc).__name__})") from exc
    if reply.status_code in (401, 403):
        raise RuntimeError("OpenRouter rejects the saved key; a new one is needed in Settings > Keys")
    try:
        data = reply.json()
    except ValueError:
        data = {}
    if not reply.ok or data.get("error"):   # OpenRouter can report a model's failure inside a 200 reply
        reason = (data.get("error") or {}).get("message", "")
        raise RuntimeError(f"OpenRouter said {reply.status_code}: {reason[:120]}")
    text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if not text.strip():
        raise RuntimeError("OpenRouter's model gave no answer")
    return text.strip()
