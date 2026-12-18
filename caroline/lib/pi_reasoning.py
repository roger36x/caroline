"""Display policy for encrypted OpenAI-family reasoning summary payloads."""

_OPENAI_MODEL_PREFIXES = ("gpt-", "o1", "o3", "o4", "codex-", "chatgpt-")


def _has_encrypted_reasoning_signature(signature):
    sig = str(signature or "").strip()
    return sig.startswith("{") and '"encrypted_content"' in sig


def is_openai_reasoning_provider(provider, api="", model="", signature=""):
    """Whether the message comes from an OpenAI-family encrypted reasoning channel."""
    p = str(provider or "").strip().lower()
    if p == "openai" or p.startswith("openai-") or p == "azure-openai":
        return True
    a = str(api or "").strip().lower()
    if a in ("openai-responses", "openai-codex-responses") or a.endswith("-responses"):
        return True
    if _has_encrypted_reasoning_signature(signature):
        return True
    m = str(model or "").strip().lower()
    slug = m.rsplit("/", 1)[-1]
    if any(slug == pref.rstrip("-") or slug.startswith(pref) for pref in _OPENAI_MODEL_PREFIXES):
        return True
    return False


def _is_markdown_summary_title(line):
    for marker in ("**", "__"):
        if line.startswith(marker) and line.endswith(marker):
            inner = line[len(marker):-len(marker)].strip()
            return bool(inner) and marker not in inner
    return False


def is_summary_titles_only(text):
    """Whether text consists solely of standalone bold summary title lines."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    return bool(lines) and all(_is_markdown_summary_title(line) for line in lines)


def is_openai_summary_titles_only(provider, text, api="", model="", signature=""):
    """Whether an OpenAI-family turn exposed only summary titles without visible prose."""
    if not is_openai_reasoning_provider(provider, api=api, model=model, signature=signature):
        return False
    return is_summary_titles_only(text)
