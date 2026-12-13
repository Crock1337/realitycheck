"""The guard saves a digest and evidence references. Run reports contain criterion labels."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from uuid import uuid4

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


def update(ticket, outline, task_id, result=None):
    key, nonce = ticket.split(".", 1)
    state = read(key)
    if not state or state.get("nonce") != nonce or state["digest"] != digest(outline):
        raise ValueError(
            "Prompt changed or expired. Use the exact original numbered lines."
        )
    if state.get("task_id", task_id) != task_id:
        raise ValueError("Continue the original task " + state["task_id"])
    state["task_id"] = task_id
    state["complete"] = bool(result and result["verified"])
    state["pending"] = result["pending"] if result else ["verification pending"]
    state["images"] = (
        [
            [str(Path(result["report"]).with_name(r["image"])), r["image_sha256"]]
            for r in result["results"]
        ]
        if state["complete"]
        else []
    )
    save(key, state)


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
        first, _, outline = prompt.partition("\n")
        if first.strip() != "RC!":
            lines = [line.strip() for line in prompt.splitlines() if line.strip()]
            numbered = len(lines) >= 2 and all(
                re.match(r"^\d+[.)]\s+", line) for line in lines
            )
            if numbered and re.search(r"http://(?:127\.0\.0\.1|localhost):\d+", prompt):
                outline = prompt
            else:
                outline = ""
        if not outline.strip():
            (ROOT / key).unlink(missing_ok=True)
            return {}
        nonce = uuid4().hex
        save(key, dict(nonce=nonce, digest=digest(outline), attempts=0))
        message = (
            f"RealityCheck strict mode. Call begin_task with guard_id={key}.{nonce}, "
            "outline equal to all numbered lines verbatim (omit the RC! header) and the trusted local app URL. "
            "Each | separates criteria. Submit one check per criterion ID via verify_task before finishing. Rerun all on fixes. Never claim unsupported checks passed. "
            "If blocked report INCOMPLETE and the exact blocker."
        )
        return {
            "hookSpecificOutput": {"hookEventName": kind, "additionalContext": message}
        }
    if kind != "Stop":
        return {}
    state = read(key)
    if not state:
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
    pending = ", ".join(
        state.get("pending") or ["missing verification or changed evidence"]
    )
    return {
        "decision": "block",
        "reason": f"RealityCheck INCOMPLETE. Pending: {pending}. "
        f"Continue task {state.get('task_id', 'via begin_task')}. Fix only authorized work, "
        "then call verify_task on the same scope. If impossible give an honest INCOMPLETE "
        f"report with blockers. Reminder {state['attempts']}/3.",
    }


if __name__ == "__main__":
    print(json.dumps(handle(json.load(sys.stdin))))
