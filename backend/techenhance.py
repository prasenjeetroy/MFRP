"""TechEnhance: everyday developer and writing tools."""

import base64
import binascii
import hashlib
import json
import math
import re
import secrets
import string
from collections import Counter

MAX_TEXT = 200_000

STOP_WORDS = set("""a an and are as at be but by for from has have i in is it its of on or
that the this to was were will with you your we they he she not""".split())


class ToolError(ValueError):
    """Raised for bad tool input."""


def _words(text):
    return re.findall(r"[A-Za-z0-9']+", text)


def text_stats(text):
    words = _words(text)
    sentences = [s for s in re.split(r"[.!?]+", text) if s.strip()]
    counts = Counter(w.lower() for w in words if w.lower() not in STOP_WORDS)
    return {
        "characters": len(text),
        "characters_no_spaces": len(re.sub(r"\s", "", text)),
        "words": len(words),
        "sentences": len(sentences),
        "lines": text.count("\n") + 1 if text else 0,
        "reading_time_minutes": round(len(words) / 200, 1),
        "top_words": [{"word": w, "count": c} for w, c in counts.most_common(8)],
    }


def convert_case(text, style):
    words = _words(text)
    styles = {
        "upper": lambda: text.upper(),
        "lower": lambda: text.lower(),
        "title": lambda: text.title(),
        "snake": lambda: "_".join(w.lower() for w in words),
        "kebab": lambda: "-".join(w.lower() for w in words),
        "camel": lambda: (words[0].lower() + "".join(w.capitalize() for w in words[1:]))
                         if words else "",
        "pascal": lambda: "".join(w.capitalize() for w in words),
    }
    if style not in styles:
        raise ToolError(f"Unknown case style. Use one of: {', '.join(styles)}")
    return styles[style]()


def run_tool(action: str, text: str, option: str = "") -> dict:
    text = text if isinstance(text, str) else ""
    if len(text) > MAX_TEXT:
        raise ToolError("Text is too long (200,000 characters max)")

    if action == "stats":
        return {"stats": text_stats(text)}
    if action == "case":
        return {"output": convert_case(text, option or "upper")}
    if action in ("json_pretty", "json_minify"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ToolError(f"Invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from None
        if action == "json_pretty":
            return {"output": json.dumps(parsed, indent=2, ensure_ascii=False)}
        return {"output": json.dumps(parsed, separators=(",", ":"), ensure_ascii=False)}
    if action == "base64_encode":
        return {"output": base64.b64encode(text.encode("utf-8")).decode("ascii")}
    if action == "base64_decode":
        try:
            raw = base64.b64decode(text.strip(), validate=True)
            return {"output": raw.decode("utf-8")}
        except (binascii.Error, UnicodeDecodeError):
            raise ToolError("That is not valid Base64 text") from None
    if action == "hash":
        data = text.encode("utf-8")
        return {"hashes": {name: hashlib.new(name, data).hexdigest()
                           for name in ("md5", "sha1", "sha256", "sha512")}}
    if action == "slug":
        return {"output": convert_case(text, "kebab")}
    raise ToolError("Unknown tool")


def generate_password(length=16, symbols=True, count=5) -> dict:
    try:
        length, count = int(length), int(count)
    except (TypeError, ValueError):
        raise ToolError("Length and count must be whole numbers") from None
    if not 8 <= length <= 128:
        raise ToolError("Length must be between 8 and 128")
    count = max(1, min(count, 20))
    pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits]
    if symbols:
        pools.append("!@#$%^&*()-_=+[]{};:,.?")
    alphabet = "".join(pools)
    passwords = []
    for _ in range(count):
        # Guarantee one character from each pool, then shuffle securely.
        chars = [secrets.choice(p) for p in pools]
        chars += [secrets.choice(alphabet) for _ in range(length - len(chars))]
        for i in range(len(chars) - 1, 0, -1):
            j = secrets.randbelow(i + 1)
            chars[i], chars[j] = chars[j], chars[i]
        passwords.append("".join(chars))
    bits = round(length * math.log2(len(alphabet)))
    return {"passwords": passwords, "entropy_bits": bits}
