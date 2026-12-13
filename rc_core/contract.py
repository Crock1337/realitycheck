"""One dependency-free parser shared by hooks, CLI and MCP."""

import re

ACTION = re.compile(
    r"^(?:(?:please|пожалуйста|давай)[, ]+)?(?:сделай|создай|добавь|реализуй|проверь|исправь|разработай|обнови|build|create|make|add|implement|fix|test|update|verify|check)\b",
    re.I,
)
WEB = re.compile(
    r"\b(?:сайт|интернет-магазин|магазин|лендинг|корзин|авторизац|регистрац|страниц|интерфейс|веб|форм[ауые]|api\b|sqlite\b|cli\b|бэкенд|backend|frontend|website|site\b|web\b|page\b|cart\b|checkout\b|login\b|dashboard\b|localhost|127\.0\.0\.1)",
    re.I,
)


def parse(outline):
    criteria = {}
    for number, line in enumerate(filter(str.strip, outline.splitlines()), 1):
        match = re.fullmatch(r"(\d+)[.)]\s+(.+)", line.strip())
        if not match or int(match[1]) != number:
            raise ValueError("Number each step consecutively from 1, one per line.")
        for j, text in enumerate(match[2].split("|"), 1):
            if not 1 <= len(text.strip()) <= 480:
                raise ValueError("Each criterion needs 1–480 characters")
            criteria[f"{number}.{j}"] = text.strip()
    if not 1 <= len(criteria) <= 30:
        raise ValueError("Supply 1–30 criteria")
    return criteria


PAIRS = {'"': '"', "'": "'", "«": "»", "“": "”", "`": "`", "(": ")", "[": "]", "{": "}"}
BREAK = re.compile(
    r"(?:[,;]\s*(?:(?:and|и|а также)\s+)?|\s+(?:и|and|а также|then|затем)\s+|(?<=[.!])\s+)",
    re.I,
)
NUMBER = re.compile(r"^(\d+)[.)]\s+(.+)$")
BULLET = re.compile(r"^[-*•]\s+(?:\[ \]\s+)?(.+)$")


def clauses(line):
    stack = []
    start = i = 0
    parts = []
    while i < len(line):
        char = line[i]
        if char == "\\" and i + 1 < len(line):
            i += 2
            continue
        if stack and char == stack[-1]:
            stack.pop()
        elif stack and stack[-1] not in ")]}":
            pass
        elif char in PAIRS and not (char == "'" and i and line[i - 1].isalnum()):
            stack.append(PAIRS[char])
        elif not stack:
            match = (
                None
                if char.isspace() and i and line[i - 1].isspace()
                else BREAK.match(line, i)
            )
            if match and not (
                char == ","
                and i
                and line[i - 1].isdigit()
                and line[i + 1 : i + 2].isdigit()
            ):
                part = line[start:i].strip()
                if part:
                    parts.append(part)
                i = start = match.end()
                continue
        i += 1
    if stack:
        raise ValueError("Unclosed quote or group")
    if line[start:].strip():
        parts.append(line[start:].strip())
    if not parts:
        raise ValueError("Empty instruction")
    return parts


def compile_prompt(prompt):
    text = prompt.strip().replace("\r\n", "\n")
    if not text or len(text) > 16000:
        raise ValueError("Supply a prompt up to 16000 characters")
    first, _, body = text.partition("\n")
    if first.strip() == "RC!":
        outline = body.strip()
        mode = "explicit"
    else:
        if text.endswith("?") or "```" in text or not WEB.search(text):
            raise ValueError("No supported implementation request")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        intro = ""
        if (
            len(lines) > 1
            and lines[0].endswith(":")
            and ACTION.match(lines[0])
            and (NUMBER.match(lines[1]) or BULLET.match(lines[1]))
        ):
            intro = lines.pop(0) + " "
        numbered = [NUMBER.fullmatch(line) for line in lines]
        bullets = [BULLET.fullmatch(line) for line in lines]
        if all(numbered) or all(bullets):
            mode = "numbered" if all(numbered) else "bullets"
            rows = []
            for n, line in enumerate(lines, 1):
                match = numbered[n - 1] or bullets[n - 1]
                if numbered[n - 1] and int(match[1]) != n:
                    raise ValueError("Keep numbered steps consecutive")
                content = match.groups()[-1]
                if "|" in content:
                    parts = content.split("|")
                else:
                    parts = clauses(content)
                if n == 1:
                    parts[0] = intro + parts[0]
                rows.append(f"{n}. " + " | ".join(p.strip() for p in parts))
        else:
            if any(numbered) or any(bullets) or "|" in text or not ACTION.match(text):
                raise ValueError(
                    "Use consistent numbered lines or an explicit RC! outline"
                )
            mode = "automatic"
            parts = [part for line in lines for part in clauses(line)]
            rows = [f"{i}. {part}" for i, part in enumerate(parts, 1)]
        outline = "\n".join(rows)
    return dict(active=True, mode=mode, outline=outline, criteria=parse(outline))


def analyze_prompt(prompt: str) -> dict:
    """Preview exact task IDs without creating a task. Review inactive reasons before proceeding."""
    try:
        return compile_prompt(prompt)
    except ValueError as error:
        return dict(active=False, reason=str(error))
