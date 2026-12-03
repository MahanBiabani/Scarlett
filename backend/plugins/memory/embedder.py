"""
Embedding layer for semantic recall.

Provider order:
  1. Gemini embeddings (if GEMINI_API_KEY works and the model is available)
  2. Ollama, if a local server is running (nomic-embed-text & friends)
  3. Nothing - retrieval falls back to SQLite FTS5 + character-trigram
     similarity, which still works completely offline.

Failures are *expected* (bad key, no network, quota) and must never break
memory writes: every failure just disables the provider for a cooldown and
returns None. Vectors are L2-normalised so cosine is a plain dot product.
"""

import hashlib
import os
import threading
import time

import requests

_DEFAULT_GEMINI_MODELS = ["gemini-embedding-001", "text-embedding-004"]
_DEFAULT_OLLAMA_MODELS = ["nomic-embed-text", "mxbai-embed-large", "all-minilm"]


def _normalise(vector):
    if not vector:
        return None
    norm = sum(float(x) * float(x) for x in vector) ** 0.5
    if norm <= 0:
        return None
    return [float(x) / norm for x in vector]


def _is_auth_error(exc: Exception) -> bool:
    text = str(exc)
    return any(code in text for code in ("401", "403", "API key not valid", "PERMISSION_DENIED", "UNAUTHENTICATED"))


class EmbeddingEngine:
    def __init__(self):
        self._lock = threading.Lock()
        self._cache = {}
        self._provider = None          # e.g. "gemini:gemini-embedding-001"
        self._cooldown_until = 0.0
        self._failure = ""
        self._gemini_client = None
        self._tried_ollama = False

    @property
    def model_id(self) -> str:
        return self._provider or ""

    def status(self) -> dict:
        return {
            "provider": self._provider,
            "available": self._provider is not None,
            "cooldown_seconds": max(0, int(self._cooldown_until - time.time())),
            "last_error": self._failure,
        }

    def _cool_down(self, seconds: int, reason: str):
        self._cooldown_until = time.time() + seconds
        self._failure = reason[:300]

    def embed(self, texts):
        """Returns (list[vector] | None, model_id). Blocking - call in a thread."""
        texts = [str(t)[:8000] for t in texts if t and str(t).strip()]
        if not texts:
            return [], self._provider or ""

        if os.getenv("MEMORY_EMBEDDINGS", "1") in ("0", "false", "no"):
            return None, ""
        if time.time() < self._cooldown_until:
            return None, ""
        if os.getenv("MEMORY_EMBED_PROVIDER", "auto").lower() == "none":
            return None, ""

        with self._lock:
            if self._provider is None:
                self._detect_provider()
            provider = self._provider

        if provider is None:
            return None, ""

        try:
            if provider.startswith("gemini:"):
                vectors = self._embed_gemini(provider.split(":", 1)[1], texts)
            elif provider.startswith("ollama:"):
                vectors = self._embed_ollama(provider.split(":", 1)[1], texts)
            else:
                return None, ""
        except Exception as exc:
            if _is_auth_error(exc):
                self._cool_down(3600, f"Authentication/permission error: {exc}")
            else:
                self._cool_down(300, f"Embedding call failed: {exc}")
            print(f"[memory] Embeddings unavailable for now: {self._failure}")
            return None, ""

        return vectors, provider

    # ── provider detection ───────────────────────────────────

    def _detect_provider(self):
        forced = os.getenv("MEMORY_EMBED_PROVIDER", "auto").lower()

        if forced in ("auto", "gemini") and os.getenv("GEMINI_API_KEY"):
            if self._try_gemini_detect():
                return
        if forced in ("auto", "ollama"):
            if self._try_ollama_detect():
                return
        if forced == "gemini":
            self._cool_down(600, "Gemini embeddings unavailable")
        elif forced == "ollama":
            self._cool_down(600, "Ollama embeddings unavailable")
        else:
            self._cool_down(600, "No embedding provider available (keyword search only)")

    def _try_gemini_detect(self) -> bool:
        models = []
        env_model = os.getenv("MEMORY_EMBED_MODEL")
        if env_model:
            models.append(env_model)
        models.extend(_DEFAULT_GEMINI_MODELS)

        try:
            from google import genai
            from google.genai import types
        except ImportError:
            return False

        if self._gemini_client is None:
            self._gemini_client = genai.Client(
                api_key=os.getenv("GEMINI_API_KEY"),
                http_options=types.HttpOptions(api_version="v1beta"),
            )

        for model in models:
            try:
                vector = self._gemini_call(model, ["memory probe"], with_config=False)
                if vector:
                    self._provider = f"gemini:{model}"
                    print(f"[memory] Using Gemini embeddings: {model} (dim {len(vector[0])})")
                    return True
            except Exception as exc:
                print(f"[memory] Gemini embedding model '{model}' unavailable: {str(exc)[:160]}")
        return False

    def _gemini_call(self, model: str, texts, with_config: bool = True):
        from google.genai import types

        kwargs = {"model": model, "contents": texts}
        if with_config:
            kwargs["config"] = types.EmbedContentConfig(task_type="SEMANTIC_SIMILARITY")
        response = self._gemini_client.models.embed_content(**kwargs)
        embeddings = getattr(response, "embeddings", None)
        if not embeddings:
            raise RuntimeError("empty embedding response")
        return [_normalise(list(item.values)) for item in embeddings]

    def _embed_gemini(self, model: str, texts):
        vectors = []
        missing = []
        for text in texts:
            key = hashlib.sha1(f"{model}|{text}".encode("utf-8")).hexdigest()
            cached = self._cache.get(key)
            if cached is None:
                missing.append((key, text))
            else:
                vectors.append((key, cached))

        if missing:
            fresh = self._gemini_call(model, [text for _, text in missing])
            for (key, _), vector in zip(missing, fresh):
                if vector:
                    self._cache[key] = vector
                    vectors.append((key, vector))

        by_key = dict(vectors)
        result = []
        for text in texts:
            key = hashlib.sha1(f"{model}|{text}".encode("utf-8")).hexdigest()
            if key in by_key:
                result.append(by_key[key])
        return result if len(result) == len(texts) else None

    def _try_ollama_detect(self) -> bool:
        host = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
        try:
            response = requests.get(f"{host}/api/tags", timeout=0.8)
            if response.status_code != 200:
                return False
            installed = {model.get("name", "").split(":")[0] for model in response.json().get("models", [])}
        except Exception:
            return False

        env_model = os.getenv("MEMORY_EMBED_MODEL")
        candidates = ([env_model] if env_model else []) + _DEFAULT_OLLAMA_MODELS
        for model in candidates:
            if model and model.split(":")[0] in installed:
                try:
                    vector = self._ollama_call(host, model, "memory probe")
                    if vector:
                        self._provider = f"ollama:{model}"
                        print(f"[memory] Using Ollama embeddings: {model} (dim {len(vector)})")
                        return True
                except Exception:
                    continue
        return False

    def _ollama_call(self, host: str, model: str, text: str):
        response = requests.post(
            f"{host}/api/embeddings", json={"model": model, "prompt": text}, timeout=20
        )
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}: {response.text[:160]}")
        return _normalise(response.json().get("embedding"))

    def _embed_ollama(self, model: str, texts):
        host = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
        results = []
        for text in texts:
            key = hashlib.sha1(f"{model}|{text}".encode("utf-8")).hexdigest()
            vector = self._cache.get(key)
            if vector is None:
                vector = self._ollama_call(host, model, text)
                self._cache[key] = vector
            results.append(vector)
        return results
