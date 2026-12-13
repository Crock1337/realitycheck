"""Command-line entry point and compatible Python imports."""

import argparse
import json
from pathlib import Path

from pydantic import ValidationError

from rc_core.evidence import (
    capture_screenshot,
    collect_console_errors,
    compare_runs,
    generate_report,
    get_verification_status,
)
from rc_core.models import Check, Plan, Step, Strict, verify_requirements
from rc_core.runner import (
    check_responsive,
    dependency_status,
    measure_performance,
    verify,
)
from rc_core.tasks import audit_task, begin_prompt, begin_task, verify_task

__all__ = [
    "Plan",
    "Step",
    "Check",
    "verify_requirements",
    "verify",
    "check_responsive",
    "measure_performance",
    "dependency_status",
    "capture_screenshot",
    "compare_runs",
    "collect_console_errors",
    "generate_report",
    "get_verification_status",
]


class TaskFile(Strict):
    url: str
    outline: str | None = None
    prompt: str | None = None
    checks: list[Check]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", nargs="?", type=Path)
    parser.add_argument(
        "--validate", action="store_true", help="Check a plan without opening Chromium"
    )
    parser.add_argument("--expect-sha256", help="Require the reviewed plan hash")
    parser.add_argument(
        "--task",
        action="store_true",
        help="Verify a numbered task file and print step outcomes",
    )
    parser.add_argument(
        "--review-changes",
        action="store_true",
        help="Review tracked additions in the current Git project",
    )
    parser.add_argument(
        "--analyze", metavar="PROMPT", help="Preview automatic task detection"
    )
    args = parser.parse_args()
    if args.review_changes or args.analyze is not None:
        if (
            args.plan
            or args.validate
            or args.task
            or args.expect_sha256
            or (args.review_changes and args.analyze is not None)
        ):
            parser.error("Use one preview command at a time")
        if args.review_changes:
            import subprocess

            from rc_core.review import review

            try:
                info = review(Path.cwd())
            except (OSError, subprocess.CalledProcessError):
                parser.error("Review requires Git and a repository with a HEAD commit")
        else:
            from rc_core.guard import analyze_prompt

            info = analyze_prompt(args.analyze)
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return 0
    if not args.plan:
        if args.task or args.validate or args.expect_sha256 is not None:
            parser.error("Provide a plan file")
        from rc_core.server import create_server

        create_server().run(transport="stdio")
        return 0
    try:
        if args.task:
            if args.validate or args.expect_sha256 is not None:
                parser.error("--task is separate from plan preview and hash arguments")
            task = TaskFile.model_validate_json(args.plan.read_bytes())
            if (task.prompt is None) == (task.outline is None):
                parser.error("Supply exactly one of prompt or outline")
            task_info = (
                begin_prompt(task.url, task.prompt)
                if task.prompt is not None
                else begin_task(task.url, task.outline)
            )
            key = task_info["task_id"]
            result = verify_task(key, task.checks)
            audit = audit_task(
                key, task.prompt if task.prompt is not None else task.outline
            )
            result.update(audit)
            for row in result["stages"]:
                print(
                    f"{row['number']:02}  {row['status']:<12} {row['passed']}/{row['total']}"
                )
            verdict = "COMPLETE" if result["verified"] else "INCOMPLETE"
            print(
                f"{verdict}  {result['completed_steps']}/{len(result['stages'])} steps"
            )
            print("Criterion coverage", str(result["coverage_percent"]) + "%")
            for key, reason in result["quality_gaps"].items():
                print(key, reason)
            if result["pending"]:
                print("Pending", ", ".join(result["pending"]))
            print(result["report"])
            return int(not result["verified"])
        plan = Plan.model_validate_json(args.plan.read_bytes())
    except OSError as exc:
        parser.error(str(exc))
    except ValidationError as exc:
        parser.error(
            str(
                exc.errors(
                    include_input=False, include_url=False, include_context=False
                )
            )
        )
    except ValueError as exc:
        parser.error(str(exc))
    if args.expect_sha256 is not None and plan.digest() != args.expect_sha256:
        parser.error("Plan changed since preview. Review it again.")
    result = verify_requirements(plan) if args.validate else verify(plan)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return (
        int(bool(result["unverified"]))
        if args.validate
        else int(not result["verified"])
    )


if __name__ == "__main__":
    raise SystemExit(main())
