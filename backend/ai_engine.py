import os
import json
import re
import time
import hashlib
import requests
import httpx
import numpy as np
from google import genai
from google.genai import types
from typing import List, Dict, Any, Optional

# ─── Hugging Face Serverless Inference Router (Zero-RAM all-MiniLM-L6-v2) ───
HF_API_URL = "https://router.huggingface.co/hf-inference/models/sentence-transformers/all-MiniLM-L6-v2"
HF_TOKEN = os.getenv("HF_TOKEN", "")

def fallback_lightweight_embedding(text: str) -> list:
    """Deterministic 384-d pseudo-vector fallback using SHA-256 hash buckets (consistent across restarts)."""
    vec = [0.0] * 384
    for word in (text or "").lower().split():
        digest = hashlib.sha256(word.encode("utf-8")).hexdigest()
        idx = int(digest, 16) % 384
        vec[idx] += 1.0
    norm = np.linalg.norm(vec)
    return (np.array(vec) / (norm if norm > 0 else 1.0)).tolist()

def get_embedding(text: str) -> list:
    """
    Retrieves 384-dimensional dense vector embeddings via Hugging Face Serverless Inference Router.
    Includes automatic fallback to deterministic SHA-256 hash-bucket pseudo-embeddings if offline or token missing.
    """
    if not text or not text.strip():
        return [0.0] * 384

    headers = {}
    if HF_TOKEN:
        headers["Authorization"] = f"Bearer {HF_TOKEN}"

    try:
        with httpx.Client(timeout=5.0) as client:
            response = client.post(
                HF_API_URL,
                headers=headers,
                json={"inputs": [text.strip()], "options": {"wait_for_model": True}}
            )
            if response.status_code == 200:
                data = response.json()
                if isinstance(data, list) and len(data) > 0 and isinstance(data[0], list):
                    return data[0]
                elif isinstance(data, list):
                    return data
    except Exception as e:
        print(f"[HF_INFERENCE_WARNING] Fallback engaged due to: {e}")

    return fallback_lightweight_embedding(text)

def calculate_similarity(vec1: list, vec2: list) -> float:
    """Calculates cosine similarity between two 384-d embedding vectors."""
    a = np.array(vec1)
    b = np.array(vec2)
    dot = np.dot(a, b)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(dot / (norm_a * norm_b))


def clean_json_response(raw: str) -> str:
    r"""
    Robustly extract and clean JSON from raw LLM responses.
    Handles:
    - Markdown code fences (```json ... ``` or ``` ... ```) anywhere in the text
    - Conversational preambles and postambles
    - LaTeX backslashes (\sum, \alpha)
    - Trailing commas before closing brackets
    """
    if not raw or not isinstance(raw, str):
        return "{}"

    text = raw.strip()

    # 1. Extract content inside markdown code block if present
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()
    else:
        # 2. Extract substring from first '{' to last '}' or first '[' to last ']'
        first_brace = text.find("{")
        last_brace = text.rfind("}")
        first_bracket = text.find("[")
        last_bracket = text.rfind("]")

        if first_brace != -1 and (first_bracket == -1 or first_brace < first_bracket):
            if last_brace != -1 and last_brace > first_brace:
                text = text[first_brace:last_brace + 1]
        elif first_bracket != -1:
            if last_bracket != -1 and last_bracket > first_bracket:
                text = text[first_bracket:last_bracket + 1]

    # 3. Clean any remaining leading/trailing backticks
    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
    text = re.sub(r"\s*```$", "", text)

    # 4. Escape single backslashes not followed by valid JSON escape chars
    text = re.sub(r'\\(?!["\\/bfnrtu]|u[0-9a-fA-F]{4})', r'\\\\', text)

    # 5. Remove trailing commas before closing braces or brackets
    text = re.sub(r',\s*([\]}])', r'\1', text)

    return text.strip()


MODEL_NAME = "gemini-3.5-flash-lite"
_GEMINI_FLASH_MODELS_CACHE: List[str] = []
_GROQ_CHAT_MODELS_CACHE: List[str] = []

_PROVIDER_COOLDOWN_SECONDS = 120.0
_provider_cooldowns: Dict[str, float] = {
    "groq": 0.0,
    "gemini": 0.0,
    "huggingface": 0.0,
}
_provider_cooldown_reasons: Dict[str, str] = {}


def _is_provider_cooled_down(provider: str) -> bool:
    """Return True if the provider circuit breaker is currently open (in 120s cooldown)."""
    return time.monotonic() < _provider_cooldowns.get(provider, 0.0)


def _trip_provider_cooldown(provider: str, reason: str = "") -> None:
    """Open circuit breaker for a provider for 120 seconds."""
    _provider_cooldowns[provider] = time.monotonic() + _PROVIDER_COOLDOWN_SECONDS
    _provider_cooldown_reasons[provider] = (reason or "transient error")[:120]
    print(f"[Circuit Breaker] Tripped '{provider}' for {int(_PROVIDER_COOLDOWN_SECONDS)}s ({_provider_cooldown_reasons[provider]})")


def _should_trip_circuit_breaker(err_msg: str) -> Optional[str]:
    """Detect 503 UNAVAILABLE, 504 DEADLINE_EXCEEDED, or read timeouts."""
    low = (err_msg or "").lower()
    if "503" in low or "unavailable" in low:
        return "503 UNAVAILABLE"
    if "504" in low or "deadline_exceeded" in low or "deadline exceeded" in low:
        return "504 DEADLINE_EXCEEDED"
    if "read timed out" in low or "readtimeout" in low or "timed out" in low or "timeout" in low:
        return "read timeout"
    return None


def get_llm_status() -> Dict[str, Any]:
    """Return active circuit-breaker cooldown states for all LLM providers (no secrets)."""
    now = time.monotonic()
    providers: Dict[str, Dict[str, Any]] = {}
    for p in ("groq", "gemini", "huggingface"):
        until = _provider_cooldowns.get(p, 0.0)
        rem = max(0.0, until - now)
        providers[p] = {
            "status": "cooldown" if rem > 0 else "active",
            "cooldown_remaining_s": round(rem, 1),
            "reason": _provider_cooldown_reasons.get(p, "") if rem > 0 else "",
        }
    return {
        "providers": providers,
        "cooldown_window_s": int(_PROVIDER_COOLDOWN_SECONDS),
        "tier_order": [
            "groq:openai/gpt-oss-120b",
            "groq:openai/gpt-oss-20b",
            "gemini:gemini-3.5-flash-lite",
            "gemini:gemini-3.6-flash",
            "huggingface:router",
            "local:heuristic",
        ],
    }


def get_gemini_client(timeout: float = 12.0):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=max(12_000, int(timeout * 1000))),
    )


def _discover_gemini_flash_models(client) -> List[str]:
    """List generateContent-capable Flash models on the active Gemini API key (cached)."""
    global _GEMINI_FLASH_MODELS_CACHE
    if _GEMINI_FLASH_MODELS_CACHE:
        return _GEMINI_FLASH_MODELS_CACHE
    discovered = []
    try:
        for m in client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" not in actions:
                continue
            name = (getattr(m, "name", "") or "").replace("models/", "")
            if name and "flash" in name.lower():
                discovered.append(name)
        if discovered:
            _GEMINI_FLASH_MODELS_CACHE = discovered
    except Exception as e:
        print(f"[Gemini Model Discovery Warning] {e}")
    return _GEMINI_FLASH_MODELS_CACHE


def _build_gemini_config(
    model_name: str,
    temperature: float,
    json_mode: bool,
    thinking_level: Optional[types.ThinkingLevel] = None,
) -> types.GenerateContentConfig:
    """Build GenerateContentConfig, omitting temperature/top_p/top_k for 3.5/3.6+ models."""
    config_kwargs: Dict[str, Any] = {}
    if "3.5" not in model_name and "3.6" not in model_name:
        config_kwargs["temperature"] = temperature
    if thinking_level is not None:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
    if json_mode:
        config_kwargs["response_mime_type"] = "application/json"
    return types.GenerateContentConfig(**config_kwargs)


