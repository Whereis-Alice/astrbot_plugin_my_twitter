"""推文正文中的网页链接。翻译时隐藏地址，截图时保留可复制的文本。"""

import re
from urllib.parse import urlsplit


_URL = re.compile(r"""https?://[^\s<>"。，、！？”」』】）]+""", re.IGNORECASE)
_PROTECTED = re.compile(
    rf"(?P<url>{_URL.pattern})|(?<!\w)[#＃]\w+", re.IGNORECASE,
)
_MARKER = re.compile(r"\[\[(?:URL|TAG)_\d+\]\]")


def body_links(tweet_info: dict) -> list[str]:
    """按正文、引用的顺序提取链接，排除媒体字段和重复地址。"""
    parts = (tweet_info, tweet_info.get("quote") or {})
    links = {}
    for part in parts:
        for match in _URL.finditer(str(part.get("text") or "")):
            url = match[0]
            if "…" in url or url.endswith("..."):
                continue
            try:
                parsed = urlsplit(url)
            except ValueError:
                continue
            if parsed.hostname and parsed.username is None:
                links[url] = None
    return list(links)


def has_translatable_text(text: str) -> bool:
    return bool(_PROTECTED.sub("", text).strip())


def mask_links_and_tags(text: str) -> tuple[str, dict[str, str]]:
    """网址优先于话题匹配，保留 URL 自身的 #fragment。"""
    originals = {}

    def mask(match: re.Match) -> str:
        kind = "URL" if match["url"] else "TAG"
        marker = f"[[{kind}_{len(originals) + 1}]]"
        originals[marker] = match[0]
        return marker

    return _PROTECTED.sub(mask, text), originals


def restore_links_and_tags(text: str, originals: dict[str, str]) -> str | None:
    """标记损坏或译文出现新地址时由调用方回退原文。"""
    if not originals:
        return text
    if _PROTECTED.search(text):
        return None
    markers = _MARKER.findall(text)
    if len(set(markers)) != len(markers) or any(key not in originals for key in markers):
        return None
    if re.search(r"\[\s*\[?\s*(?:url|tag)\b|(?:url|tag)_\d", _MARKER.sub("", text), re.I):
        return None

    def restore(match: re.Match) -> str:
        # 翻译模型可能移除两侧的空格，导致相邻的标签变成网址的一部分。
        left = " " if match.start() and not text[match.start() - 1].isspace() else ""
        right = ""
        if (match.end() < len(text) and not text[match.end()].isspace()
                and not _MARKER.match(text, match.end())):
            right = " "
        return left + originals[match[0]] + right

    result = _MARKER.sub(restore, text)
    missing = [value for key, value in originals.items() if key not in markers]
    return "\n".join([result, *missing])
