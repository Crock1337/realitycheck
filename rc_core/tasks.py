"""Keep the original numbered scope independent from agent-supplied checks."""

import json
from threading import Lock
from uuid import uuid4

from . import guard
from .contract import compile_prompt, parse
from .models import Check, Plan
from .quality import gap
from .runner import run_checks
from .task_memory import checkpoint

_tasks = {}
_lock = Lock()


def begin_prompt(url: str, prompt: str, guard_id: str | None = None) -> dict:
    """Create all criteria from the exact user message. Pass the submit hook guard_id when present."""
    plan = compile_prompt(prompt)
    return _begin(url, plan["outline"], guard_id, prompt)


def begin_task(url: str, outline: str, guard_id: str | None = None) -> dict:
    """Use url="local" for CLI/SQLite only. Freeze every numbered line. Separate independently verifiable criteria with |."""
    return _begin(url, outline, guard_id, None)


def _begin(url, outline, guard_id, source):
    items = parse(outline)
    Plan(url=url, checks=[Check(requirement="URL validation")])
    key = uuid4().hex
    with _lock:
        original = (
            guard.update(guard_id, outline, key, source=source)
            if guard_id
            else (guard.digest(source) if source else None)
        )
        if len(_tasks) >= 50:
            _tasks.pop(next(iter(_tasks)))
        state = dict(
            url=url,
            outline=outline,
            prompt_sha256=original,
            guard_id=guard_id,
            hashes={},
            pending=list(items),
            run_id=None,
        )
        checkpoint(key, state)
        _tasks[key] = (state, {}, Lock())
    return dict(task_id=key, criteria=items, outline_sha256=guard.digest(outline))


def _lookup(task_id):
    with _lock:
        if task_id not in _tasks:
            state = checkpoint(task_id)
            if not state:
                raise ValueError(
                    "Unknown task. Re-submit the original prompt or enable RC_HISTORY_DIR before starting."
                )
            if len(_tasks) >= 50:
                _tasks.pop(next(iter(_tasks)))
            _tasks[task_id] = (state, {}, Lock())
        return _tasks[task_id]


def task_status(task_id: str) -> dict:
    """Recover the original criteria and last pending IDs. Rerun to establish completion."""
    state, locked, lock = _lookup(task_id)
    with lock:
        return dict(
            task_id=task_id,
            criteria=parse(state["outline"]),
            pending=state["pending"],
            last_run=state["run_id"],
            resubmit=sorted(set(state["hashes"]) - locked.keys()),
            requires_fresh_run=True,
        )


def verify_task(task_id: str, checks: list[Check], compact: bool = False) -> dict:
    """Run all criteria. When audit_required is true, call audit_task with the original prompt before claiming completion."""
    state, locked, lock = _lookup(task_id)
    with lock:
        url, outline, ticket = state["url"], state["outline"], state["guard_id"]
        items = parse(outline)
        if ticket:
            guard.update(ticket, outline, task_id)
        supplied = {}
        for c in checks:
            key = c.requirement
            if key not in items or key in supplied:
                raise ValueError("Unknown or duplicate criterion " + key)
            if key in state["hashes"] and c.assertion_digest() != state["hashes"][key]:
                raise ValueError("Cannot change an existing assertion for " + key)
            supplied[key] = c
        missing = set(state["hashes"]) - locked.keys() - supplied.keys()
        if missing:
            raise ValueError(
                "Resubmit original checks after restart: " + ", ".join(sorted(missing))
            )
        rows = []
        weak = set()
        previous = state.get("passed_ids", [])
        metadata = []
        for key, text in items.items():
            c = supplied.get(key) or locked.get(key)
            if (
                c
                and key in state["hashes"]
                and c.assertion_digest() != state["hashes"][key]
            ):
                raise ValueError(
                    "Fixture configuration changed. Review the task again."
                )
            reason = gap(text, c)
            if reason:
                weak.add(key)
                c = None
            rows.append(
                Check(
                    requirement=f"{key} {text}",
                    width=c.width if c else 1280,
                    steps=c.steps if c else [],
                    local=c.local if c else None,
                )
            )
            metadata.append(
                dict(
                    criterion=key,
                    omitted=c is None and not reason,
                    quality_gap=reason,
                    previous_pass=key in previous,
                )
            )
        seen = {}
        for check in rows:
            if check.has_assertion:
                signature = json.dumps(
                    check.model_dump(exclude={"requirement"}), sort_keys=True
                )
                if signature in seen:
                    raise ValueError(
                        f"Identical evidence for {seen[signature]} and {check.requirement}. Test each outcome separately."
                    )
                seen[signature] = check.requirement
        plan = Plan(url=url, checks=rows)
        locked.update(
            {
                k: v.model_copy(deep=True)
                for k, v in supplied.items()
                if v.has_assertion and k not in weak
            }
        )
        state.update(
            hashes={k: v.assertion_digest() for k, v in locked.items()},
            pending=list(items),
            run_id=None,
        )
        checkpoint(task_id, state)
        data = run_checks(plan, metadata)
        state.update(
            pending=list(data["pending"]),
            run_id=data["run_id"],
            passed_ids=[k for k in items if k not in data["pending"]],
        )
        checkpoint(task_id, state)
        if ticket:
            guard.update(ticket, outline, task_id, data)
        data["checks_passed"] = data["verified"]
        data["audit_required"] = bool(
            (ticket or state.get("prompt_sha256")) and data["checks_passed"]
        )
        if data["audit_required"]:
            data["verified"] = False
        if compact:
            return {
                k: data[k]
                for k in (
                    "run_id",
                    "verified",
                    "stages",
                    "completed_steps",
                    "audit_required",
                    "checks_passed",
                    "pending",
                    "quality_gaps",
                    "regressions",
                    "coverage_percent",
                    "report",
                )
            }
        return data


def audit_task(task_id: str, original_prompt: str) -> dict:
    """Recheck scope and evidence. Use the original prompt, or the outline for legacy unguarded begin_task. Finalize guarded runs without rerunning tests."""
    from .evidence import get_verification_status

    state, _, lock = _lookup(task_id)
    with lock:
        expected = state.get("prompt_sha256")
        items = parse(state["outline"])
        matches = guard.digest(original_prompt) == (
            expected or guard.digest(state["outline"])
        )
        result = dict(
            task_id=task_id,
            scope_matches=matches,
            scope_source="prompt" if expected else "outline",
            verified=False,
            pending=list(items),
            coverage_percent=0,
            run_id=state["run_id"],
            criteria=items,
        )
        if not state["run_id"]:
            return result
        data = get_verification_status(state["run_id"])
        if [(r.get("criterion"), r["requirement"]) for r in data["results"]] != [
            (k, f"{k} {v}") for k, v in items.items()
        ]:
            raise ValueError("Recorded scope mismatch")
        result.update(
            {
                k: data[k]
                for k in (
                    "pending",
                    "regressions",
                    "quality_gaps",
                    "coverage_percent",
                    "invalid_evidence",
                    "report",
                )
            }
        )
        result["verified"] = matches and data["verified"]
        if state["guard_id"]:
            result["verified"] = guard.finalize(
                state["guard_id"], task_id, state["run_id"], result["verified"]
            )
        return result