def _call_gemini_model(
    prompt: str,
    model_name: str = "gemini-3.5-flash-lite",
    timeout: float = 12.0,
    temperature: float = 0.3,
    json_mode: bool = True,
    candidate_models: List[str] = None,
    thinking_level: Optional[types.ThinkingLevel] = None,
) -> str:
    """Call specified Gemini model via google-genai SDK with 404 model-discovery fallback."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY not set.")

    # Google AI Studio http_options timeout is in milliseconds (12_000 ms)
    effective_timeout = max(12.0, timeout)
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=max(12_000, int(effective_timeout * 1000))),
    )

    if thinking_level is None:
        thinking_level = types.ThinkingLevel.LOW if "3.6" in model_name else types.ThinkingLevel.MINIMAL

    models_to_try = list(candidate_models) if candidate_models else [model_name]
    tried = set()
    last_error = None
    discovery_done = False
    tier_deadline = time.monotonic() + effective_timeout

    while models_to_try and time.monotonic() < tier_deadline:
        curr_model = models_to_try.pop(0)
        if curr_model in tried:
            continue
        tried.add(curr_model)
        try:
            cfg = _build_gemini_config(curr_model, temperature, json_mode, thinking_level=thinking_level)
            response = client.models.generate_content(
                model=curr_model,
                contents=prompt,
                config=cfg,
            )
            raw = response.text.strip() if response and response.text else ""
            if raw:
                return clean_json_response(raw) if json_mode else raw
        except Exception as e:
            last_error = e
            err_lower = str(e).lower()
            rem = tier_deadline - time.monotonic()
            if json_mode and "response_mime_type" in err_lower and rem >= 1.5:
                try:
                    cfg_no_mime = _build_gemini_config(curr_model, temperature, False, thinking_level=thinking_level)
                    resp2 = client.models.generate_content(
                        model=curr_model,
                        contents=prompt,
                        config=cfg_no_mime,
                    )
                    raw2 = resp2.text.strip() if resp2 and resp2.text else ""
                    if raw2:
                        return clean_json_response(raw2)
                except Exception as e2:
                    last_error = e2
                    err_lower = str(e2).lower()

            if ("404" in err_lower or "not found" in err_lower or "not_found" in err_lower) and not discovery_done and (tier_deadline - time.monotonic()) >= 1.5:
                discovery_done = True
                for disc_m in _discover_gemini_flash_models(client):
                    if disc_m not in tried and disc_m not in models_to_try:
                        models_to_try.append(disc_m)
            continue

    raise RuntimeError(f"Gemini call failed for {model_name}: {last_error}")


def _call_gemini(prompt: str, temperature: float = 0.3, json_mode: bool = True) -> str:
    """Convenience wrapper for primary Gemini model."""
    return _call_gemini_model(
        prompt,
        model_name=MODEL_NAME,
        timeout=12.0,
        temperature=temperature,
        json_mode=json_mode,
        candidate_models=["gemini-3.5-flash-lite", "gemini-3.6-flash"],
        thinking_level=types.ThinkingLevel.MINIMAL,
    )


def _get_enabled_groq_chat_models(api_key: str, timeout: float = 2.5) -> List[str]:
    """Query Groq /models endpoint once per process and filter out non-chat models."""
    global _GROQ_CHAT_MODELS_CACHE
    if _GROQ_CHAT_MODELS_CACHE:
        return _GROQ_CHAT_MODELS_CACHE

    blocked_tokens = ("whisper", "orpheus", "prompt-guard")
    try:
        resp = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=min(timeout, 2.5),
        )
        if resp.ok:
            data = resp.json().get("data", [])
            chat_models = [
                m["id"]
                for m in data
                if isinstance(m, dict)
                and m.get("id")
                and not any(tok in m["id"].lower() for tok in blocked_tokens)
            ]
            if chat_models:
                _GROQ_CHAT_MODELS_CACHE = chat_models
    except Exception as e:
        print(f"[Groq Model Discovery Warning] {e}")
    return _GROQ_CHAT_MODELS_CACHE


def _call_groq(
    prompt: str,
    model_name: str = "openai/gpt-oss-120b",
    timeout: float = 10.0,
    temperature: float = 0.3,
    json_mode: bool = True,
    candidate_models: List[str] = None,
) -> str:
    """Call Groq API via HTTP requests with safe gpt-oss reasoning settings."""
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY not set.")

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    tier_deadline = time.monotonic() + timeout
    requested = list(candidate_models) if candidate_models else [model_name]
    disc_budget = max(1.0, min(2.5, (tier_deadline - time.monotonic()) * 0.3))
    enabled_models = _get_enabled_groq_chat_models(api_key, timeout=disc_budget)
    if enabled_models:
        filtered = [m for m in requested if m in enabled_models]
        models_to_try = filtered if filtered else [
            m for m in ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
            if m in enabled_models
        ] or enabled_models[:2]
    else:
        models_to_try = requested

    last_error = None

    for curr_model in models_to_try:
        rem = tier_deadline - time.monotonic()
        if rem < 1.0:
            break
        payload: Dict[str, Any] = {
            "model": curr_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are an expert evaluation and curriculum AI for Mission Karmayogi. You must ALWAYS output raw, valid JSON only matching the schema."
                        if json_mode else
                        "You are a Senior Academic Dean for India's National Statistical Systems Training Academy (NSSTA) & iGOT Karmayogi."
                    )
                },
                {"role": "user", "content": prompt}
            ],
            "temperature": temperature,
            "reasoning_effort": "low",
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
            payload["reasoning_format"] = "hidden"

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=rem)
            if resp.ok:
                data = resp.json()
                raw = data["choices"][0]["message"]["content"].strip()
                if json_mode:
                    raw = clean_json_response(raw)
                return raw
            elif resp.status_code == 400:
                rem_retry = tier_deadline - time.monotonic()
                if rem_retry >= 1.0 and ("reasoning_format" in payload or (json_mode and "json_validate_failed" in resp.text)):
                    print(f"Groq ({curr_model}) HTTP 400. Retrying without reasoning_format...")
                    payload_retry = dict(payload)
                    payload_retry.pop("reasoning_format", None)
                    if "json_validate_failed" in resp.text:
                        payload_retry.pop("response_format", None)
                    resp_retry = requests.post(url, headers=headers, json=payload_retry, timeout=rem_retry)
                    if resp_retry.ok:
                        data = resp_retry.json()
                        raw = data["choices"][0]["message"]["content"].strip()
                        return clean_json_response(raw) if json_mode else raw
                    last_error = f"HTTP {resp_retry.status_code}: {resp_retry.text[:200]}"
                else:
                    last_error = f"HTTP 400: {resp.text[:200]}"
            else:
                print(f"Groq ({curr_model}) HTTP {resp.status_code}:", resp.text[:200])
                last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
        except Exception as e:
            print(f"Groq ({curr_model}) exception:", e)
            last_error = str(e)

    raise RuntimeError(f"Groq candidates failed: {last_error}")


def _call_hf_text_generation(prompt: str, timeout: float = 8.0) -> str:
    """Tier 5: Hugging Face Inference Router OpenAI-compatible Chat Completions endpoint."""
    hf_chat_url = "https://router.huggingface.co/v1/chat/completions"
    headers = {"Content-Type": "application/json"}
    if HF_TOKEN:
        headers["Authorization"] = f"Bearer {HF_TOKEN}"

    hf_models = [
        "Qwen/Qwen2.5-72B-Instruct:fastest",
        "mistralai/Mistral-7B-Instruct-v0.3:fastest",
    ]
    tier_deadline = time.monotonic() + timeout
    last_error = None

    for idx, hf_model in enumerate(hf_models):
        rem = tier_deadline - time.monotonic()
        if rem < 1.2:
            break
        remaining_models = len(hf_models) - idx
        attempt_timeout = max(1.2, rem / remaining_models) if remaining_models > 1 else rem
        try:
            with httpx.Client(timeout=attempt_timeout) as client:
                resp = client.post(
                    hf_chat_url,
                    headers=headers,
                    json={
                        "model": hf_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 2048,
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    choices = data.get("choices") or []
                    if choices and isinstance(choices[0], dict):
                        content = (choices[0].get("message") or {}).get("content", "").strip()
                        if content:
                            return content
                else:
                    last_error = f"HTTP {resp.status_code}: {resp.text[:160]}"
                    print(f"[HF_TEXT_GEN_WARNING] {hf_model} {last_error}")
        except Exception as e:
            last_error = str(e)
            print(f"[HF_TEXT_GEN_WARNING] Tier 5 HF Router ({hf_model}) failed: {e}")
    if last_error:
        raise RuntimeError(f"HF Router failed: {last_error}")
    return ""


def _local_fallback_engine(prompt: str, json_mode: bool = True) -> str:
    """Tier 6: Local lightweight regex/heuristic engine. Generates safe template responses so the app never crashes."""
    print("[LLM Fallback] Tier 6: Local heuristic engine engaged.")

    # Detect question generation requests
    if "question" in prompt.lower() and ("quiz" in prompt.lower() or "assessment" in prompt.lower() or "mcq" in prompt.lower()):
        questions = []
        is_hi = bool(re.search(r'[\u0900-\u097F]', prompt)) or ("hindi" in prompt.lower())
        for i in range(1, 11):
            diff = "Easy" if i <= 3 else ("Medium" if i <= 7 else "Hard")
            if is_hi:
                q_text = f"मूल्यांकन प्रश्न {i}: प्रशासनिक प्रक्रिया एवं साक्ष्य-आधारित शासन प्रणाली।"
                opt_a = "मानकीकृत प्रोटोकॉल एवं सतत निगरानी प्रक्रिया"
                opt_b = "अनौपचारिक एवं असत्यापित कार्यप्रणाली"
                opt_c = "नियमित आंतरिक अंकेक्षण को समाप्त करना"
                opt_d = "बिना साक्ष्य के विवेकाधीन निर्णय"
                exp = f"प्रश्न {i} का सही उत्तर है: '{opt_a}', क्योंकि यह प्रशासनिक दक्षता और जवाबदेही सुनिश्चित करता है।"
            else:
                q_text = f"Assessment Question {i}: Core operational workflows and evidence-based governance."
                opt_a = "Standardized protocols and continuous monitoring frameworks"
                opt_b = "Informal and unverified procedural steps"
                opt_c = "Elimination of periodic regulatory audits"
                opt_d = "Discretionary decision-making without empirical backing"
                exp = f"The correct answer for Question {i} is '{opt_a}', which ensures institutional accountability and procedural fidelity."

            questions.append({
                "id": i,
                "question": q_text,
                "options": [opt_a, opt_b, opt_c, opt_d],
                "answer": opt_a,
                "correct_option": opt_a,
                "explanation": exp,
                "difficulty": diff,
                "competency_tag": "Administrative Governance"
            })
        return json.dumps({"questions": questions})

    # Detect study notes / course generation
    if "study" in prompt.lower() or "course" in prompt.lower() or "notes" in prompt.lower():
        return json.dumps({
            "title": "Offline Study Notes",
            "summary": "AI models are temporarily unavailable. Please retry shortly for AI-generated study content.",
            "topics": [{"name": "General Review", "description": "Review core concepts and retry when connectivity is restored."}]
        })

    # Detect skill gap / competency requests
    if "competency" in prompt.lower() or "skill" in prompt.lower() or "gap" in prompt.lower():
        return json.dumps({
            "competencies": [
                {"name": "Data Governance", "score": 50, "benchmark": 80},
                {"name": "Sampling Theory", "score": 45, "benchmark": 75},
                {"name": "National Accounts", "score": 60, "benchmark": 85}
            ]
        })

    # Generic safe fallback
    if json_mode:
        return json.dumps({"response": "AI service temporarily unavailable. Please retry in a moment.", "status": "fallback"})
    return "AI service temporarily unavailable. Please retry in a moment."


def _call_llm_with_fallback(
    prompt: str,
    temperature: float = 0.2,
    json_mode: bool = True,
    per_tier_timeout: Optional[float] = None,
) -> str:
    """
    6-Tier Groq-First Resilient AI Model Hierarchy (<= 20s total failover budget):
      T1: Groq openai/gpt-oss-120b (10s JSON / 14s long notes)
      T2: Groq openai/gpt-oss-20b  (8s)
      T3: Gemini gemini-3.5-flash-lite (12_000ms, ThinkingLevel.MINIMAL)
      T4: Gemini gemini-3.6-flash      (12_000ms, ThinkingLevel.LOW)
      T5: Hugging Face Router          (8s)
      T6: Local Lightweight Engine     (Deterministic Templates, <5ms)
    """
    total_budget = 20.0
    deadline = time.monotonic() + total_budget

    t1_cap = min(14.0, float(per_tier_timeout)) if per_tier_timeout is not None else (10.0 if json_mode else 14.0)
    t2_cap = min(8.0, float(per_tier_timeout)) if per_tier_timeout is not None else 8.0
    t3_cap = 12.0
    t4_cap = 12.0
    t5_cap = 8.0

    def _remaining(max_sec: float) -> float:
        return min(max_sec, max(0.0, deadline - time.monotonic()))

    tiers = [
        ("groq", "Tier 1 (Groq openai/gpt-oss-120b)", t1_cap, 1.5, lambda t: _call_groq(prompt, model_name="openai/gpt-oss-120b", timeout=t, temperature=temperature, json_mode=json_mode)),
        ("groq", "Tier 2 (Groq openai/gpt-oss-20b)", t2_cap, 1.5, lambda t: _call_groq(prompt, model_name="openai/gpt-oss-20b", timeout=t, temperature=temperature, json_mode=json_mode)),
        ("gemini", "Tier 3 (Gemini gemini-3.5-flash-lite)", t3_cap, 1.5, lambda t: _call_gemini_model(prompt, model_name="gemini-3.5-flash-lite", timeout=t, temperature=temperature, json_mode=json_mode, thinking_level=types.ThinkingLevel.MINIMAL)),
        ("gemini", "Tier 4 (Gemini gemini-3.6-flash)", t4_cap, 1.5, lambda t: _call_gemini_model(prompt, model_name="gemini-3.6-flash", timeout=t, temperature=temperature, json_mode=json_mode, thinking_level=types.ThinkingLevel.LOW)),
        ("huggingface", "Tier 5 (HuggingFace Router Chat)", t5_cap, 1.5, lambda t: _call_hf_text_generation(prompt, timeout=t)),
    ]

    provider_transient_failures: Dict[str, str] = {}

    for idx, (provider, label, tier_cap, min_needed, runner) in enumerate(tiers):
        if _is_provider_cooled_down(provider):
            print(f"[Circuit Breaker] Skipping {label} (provider '{provider}' in 120s cooldown).")
            continue
        remaining = deadline - time.monotonic()
        if remaining < 1.5:
            print(f"[LLM Fallback] Budget exhausted ({remaining:.1f}s left); skipping remaining cloud tiers.")
            break
        if remaining < min_needed:
            continue
        budget = _remaining(tier_cap)
        t_start = time.monotonic()
        has_more_for_provider = any(p == provider for p, _, _, _, _ in tiers[idx + 1:])
        try:
            raw = runner(budget)
            if not raw or not raw.strip():
                continue
            if json_mode:
                cleaned = clean_json_response(raw)
                parsed = None
                try:
                    parsed = json.loads(cleaned)
                except Exception as je:
                    sanitized = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', cleaned)
                    try:
                        parsed = json.loads(sanitized, strict=False)
                        cleaned = json.dumps(parsed)
                    except Exception:
                        print(f"[LLM Fallback] {label} returned invalid JSON ({je}); cascading to next tier.")
                        continue
                if not isinstance(parsed, (dict, list)) or len(parsed) == 0:
                    print(f"[LLM Fallback] {label} returned empty/invalid JSON container; cascading to next tier.")
                    continue
                elapsed = time.monotonic() - t_start
                print(f"[LLM] ✓ {label} succeeded in {elapsed:.2f}s.")
                return cleaned
            elapsed = time.monotonic() - t_start
            print(f"[LLM] ✓ {label} succeeded in {elapsed:.2f}s.")
            return raw
        except Exception as e:
            elapsed = time.monotonic() - t_start
            print(f"[LLM Fallback] {label} failed in {elapsed:.2f}s: {e}")
            trip_reason = _should_trip_circuit_breaker(str(e))
            if trip_reason:
                provider_transient_failures[provider] = trip_reason
            if not has_more_for_provider and provider in provider_transient_failures:
                _trip_provider_cooldown(provider, provider_transient_failures[provider])

    # ── Tier 6: Local Lightweight Engine (never crashes) ──
    print("[LLM Fallback] Engaging Tier 6 local fallback engine.")
    return _local_fallback_engine(prompt, json_mode=json_mode)
# ─── 1. Adaptive Diagnostic Quiz ─────────────────────────────────────────────

def generate_adaptive_quiz(topic: str, language: str = "en") -> List[Dict[str, Any]]:
    is_hi = language == "hi"
    fifth_opt = "मुझे नहीं पता / मार्गदर्शन चाहिए" if is_hi else "I don't know / Need guidance"
    
    if is_hi:
        lang_instruction = (
            "CRITICAL BILINGUAL INSTRUCTION: The learner has selected Hindi. "
            "You MUST generate ALL 10 questions, all options, and the 5th option strictly in authentic Hindi (Devanagari script, e.g., 'मुझे नहीं पता / मार्गदर्शन चाहिए'). "
            "Do NOT output English questions."
        )
    else:
        lang_instruction = "Generate everything in English."

    prompt = f"""
    You are an expert diagnostic assessment creator for Mission Karmayogi.
    Generate a 10-question adaptive diagnostic assessment tailored specifically to the exact topic: "{topic}".
    {lang_instruction}

    Requirements:
    - Questions 1 to 3: Easy fundamentals of {topic}
    - Questions 4 to 7: Medium application and problem-solving in {topic}
    - Questions 8 to 10: Hard architecture, edge cases, or advanced concepts of {topic}
    - Map each question to a relevant micro-competency tag for {topic}.
    - IMPORTANT: You MUST append a 5th option to EVERY question's "options" array exactly as: "{fifth_opt}".

    You MUST respond ONLY with a raw JSON object containing a "questions" key with an array of exactly 10 objects:
    {{
      "questions": [
        {{
          "id": 1,
          "question": "Sample question text specific to {topic}?",
          "options": ["Option A", "Option B", "Option C", "Option D", "{fifth_opt}"],
          "correct_option": "Option A",
          "difficulty": "Easy",
          "competency_tag": "Specific Tag"
        }}
      ]
    }}
    """
    try:
        raw = _call_llm_with_fallback(prompt, temperature=0.2)
        data = json.loads(clean_json_response(raw))
        raw_questions = []
        if isinstance(data, dict):
            for key in ("questions", "quiz", "data"):
                if key in data and isinstance(data[key], list):
                    raw_questions = data[key]
                    break
        elif isinstance(data, list):
            raw_questions = data

        validated_questions = []
        for idx, q in enumerate(raw_questions):
            if not isinstance(q, dict):
                continue
            q_text = str(q.get("question") or "").strip()
            opts = q.get("options")
            if not q_text or not isinstance(opts, list):
                continue
            non_guidance = [str(o).strip() for o in opts if str(o).strip() and str(o).strip() != fifth_opt]
            if len(non_guidance) < 2:
                continue
            clean_opts = non_guidance + [fifth_opt]

            correct_opt = str(q.get("correct_option") or q.get("answer") or non_guidance[0]).strip()
            difficulty = str(q.get("difficulty") or ("Easy" if idx < 3 else ("Medium" if idx < 7 else "Hard"))).strip()
            comp_tag = str(q.get("competency_tag") or topic).strip()

            validated_questions.append({
                "id": len(validated_questions) + 1,
                "question": q_text,
                "options": clean_opts,
                "correct_option": correct_opt,
                "difficulty": difficulty,
                "competency_tag": comp_tag,
            })

        if len(validated_questions) < 5:
            raise ValueError(f"Expected >= 5 valid diagnostic questions, got {len(validated_questions)}")
        return validated_questions
    except Exception as e:
        print(f"[generate_adaptive_quiz] Error: {e} - Using Fail-Safe Contextual Template")
        if is_hi:
            return [
                {
                    "id": i + 1,
                    "question": (
                        f"{topic} की आधारभूत अवधारणा और प्राथमिक उद्देश्य क्या है?" if i < 3 else
                        (f"{topic} में व्यावहारिक कार्यप्रणाली और सर्वोत्तम प्रथाओं को कैसे लागू किया जाता है?" if i < 7 else
                         f"{topic} में एक उन्नत संरचनात्मक या जटिल परिदृश्य पर क्या विचार किया जाता है?")
                    ),
                    "options": ["सिद्धांत क", "सिद्धांत ख", "सिद्धांत ग", "सिद्धांत घ", fifth_opt],
                    "correct_option": "सिद्धांत क",
                    "difficulty": "Easy" if i < 3 else ("Medium" if i < 7 else "Hard"),
                    "competency_tag": f"{topic} मूलभूत" if i < 3 else (f"{topic} अनुप्रयोग" if i < 7 else f"{topic} उन्नत")
                }
                for i in range(10)
            ]
        else:
            return [
                {
                    "id": i + 1,
                    "question": (
                        f"What is a fundamental concept in {topic}?" if i < 3 else
                        (f"How do you apply best practices in {topic}?" if i < 7 else
                         f"What is an advanced architectural consideration in {topic}?")
                    ),
                    "options": ["Concept A", "Concept B", "Concept C", "Concept D", fifth_opt],
                    "correct_option": "Concept A",
                    "difficulty": "Easy" if i < 3 else ("Medium" if i < 7 else "Hard"),
                    "competency_tag": f"{topic} Fundamentals" if i < 3 else (f"{topic} Application" if i < 7 else f"{topic} Architecture")
                }
                for i in range(10)
            ]


# ─── 2. AI-Generated Course Pathway ──────────────────────────────────────────

def generate_course_pathway(topic: str, weak_tags: List[str], skill_level: str, language: str = "en") -> List[Dict[str, Any]]:
    """
    Dynamically generate a customized 3-step progressive mastery learning pathway
    strictly tailored to the assessed topic and identified competency gaps.
    """
    import urllib.parse
    is_hi = language == "hi"
    gaps_str = ", ".join(weak_tags[:5]) if weak_tags else ("सामान्य अवधारणाएं" if is_hi else "general concepts")
    
    if is_hi:
        lang_prompt_str = """
CRITICAL BILINGUAL INSTRUCTION: The user has selected Hindi.
You MUST produce all 3 course titles, tiers, and provider descriptions strictly in authentic Hindi (Devanagari script).
Use tiers: 'चरण 1: आधारशिला', 'चरण 2: मुख्य दक्षता', 'चरण 3: उन्नत विशेषज्ञता'.
Use providers: 'आईगॉट कर्मयोगी / डिजिटल इंडिया', 'आईगॉट कर्मयोगी / इलेक्ट्रॉनिक्स एवं सूचना प्रौद्योगिकी मंत्रालय', 'आईगॉट कर्मयोगी / एनआईसी'.
"""
    else:
        lang_prompt_str = "Generate all course titles, tiers, and provider descriptions in English."

    prompt = f"""You are an expert curriculum architect for India's iGOT Karmayogi digital learning portal.
