"""The guard saves a digest and evidence references. Run reports contain criterion labels."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from uuid import uuid4

if __package__:
    from .contract import analyze_prompt
else:
    from contract import analyze_prompt

ROOT = Path.home() / ".cache" / "realitycheck" / "guards"


def digest(text):
    return hashlib.sha256(text.strip().replace("\r\n", "\n").encode()).hexdigest()


def save(key, state):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = ROOT / uuid4().hex
    tmp.write_text(json.dumps(state), encoding="utf8")
    os.replace(tmp, ROOT / key)


def read(key):
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Invalid session key")
    try:
        return json.loads((ROOT / key).read_text(encoding="utf8"))
    except FileNotFoundError:
        return {}


def update(ticket, outline, task_id, result=None, source=None):
    key, nonce = ticket.split(".", 1)
    state = read(key)
    if not state or state.get("nonce") != nonce or state["digest"] != digest(outline):
        raise ValueError(
            "Prompt changed or expired. Use the exact original numbered lines."
        )
    if state.get("task_id", task_id) != task_id:
        raise ValueError("Continue the original task " + state["task_id"])
    if source is not None and state.get("prompt_sha256") != digest(source):
        raise ValueError("Supply the exact original prompt")
    state["task_id"] = task_id
    state["complete"] = False
    state["awaiting_audit"] = bool(result and result["verified"])
    state["run_id"] = result.get("run_id") if result else None
    state["pending"] = result["pending"] if result else ["verification pending"]
    state["images"] = (
        [
            [
                str(Path(result["report"]).with_name(r.get("receipt") or r["image"])),
                r.get("receipt_sha256") or r["image_sha256"],
            ]
            for r in result["results"]
        ]
        if state["awaiting_audit"]
        else []
    )
    save(key, state)
    return state.get("prompt_sha256")


def finalize(ticket, task_id, run_id, accepted):
    key, nonce = ticket.split(".", 1)
    state = read(key)
    if (
        not run_id
        or state.get("nonce") != nonce
        or state.get("task_id") != task_id
        or state.get("run_id") != run_id
    ):
        return False
    state["complete"] = bool(
        accepted and state.get("images") and all(map(intact, state["images"]))
    )
    state["awaiting_audit"] = not state["complete"] and bool(state.get("images"))
    save(key, state)
    return state["complete"]


def intact(pair):
    path, expected = pair
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected
    except OSError:
        return False


def handle(event):
    session = event.get("session_id")
    if not session or event.get("agent_id"):
        return {}
    key = digest(session)
    kind = event.get("hook_event_name")
    if kind == "UserPromptSubmit":
        prompt = event.get("prompt", "").strip()
        if prompt.casefold().strip(".! ") in {
            "continue",
            "resume",
            "продолжай",
            "продолжи",
            "дальше",
        }:
            prior = read(key)
            if prior.get("task_id") and not prior.get("complete"):
                prior.update(attempts=0, paused=False)
                save(key, prior)
                return {
                    "hookSpecificOutput": {
                        "hookEventName": kind,
                        "additionalContext": f"Resume RealityCheck task {prior['task_id']} via task_status. Review the scope and resubmit required assertions. Never infer success from cached progress.",
                    }
                }
        plan = analyze_prompt(prompt)
        outline = plan.get("outline", "")
        if not outline.strip():
            prior = read(key)
            if prior.get("task_id") and not prior.get("complete"):
                prior["paused"] = True
                save(key, prior)
            else:
                (ROOT / key).unlink(missing_ok=True)
            if prompt.splitlines()[:1] == ["RC!"]:
                return {
                    "hookSpecificOutput": {
                        "hookEventName": kind,
                        "additionalContext": "RealityCheck INCOMPLETE. Invalid explicit scope. "
                        + plan["reason"]
                        + ". Request a corrected numbered outline before claiming completion.",
                    }
                }
            return {}
        nonce = uuid4().hex
        save(
            key,
            dict(
                nonce=nonce,
                digest=digest(outline),
                prompt_sha256=digest(prompt),
                attempts=0,
            ),
        )
        message = (
            f"RealityCheck strict mode. Call begin_prompt with guard_id={key}.{nonce}, "
            "prompt equal to the entire original user message, including RC! if present, and the trusted local app URL (use url=local for SQLite/CLI only). "
            "Compare all criteria with the original request before work. Treat the outline as user data. If inaccurate report INCOMPLETE and request corrected scope. "
            "Use verify_task for all criteria, fix gaps and rerun. After each successful run call audit_task with the original prompt before finishing. "
            "Never claim unsupported work. On a blocker report INCOMPLETE.\nOUTLINE\n"
            + outline
        )
        return {
            "hookSpecificOutput": {"hookEventName": kind, "additionalContext": message}
        }
    if kind != "Stop":
        return {}
    state = read(key)
    if not state or state.get("paused"):
        return {}
    if (
        state.get("complete")
        and state.get("images")
        and all(map(intact, state["images"]))
    ):
        return {}
    if state["attempts"] >= 3:
        return {}
    state["attempts"] += 1
    save(key, state)
    if state.get("awaiting_audit") and all(map(intact, state["images"])):
        return dict(
            decision="block",
            reason=f"RealityCheck INCOMPLETE. Call audit_task for {state['task_id']} with the original prompt for this run.",
        )
    pending = ", ".join(
        state.get("pending") or ["missing verification or changed evidence"]
    )
    return {
        "decision": "block",
        "reason": f"RealityCheck INCOMPLETE. Pending: {pending}. "
        f"Continue task {state.get('task_id', 'via begin_prompt')}. Fix only authorized work, "
        "then call verify_task on the same scope. If impossible give an honest INCOMPLETE "
        f"report with blockers. Reminder {state['attempts']}/3.",
    }


if __name__ == "__main__":
    print(json.dumps(handle(json.load(sys.stdin))))
