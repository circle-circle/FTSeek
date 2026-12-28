"""Stable content identity for versioned, non-duplicate report delivery.

Report timestamps describe when a renderer ran; they do not change the economic
facts being delivered.  They are therefore excluded from the content hash.
"""
from __future__ import annotations

import hashlib
import re
from typing import Optional, Tuple


_DYNAMIC_LINE = re.compile(
    r"^[ \t]*(?:>[ \t]*)?(?:[-*][ \t]+)?(?:\*\*)?(?:⏰\s*)?(?:报告)?生成时间(?:\*\*)?"
    r"(?:[ \t]*[:：].*|[ \t]+\d.*)$",
    flags=re.MULTILINE,
)


def report_content_sha256(text: str) -> str:
    """Hash business content, not a fresh rendering timestamp or CRLF encoding."""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    normalized = _DYNAMIC_LINE.sub("", normalized)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def versioned_report_text(
    title: str,
    body: str,
    content_sha256: str,
    supersedes_sha256: Optional[str] = None,
) -> Tuple[str, str]:
    """Attach a visible version and, when needed, an explicit correction relation."""
    version = content_sha256[:12]
    if supersedes_sha256 and supersedes_sha256 != content_sha256:
        previous = supersedes_sha256[:12]
        return (
            f"{title}【订正版】",
            f"⚠️ 本版替代同日此前版本 {previous}，请以本版为准。\n"
            f"{body}\n\n——\n内容版本: {version}｜替代: {previous}",
        )
    return title, f"{body}\n\n——\n内容版本: {version}"