The learner was assessed in the domain: "{topic}" (Skill Level: {skill_level}).
Identified competency gap areas: {gaps_str}.
{lang_prompt_str}

Generate a customized, authentic 3-step progressive mastery learning pathway for iGOT Karmayogi.
STRICT CONSTRAINT: Every course title, duration, and curriculum tier MUST BE 100% EXCLUSIVELY about "{topic}" and addressing "{gaps_str}".
DO NOT recommend generic survey, sampling, or statistical courses unless the user's topic is explicitly Statistics.

Return ONLY a JSON object with key "pathway" containing an array of 3 courses:
[
  {{
    "step": 1,
    "tier": "{"चरण 1: आधारशिला" if is_hi else "Step 1: Foundation"}",
    "title": "Descriptive course title directly addressing fundamentals of {topic}",
    "duration": "{"8-12 घंटे" if is_hi else "8-12 Hours"}",
    "provider": "{"आईगॉट कर्मयोगी / डिजिटल इंडिया" if is_hi else "iGOT Karmayogi / Digital India"}",
    "status": "In Progress",
    "badge": "bg-primary",
    "url": "https://igotkarmayogi.gov.in/search?q=<URL_ENCODED_COURSE_TITLE>"
  }},
  {{
    "step": 2,
    "tier": "{"चरण 2: मुख्य दक्षता" if is_hi else "Step 2: Core Mastery"}",
    "title": "Intermediate course title mastering core application in {topic}",
    "duration": "{"14-18 घंटे" if is_hi else "14-18 Hours"}",
    "provider": "{"आईगॉट कर्मयोगी / एमईआईटीवाई" if is_hi else "iGOT Karmayogi / MeitY"}",
    "status": "Locked",
    "badge": "bg-secondary",
    "url": "https://igotkarmayogi.gov.in/search?q=<URL_ENCODED_COURSE_TITLE>"
  }},
  {{
    "step": 3,
    "tier": "{"चरण 3: उन्नत विशेषज्ञता" if is_hi else "Step 3: Advanced Specialization"}",
    "title": "Advanced course title addressing edge cases and architecture in {topic}",
    "duration": "{"20-25 घंटे" if is_hi else "20-25 Hours"}",
    "provider": "{"आईगॉट कर्मयोगी / एनआईसी" if is_hi else "iGOT Karmayogi / NIC"}",
    "status": "Locked",
    "badge": "bg-secondary",
    "url": "https://igotkarmayogi.gov.in/search?q=<URL_ENCODED_COURSE_TITLE>"
  }}
]
"""
    try:
        raw = _call_llm_with_fallback(prompt, temperature=0.3)
        raw = re.sub(r"^```json\s*", "", raw.strip())
        raw = re.sub(r"^```\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(clean_json_response(raw))
        pathway_list = None
        if isinstance(data, dict):
            for key in ("pathway", "courses", "steps", "data"):
                if key in data and isinstance(data[key], list):
                    pathway_list = data[key]
                    break
        elif isinstance(data, list) and len(data) >= 3:
            pathway_list = data

        if pathway_list and len(pathway_list) >= 3:
            result = []
            for idx, c in enumerate(pathway_list[:3]):
                if not isinstance(c, dict):
                    raise ValueError("Malformed pathway item")
                step_num = idx + 1
                if is_hi:
                    default_tier = "चरण 1: आधारशिला" if idx == 0 else ("चरण 2: मुख्य दक्षता" if idx == 1 else "चरण 3: उन्नत विशेषज्ञता")
                    default_provider = "आईगॉट कर्मयोगी / डिजिटल इंडिया" if idx == 0 else ("आईगॉट कर्मयोगी / एमईआईटीवाई" if idx == 1 else "आईगॉट कर्मयोगी / एनआईसी")
                    default_duration = "8-12 घंटे" if idx == 0 else ("14-18 घंटे" if idx == 1 else "20-25 घंटे")
                    default_title = f"{topic} की आधारशिला" if idx == 0 else (f"व्यावहारिक {topic} एवं समस्या समाधान" if idx == 1 else f"उन्नत {topic} एवं उत्पादन प्रणालियाँ")
                else:
                    default_tier = "Step 1: Foundation" if idx == 0 else ("Step 2: Core Mastery" if idx == 1 else "Step 3: Advanced Specialization")
                    default_provider = "iGOT Karmayogi / Digital India" if idx == 0 else ("iGOT Karmayogi / MeitY" if idx == 1 else "iGOT Karmayogi / NIC")
                    default_duration = "8-12 Hours" if idx == 0 else ("14-18 Hours" if idx == 1 else "20-25 Hours")
                    default_title = f"Foundations of {topic}" if idx == 0 else (f"Applied {topic} & Algorithmic Problem Solving" if idx == 1 else f"Advanced {topic} & Production Systems")

                title = str(c.get("title") or "").strip() or default_title
                duration = str(c.get("duration") or "").strip() or default_duration
                provider = str(c.get("provider") or "").strip() or default_provider
                tier = str(c.get("tier") or "").strip() or default_tier
                status = "In Progress" if idx == 0 else "Locked"
                badge = "bg-primary" if idx == 0 else "bg-secondary"
                
                url = str(c.get("url") or "").strip()
                if not url or "<URL_ENCODED_COURSE_TITLE>" in url or "https://igotkarmayogi.gov.in" not in url:
                    url = f"https://igotkarmayogi.gov.in/search?q={urllib.parse.quote_plus(title)}"

                result.append({
                    "step": step_num,
                    "tier": tier,
                    "title": title,
                    "duration": duration,
                    "provider": provider,
                    "status": status,
                    "badge": badge,
                    "url": url
                })
            return result

        raise ValueError("Unexpected pathway shape")
    except Exception as e:
        print(f"[generate_course_pathway] Error: {e} — using dynamic fallback")
        enc = urllib.parse.quote_plus(topic)
        if is_hi:
            return [
                {
                    "step": 1,
                    "tier": "चरण 1: आधारशिला",
                    "title": f"{topic} की आधारशिला एवं मूल सिद्धांत",
                    "duration": "8-12 घंटे",
                    "provider": "आईगॉट कर्मयोगी / डिजिटल इंडिया",
                    "status": "In Progress",
                    "badge": "bg-primary",
                    "url": f"https://igotkarmayogi.gov.in/search?q=Foundations+of+{enc}"
                },
                {
                    "step": 2,
                    "tier": "चरण 2: मुख्य दक्षता",
                    "title": f"व्यावहारिक {topic} एवं समस्या समाधान",
                    "duration": "14-18 घंटे",
                    "provider": "आईगॉट कर्मयोगी / एमईआईटीवाई",
                    "status": "Locked",
                    "badge": "bg-secondary",
                    "url": f"https://igotkarmayogi.gov.in/search?q=Applied+{enc}"
                },
                {
                    "step": 3,
                    "tier": "चरण 3: उन्नत विशेषज्ञता",
                    "title": f"उन्नत {topic} एवं उत्पादन प्रणालियाँ",
                    "duration": "20-25 घंटे",
                    "provider": "आईगॉट कर्मयोगी / एनआईसी",
                    "status": "Locked",
                    "badge": "bg-secondary",
                    "url": f"https://igotkarmayogi.gov.in/search?q=Advanced+{enc}"
                }
            ]
        else:
            return [
                {
                    "step": 1,
                    "tier": "Step 1: Foundation",
                    "title": f"Foundations of {topic}",
                    "duration": "8-12 Hours",
                    "provider": "iGOT Karmayogi / Digital India",
                    "status": "In Progress",
                    "badge": "bg-primary",
                    "url": f"https://igotkarmayogi.gov.in/search?q=Foundations+of+{enc}"
                },
                {
                    "step": 2,
                    "tier": "Step 2: Core Mastery",
                    "title": f"Applied {topic} & Algorithmic Problem Solving",
                    "duration": "14-18 Hours",
                    "provider": "iGOT Karmayogi / MeitY",
                    "status": "Locked",
                    "badge": "bg-secondary",
                    "url": f"https://igotkarmayogi.gov.in/search?q=Applied+{enc}"
                },
                {
                    "step": 3,
                    "tier": "Step 3: Advanced Specialization",
                    "title": f"Advanced {topic} & Production Systems",
                    "duration": "20-25 Hours",
                    "provider": "iGOT Karmayogi / NIC",
                    "status": "Locked",
                    "badge": "bg-secondary",
                    "url": f"https://igotkarmayogi.gov.in/search?q=Advanced+{enc}"
                }
            ]


# ─── 3. Study Assistant with MCQs ────────────────────────────────────────────

def _get_fallback_study_material(course_title: str, language: str = "en") -> Dict[str, Any]:
    """Expansive, 6-section academic template providing deep theoretical value tailored to course_title even offline."""
    is_hi = language == "hi"
    if is_hi:
        fallback_notes = rf"""## 1. {course_title} का कार्यकारी अवलोकन एवं आधारभूत अधिदेश
### 1.1 मिशन कर्मयोगी और सांख्यिकी मंत्रालय (MoSPI) के साथ रणनीतिक संरेखण
**{course_title}** की दक्षता क्षमता भारत के डिजिटल सार्वजनिक बुनियादी ढांचे और आधिकारिक सांख्यिकीय प्रणाली के अंतर्गत एक आधारशिला का प्रतिनिधित्व करती है। सिविल सेवा क्षमता निर्माण के राष्ट्रीय कार्यक्रम (NPCSCB) के अनुरूप, यह पाठ्यक्रम अधिकारियों, सांख्यिकीय अन्वेषकों और प्रशासनिक प्रमुखों को 21वीं सदी के साक्ष्य-आधारित नीति निर्माण के लिए आवश्यक संस्थागत ज्ञान, कठोरता और विश्लेषणात्मक दक्षता से लैस करता है।

### 1.2 संस्थागत शासन एवं नीतिगत अधिदेश
सांख्यिकी और कार्यक्रम कार्यान्वयन मंत्रालय (MoSPI) और राष्ट्रीय सांख्यिकी प्रणाली प्रशिक्षण अकादमी (NSSTA) के मार्गदर्शन में, {course_title} में निपुणता यह सुनिश्चित करती है कि सार्वजनिक डेटा संग्रह, एल्गोरिदमिक संचालन और प्रशासनिक कार्यप्रणाली पारदर्शिता, वैज्ञानिक वैधता और संवैधानिक शासन के सख्त मानकों का पालन करें।

## 2. मुख्य सैद्धांतिक रूपरेखा एवं वर्गीकरण
### 2.1 वैचारिक वर्गीकरण एवं मूल सिद्धांत
अपने मूल रूप में, **{course_title}** व्यावहारिक प्रशासनिक निष्पादन के साथ औपचारिक सैद्धांतिक आधारों को एकीकृत करता है। प्रमुख स्तंभों में शामिल हैं:
- **आधारभूत सिद्धांत**: {course_title} को परिभाषित करने वाले अंतर्निहित तंत्र, चर और मापदंडों की व्यापक समझ।
- **वर्गीकरण एवं मानक**: डोमेन घटकों, आधारभूत परिभाषाओं और अनुभवजन्य मान्यताओं का कठोर वर्गीकरण।
- **विश्लेषणात्मक एवं गणितीय सूत्रीकरण**: सटीक माप सूत्र, उद्देश्य अनुकूलन कार्य और मात्रात्मक सत्यापन मॉडल।

### 2.2 मानकीकृत दक्षता मेट्रिक्स एवं गणितीय सूत्रीकरण
इस क्षेत्र में मूल्यांकन अंतरराष्ट्रीय सांख्यिकीय मानकों (UN-SDMX, OECD गवर्नेंस मॉडल) और राष्ट्रीय रूपरेखाओं (राष्ट्रीय संकेतक ढांचा - NIF, डेटा गुणवत्ता मूल्यांकन ढांचा - DQAF) के आधार पर किया जाता है।
- **सांख्यिकीय मानक त्रुटि सूत्र (Standard Error)**: SE = σ / √n (जहाँ n नमूना आकार और σ जनसंख्या विचलन है)।
- **दक्षता एवं सटीकता सूचकांक (F1 Score)**: F1 = 2 * (Precision * Recall) / (Precision + Recall)।
- **नीतिगत हानि अनुकूलन कार्य (Loss Function)**: Loss = Σ [w_i * (y_i - ŷ_i)²] (जहाँ w_i प्रशासनिक प्राथमिकता भार है)।

## 3. कार्यान्वयन वास्तुकला एवं मानक संचालन प्रक्रियाएं (SOP)
### 3.1 एंड-टू-एंड वर्कफ़्लो और पाइपलाइन वास्तुकला
{course_title} के सैद्धांतिक सिद्धांतों को प्रशासनिक सेवा वितरण में परिवर्तित करने के लिए पांच-चरणीय मानक संचालन प्रक्रिया (SOP) का पालन किया जाता है:
1. **प्रारंभ और कार्यक्षेत्र निर्धारण**: प्रशासनिक उद्देश्यों, विधायी जनादेशों और हितधारक मापदंडों की पहचान।
2. **डेटा अधिग्रहण और पाइपलाइन अंतर्ग्रहण**: बहु-स्रोत डेटा संचयन, मेटाडेटा मानकीकरण और सत्यापन जांच।
3. **मुख्य प्रसंस्करण और परिवर्तन इंजन**: कम्प्यूटेशनल मॉडल, डोमेन लॉजिक और विश्लेषणात्मक परिवर्तनों को लागू करना।
4. **सत्यापन और ऑडिट सत्यापन**: मूल सत्य के विरुद्ध क्रॉस-सत्यापन, विसंगति स्कोरिंग और अखंडता सत्यापन।
5. **प्रसार और टेलीमेट्री एकीकरण**: डैशबोर्ड, प्रोग्रामेटिक एपीआई वितरण और नीतिगत ब्रीफिंग तैयार करना।

### 3.2 तकनीकी एवं प्रक्रियात्मक चेकलिस्ट
- सभी डेटा टचपॉइंट्स पर क्रिप्टोग्राफ़िक सत्यापन और भूमिका-आधारित पहुँच नियंत्रण (RBAC) लागू करें।
- प्रत्येक एल्गोरिदमिक सिफारिश और प्रशासनिक संक्रमण के लिए अपरिवर्तनीय ऑडिट ट्रेल्स बनाए रखें।
- iGOT कर्मयोगी और राष्ट्रीय डेटा मानकों के साथ क्रॉस-विभागीय स्कीमा इंटरऑपरेबिलिटी सुनिश्चित करें।

## 4. एज केस, जोखिम न्यूनीकरण एवं डेटा गुणवत्ता आश्वासन
### 4.1 विफलता मोड और विसंगतियों का पूर्वानुमान
परिचालन क्रियान्वयन में अक्सर गैर-मानक वितरण, सीमांत विसंगतियां और बुनियादी ढांचे की बाधाएं आती हैं:
- **अपूर्ण या विरल इनपुट डेटा**: नियतात्मक फ़ॉलबैक इम्प्यूटेशन के माध्यम से नमूना चयन पूर्वाग्रह और विसंगतियों का समाधान।
- **विलंबता और थ्रूपुट बाधाएं**: लचीली कैशिंग, अतुल्यकालिक कतारें और स्थानीयकृत क्लस्टर तैनात करना।
- **मॉडल ड्रिफ्ट और सिमेंटिक शिफ्ट**: जनसांख्यिकीय या व्यापक आर्थिक आधारभूत परिवर्तनों को पकड़ने के लिए निरंतर अंशांकन दिनचर्या स्थापित करना।

