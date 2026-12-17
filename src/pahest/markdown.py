"""A small Markdown to HTML converter for what AI apps write: paragraphs, headings, lists, quotes, code
blocks, tables, and inline code, bold, italic and links.

All text is escaped. Only http, https and mailto links are made clickable, so nothing in a session
can run as code in the browser or open a file.
"""
from __future__ import annotations

import html
import re
from typing import List

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([\w+#.-]*)")
_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_RULE = re.compile(r"^ {0,3}([-*_])(\s*\1){2,}\s*$")
_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$")
_TABLE_LINE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_INLINE = re.compile(
    r"(?P<ticks>`+)(?P<code>.+?)(?P=ticks)"
    r"|\[(?P<label>[^\]\n]+)\]\((?P<href>(?:https?://|mailto:)[^)\s]+)\)"
    r"|(?P<url>https?://[^\s<>()\"']+[^\s<>()\"'.,;:!?])")


def esc(text: str) -> str:
    """Text in a page: <, > and & escaped."""
    return html.escape(text, quote=False)


def attr(text: str) -> str:
    """A value in an attribute (href="..."): quotes escaped too."""
    return html.escape(text, quote=True)


def _emphasis(escaped: str) -> str:
    s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", escaped)
    s = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])", r"<em>\1</em>", s)
    return re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<del>\1</del>", s)


def inline(text: str) -> str:
    """One line: code, links and web addresses are set aside first, so that **bold** can go around them."""
    held: List[str] = []

    def hold(m) -> str:
        if m.group("code") is not None:
            held.append(f"<code>{esc(m.group('code').strip())}</code>")
        elif m.group("href"):
            held.append(f'<a href="{attr(m.group("href"))}">{_emphasis(esc(m.group("label")))}</a>')
        else:
            held.append(f'<a href="{attr(m.group("url"))}">{esc(m.group("url"))}</a>')
        return f"\x00{len(held) - 1}\x00"
    s = _emphasis(esc(_INLINE.sub(hold, text.replace("\x00", ""))))
    return re.sub("\x00(\\d+)\x00", lambda m: held[int(m.group(1))], s)


def _cells(row: str) -> List[str]:
    row = row.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") else row
    return [c.strip() for c in re.split(r"(?<!\\)\|", row)]


def _list(items: List[list]) -> str:
    """List items, nested by their indent."""
    out: List[str] = []
    open_lists: List[tuple] = []                   # (indent, tag) of each list that is open
    for indent, tag, text in items:
        if open_lists and indent > open_lists[-1][0]:
            out.append(f"<{tag}>")                  # a list inside the item before
            open_lists.append((indent, tag))
        else:
            while open_lists and indent < open_lists[-1][0]:
                out.append(f"</li></{open_lists.pop()[1]}>")
            if open_lists:
                out.append("</li>")
            else:
                out.append(f"<{tag}>")
                open_lists.append((indent, tag))
        out.append(f"<li>{inline(text)}")
    while open_lists:
        out.append(f"</li></{open_lists.pop()[1]}>")
    return "".join(out)


def to_html(md: str, depth: int = 0) -> str:
    lines = md.replace("\r\n", "\n").split("\n")
    out: List[str] = []
    i, n = 0, len(lines)

    def block_start(line: str) -> bool:
        return bool(_FENCE.match(line) or _HEADING.match(line) or _RULE.match(line) or _ITEM.match(line)
                    or line.lstrip().startswith(">"))

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        m = _FENCE.match(line)
        if m:
            fence = m.group(1)
            body = []
            i += 1
            while i < n and not lines[i].strip().startswith(fence):
                body.append(lines[i])
                i += 1
            i += 1
            out.append(f"<pre><code>{esc(chr(10).join(body))}</code></pre>")
            continue
        m = _HEADING.match(line)
        if m:
            level = min(len(m.group(1)) + 2, 6)          # the page itself has h1 and h2
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            i += 1
            continue
        if _RULE.match(line):
            out.append("<hr>")
            i += 1
            continue
        if line.lstrip().startswith(">"):
            quote = []
            while i < n and lines[i].lstrip().startswith(">"):
                quote.append(re.sub(r"^\s*> ?", "", lines[i]))
                i += 1
            inner = "\n".join(quote)        # a quote in a quote, but not without end
            inner = to_html(inner, depth + 1) if depth < 8 else f"<p>{esc(inner)}</p>"
            out.append(f"<blockquote>{inner}</blockquote>")
            continue
        if "|" in line and i + 1 < n and _TABLE_LINE.match(lines[i + 1]) and "-" in lines[i + 1]:
            rows = [_cells(line)]
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            head = "".join(f"<th>{inline(c)}</th>" for c in rows[0])
            body = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
            out.append(f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')
            continue
        if _ITEM.match(line):
            items: List[list] = []                    # [indent, list tag, text]
            while i < n:
                m = _ITEM.match(lines[i])
                if m:
                    items.append([len(m.group(1).expandtabs(4)), "ol" if m.group(2)[0].isdigit() else "ul", m.group(3)])
                elif lines[i].strip() and lines[i].startswith((" ", "\t")) and items:
                    items[-1][2] += " " + lines[i].strip()   # an item that goes on to the next line
                else:
                    break
                i += 1
            out.append(_list(items))
            continue
        para = [line]
        i += 1
        while i < n and lines[i].strip() and not block_start(lines[i]):
            para.append(lines[i])
            i += 1
        out.append("<p>" + "<br>".join(inline(x.strip()) for x in para) + "</p>")
    return "\n".join(out)
