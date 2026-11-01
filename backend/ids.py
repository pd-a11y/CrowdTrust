"""Post IDs (PostId in openapi.yaml): x:<status id> for X links, text:<SHA-256> for pasted text."""

import hashlib
import re
import unicodedata

X_POST = re.compile(
    r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[A-Za-z0-9_]+/status/(\d+)", re.I
)
ZERO_WIDTH = re.compile("[​‌‍﻿]")


def x_post_id(url: str) -> str | None:
    """x.com and twitter.com links, with or without a query string, give the same ID."""
    match = X_POST.match(url.strip())
    return f"x:{match.group(1)}" if match else None


def normalise(text: str) -> str:
    return " ".join(ZERO_WIDTH.sub("", unicodedata.normalize("NFC", text)).split())


def text_post_id(text: str) -> str:
    return "text:" + hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()