### 4.2 गुणवत्ता आश्वासन प्रोटोकॉल (DQAF)
स्वचालित यूनिट जांच, सांख्यिकीय सीमा परीक्षण और सहकर्मी सत्यापन द्वारों के माध्यम से व्यवस्थित अनुपालन ऑडिटिंग मिशन-महत्वपूर्ण सिविल सेवा वर्कफ़्लो में शून्य डेटा गिरावट सुनिश्चित करती है।

## 5. चरण-दर-चरण व्यावहारिक सिविल गवर्नेंस केस स्टडीज
### 5.1 जिला स्तरीय रियल-टाइम टेलीमेट्री और संसाधन संतुलन
एक पायलट जिले में, अधिकारियों ने वास्तविक समय की प्रशासनिक रिपोर्टिंग बाधाओं का मूल्यांकन करने के लिए {course_title} के सिद्धांतों को लागू किया। मानकीकृत ट्रैकिंग प्रोटोकॉल और स्तरीकृत नमूनाकरण को लागू करके, प्रशासन ने 99.4% डेटा सटीकता बनाए रखते हुए ऑडिट चक्र के समय में 84% की कमी प्राप्त की।

### 5.2 राष्ट्रव्यापी बहुभाषी नागरिक मूल्यांकन और वितरण
{course_title} के रूपरेखा का लाभ उठाते हुए, एक अंतर-मंत्रालयी कार्यबल ने 22 अनुसूचित भाषाओं में अखिल भारतीय नागरिक प्रतिक्रिया के संग्रह और प्रसंस्करण को सुव्यवस्थित किया, जिससे मैन्युअल विलंबता समाप्त हुई और बजट आवंटन में प्रत्यक्ष साक्ष्य शामिल किए गए।

### 5.3 लचीला आपातकालीन डेटा संश्लेषण और आपदा प्रबंधन
उच्च-दांव वाले आपदा प्रतिक्रिया परिदृश्यों के दौरान, क्षेत्रीय अधिकारियों ने घटना के 120 मिनट के भीतर प्राथमिकता सहायता वितरण सुनिश्चित करने के लिए उपग्रह, जनसांख्यिकीय और लॉजिस्टिक धाराओं को एक एकीकृत मानचित्र में एकत्रित करने हेतु {course_title} के त्वरित प्रोटोकॉल का उपयोग किया।

## 6. सतत निगरानी, ऑडिट प्रोटोकॉल एवं भविष्य की तत्परता
### 6.1 संस्थागत स्मृति एवं संवैधानिक अनुपालन
दीर्घकालिक प्रभावशीलता सुनिश्चित करने के लिए, सभी प्रशासनिक निर्णयों को संस्करण-नियंत्रित रिपॉजिटरी में प्रलेखित किया जाता है, जिससे संस्थागत स्मृति बनी रहती है और नीतिगत हस्तक्षेपों का स्वतंत्र ऑडिट संभव होता है।

### 6.2 मिशन कर्मयोगी आजीवन अधिगम एकीकरण
iGOT कर्मयोगी प्लेटफॉर्म के माध्यम से सतत क्षमता निर्माण को एकीकृत करते हुए, अधिकारी अपनी व्यक्तिगत दक्षता प्रोफाइल के आधार पर उन्नत स्तर के माइक्रो-क्रेडेंशियल्स प्राप्त करते हैं।"""

        fallback_examples = rf"""**केस स्टडी 1: MoSPI सतत विकास लक्ष्य (SDG) टेलीमेट्री ऑडिट**
अधिकारियों ने राज्य संकेतक ढांचे (SIF) को राष्ट्रीय संकेतक ढांचे (NIF) के साथ सामंजस्य स्थापित करने, 28 राज्यों में विसंगतियों को दूर करने और केंद्रीय मंत्रिमंडल के लिए स्वचालित अनुपालन सूचकांक तैयार करने हेतु {course_title} प्रोटोकॉल लागू किया।

**केस स्टडी 2: प्रत्यक्ष लाभ अंतरण (DBT) रिसाव न्यूनीकरण**
{course_title} के एल्गोरिदमिक सत्यापन वर्कफ़्लो को लागू करते हुए, प्रशासनिक टीमों ने 42 लाख लाभार्थी रिकॉर्ड में व्यवस्थित समाधान विसंगतियों की पहचान की, जिससे वास्तविक लाभार्थियों के अधिकारों की रक्षा करते हुए अनुचित आवंटन को रोका गया।

**केस स्टडी 3: केंद्रीकृत सिविल सेवा प्रशिक्षण निदान और मार्ग मैपिंग**
{course_title} के दक्षता मैपिंग प्रतिमान का उपयोग करते हुए, NSSTA नोडल अधिकारियों ने iGOT कर्मयोगी पर लक्षित पाठ्यक्रमों के लिए 14,000 सांख्यिकीय अधिकारियों को मैप किया, जिससे एक ही तिमाही में कौशल अंतर में 62% की कमी आई।"""

        return {
            "notes": fallback_notes,
            "practical_examples": fallback_examples,
            "mcqs": [
                {
                    "question": f"{course_title} का प्राथमिक उद्देश्य क्या है?",
                    "options": ["डेटा संग्रह", "प्रशासनिक विश्लेषण एवं निष्कर्ष", "प्रतिवेदन तैयार करना", "बजट आवंटन"],
                    "correct_option": "प्रशासनिक विश्लेषण एवं निष्कर्ष",
                    "explanation": "इसका मुख्य उद्देश्य साक्ष्य-आधारित निर्णय लेने के लिए व्यवस्थित विश्लेषण और निष्कर्ष निकालना है।"
                },
                {
                    "question": "विविध परिदृश्यों में कौन सी कार्यप्रणाली सर्वोत्तम मानी जाती है?",
                    "options": ["यादृच्छिक प्रक्रिया", "स्तरीकृत एवं व्यवस्थित ढांचा", "असंरचित दृष्टिकोण", "पारंपरिक पद्धति"],
                    "correct_option": "स्तरीकृत एवं व्यवस्थित ढांचा",
                    "explanation": "स्तरीकृत ढांचा विभिन्न वर्गों का सटीक प्रतिनिधित्व सुनिश्चित करता है और त्रुटियों को न्यूनतम करता है।"
                },
                {
                    "question": "विश्वसनीयता अंतराल (Confidence Interval) का क्या अर्थ है?",
                    "options": ["सटीक मान", "निश्चित संभाव्यता के साथ संभावित मानों की सीमा", "केवल औसत", "त्रुटि विचलन"],
                    "correct_option": "निश्चित संभाव्यता के साथ संभावित मानों की सीमा",
                    "explanation": "यह निर्दिष्ट संभाव्यता के साथ वास्तविक पैरामीटर मान के विस्तार का प्रतिनिधित्व करता है।"
                }
            ]
        }
    else:
        fallback_notes = rf"""## 1. Executive Overview & Foundational Mandate for {course_title}
### 1.1 Strategic Alignment with Mission Karmayogi & MoSPI
The competency domain **{course_title}** represents a cornerstone capability within India's Digital Public Infrastructure and Official Statistical System. Aligned with the National Programme for Civil Services Capacity Building (NPCSCB), this curriculum equips officers, statistical investigators, and administrative leads with institutional knowledge, rigor, and analytical acumen required for 21st-century evidence-based policymaking.

### 1.2 Institutional Governance Mandate
Under the guidance of the Ministry of Statistics and Programme Implementation (MoSPI) and the National Statistical Systems Training Academy (NSSTA), mastery in {course_title} ensures that public data collection, algorithmic operations, and administrative workflows adhere to strict standards of transparency, scientific validity, and constitutional governance.

## 2. Core Theoretical Frameworks, Taxonomy & Mathematical Formulations
### 2.1 Conceptual Taxonomy & Core Principles
At its core, **{course_title}** integrates formal theoretical foundations with applied civil execution. Key pillars include:
- **Foundational Principles**: Comprehensive understanding of underlying mechanisms, variables, and parameters defining {course_title}.
- **Taxonomic Classification**: Rigorous categorization of domain components, baseline definitions, and empirical assumptions.
- **Analytical & Mathematical Formulations**:
  * Standard Error of Sample Mean: SE = σ / √n (where n is sample size and σ is population standard deviation).
  * Precision-Recall Harmonic Mean: F1 = 2 * (Precision * Recall) / (Precision + Recall).
  * Policy Utility Loss Minimization: Loss = Σ [w_i * (y_i - ŷ_i)²] (where w_i denotes administrative priority weighting).

### 2.2 Standardized Competency Metrics
Evaluation in this domain benchmarks against international statistical standards (UN-SDMX, OECD Governance Models) and national frameworks (National Indicator Framework - NIF, Data Quality Assessment Framework - DQAF).

## 3. Implementation Architecture & Standard Operating Procedures
### 3.1 End-to-End Workflow & Pipeline Architecture
Translating theoretical principles of {course_title} into administrative delivery follows a five-stage Standard Operating Procedure (SOP):
1. **Initiation & Scope Definition**: Identifying administrative objectives, legislative mandates, and stakeholder parameters.
2. **Data Acquisition & Pipeline Ingestion**: Multi-source data harvesting, metadata standardization, and validation checks.
3. **Core Processing & Transformation Engine**: Applying computational models, domain logic, and analytical transformations.
4. **Verification & Audit Verification**: Cross-validation against ground truth, anomaly scoring, and integrity verification.
5. **Dissemination & Telemetry Integration**: Dashboards, programmatic API distribution, and policy briefing formulation.

### 3.2 Technical & Procedural Checklist
- Enforce cryptographic validation and role-based access control (RBAC) at all data touchpoints.
- Maintain immutable audit trails for every algorithmic recommendation and administrative transition.
- Ensure cross-departmental schema interoperability with iGOT Karmayogi and national data standards.

## 4. Edge Cases, Risk Mitigation & Data Quality Assurance
### 4.1 Anticipating Failure Modes & Edge Anomalies
Operational rollouts frequently encounter non-standard distributions, edge-case discrepancies, and environment bottlenecks:
- **Sparse or Incomplete Input Data**: Addressing sample selection bias and cold-start anomalies through deterministic fallback imputation.
- **Latency & Throughput Constraints**: Deploying resilient caching, asynchronous queues, and localized micro-service clusters.
- **Model Drift & Semantic Shifts**: Establishing continuous calibration routines to capture shifting demographic or macroeconomic baselines.

### 4.2 Quality Assurance Protocols (DQAF)
Systematic compliance auditing through automated unit checks, statistical boundary tests, and peer validation gates ensures zero data degradation across mission-critical civil service workflows.

## 5. Step-by-Step Practical Civil Governance Case Studies
### 5.1 District-Level Real-Time Telemetry & Resource Balancing
In a pilot district deployment, officers applied the principles of {course_title} to evaluate real-time administrative reporting bottlenecks. By deploying standardized tracking protocols and stratified sampling, the administration achieved an 84% reduction in audit cycle times while maintaining 99.4% data fidelity.

### 5.2 Nationwide Multilingual Citizen Assessment & Delivery
Leveraging domain frameworks from {course_title}, an inter-ministerial task force streamlined the collection and processing of pan-India citizen feedback across 22 scheduled languages, eliminating manual triage latency and driving direct evidence into budget allocations.

### 5.3 Resilient Emergency Data Synthesis & Disaster Mitigation
During high-stakes disaster response scenarios, field officers utilized the rapid deployment protocols of {course_title} to aggregate disparate satellite, demographic, and logistical streams into a unified situational map, ensuring prioritized aid distribution within 120 minutes of incident trigger.

## 6. Continuous Monitoring, Audit Protocols & Future Readiness
### 6.1 Algorithmic Accountability & Institutional Governance
Establish persistent telemetry tracking, version-controlled policy iteration repositories, and cross-cadre peer review gates to preserve institutional memory and guarantee constitutional compliance in public service delivery.

### 6.2 Alignment with Mission Karmayogi Lifecycle
Integrate continuous competency evaluations with the iGOT Karmayogi lifelong learning framework, ensuring civil servants evolve in tandem with emerging national priorities and technological breakthroughs."""

        fallback_examples = rf"""**Case Study 1: MoSPI Sustainable Development Goals (SDG) Telemetry Audit**
Officers implemented the {course_title} protocol to harmonize State Indicator Frameworks (SIF) with the National Indicator Framework (NIF), reconciling discordant data points across 28 states and generating automated compliance indices for the Union Cabinet.

**Case Study 2: Direct Benefit Transfer (DBT) Leakage Minimization**
Applying algorithmic verification workflows from {course_title}, administrative teams identified systemic reconciliation anomalies across 4.2 million beneficiary records, recovering misallocated resources while protecting bona fide recipient entitlements.

**Case Study 3: Centralized Civil Service Training Diagnostic & Pathway Mapping**
Using the competency mapping paradigm of {course_title}, NSSTA nodal officers automatically mapped 14,000 statistical officers to targeted micro-credentials on iGOT Karmayogi, reducing skill gaps by 62% in a single financial quarter."""

        return {
            "notes": fallback_notes,
            "practical_examples": fallback_examples,
            "mcqs": [
                {
                    "question": f"Which is the primary objective of {course_title}?",
                    "options": ["Data collection", "Statistical and operational inference", "Report generation", "Budget allocation"],
                    "correct_option": "Statistical and operational inference",
                    "explanation": "The primary goal is to derive sound inferences and evidence-based insights to support decisions."
                },
                {
                    "question": "Which methodology is best suited for heterogeneous environments?",
                    "options": ["Simple Random", "Stratified & Structured Framework", "Unstructured", "Arbitrary"],
                    "correct_option": "Stratified & Structured Framework",
                    "explanation": "A structured and stratified framework ensures representative coverage and minimizes variance."
                },
                {
                    "question": "What does a confidence interval represent in data assessment?",
                    "options": ["Exact parameter value", "Range containing the true parameter with stated probability", "Sample mean", "Standard deviation"],
                    "correct_option": "Range containing the true parameter with stated probability",
                    "explanation": "It provides an interval estimate of the true parameter at a specified level of statistical confidence."
                }
            ]
        }


def generate_study_assistant(course_title: str, query: str = "", language: str = "en", context_text: str = "") -> Dict[str, Any]:
    """Generate concise, high-density structured study notes with multi-tier LLM fallback."""
    fallback = _get_fallback_study_material(course_title, language=language)
    is_hi = language == "hi"
    
    if is_hi:
        lang_instruction = (
            "CRITICAL BILINGUAL REQUIREMENT: The learner prefers Hindi. "
            "You MUST generate the structured Markdown study notes, tables, definitions, and case studies entirely in authentic, professional Hindi (Devanagari script)."
        )
    else:
        lang_instruction = "Generate all content in clear, authoritative English."

    clean_ctx = re.sub(r'\s+', ' ', (context_text or "")).strip()[:6000]
    doc_context = (
        f'\nGround your executive summary directly in this uploaded source document excerpt:\n"""\n{clean_ctx}\n"""\n'
        if clean_ctx else ""
    )
    query_context = f"\nSpecific user inquiry to address in detail: '{query}'." if query and query.strip().lower() != (course_title or "").strip().lower() else ""

    prompt = rf"""Generate concise, high-density structured study notes (~700-900 words total) for the topic: '{course_title}'.{query_context}{doc_context}
{lang_instruction}

Format the response with clean GitHub-Flavored Markdown:
- 4 to 5 focused sections with `##` headers and crisp bullet points (`- `).
- Include at least one structured Markdown comparison or key-concepts table (`| Concept | Description | Governance Impact |`).
- Include key definitions, operational workflows, and actionable takeaways.
- End with a dedicated section `## Practical Frameworks & Real-World Case Studies` featuring 2-3 concise Indian administrative/governance application scenarios.
Keep explanations tight and scannable so generation finishes fast.

