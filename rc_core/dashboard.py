"""Offline, self-contained UI. No analytics, external fonts or scripts."""

import json
from html import escape
from pathlib import Path

from PIL import Image, ImageChops

from .stages import summarize

HEAD = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>RealityCheck / Evidence</title>
<style>
*{box-sizing:border-box}body{background:#10151e;color:#e7edf6;margin:auto;width:min(94%,1040px);font:16px/1.5 system-ui;padding:4vh 0 10vh}
header,nav,summary,.grid{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
header{justify-content:space-between;border-bottom:1px solid #334051;padding-bottom:18px}
strong{letter-spacing:-.5px;font-size:20px}i{font-style:normal;background:#86edc4;color:#123628;padding:2px 8px;border-radius:8px;margin-right:7px}
h1{font-size:clamp(28px,5vw,54px);letter-spacing:-.04em;line-height:1.1;margin-bottom:14px}
p,small{color:#adbccc}small,code{font:13px/1.6 monospace;overflow-wrap:anywhere}
progress{width:100%;accent-color:#79e8bf;height:12px}nav{margin:28px 0 18px;gap:8px}
button,input{background:#161f2e;color:inherit;border:1px solid #364256;padding:10px 14px;border-radius:9px;font:inherit;max-width:100%}
input{margin-left:auto}button,summary{cursor:pointer}button[aria-pressed=true]{background:#cffbe9;color:#123628}
details{background:#192230;border:1px solid #303d50;border-radius:14px;margin:10px 0;padding:18px}
summary{list-style:none}summary:after{content:'+'}details[open] summary:after{content:'−'}
b{font: bold 12px monospace;letter-spacing:.04em;color:#ffd078}.PASS{color:#80eabd}.FAIL{color:#ff939b}
span{flex:1;min-width:145px;overflow-wrap:anywhere}img{display:block;width:100%;border-radius:8px;margin:12px 0}
figure{margin:0;flex:1;min-width:min(270px,100%)}.grid{align-items:start}footer{margin-top:32px}
@media(max-width:650px){input{width:100%}summary{gap:8px}summary span{order:3;flex-basis:100%}button{font-size:13px}}
</style><header><strong><i>✓</i> RealityCheck</strong><small>LOCAL EVIDENCE &nbsp; / &nbsp; 2.3</small></header>"""

FILTER = """<p id="empty" hidden>No matching checks.</p><script>
let filter='ALL';
const search=document.querySelector('input');
function update(){
 let count=0;
 document.querySelectorAll('details').forEach(row=>{
 row.hidden=(filter!=='ALL' && row.dataset.status!==filter)||
 !row.textContent.toLowerCase().includes(search.value.toLowerCase());
 if(!row.hidden) count++;
 });
 document.getElementById('empty').hidden=count!==0;
}
document.querySelectorAll('button').forEach(b=>b.onclick=()=>{
 document.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',x===b));
 filter=b.dataset.status;update();
});
search.oninput=update;
</script></html>"""


def report(folder, rows, digest, run_id, started):
    passed = sum(r["status"] == "PASS" for r in rows)
    data = dict(
        verified=passed == len(rows),
        passed=passed,
        total=len(rows),
        run_id=run_id,
        started=started,
        plan_sha256=digest,
        results=rows,
        report=str(folder / "index.html"),
    )
    summarize(data)
    (folder / "results.json").write_text(json.dumps(data, indent=2), encoding="utf8")
    body = (
        HEAD
        + f"<h1>{passed} of {len(rows)} verified</h1><p>{started} · Open a check for its evidence</p>"
    )
    if "coverage_percent" in data:
        body += f"<p>Criterion coverage {data['coverage_percent']}%</p>"
        if data["regressions"]:
            body += (
                "<p>Regressions · " + escape(", ".join(data["regressions"])) + "</p>"
            )
    for stage in data.get("stages", []):
        body += f"<p>Step {stage['number']} · {escape(stage['status'])} · {stage['passed']}/{stage['total']}</p>"
    body += f'<progress aria-label="Passed" value="{passed}" max="{len(rows)}"></progress><nav>'
    for s in ("ALL", "PASS", "FAIL", "UNVERIFIED"):
        count = sum(s == "ALL" or r["status"] == s for r in rows)
        body += f'<button aria-pressed="{str(s == "ALL").lower()}" data-status="{s}">{s.title()} · {count}</button>'
    body += '<input placeholder="Find a requirement" aria-label="Filter checks"></nav>'
    for i, r in enumerate(rows, 1):
        status = r["status"]
        m = r["metrics"]
        label = escape(r.get("kind") or str(r["width"]) + " px")
        body += f'<details data-status="{status}"><summary><small>{i:02}</small><b class="{status}">{status}</b><span>{escape(r["requirement"])}</span><small>{label}</small></summary>'
        body += f"<p>{escape(r['detail'])}</p>"
        if m.get("load_ms") is not None:
            body += f"<small>Load {m['load_ms']} ms · Errors {m['errors']} · Blocked HTTP requests {m['blocked']}</small>"
        if r.get("receipt"):
            body += f'<a href="{i}.json">JSON evidence</a>'
        if r["image"]:
            body += (
                f'<img loading="lazy" src="{r["image"]}" alt="Check {i} screenshot">'
            )
        body += "</details>"
    body += f"<footer><small>Run {run_id}<br>Plan SHA-256 {digest}</small></footer>"
    (folder / "index.html").write_text(body + FILTER, encoding="utf8")
    return data


def compare(before, after):
    if before["plan_sha256"] != after["plan_sha256"]:
        raise ValueError(
            "Plans differ. Repeat both runs with identical requirements and URL."
        )
    folder = Path(after["report"]).parent
    body = (
        HEAD
        + "<h1>Before &amp; after</h1><p>Pixel changes are review signals. Open each row for images.</p>"
    )
    pending = sum(row["status"] == "UNVERIFIED" for row in after["results"])
    failed = sum(row["status"] == "FAIL" for row in after["results"])
    complete = not (pending or failed)
    label = "All supplied checks passed" if complete else "Verification incomplete"
    body += f"<h2>{label}</h2><p>After · {failed} failed · {pending} unverified</p>"
    changes = []
    for i, (a, b) in enumerate(
        zip(before["results"], after["results"], strict=True), 1
    ):
        item = dict(
            requirement=a["requirement"],
            width=a["width"],
            before=a["status"],
            after=b["status"],
            regression=a["status"] == "PASS" and b["status"] != "PASS",
            changed_pixels=None,
        )
        images = ""
        if a["image"] and b["image"]:
            left = Path(before["report"]).with_name(a["image"])
            right = folder / b["image"]
            if left.is_file() and right.is_file():
                with Image.open(left) as x, Image.open(right) as y:
                    prefix = f"{before['run_id']}-{i}"
                    x.save(folder / f"{prefix}-before.png")
                    paths = [("Before", f"{prefix}-before.png"), ("After", right.name)]
                    if x.size == y.size:
                        diff = ImageChops.difference(x.convert("RGB"), y.convert("RGB"))
                        red, green, blue = diff.split()
                        mask = ImageChops.lighter(red, ImageChops.lighter(green, blue))
                        item["changed_pixels"] = (
                            x.width * x.height - mask.histogram()[0]
                        )
                        item["bounds"] = mask.getbbox()
                        mask.point(lambda v: 255 if v else 0).save(
                            folder / f"{prefix}-diff.png"
                        )
                        paths.append(("Changed pixels", f"{prefix}-diff.png"))
                    images = "".join(
                        f'<figure>{title}<img src="{path}" alt="{title}"></figure>'
                        for title, path in paths
                    )
        changes.append(item)
        count = item["changed_pixels"]
        note = (
            "Images unavailable or different sizes"
            if count is None
            else f"{count:,} changed pixels"
        )
        if a.get("kind"):
            note = "Local assertion · " + escape(b["detail"])
        label = escape(a.get("kind") or str(a["width"]) + " px")
        body += f'<details><summary><b>{a["status"]} → {b["status"]}</b><span>{escape(a["requirement"])}</span><small>{label}</small></summary><p>{note}</p><div class="grid">{images}</div></details>'
    path = folder / f"compare-{before['run_id']}.html"
    path.write_text(body + "</html>", encoding="utf8")
    return dict(
        after_verified=complete,
        failed=failed,
        unverified=pending,
        changes=changes,
        report=str(path),
        regressions=sum(r["regression"] for r in changes),
    )
