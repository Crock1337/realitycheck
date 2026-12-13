"""Keep the original numbered scope independent from agent-supplied checks."""

import re
from threading import Lock
from uuid import uuid4

from . import guard
from .models import Check, Plan
from .runner import run_checks

_tasks = {}
_lock = Lock()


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


def begin_task(url: str, outline: str, guard_id: str | None = None) -> dict:
    """Freeze every numbered line. Separate independently verifiable criteria with |."""
    items = parse(outline)
    Plan(url=url, checks=[Check(requirement="URL validation")])
    key = uuid4().hex
    with _lock:
        if guard_id:
            guard.update(guard_id, outline, key)
        if len(_tasks) >= 50:
            _tasks.pop(next(iter(_tasks)))
        _tasks[key] = (url, outline, guard_id, items, {}, Lock())
    return dict(task_id=key, criteria=items, outline_sha256=guard.digest(outline))


def verify_task(task_id: str, checks: list[Check]) -> dict:
    """Run all criteria. Set requirement to an ID like 3.2. Missing checks never pass."""
    with _lock:
        if task_id not in _tasks:
            raise ValueError(
                "Unknown task. Restore the original outline in this MCP session."
            )
        url, outline, ticket, items, locked, lock = _tasks[task_id]
    with lock:
        if ticket:
            guard.update(ticket, outline, task_id)
        supplied = {}
        for c in checks:
            key = c.requirement
            if key not in items or key in supplied:
                raise ValueError("Unknown or duplicate criterion " + key)
            if key in locked and c != locked[key]:
                raise ValueError("Cannot change an existing assertion for " + key)
            supplied[key] = c
        rows = []
        metadata = []
        for key, text in items.items():
            c = supplied.get(key) or locked.get(key)
            rows.append(
                Check(
                    requirement=f"{key} {text}",
                    width=c.width if c else 1280,
                    steps=c.steps if c else [],
                )
            )
            metadata.append(dict(criterion=key, omitted=c is None))
        seen = {}
        for check in rows:
            if check.has_assertion:
                signature = check.model_dump_json(exclude={"requirement"})
                if signature in seen:
                    raise ValueError(
                        f"Identical evidence for {seen[signature]} and {check.requirement}. Test each outcome separately."
                    )
                seen[signature] = check.requirement
        plan = Plan(url=url, checks=rows)
        locked.update(
            {k: v.model_copy(deep=True) for k, v in supplied.items() if v.has_assertion}
        )
        data = run_checks(plan, metadata)
        if ticket:
            guard.update(ticket, outline, task_id, data)
        return data