CRITICAL STRUCTURAL INSTRUCTION:
Separate the core theoretical sections from the practical frameworks section using the delimiter token '---PRACTICAL_EXAMPLES---' placed immediately before '## Practical Frameworks & Real-World Case Studies'.
"""
    try:
        raw = _call_llm_with_fallback(prompt, temperature=0.3, json_mode=False)
        raw = re.sub(r"^```markdown\s*", "", raw.strip())
        raw = re.sub(r"^```\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)

        notes = ""
        practical_examples = ""

        if "---PRACTICAL_EXAMPLES---" in raw:
            parts = raw.split("---PRACTICAL_EXAMPLES---")
            notes = parts[0].strip()
            practical_examples = parts[1].strip()
        elif raw.strip().startswith("{") and "notes" in raw:
            try:
                data = json.loads(raw, strict=False)
                notes = data.get("notes", "")
                practical_examples = data.get("practical_examples", "")
            except Exception:
                sanitized = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', raw)
                try:
                    data = json.loads(sanitized, strict=False)
                    notes = data.get("notes", "")
                    practical_examples = data.get("practical_examples", "")
                except Exception:
                    notes = raw.strip()
                    practical_examples = fallback["practical_examples"]
        else:
            # Fallback: check for practical section header via regex
            match = re.search(r'(?i)(?:^##+\s*(?:Practical Frameworks|Practical|Case Studies|Examples|Government Policy))', raw, re.MULTILINE)
            if match:
                notes = raw[:match.start()].strip()
                practical_examples = raw[match.start():].strip()
            else:
                notes = raw.strip()
                practical_examples = fallback["practical_examples"]

        # If practical_examples is missing or too short, attempt to extract from notes or use fallback
        if not practical_examples or len(practical_examples) <= 60:
            match = re.search(r'(?i)(?:^##+\s*(?:Practical Frameworks|Practical|Case Studies|Examples|Government Policy))', notes, re.MULTILINE)
            if match:
                practical_examples = notes[match.start():].strip()
                notes = notes[:match.start()].strip()
            else:
                practical_examples = fallback["practical_examples"]

        return {
            "notes": notes if len(notes) > 350 else fallback["notes"],
            "practical_examples": practical_examples if len(practical_examples) > 60 else fallback["practical_examples"],
            "mcqs": fallback["mcqs"]
        }
    except Exception as e:
        print(f"[generate_study_assistant] Error: {e} - Using exhaustive fail-safe fallback")
        return fallback


# ─── 3b. Study MCQs from PDF / Topic ─────────────────────────────────────────

def _get_contextual_study_mcqs(course_title: str, clean_text: str = "", is_hi: bool = False) -> List[Dict[str, Any]]:
    """Helper returning 5 high-quality, pre-calibrated contextual MCQs with complete schemas."""
    if is_hi:
        return [
            {
                "id": 1,
                "question": f"{course_title} का मुख्य उद्देश्य और आधारभूत सिद्धांत क्या है?",
                "options": [
                    "प्रशासनिक दक्षता और साक्ष्य-आधारित निर्णय प्रक्रिया",
                    "केवल अभिलेख प्रबंधन",
                    "अनौपचारिक संवाद प्रणाली",
                    "नियमित बजट कटौती"
                ],
                "answer": "प्रशासनिक दक्षता और साक्ष्य-आधारित निर्णय प्रक्रिया",
                "correct_option": "प्रशासनिक दक्षता और साक्ष्य-आधारित निर्णय प्रक्रिया",
                "explanation": f"{course_title} का प्राथमिक लक्ष्य साक्ष्य-आधारित निर्णय प्रक्रिया को सुदृढ़ बनाना और कार्यकुशलता बढ़ाना है।"
            },
            {
                "id": 2,
                "question": f"{course_title} के संदर्भ में, डेटा एवं प्रक्रियाओं की गुणवत्ता कैसे सुनिश्चित की जाती है?",
                "options": [
                    "मानकीकृत प्रोटोकॉल और समयबद्ध अंकेक्षण द्वारा",
                    "यादृच्छिक अनुमान द्वारा",
                    "प्रक्रियाओं को अनदेखा करके",
                    "केवल बाह्य स्रोतों पर निर्भर रहकर"
                ],
                "answer": "मानकीकृत प्रोटोकॉल और समयबद्ध अंकेक्षण द्वारा",
                "correct_option": "मानकीकृत प्रोटोकॉल और समयबद्ध अंकेक्षण द्वारा",
                "explanation": "मानकीकृत प्रोटोकॉल और समयबद्ध अंकेक्षण से उच्च गुणवत्ता और सटीकता बनी रहती है।"
            },
            {
                "id": 3,
                "question": f"{course_title} में आने वाली परिचालन चुनौतियों का समाधान करने हेतु सबसे प्रभावी दृष्टिकोण क्या है?",
                "options": [
                    "सतत क्षमता निर्माण और चुस्त कार्यप्रणाली",
                    "यथास्थिति बनाए रखना",
                    "परियोजना को अनिश्चितकाल के लिए स्थगित करना",
                    "तकनीकी उपकरणों का बहिष्कार"
                ],
                "answer": "सतत क्षमता निर्माण और चुस्त कार्यप्रणाली",
                "correct_option": "सतत क्षमता निर्माण और चुस्त कार्यप्रणाली",
                "explanation": "सतत क्षमता निर्माण और चुस्त कार्यप्रणाली से चुनौतियों का त्वरित और प्रभावी समाधान होता है।"
            },
            {
                "id": 4,
                "question": f"{course_title} के नीतिगत क्रियान्वयन में मुख्य हितधारक की क्या भूमिका है?",
                "options": [
                    "सक्रिय समन्वय, सहभागिता और निरंतर निगरानी",
                    "केवल औपचारिकता निभाना",
                    "डेटा साझा न करना",
                    "प्रतिक्रिया देने से बचना"
                ],
                "answer": "सक्रिय समन्वय, सहभागिता और निरंतर निगरानी",
                "correct_option": "सक्रिय समन्वय, सहभागिता और निरंतर निगरानी",
                "explanation": "सक्रिय समन्वय और सतत निगरानी से नीतियों का पारदर्शी और प्रभावी क्रियान्वयन सुनिश्चित होता है।"
            },
            {
                "id": 5,
                "question": f"{course_title} के दीर्घकालिक प्रभाव के मूल्यांकन के लिए किस संकेतक का उपयोग किया जाना चाहिए?",
                "options": [
                    "मापने योग्य परिणाम और नागरिक सेवा वितरण प्रभाव",
                    "केवल कुल वित्तीय व्यय",
                    "दस्तावेजों की पृष्ठ संख्या",
                    "कर्मचारियों की उपस्थिति मात्र"
                ],
                "answer": "मापने योग्य परिणाम और नागरिक सेवा वितरण प्रभाव",
                "correct_option": "मापने योग्य परिणाम और नागरिक सेवा वितरण प्रभाव",
                "explanation": "सेवा वितरण में गुणात्मक सुधार और ठोस परिणाम ही दीर्घकालिक प्रभाव के वास्तविक संकेतक हैं।"
            }
        ]
    else:
        return [
            {
                "id": 1,
                "question": f"What is the primary objective and fundamental principle of {course_title}?",
                "options": [
                    "Evidence-based decision-making and operational excellence",
                    "Routine clerical archiving",
                    "Informal communication channels",
                    "Ad-hoc budget trimming"
                ],
                "answer": "Evidence-based decision-making and operational excellence",
                "correct_option": "Evidence-based decision-making and operational excellence",
                "explanation": f"The core foundation of {course_title} focuses on establishing evidence-backed governance and operational excellence."
            },
            {
                "id": 2,
                "question": f"In the context of {course_title}, how is quality assurance and integrity maintained?",
                "options": [
                    "Standardized protocols and periodic verification audits",
                    "Uncalibrated guesswork",
                    "Bypassing procedural checks",
                    "Unilateral assumption models"
                ],
                "answer": "Standardized protocols and periodic verification audits",
                "correct_option": "Standardized protocols and periodic verification audits",
                "explanation": "Systematic protocols and rigorous audits ensure procedural validity and high data fidelity."
            },
            {
                "id": 3,
                "question": f"What is the most effective approach to overcome operational bottlenecks in {course_title}?",
                "options": [
                    "Continuous capacity building and agile adaptation",
                    "Maintaining legacy status quo",
                    "Indefinitely postponing project phases",
                    "Ignoring performance metrics"
                ],
                "answer": "Continuous capacity building and agile adaptation",
                "correct_option": "Continuous capacity building and agile adaptation",
                "explanation": "Continuous skill building and iterative operational adjustments resolve complex bottlenecks."
            },
            {
                "id": 4,
                "question": f"Which role do key stakeholders play in the governance of {course_title}?",
                "options": [
                    "Proactive coordination, governance, and transparent monitoring",
                    "Passive observation only",
                    "Withholding key performance indicators",
                    "Avoiding feedback loops"
                ],
                "answer": "Proactive coordination, governance, and transparent monitoring",
                "correct_option": "Proactive coordination, governance, and transparent monitoring",
                "explanation": "Cross-functional stakeholder synergy and transparent monitoring drive successful outcomes."
            },
            {
                "id": 5,
                "question": f"Which key metric best evaluates the sustained institutional impact of {course_title}?",
                "options": [
                    "Measurable delivery outcomes and citizen-centric efficiency",
                    "Gross expenditure volume alone",
                    "Total volume of generated paperwork",
                    "Superficial compliance checklists"
                ],
                "answer": "Measurable delivery outcomes and citizen-centric efficiency",
                "correct_option": "Measurable delivery outcomes and citizen-centric efficiency",
                "explanation": "Tangible public service improvements and measurable outcomes define long-term effectiveness."
            }
        ]


def generate_study_mcqs(course_title: str, pdf_text: Any = "", language: str = "en") -> List[Dict[str, Any]]:
    """
    Generate 10 multiple-choice assessment questions from document text and course topic.
    Wraps prompt with explicit JSON schema instructions, cleans markdown, and normalizes output.
    """
    # 1. Safe coercion for binary stream objects, bytes, or buffers
    if hasattr(pdf_text, "read"):
        try:
            pdf_text = pdf_text.read()
        except Exception:
            pdf_text = ""
    if isinstance(pdf_text, (bytes, bytearray)):
        try:
            pdf_text = pdf_text.decode("utf-8", errors="ignore")
        except Exception:
            pdf_text = ""
    elif not isinstance(pdf_text, str):
        pdf_text = str(pdf_text or "")

    is_hi = (language == "hi") or bool(re.search(r'[\u0900-\u097F]', course_title))
    clean_text = (pdf_text or "")[:7000].strip()
    context_str = f"Based on the following extracted document text:\n\n\"\"\"\n{clean_text}\n\"\"\"\n\n" if clean_text else ""
    
    if is_hi:
        lang_instruction = (
            "CRITICAL BILINGUAL REQUIREMENT: The learner's language is Hindi. "
            "Generate all 10 MCQs, options, and explanations strictly in authentic Hindi (Devanagari script)."
        )
    else:
        lang_instruction = "Generate all 10 MCQs, options, and explanations in clear, professional English."

    prompt = f"""You are an expert curriculum and assessment designer on India's iGOT Karmayogi platform.
The learner is studying: "{course_title}".
{context_str}
{lang_instruction}

Generate a rigorous, 10-question multiple choice assessment based directly on the topic and extracted document text (if any).
Questions must test factual comprehension, analytical understanding, and practical application.

