from __future__ import annotations

WIKILINK_ALIAS_TRANSLATION = str.maketrans(
    {
        "[": "［",
        "]": "］",
        "|": "｜",
    }
)


def normalize_inline_text(text: str) -> str:
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def sanitize_wikilink_alias(text: str) -> str:
    return normalize_inline_text(text).translate(WIKILINK_ALIAS_TRANSLATION)


def escape_markdown_link_text(text: str) -> str:
    normalized = normalize_inline_text(text)
    normalized = normalized.replace("\\", "\\\\")
    normalized = normalized.replace("[", r"\[").replace("]", r"\]")
    return normalized


def format_obsidian_wikilink(target: str, alias: str) -> str:
    safe_alias = sanitize_wikilink_alias(alias)
    if not safe_alias:
        return f"[[{target}]]"
    return f"[[{target}|{safe_alias}]]"


def format_markdown_link(text: str, href: str) -> str:
    safe_text = escape_markdown_link_text(text)
    safe_href = href.replace(">", "%3E")
    return f"[{safe_text}](<{safe_href}>)"
