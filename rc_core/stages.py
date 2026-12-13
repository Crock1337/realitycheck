"""Aggregate independent criteria without giving partial work a passing grade."""


def summarize(data):
    rows = data["results"]
    if not rows or "criterion" not in rows[0]:
        return data
    groups = {}
    for row in rows:
        number = int(row["criterion"].split(".")[0])
        groups.setdefault(number, []).append(row)
    stages = []
    for number, items in groups.items():
        passed = sum(r["status"] == "PASS" for r in items)
        if passed == len(items):
            status = "DONE"
        elif passed:
            status = "PARTIAL"
        elif all(r["omitted"] for r in items):
            status = "SKIPPED"
        elif any(r["status"] == "FAIL" for r in items):
            status = "FAILED"
        else:
            status = "UNVERIFIED"
        stages.append(
            dict(number=number, status=status, passed=passed, total=len(items))
        )
    data.update(
        coverage_percent=round(
            100 * sum(row["status"] == "PASS" for row in rows) / len(rows), 2
        ),
        quality_gaps={
            r["criterion"]: r["quality_gap"] for r in rows if r.get("quality_gap")
        },
        regressions=[
            r["criterion"]
            for r in rows
            if r.get("previous_pass") and r["status"] != "PASS"
        ],
        stages=stages,
        completed_steps=sum(s["status"] == "DONE" for s in stages),
        pending=[r["criterion"] for r in rows if r["status"] != "PASS"],
    )
    return data