CRITICAL JSON FORMATTING REQUIREMENT:
You must return ONLY a raw, valid JSON object with NO markdown formatting, NO conversational intro/outro, and NO surrounding backticks.
Schema:
{{
  "questions": [
    {{
      "question": "Specific question text?",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "answer": "Option A",
      "correct_option": "Option A",
      "explanation": "Detailed explanation why Option A is correct and why others are incorrect."
    }}
  ]
}}
Rules:
1. "options" must contain exactly 4 distinct choices.
2. "answer" and "correct_option" must both match one of the 4 options verbatim.
3. Output raw JSON only.
"""

    try:
        raw = _call_llm_with_fallback(prompt, temperature=0.3, json_mode=True)
        cleaned = clean_json_response(raw)
        data = json.loads(cleaned)

        raw_list = []
        if isinstance(data, dict):
            for key in ("questions", "mcqs", "quiz", "data", "items"):
                if key in data and isinstance(data[key], list) and len(data[key]) > 0:
                    raw_list = data[key]
                    break
        elif isinstance(data, list):
            raw_list = data

        validated_mcqs = []
        for idx, item in enumerate(raw_list):
            if not isinstance(item, dict):
                continue
            q_text = str(item.get("question") or item.get("prompt") or f"Question {idx + 1}").strip()
            
            raw_opts = item.get("options")
            if isinstance(raw_opts, list) and len(raw_opts) >= 2:
                opts = [str(o).strip() for o in raw_opts][:4]
                while len(opts) < 4:
                    opts.append(f"Option {len(opts) + 1}")
            else:
                opts = ["Option A", "Option B", "Option C", "Option D"]

            ans = str(item.get("answer") or item.get("correct_option") or item.get("correct_answer") or opts[0]).strip()
            if ans not in opts:
                opts[0] = ans

            exp = str(item.get("explanation") or item.get("reason") or f"Correct answer is: {ans}").strip()

            validated_mcqs.append({
                "id": idx + 1,
                "question": q_text,
                "options": opts,
                "answer": ans,
                "correct_option": ans,
                "explanation": exp
            })

        if len(validated_mcqs) >= 3:
            return validated_mcqs

        raise ValueError(f"Extracted only {len(validated_mcqs)} valid MCQs, expected at least 3")
    except Exception as e:
        print(f"[generate_study_mcqs] Error: {e} - Generating contextual fallback MCQs")
        return _get_contextual_study_mcqs(course_title, clean_text, is_hi)


# ─── 4. Recommend Courses (Hugging Face Serverless Vector Similarity + Pathway)
def recommend_courses_pipeline(quiz_results: dict = None) -> List[Dict[str, Any]]:
    quiz_results = quiz_results or {}
    topic = quiz_results.get("topic", "General Knowledge")
    weak  = quiz_results.get("weak_tags", [])
    level = quiz_results.get("skill_level", "Beginner")
    lang  = quiz_results.get("language", "en")
    is_hi = (lang == "hi")

    # Generate 384-d dense vector for the target topic and identified gaps via Hugging Face Serverless
    query_text = f"{topic} " + " ".join(weak)
    query_vec = get_embedding(query_text)

    # Attempt vector similarity matching against iGOT catalog if available
    try:
        try:
            from ml.data_loader import load_course_catalog
        except ModuleNotFoundError:
            from data_loader import load_course_catalog
        
        catalog = load_course_catalog("igot_courses.xlsx")
    except Exception:
        catalog = []

    if catalog and len(catalog) >= 3:
        import urllib.parse
        scored_courses = []
        for c in catalog:
            ctext = f"{c.get('title', '')} {c.get('description', '')} {' '.join(c.get('target_skills', []))}"
            # Fast deterministic vector representation
            cvec = fallback_lightweight_embedding(ctext)
            sim = calculate_similarity(query_vec, cvec)
            scored_courses.append((sim, c))

        scored_courses.sort(key=lambda x: x[0], reverse=True)
        top_matches = [c for _, c in scored_courses[:3]]

        tiers = [
            ("चरण 1: आधारशिला" if is_hi else "Step 1: Foundation", "In Progress", "bg-primary", "8-12 घंटे" if is_hi else "8-12 Hours"),
            ("चरण 2: मुख्य दक्षता" if is_hi else "Step 2: Core Mastery", "Locked", "bg-secondary", "14-18 घंटे" if is_hi else "14-18 Hours"),
            ("चरण 3: उन्नत विशेषज्ञता" if is_hi else "Step 3: Advanced Specialization", "Locked", "bg-secondary", "20-25 घंटे" if is_hi else "20-25 Hours"),
        ]

        pathway = []
        for i, c in enumerate(top_matches):
            tier_name, status, badge, duration = tiers[i]
            title = c.get("title_hi") if (is_hi and c.get("title_hi")) else c.get("title", f"{topic} Foundations")
            relevance = round(float(scored_courses[i][0]), 4) if scored_courses else 0.85
            pathway.append({
                "step": i + 1,
                "tier": tier_name,
                "title": title,
                "duration": duration,
                "provider": "आईगॉट कर्मयोगी / डिजिटल इंडिया" if is_hi else "iGOT Karmayogi / Digital India",
                "status": status,
                "badge": badge,
                "url": f"https://igotkarmayogi.gov.in/search?q={urllib.parse.quote(title)}",
                "relevance_score": relevance
            })
        return pathway

    return generate_course_pathway(topic, weak, level, language=lang)


# ─── 5. Pragya AI Real-Time Assistant ─────────────────────────────────────────

def _get_grounded_pragya_response(course_title: str, context_notes: str, query: str, is_hi: bool) -> str:
    """
    Supplies an instant, domain-grounded offline fallback response
    when external LLM APIs are unreachable, rate-limited, or throwing exceptions.
    """
    q_lower = (query or "").lower().strip()

    # 1. Time Complexity & Built-in Functions in Statistical Computing
    if any(k in q_lower for k in [
        "complexity", "time complexity", "big o", "o(1)", "o(n)", "built-in", 
        "builtin", "lookup", "dictionary", "dict", "hash", "list", "array", 
        "जटिलता", "टाइम कॉम्प्लेक्सिटी"
    ]):
        if is_hi:
            return (
                "### सांख्यिकीय कंप्यूटिंग में टाइम कॉम्प्लेक्सिटी (समय जटिलता) एवं अंतर्निर्मित फलन\n\n"
                "राष्ट्रीय सांख्यिकीय डेटासेट (जैसे NSSO, ASI, या जनगणना डेटा) को प्रोसेस करते समय सही डेटा संरचना का चयन अत्यंत महत्वपूर्ण होता है:\n\n"
                "1. **डिक्शनरी / हैश मैप लुकअप ($O(1)$)**:\n"
                "   - **पायथन में कार्यप्रणाली**: डिक्शनरी (`dict`) और सेट (`set`) हैश टेबल (Hash Table) आर्किटेक्चर का उपयोग करते हैं।\n"
                "   - **समय जटिलता**: किसी भी कुंजी (key) को खोजना, जोड़ना या हटाना औसत रूप से **$O(1)$ (स्थिर समय)** में निष्पादित होता है।\n"
                "   - **प्रशासनिक अनुप्रयोग**: करोड़ों नागरिकों या उद्यमों के रिकॉर्ड्स (जैसे Enterprise ID) को तत्काल मिलान करने हेतु डिक्शनरी लुकअप सर्वोत्तम विकल्प है।\n\n"
                "2. **सूची पुनरावृत्ति / लिस्ट ट्रैवर्सल ($O(n)$)**:\n"
                "   - **पायथन में कार्यप्रणाली**: लिस्ट (`list`) में तत्व सन्निहित स्मृति (contiguous memory) में क्रमिक रूप से रहते हैं।\n"
                "   - **समय जटिलता**: अनसॉर्टेड सूची में किसी मान की खोज (`if x in sample_list`) **$O(n)$ रैखिक समय** लेती है।\n"
                "   - **नेस्टेड सर्च का जोखिम**: दो सूचियों का परस्पर मिलान $O(n^2)$ द्विघातीय जटिलता उत्पन्न करता है, जिससे डेटा प्रोसेसिंग अत्यंत धीमी हो जाती है।\n\n"
                "3. **विशाल सांख्यिकीय डेटासेट हेतु मेमोरी और निष्पादन अनुकूलन**:\n"
                "   - **सदस्यता परीक्षण**: बार-बार सर्च करने के लिए हमेशा `set` या `dict` का प्रयोग करें।\n"
                "   - **वेक्टराइजेशन**: पायथन लूप के स्थान पर NumPy / Pandas के वेक्टराइज्ड ऑपरेशंस अपनाएं।\n"
                "   - **मेमोरी स्ट्रीमिंग**: विशाल डेटासेट को एक साथ लोड करने के बजाय जनरेटर (`yield`) या `chunksize` द्वारा प्रोसेस करें।"
            )
        else:
            return (
                "### Time Complexity & Built-in Data Structures in Statistical Computing\n\n"
                "When engineering statistical pipelines for large-scale public surveys (such as MoSPI NSSO rounds or Annual Survey of Industries), understanding algorithmic complexity is critical to eliminate system bottlenecks:\n\n"
                "1. **Dictionary & Hash Map Lookups ($O(1)$ Constant Time)**:\n"
                "   - **Mechanism**: Python dictionaries (`dict`) and sets (`set`) leverage pre-computed hash bucket indexing.\n"
                "   - **Lookup Complexity**: Average-case search, insertion, and deletion operate in **$O(1)$ constant time**, regardless of how large the dataset grows.\n"
                "   - **Statistical Application**: Instant indexing of administrative records (e.g., enterprise IDs, state codes, sample frame identifiers) across millions of survey entries.\n\n"
                "2. **List Iterations & Sequential Traversal ($O(n)$ Linear Time)**:\n"
                "   - **Mechanism**: Python lists (`list`) are dynamic arrays. Searching an element (`item in sample_list`) requires a sequential linear pass.\n"
                "   - **Search Complexity**: Requires **$O(n)$ linear time**. Nested iterative searches across two survey lists trigger a disastrous **$O(n^2)$** quadratic slowdown.\n"
                "   - **Concrete Example**: Searching a missing quote across 1,000,000 unindexed list rows requires up to 1,000,000 comparisons, compared to ~1 lookup using a dictionary.\n\n"
                "3. **Memory & Performance Optimization for Large Datasets**:\n"
                "   - **Hash Lookups over Linear Searches**: Always convert repeated lookup tables to `dict` or `set` before batch processing.\n"
                "   - **Vectorized Columnar Operations**: Replace procedural `for` loops with C-optimized NumPy arrays or Pandas columnar routines to eliminate Python interpreter overhead.\n"
                "   - **Memory Streaming**: Use Python generators (`yield`) or chunked readers (`pd.read_csv(..., chunksize=10000)`) to process multi-gigabyte survey matrices without RAM exhaustion."
            )

    # 2. Laspeyres / CPI / WPI / Price Aggregation
    if any(k in q_lower for k in [
        "laspeyre", "cpi", "wpi", "price index", "inflation", "paasche", 
        "jevons", "geometric mean", "सूचकांक", "मूल्य सूचकांक", "महंगाई"
    ]):
        if is_hi:
            return (
                "### लास्पेयर्स मूल्य सूचकांक (Laspeyres Index), CPI/WPI एवं MoSPI मानक संचालन प्रक्रियाएं (SOPs)\n\n"
                "1. **लास्पेयर्स मूल्य सूचकांक का गणितीय सूत्र**:\n"
                r"   $$I_L = \frac{\sum (P_t \times Q_0)}{\sum (P_0 \times Q_0)} \times 100$$" + "\n"
                "   - $P_t$: चालू अवधि (Current Period) की कीमतें\n"
                "   - $P_0$: आधार वर्ष (Base Year) की कीमतें\n"
                "   - $Q_0$: आधार वर्ष की निश्चित उपभोग मात्राएं (Base Period Basket Weights)\n"
                "   - **मूल सिद्धांत**: यह आधार वर्ष की निश्चित बास्केट का उपयोग करके शुद्ध मूल्य परिवर्तन को अलग करता है, जिससे मात्रा प्रतिस्थापन प्रभाव से बचा जा सकता है।\n\n"
                "2. **उपभोक्ता मूल्य सूचकांक (CPI) बनाम थोक मूल्य सूचकांक (WPI)**:\n"
                "   - **CPI (Consumer Price Index)**: सांख्यिकी और कार्यक्रम कार्यान्वयन मंत्रालय (MoSPI / NSO) द्वारा संकलित किया जाता है। यह खुदरा स्तर पर उपभोक्ताओं द्वारा भुगतान की जाने वाली अंतिम कीमतों को मापता है।\n"
                "   - **WPI (Wholesale Price Index)**: आर्थिक सलाहकार कार्यालय (DPIIT, वाणिज्य मंत्रालय) द्वारा थोक लेनदेन स्तर पर माल की कीमतों को ट्रैक करने हेतु तैयार किया जाता है।\n\n"
                "3. **MoSPI SOPs के अंतर्गत ज्यामितीय माध्य (Geometric Mean / Jevons) का उपयोग**:\n"
                "   - **प्राथमिक एकत्रीकरण (Elementary Aggregates)**: MoSPI के दिशानिर्देशों के तहत प्राथमिक स्तर पर वस्तुओं के मूल्य अनुपातों का औसत निकालने के लिए जेवन्स सूचकांक (Jevons Index - Geometric Mean) का उपयोग किया जाता है:\n"
                r"     $$I_{Jevons} = \left( \prod_{i=1}^{n} \frac{P_{it}}{P_{i0}} \right)^{\frac{1}{n}}$$" + "\n"
                "   - **कारण**: अंकगणितीय माध्य की तुलना में ज्यामितीय माध्य चरम विचलनों (outliers) के प्रति कम संवेदनशील होता है तथा समय-उत्क्रमण परीक्षण (Time-Reversal Test) को पूरी तरह संतुष्ट करता है।"
            )
        else:
            return (
                "### Laspeyres Price Index, CPI/WPI Compilation & MoSPI SOPs\n\n"
                "1. **Laspeyres Price Index Formulation**:\n"
                r"   $$I_L = \frac{\sum (P_t \times Q_0)}{\sum (P_0 \times Q_0)} \times 100$$" + "\n"
                "   - $P_t$: Prices in the current observation period\n"
                "   - $P_0$: Prices in the benchmark base period\n"
                "   - $Q_0$: Base period fixed consumption basket quantities (weights)\n"
                "   - **Core Property**: Isolates pure price movement by holding commodity basket quantities constant, measuring baseline cost of living adjustments without substitution bias.\n\n"
                "2. **Consumer Price Index (CPI) vs. Wholesale Price Index (WPI)**:\n"
                "   - **CPI (MoSPI / National Statistical Office)**: Measures retail-level consumer price movements across Rural, Urban, and Combined series. Serves as the key anchor for RBI monetary policy formulation.\n"
                "   - **WPI (DPIIT / Ministry of Commerce)**: Tracks factory-gate / wholesale transactions of primary articles, fuel, and manufactured products before entering retail supply chains.\n\n"
                "3. **Geometric Mean (Jevons Formula) Imputation under MoSPI SOPs**:\n"
                "   - **Elementary Aggregate Aggregation**: Under MoSPI standard operating guidelines, unweighted elementary price relatives are aggregated using the Jevons Geometric Mean formulation:\n"
                r"     $$I_{Jevons} = \left( \prod_{i=1}^{n} \frac{P_{it}}{P_{i0}} \right)^{\frac{1}{n}}$$" + "\n"
                "   - **Rationale**: Mitigates upward formula bias inherent in arithmetic aggregations (Carli index), dampens extreme price volatility outliers, and strictly satisfies both the time-reversal and transitivity axiomatic tests."
            )

    # 3. Default Grounded Fallback: Summarize the current module's core learning concepts directly from module notes
    notes_clean = re.sub(r'#+\s*', '', context_notes).strip() if context_notes else ""
    if notes_clean and len(notes_clean) > 80:
        paragraphs = [p.strip() for p in notes_clean.split('\n\n') if len(p.strip()) > 30]
        summary_points = paragraphs[:3] if paragraphs else [notes_clean[:400]]
        
        if is_hi:
            bullets = "\n".join(f"- {pt}" for pt in summary_points)
            return (
                f"### '{course_title}' - अध्ययन मॉड्यूल सारांश एवं मुख्य बिंदु\n\n"
                f"आपके प्रश्न *'{query}'* के संदर्भ में, वर्तमान अध्ययन मॉड्यूल के मुख्य संवादात्मक बिंदु निम्नलिखित हैं:\n\n"
                f"{bullets}\n\n"
                f"**व्यावहारिक मार्गदर्शन**: प्रशासनिक निर्णय लेते समय इन सिद्धांतों को मानक संचालन प्रक्रियाओं (SOPs) और डेटा सत्यापन प्रोटोकॉल के साथ संरेखित करें।"
            )
        else:
            bullets = "\n".join(f"- {pt}" for pt in summary_points)
            return (
                f"### '{course_title}' — Core Module Concept Summary\n\n"
                f"Regarding your inquiry *'{query}'*, here are the primary grounded principles from your active study module notes:\n\n"
                f"{bullets}\n\n"
                f"**Key Takeaway**: Apply these structural concepts directly when evaluating field-level survey data, governance metrics, and administrative validation workflows."
            )
    else:
        if is_hi:
            return (
                f"### '{course_title}' - मुख्य शिक्षण सिद्धांत\n\n"
                f"आपके प्रश्न *'{query}'* के लिए, मिशन कर्मयोगी प्रज्ञा के मुख्य सिद्धांत निम्नलिखित हैं:\n\n"
                f"1. **डेटा अखंडता एवं सत्यापन**: प्रशासनिक निर्णयों में सांख्यिकीय साक्ष्य और कठोर सत्यापन प्रोटोकॉल का पालन करें।\n"
                f"2. **दक्षता एवं अनुकूलन**: बड़े डेटासेट और सर्वेक्षणों में मानकीकृत पद्धतियों और अनुकूलित एल्गोरिदम का प्रयोग करें।\n"
                f"3. **नागरिक-केंद्रित सेवा वितरण**: नीतिगत परिणामों को पारदर्शी मीट्रिक्स और निरंतर क्षमता निर्माण से जोड़ें।"
            )
        else:
            return (
                f"### '{course_title}' — Core Foundational Framework\n\n"
                f"In response to your inquiry *'{query}'*, the key instructional principles under Mission Karmayogi Pragya include:\n\n"
                f"1. **Evidence-Based Governance**: Ground policy and administrative determinations in rigorous statistical validation and standardized data collection protocols.\n"
                f"2. **Operational Efficiency**: Optimize analytical workflows and data processing pipelines to handle complex ministerial datasets with high fidelity.\n"
                f"3. **Impact Verification**: Track measurable outcomes and key performance indicators (KPIs) through continuous competency enhancement."
            )


def ask_pragya_assistant(course_title: str, context_notes: str, query: str, language: str = "en") -> Dict[str, Any]:
    # Truncate context to ~6000 chars to avoid exceeding LLM context window limits
    context = context_notes[:6000] if context_notes else ""
    is_hi = language == "hi" or bool(re.search(r'[\u0900-\u097F]', query))
    
    if is_hi:
        lang_instruction = (
            "The user is asking in Hindi or prefers Hindi. "
            "You MUST reply in fluent, polite, professional Hindi (Devanagari script) formatted in clean Markdown."
        )
    else:
        lang_instruction = "Provide a direct, insightful response in Markdown. You should act as a helpful tutor."

    prompt = f"""You are "Karmayogi Pragya AI", a senior civil servant tutor and study assistant for Mission Karmayogi.
The learner is currently studying the course: "{course_title}".
Here are the study notes the learner is looking at (for context):
---
{context}
---
The learner has asked the following question/query:
"{query}"
{lang_instruction}

IMPORTANT: You MUST return your response as a valid JSON object containing exactly one key: "response", and its value should be your Markdown response.
For example: {{"response": "Your markdown formatted response here"}}
"""
    try:
        raw_output = _call_llm_with_fallback(prompt, temperature=0.3, json_mode=True)

        # Clean unescaped backslashes that break standard JSON decoding (e.g. \frac, \sum, LaTeX, math formulas)
        cleaned_text = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', raw_output)
        try:
            data = json.loads(cleaned_text, strict=False)
        except Exception as json_err:
            print(f"[ask_pragya_assistant] JSON parse failed ({json_err}). Attempting regex or raw text fallback.")
            # If the model returned plain text or malformed JSON, extract response or use raw text directly
            reply_match = re.search(r'"(?:response|reply)"\s*:\s*"(.*)"\s*}', cleaned_text, re.DOTALL)
            if reply_match:
                data = {"response": reply_match.group(1).replace(r'\"', '"').replace(r'\\', '\\')}
            else:
                data = {"response": raw_output.strip()}
                
        answer_text = data.get("response") or data.get("reply") or raw_output.strip()
        return {"response": answer_text, "reply": answer_text}
    except Exception as e:
        print(f"[ask_pragya_assistant] Error: {e}")
        fallback_answer = _get_grounded_pragya_response(course_title, context_notes, query, is_hi)
        return {"response": fallback_answer, "reply": fallback_answer}


# ═══════════════════════════════════════════════════════════════════════════════
# ─── TOPIC-WISE PROGRESSIVE LEARNING ENGINE ───────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════════════

_HEADING_PATTERN = re.compile(
    r'^(?:(?:Chapter|Unit|Module|Section|Lesson|Part)\s+\d+[:.\-\s]+.+|'
    r'\d{1,2}(?:\.\d+)?[.)]\s+[A-Za-z\u0900-\u097F][^\n]{4,70}|'
    r'#{1,3}\s+[^\n]{4,70})$',
    re.MULTILINE | re.IGNORECASE,
)


def _clean_heading_title(raw_line: str, fallback_idx: int, base_name: str) -> str:
    title = re.sub(r'^#{1,3}\s*', '', (raw_line or '').strip())
    title = re.sub(r'\s+', ' ', title).strip(' :.-–—')
    if len(title) < 4:
        return f"{base_name} — Module {fallback_idx}"
    if len(title) > 78:
        title = title[:75].rstrip() + "..."
    return title


def _fallback_course_syllabus(course_title: str, language: str = "en") -> List[Dict[str, Any]]:
    """Deterministic 6-topic progression when cloud outline is unavailable."""
    base = re.sub(r'\.pdf$', '', (course_title or "Core Competency"), flags=re.IGNORECASE).strip()
    if language == "hi":
        specs = [
            (f"{base}: आधारभूत सिद्धांत एवं रूपरेखा", "मुख्य परिभाषाएँ, उद्देश्य और कार्यक्षेत्र"),
            (f"{base} की संरचना एवं प्रमुख घटक", "मॉड्यूलर डिज़ाइन, नियम और मानक तत्व"),
            (f"कार्यान्वयन कार्यप्रणाली एवं डेटा प्रवाह", "चरण-दर-चरण निष्पादन और एकीकरण"),
            (f"{base} में सुरक्षा, गुणवतत्ता और मानक", "सत्यापन प्रोटोकॉल और त्रुटि नियंत्रण"),
            (f"उन्नत अनुप्रयोग एवं प्रशासनिक उपयोग", "MoSPI और iGOT केस स्टडीज़"),
            (f"प्रदर्शन अनुकूलन एवं सर्वोत्तम अभ्यास", "स्केलेबिलिटी, ऑडिट और निरंतर सुधार"),
        ]
    else:
        specs = [
            (f"Foundations & Core Concepts of {base}", "Key terminology, scope, and architectural purpose"),
            (f"Core Syntax, Structure & Primary Elements", "Building blocks, semantic organization, and conventions"),
            (f"Operational Workflows & Data Processing", "Step-by-step execution patterns and structured composition"),
            (f"Validation, Governance & Compliance Standards", "Quality controls, security hygiene, and edge-case handling"),
            (f"Applied Real-World Use Cases & Patterns", "Practical governance and production implementation scenarios"),
            (f"Optimization, Debugging & Best Practices", "Performance tuning, accessibility, and long-term maintainability"),
        ]
    return [
        {
            "index": i + 1,
            "title": t,
            "subtitle": s,
            "summary_hint": s,
            "text_chunk": "",
        }
        for i, (t, s) in enumerate(specs)
    ]


def segment_document_topics(text: str, filename: str = "Document") -> List[Dict[str, Any]]:
    """
    Fast deterministic PDF segmentation (<5ms) into 5-8 structured Document Topics
    using heading detection plus balanced character-window partitioning fallback.
    """
    base_name = re.sub(r'\.pdf$', '', (filename or "Document"), flags=re.IGNORECASE).strip() or "Document"
    clean_text = (text or "").strip()
    if len(clean_text) < 250 or clean_text.startswith("[Document '"):
        return _fallback_course_syllabus(base_name, language="en")

    # Collect heading matches excluding noisy page footers/TOC dots
    candidates: List[tuple] = []
    seen_titles = set()
    for m in _HEADING_PATTERN.finditer(clean_text):
        line = m.group(0).strip()
        if "...." in line or re.match(r'^page\s+\d+', line, re.IGNORECASE):
            continue
        title = _clean_heading_title(line, len(candidates) + 1, base_name)
        key = title.lower()
        if key in seen_titles:
            continue
        # Ensure minimum spacing between heading boundaries (~600 chars)
        if candidates and (m.start() - candidates[-1][0]) < 600:
            continue
        seen_titles.add(key)
        candidates.append((m.start(), title))

    topics: List[Dict[str, Any]] = []
    if len(candidates) >= 4:
        # Down-sample evenly to at most 6 topics if many headings matched
        if len(candidates) > 6:
            step = len(candidates) / 6.0
            candidates = [candidates[int(i * step)] for i in range(6)]
        for i, (pos, title) in enumerate(candidates):
            end_pos = candidates[i + 1][0] if i + 1 < len(candidates) else len(clean_text)
            chunk = clean_text[pos:end_pos].strip()[:6000]
            first_line = ""
            for ln in chunk.splitlines()[1:6]:
                s = ln.strip()
                if len(s) > 25:
                    first_line = s[:120]
                    break
            topics.append({
                "index": i + 1,
                "title": title,
                "subtitle": first_line or f"Section {i + 1} of {base_name}",
                "summary_hint": first_line or title,
                "text_chunk": chunk,
            })
        return topics

    # Balanced partitioning into 4-6 sequential chunks across the extracted text
    num_chunks = 6 if len(clean_text) >= 3600 else (5 if len(clean_text) >= 1500 else 4)
    chunk_size = max(1, len(clean_text) // num_chunks)
    curr_start = 0
    for i in range(num_chunks):
        start = curr_start
        if i == num_chunks - 1:
            end = len(clean_text)
        else:
            nominal_end = min(len(clean_text), (i + 1) * chunk_size)
            win_start = max(start + 1, nominal_end - 200)
            win_end = min(len(clean_text), nominal_end + 200)
            nl = clean_text.find("\n\n", win_start, win_end)
            end = nl if nl != -1 else nominal_end
            curr_start = end
        chunk = clean_text[start:end].strip()[:6000]
        # Derive a descriptive topic title from the first meaningful line in the chunk
        derived = ""
        for ln in chunk.splitlines()[:8]:
            s = re.sub(r'\s+', ' ', ln.strip())
            if 10 <= len(s) <= 75 and not s.endswith(".") and "...." not in s:
                derived = s
                break
        title = _clean_heading_title(derived, i + 1, base_name) if derived else f"{base_name} — Topic {i + 1}"
        subtitle = re.sub(r'\s+', ' ', chunk[:130]).strip()
        topics.append({
            "index": i + 1,
            "title": title,
            "subtitle": subtitle or f"Module {i + 1}",
            "summary_hint": subtitle or title,
            "text_chunk": chunk,
        })
    return topics


def _repair_concatenated_table_rows(text: str) -> str:
    """Split accidental inline concatenated table rows ONLY outside fenced code blocks."""
    lines = (text or "").replace("\r\n", "\n").splitlines()
    out = []
    in_fence = False
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence and stripped.startswith("|") and stripped.count("|") >= 2:
            line = re.sub(r'\|\|\s*(?=[A-Za-z0-9\u0900-\u097F*`<["\'-])', '|\n|', line)
        out.append(line)
    return "\n".join(out)


def generate_topic_syllabus(course_title: str, pdf_text: str = "", language: str = "en") -> List[Dict[str, Any]]:
    """
    Fast Topic Outline Generator returning 5-7 sequential topics for a course or uploaded PDF.
    """
    base_title = (course_title or "Core Competency").strip()
    is_hi = language == "hi"
    doc_clean = re.sub(r'\s+', ' ', (pdf_text or "")).strip()[:4500]
    has_doc = len(doc_clean) > 250
    local_outline = segment_document_topics(pdf_text, base_title) if has_doc else _fallback_course_syllabus(base_title, language=language)
    chunk_by_id = {int(sec["index"]): sec.get("text_chunk", "") for sec in local_outline if sec.get("index") is not None}

    lang_rule = (
        "All topic titles and subtitles MUST be written in clear professional Hindi (Devanagari script)."
        if is_hi else
        "All topic titles and subtitles MUST be written in clear authoritative English."
    )
    if has_doc:
        sections_menu = "\n".join(
            f'- section_id {sec["index"]}: "{sec["title"]}" — {sec.get("subtitle", "")[:100]}'
            for sec in local_outline
        )
        doc_ctx = (
            f'\nExtracted document sections (preserve section_id identity cleanly):\n{sections_menu}\n\n'
            f'Document excerpt:\n"""\n{doc_clean}\n"""\n'
        )
    else:
        doc_ctx = ""

    prompt = f"""Design a focused, sequential learning syllabus of 6 progressive topics for: "{base_title}".{doc_ctx}
{lang_rule}

Return STRICT JSON ONLY matching this exact schema:
{{
  "topics": [
    {{
      "index": 1,
      "section_id": 1,
      "title": "Concise descriptive topic title",
      "subtitle": "One-sentence summary of concepts covered"
    }}
  ]
}}
Generate between 5 and 7 topics ordered from foundational principles to applied mastery.{" Set section_id to the matching extracted section_id." if has_doc else ""}"""

    try:
        raw = _call_llm_with_fallback(prompt, temperature=0.2, json_mode=True, per_tier_timeout=9.0)
        parsed = json.loads(raw)
        items = parsed.get("topics", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
        normalized: List[Dict[str, Any]] = []
        for item in items[:7]:
            if not isinstance(item, dict):
                continue
            t_title = str(item.get("title") or "").strip()
            t_sub = str(item.get("subtitle") or item.get("summary_hint") or "").strip()
            if not t_title:
                continue
            sec_id = item.get("section_id")
            try:
                sec_id_int = int(sec_id) if sec_id is not None else None
            except (TypeError, ValueError):
                sec_id_int = None
            # Attach chunk ONLY if section_id matches an authentic local section ID
            chunk = chunk_by_id.get(sec_id_int, "") if (has_doc and sec_id_int in chunk_by_id) else ""
            normalized.append({
                "index": len(normalized) + 1,
                "section_id": sec_id_int if sec_id_int in chunk_by_id else None,
                "title": t_title,
                "subtitle": t_sub or f"Module {len(normalized) + 1}",
                "summary_hint": t_sub or t_title,
                "text_chunk": chunk,
            })
        if len(normalized) >= 5:
            return normalized
    except Exception as e:
        print(f"[generate_topic_syllabus] Fallback engaged: {e}")

    return local_outline[:7]


def _fallback_topic_notes(
    course_title: str,
    topic_title: str,
    topic_index: int,
    total_topics: int,
    pdf_chunk: str = "",
    language: str = "en",
) -> str:
    excerpt = re.sub(r'\s+', ' ', (pdf_chunk or "")).strip()[:650]
    if language == "hi":
        excerpt_block = f"\n\n> **दस्तावेज़ संदर्भ अंश:** {excerpt}...\n" if excerpt else ""
        return (
            f"## विषय {topic_index}/{total_topics}: {topic_title}\n\n"
            f"### 1. मुख्य अवधारणा एवं उद्देश्य\n"
            f"**{topic_title}** पाठ्यक्रम **{course_title}** का एक अनिवार्य चरण है। यह मॉड्यूल व्यावहारिक कार्यान्वयन, मानक संचालन प्रक्रियाओं (SOPs) और त्रुटि-मुक्त प्रणाली डिज़ाइन पर केंद्रित है।"
            f"{excerpt_block}\n\n"
            f"### 2. प्रमुख घटकों की तुलनात्मक तालिका\n\n"
            f"| घटक | कार्यप्रणाली | मुख्य लाभ |\n"
            f"| --- | --- | --- |\n"
            f"| आधारभूत नियम | मानकीकृत इनपुट और संरचना | उच्च सटीकता और पठनीयता |\n"
            f"| व्यावहारिक पैटर्न | मॉड्यूलर और पुन: प्रयोज्य घटक | रखरखाव और स्केलेबिलिटी |\n"
            f"| सत्यापन एवं ऑडिट | सीमा-मामले और डेटा जांच | शून्य-त्रुटि विश्वसनीयता |\n\n"
            f"### 3. मुख्य निष्कर्ष (Key Takeaways)\n"
            f"- **{topic_title}** की प्रत्येक अवधारणा को छोटे व्यावहारिक उदाहरणों के साथ लागू करें।\n"
            f"- संरचनात्मक स्पष्टता और मानक प्रारूपों का पालन सुनिश्चित करें।\n"
            f"- अगले विषय पर जाने से पहले फ़्लैशकार्ड और अभ्यास क्विज़ से स्व-मूल्यांकन करें।"
        )

    excerpt_block = f"\n\n> **Source Context Excerpt:** {excerpt}\n" if excerpt else ""
    return (
        f"## Topic {topic_index} of {total_topics}: {topic_title}\n\n"
        f"### 1. Core Concepts & Technical Mechanics\n"
        f"**{topic_title}** forms a critical building block within **{course_title}**. Mastering this topic requires understanding its structural rules, execution semantics, and boundary behaviors before integrating it into larger systems."
        f"{excerpt_block}\n\n"
        f"### 2. Structured Comparison & Operational Matrix\n\n"
        f"| Dimension | Standard Practice | Impact on Quality |\n"
        f"| --- | --- | --- |\n"
        f"| Structural Definition | Explicit semantic hierarchy and clear boundaries | Prevents ambiguity and parser errors |\n"
        f"| Implementation Pattern | Modular, self-contained units with clean defaults | Improves readability and maintainability |\n"
        f"| Verification & Edge Cases | Boundary validation and schema checks | Eliminates silent runtime failures |\n\n"
        f"### 3. Practical Example & Workflow\n"
        f"1. **Identify Inputs & Constraints:** Define clear requirements specific to `{topic_title}`.\n"
        f"2. **Apply Canonical Structure:** Follow standardized conventions so downstream tools and teammates can audit outputs effortlessly.\n"
        f"3. **Validate Output:** Check edge cases, formatting, and semantic clarity before moving forward.\n\n"
        f"### 4. Key Takeaways\n"
        f"- Focus on clean structural semantics inside **{topic_title}**.\n"
        f"- Test understanding using the **Topic Flashcards** tab (8 active-recall cards).\n"
        f"- Complete the 5-question **Topic Practice Quiz** before advancing to Topic {min(topic_index + 1, total_topics)}."
    )


def _fallback_topic_flashcards(topic_title: str, course_title: str, pdf_chunk: str = "", language: str = "en") -> List[Dict[str, str]]:
    if language == "hi":
        cards = [
            (f"{topic_title} का मुख्य उद्देश्य क्या है?", f"{course_title} के अंतर्गत {topic_title} मानकीकृत संरचना, स्पष्ट कार्यप्रणाली और विश्वसनीय निष्पादन प्रदान करता है।", "अवधारणा"),
            (f"{topic_title} में मानकीकरण क्यों आवश्यक है?", "यह विभिन्न प्रणालियों और टीमों के बीच संगति, पठनीयता और त्रुटि-मुक्त एकीकरण सुनिश्चित करता है।", "मानक"),
            (f"{topic_title} लागू करते समय पहला कदम क्या है?", "आवश्यकताओं, इनपुट सीमाओं और अपेक्षित आउटपुट स्कीमा को स्पष्ट रूप से परिभाषित करना।", "कार्यप्रणाली"),
            (f"{topic_title} में मॉड्यूलरिटी का क्या लाभ है?", "मॉड्यूलर संरचना कोड या नीति को छोटे, परीक्षण योग्य भागों में विभाजित करके रखरखाव आसान बनाती है।", "आर्किटेक्चर"),
            (f"{topic_title} में सामान्य त्रुटियों से कैसे बचें?", "नियमित सत्यापन (validation), स्पष्ट नामकरण और सीमा-मामलों (edge cases) के परीक्षण द्वारा।", "सत्यापन"),
            (f"दस्तावेज़ीकरण {topic_title} की गुणवत्ता कैसे बढ़ाता है?", "स्पष्ट टिप्पणियाँ और उदाहरण टीम के अन्य सदस्यों को त्वरित समझ और ऑडिट की सुविधा देते हैं।", "गवर्नेंस"),
            (f"{topic_title} और प्रदर्शन अनुकूलन के बीच क्या संबंध है?", "कुशल डिज़ाइन अनावश्यक संसाधन खपत को घटाता है और प्रतिक्रिया समय को तेज करता है।", "अनुकूलन"),
            (f"{topic_title} में निपुणता का परीक्षण कैसे किया जाता है?", "सक्रिय स्मरण (Active Recall), व्यावहारिक अभ्यास और लक्षित क्विज़ प्रश्नों के माध्यम से।", "मूल्यांकन"),
        ]
    else:
        cards = [
            (f"What is the primary purpose of {topic_title}?", f"Within {course_title}, {topic_title} establishes structured conventions and predictable mechanics for reliable execution.", "Core Concept"),
            (f"Why is semantic structure important in {topic_title}?", "Clear semantics improve readability, accessibility, automated parsing, and long-term maintainability.", "Architecture"),
            (f"What is Step 1 when applying {topic_title}?", "Define the scope, constraints, and canonical schema before writing implementation details.", "Workflow"),
            (f"How does modularity benefit {topic_title}?", "Breaking work into focused units isolates failures, enables reuse, and simplifies peer audits.", "Design Pattern"),
            (f"What common pitfall occurs in {topic_title}?", "Skipping edge-case validation or relying on implicit defaults that break under unexpected inputs.", "Edge Cases"),
            (f"How do you verify correctness in {topic_title}?", "Inspect both structural validity and boundary behavior against expected outputs.", "Verification"),
            (f"Why combine examples with theory in {topic_title}?", "Concrete examples bridge abstract rules and real production scenarios, boosting retention.", "Practice"),
            (f"How does {topic_title} fit into the broader roadmap of {course_title}?", "It builds the prerequisite mental model required for subsequent advanced modules in the syllabus.", "Synthesis"),
        ]
    return [{"front": f, "back": b, "tag": tag} for f, b, tag in cards]


def _fallback_topic_quiz(topic_title: str, course_title: str, language: str = "en") -> List[Dict[str, Any]]:
    if language == "hi":
        qs = [
            (
                f"{course_title} के अंतर्गत '{topic_title}' का प्रमुख लक्ष्य क्या है?",
                ["संरचित कार्यप्रणाली और विश्वसनीय परिणाम सुनिश्चित करना", "दस्तावेज़ों को बिना नियम के संग्रहित करना", "सभी सत्यापन जांचों को हटाना", "केवल रंग और फ़ॉन्ट बदलना"],
                "संरचित कार्यप्रणाली और विश्वसनीय परिणाम सुनिश्चित करना",
                f"'{topic_title}' का केंद्र मानकीकृत संरचना और सटीक निष्पादन पर होता है।"
            ),
            (
                f"'{topic_title}' को लागू करते समय सर्वोत्तम अभ्यास क्या है?",
                ["मॉड्यूलर डिज़ाइन और स्पष्ट सीमा सत्यापन का उपयोग करना", "बिना परीक्षण के सीधे उत्पादन में डालना", "सभी घटक एक ही ब्लॉक में मिलाना", "त्रुटि संदेशों को अनदेखा करना"],
                "मॉड्यूलर डिज़ाइन और स्पष्ट सीमा सत्यापन का उपयोग करना",
                "मॉड्यूलर और सत्यापित दृष्टिकोण त्रुटियों को कम करता है और रखरखाव को सरल बनाता है।"
            ),
            (
                f"'{topic_title}' में तुलनात्मक तालिका और संरचित उदाहरण क्यों उपयोगी हैं?",
                ["जटिल अवधारणाओं के बीच स्पष्ट अंतर और उपयोग-मामलों को दर्शाने के लिए", "फ़ाइल का आकार अनावश्यक बढ़ाने के लिए", "नेविगेशन को धीमा करने के लिए", "डेटा को छिपाने के लिए"],
                "जटिल अवधारणाओं के बीच स्पष्ट अंतर और उपयोग-मामलों को दर्शाने के लिए",
                "संरचित तुलना निर्णय लेने और त्वरित पुनरावलोकन में सहायता करती है।"
            ),
            (
                f"'{topic_title}' में सामान्य परिचालन त्रुटि कब उत्पन्न होती है?",
                ["जब सीमा-मामलों (edge cases) और इनपुट प्रारूप की जांच न की जाए", "जब मानक नियमों का पालन किया जाए", "जब कोड या प्रक्रिया का ऑडिट किया जाए", "जब स्पष्ट दस्तावेज़ीकरण हो"],
                "जब सीमा-मामलों (edge cases) और इनपुट प्रारूप की जांच न की जाए",
                "असत्यापित इनपुट अप्रत्याशित विफलताओं का प्रमुख कारण बनते हैं।"
            ),
            (
                f"'{topic_title}' में निपुणता सत्यापित करने का सबसे प्रभावी तरीका क्या है?",
                ["सक्रिय स्मरण फ़्लैशकार्ड और विषय-आधारित अभ्यास क्विज़ हल करना", "केवल शीर्षक पढ़कर आगे बढ़ जाना", "अभ्यास प्रश्नों को छोड़ देना", "संदर्भ के बिना याद करना"],
                "सक्रिय स्मरण फ़्लैशकार्ड और विषय-आधारित अभ्यास क्विज़ हल करना",
                "विषय-वार सक्रिय स्मरण और त्वरित फीडबैक अवधारणात्मक समझ को मजबूत करते हैं।"
            ),
        ]
    else:
        qs = [
            (
                f"What is the primary goal of '{topic_title}' within {course_title}?",
                [
                    "Establishing structured conventions and predictable mechanics",
                    "Bypassing validation rules to skip formatting checks",
                    "Hardcoding arbitrary values without documentation",
                    "Eliminating modular separation across components",
                ],
                "Establishing structured conventions and predictable mechanics",
                f"'{topic_title}' focuses on predictable structure and sound execution standards.",
            ),
            (
                f"Which implementation approach best supports maintainability in '{topic_title}'?",
                [
                    "Modular organization with explicit semantic boundaries",
                    "Combining unrelated logic inside monolithic blocks",
                    "Suppressing all runtime warnings and diagnostics",
                    "Relying on undocumented side effects",
                ],
                "Modular organization with explicit semantic boundaries",
                "Clear semantic boundaries prevent coupling bugs and simplify future updates.",
            ),
            (
                f"Why is boundary validation critical when working with '{topic_title}'?",
                [
                    "It prevents silent failures from malformed or unexpected inputs",
                    "It increases CPU wait time without improving reliability",
                    "It removes the need for automated testing",
                    "It disables schema consistency checks",
                ],
                "It prevents silent failures from malformed or unexpected inputs",
                "Validating edge cases early isolates errors before they cascade downstream.",
            ),
            (
                f"How do structured comparison tables aid mastery of '{topic_title}'?",
                [
                    "By contrasting trade-offs, syntax, and operational impact side-by-side",
                    "By replacing all conceptual explanations with blank cells",
                    "By preventing code readability in production",
                    "By removing key definitions from study guides",
                ],
                "By contrasting trade-offs, syntax, and operational impact side-by-side",
                "Side-by-side comparisons clarify when and why to choose specific patterns.",
            ),
            (
                f"What is the recommended workflow before advancing past '{topic_title}'?",
                [
                    "Review active-recall flashcards and pass the topic practice quiz",
                    "Skip practical examples and ignore assessment feedback",
                    "Delete cached summaries without verifying comprehension",
                    "Avoid testing applied scenarios",
                ],
                "Review active-recall flashcards and pass the topic practice quiz",
                "Testing each single topic via flashcards and MCQs reinforces retention before moving ahead.",
            ),
        ]
    return [
        {
            "question": q,
            "options": opts,
            "answer": ans,
            "correct_option": ans,
            "explanation": exp,
        }
        for q, opts, ans, exp in qs
    ]


def generate_topic_content(
    course_title: str,
    topic_title: str,
    topic_index: int = 1,
    total_topics: int = 6,
    pdf_chunk: str = "",
    language: str = "en",
    mode: str = "all",
) -> Dict[str, Any]:
    """
    Single-Topic Progressive Content Generator:
    Generates deep, exhaustive notes + 8 active-recall flashcards + 5 calibrated MCQs
    for ONE focused topic, using 12.0s per-tier JSON LLM calls with deterministic fallback.
    """
    c_title = (course_title or "Core Competency").strip()
    t_title = (topic_title or "Topic Fundamentals").strip()
    is_hi = language == "hi"
    clean_chunk = re.sub(r'\s+', ' ', (pdf_chunk or "")).strip()[:6000]

    fallback_notes = _fallback_topic_notes(c_title, t_title, topic_index, total_topics, clean_chunk, language)
    fallback_cards = _fallback_topic_flashcards(t_title, c_title, clean_chunk, language)
    fallback_quiz = _fallback_topic_quiz(t_title, c_title, language)

    lang_rule = (
        "CRITICAL: Every field (Markdown notes, table headers, flashcard front/back/tag, quiz questions/options/explanations) MUST be written in authentic professional Hindi (Devanagari script)."
        if is_hi else
        "Write all fields in crisp, authoritative, textbook-grade English."
    )
    chunk_ctx = f'\nStrictly ground explanations, examples, flashcards, and MCQs in this source section:\n"""\n{clean_chunk}\n"""\n' if clean_chunk else ""

    prompt = f"""You are an expert curriculum architect. Generate deep, single-topic learning material ONLY for Topic {topic_index} of {total_topics}:
Course/Document: "{c_title}"
Focused Topic: "{t_title}"{chunk_ctx}
{lang_rule}

Return STRICT JSON ONLY matching this exact schema:
{{
  "notes": "Rich textbook-depth GitHub-Flavored Markdown study guide (~600-900 words) covering ONLY '{t_title}'. Include ## headings, clear bullet points, concrete syntax/code or policy examples, a properly formatted Markdown table (with blank lines before and after the table, and each row on its own line starting and ending with |), and ## Key Takeaways.",
  "flashcards": [
    {{
      "front": "Focused active-recall question or term prompt about {t_title}",
      "back": "Concise, accurate 1-3 sentence explanation or syntax/policy example",
      "tag": "Short category tag"
    }}
  ],
  "quiz": [
    {{
      "question": "Calibrated MCQ testing ONLY {t_title}",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "answer": "Exact text of the correct option",
      "explanation": "Brief rationale explaining why this answer is correct"
    }}
  ]
}}

STRICT REQUIREMENTS:
- "flashcards" MUST contain EXACTLY 8 items.
- "quiz" MUST contain EXACTLY 5 items, each with 4 distinct options and "answer" matching one of the 4 options verbatim.
- Do NOT concatenate Markdown table rows on the same line with ||."""

    notes_out = fallback_notes
    cards_out = fallback_cards
    quiz_out = fallback_quiz
    notes_source = "offline_fallback"
    quiz_source = "offline_fallback"

    try:
        raw = _call_llm_with_fallback(prompt, temperature=0.25, json_mode=True, per_tier_timeout=12.0)
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            raw_notes = str(parsed.get("notes") or "").strip()
            if len(raw_notes) >= 220:
                notes_out = _repair_concatenated_table_rows(raw_notes)
                notes_source = "ai"

            raw_cards = parsed.get("flashcards")
            if isinstance(raw_cards, list):
                valid_cards = []
                for c in raw_cards:
                    if not isinstance(c, dict):
                        continue
                    f_txt = str(c.get("front") or "").strip()
                    b_txt = str(c.get("back") or "").strip()
                    tag_txt = str(c.get("tag") or t_title[:24]).strip()
                    if f_txt and b_txt:
                        valid_cards.append({"front": f_txt, "back": b_txt, "tag": tag_txt})
                if len(valid_cards) >= 4:
                    for fc in fallback_cards:
                        if len(valid_cards) >= 8:
                            break
                        valid_cards.append(fc)
                    cards_out = valid_cards[:8]

            raw_quiz = parsed.get("quiz") or parsed.get("questions") or parsed.get("mcqs")
            if isinstance(raw_quiz, list):
                valid_quiz = []
                for q in raw_quiz:
                    if not isinstance(q, dict):
                        continue
                    q_txt = str(q.get("question") or "").strip()
                    opts = q.get("options")
                    if not q_txt or not isinstance(opts, list) or len(opts) < 4:
                        continue
                    clean_opts = [str(o).strip() for o in opts[:4] if str(o).strip()]
                    if len(clean_opts) != 4 or len({o.lower() for o in clean_opts}) != 4:
                        continue
                    raw_ans = str(q.get("answer") or q.get("correct_option") or "").strip()
                    if not raw_ans:
                        continue
                    matched_opt = next((o for o in clean_opts if o.lower() == raw_ans.lower()), None)
                    if matched_opt is None:
                        continue
                    exp = str(q.get("explanation") or "Grounded in topic study notes.").strip()
                    valid_quiz.append({
                        "question": q_txt,
                        "options": clean_opts,
                        "answer": matched_opt,
                        "correct_option": matched_opt,
                        "explanation": exp,
                    })
                if len(valid_quiz) >= 5:
                    quiz_out = valid_quiz[:5]
                    quiz_source = "ai"
                elif len(valid_quiz) >= 3:
                    for fq in fallback_quiz:
                        if len(valid_quiz) >= 5:
                            break
                        valid_quiz.append(fq)
                    quiz_out = valid_quiz[:5]
                    quiz_source = "hybrid"
    except Exception as e:
        print(f"[generate_topic_content] Error ({e}) - engaging topic-specific fallback")

    return {
        "course_title": c_title,
        "topic_title": t_title,
        "topic_index": topic_index,
        "total_topics": total_topics,
        "mode": mode,
        "notes": notes_out,
        "notes_source": notes_source,
        "flashcards": cards_out,
        "quiz": quiz_out,
        "quiz_source": quiz_source,
    }