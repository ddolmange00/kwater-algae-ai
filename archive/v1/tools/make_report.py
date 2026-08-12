# -*- coding: utf-8 -*-
"""eval_all.py 산출물 → 자체 완결 HTML 리포트 (report/index.html).

    python v1/tools/make_report.py --report report

브라우저로 열면: 요약 표 + 분포 그림 + 전체 캡처 썸네일 그리드.
날짜/분할 필터, IoU·FP·FN 정렬, 클릭하면 6패널 원본(full/) 새 탭.
이미지는 상대경로 링크라 report/ 폴더째 zip 으로 공유하면 된다.
"""
import argparse
import csv
import json
import os
import sys
from collections import defaultdict

try:
    sys.stdout.reconfigure(encoding="utf-8")   # Windows cp949 콘솔 대비
except Exception:
    pass

HTML = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>녹조 탐지 결과 리포트</title>
<style>
:root {{ --surface:#fcfcfb; --ink:#0b0b0b; --muted:#52514e; --line:#d9d8d4;
        --unet:#2a78d6; --attunet:#eb6834; }}
* {{ box-sizing:border-box; margin:0; }}
body {{ background:var(--surface); color:var(--ink);
       font:14px/1.55 -apple-system,'Segoe UI','Malgun Gothic',sans-serif; padding:24px; }}
h1 {{ font-size:20px; margin-bottom:4px; }}
h2 {{ font-size:15px; margin:28px 0 10px; }}
.sub {{ color:var(--muted); font-size:12.5px; }}
table {{ border-collapse:collapse; margin-top:10px; }}
th,td {{ padding:5px 14px 5px 0; text-align:right; font-variant-numeric:tabular-nums; }}
th {{ color:var(--muted); font-weight:600; border-bottom:1px solid var(--line); }}
td:first-child, th:first-child {{ text-align:left; }}
.figs {{ display:flex; flex-wrap:wrap; gap:14px; margin-top:10px; }}
.figs img {{ max-width:560px; width:100%; border:1px solid var(--line); border-radius:6px; }}
.bar {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center;
       position:sticky; top:0; background:var(--surface); padding:10px 0;
       border-bottom:1px solid var(--line); z-index:5; }}
select,button {{ font:inherit; padding:4px 8px; border:1px solid var(--line);
               border-radius:6px; background:#fff; color:var(--ink); }}
button.on {{ background:var(--ink); color:#fff; border-color:var(--ink); }}
#grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(340px,1fr));
        gap:12px; margin-top:14px; }}
.card {{ border:1px solid var(--line); border-radius:8px; overflow:hidden; background:#fff; }}
.card img {{ width:100%; display:block; }}
.meta {{ padding:6px 9px; font-size:12px; display:flex; justify-content:space-between;
        color:var(--muted); }}
.meta b {{ color:var(--ink); font-weight:600; }}
.u {{ color:var(--unet); font-weight:600; }} .a {{ color:var(--attunet); font-weight:600; }}
.badge {{ font-size:10.5px; padding:1px 6px; border-radius:8px; border:1px solid var(--line); }}
#count {{ color:var(--muted); font-size:12.5px; margin-left:auto; }}
</style></head><body>
<h1>드론 다중분광 녹조 탐지 — 전수 결과 리포트</h1>
<div class="sub">{subtitle}</div>

<h2>요약 (캡처 중앙값 IoU)</h2>
{summary_table}

<h2>분포</h2>
<div class="figs">
<img src="figs/iou_hist.png"><img src="figs/iou_by_date.png">
<img src="figs/pr_scatter.png"><img src="figs/model_scatter.png">
<img src="figs/tau_sweep.png">
</div>

<h2>전체 캡처 <span class="sub">(썸네일: RGB · UNet 오차 · AttUNet 오차 — 클릭하면 6패널 원본)</span></h2>
<div class="bar">
  분할 <select id="fSplit"><option value="">전체</option>{split_opts}</select>
  날짜 <select id="fDate"><option value="">전체</option>{date_opts}</select>
  정렬 <select id="fSort">
    <option value="iou_asc">IoU 낮은 순 (문제 캡처 먼저)</option>
    <option value="iou_desc">IoU 높은 순</option>
    <option value="fp_desc">과검출(FP) 많은 순</option>
    <option value="fn_desc">미검출(FN) 많은 순</option>
    <option value="name">캡처 이름 순</option>
  </select>
  <span id="count"></span>
</div>
<div id="grid"></div>

<script>
const CAPS = {caps_json};
const grid = document.getElementById('grid');
const KEY = {{ iou_asc:c=>c.min_iou, iou_desc:c=>-c.min_iou,
              fp_desc:c=>-c.max_fp, fn_desc:c=>-c.max_fn, name:c=>c.id }};
function render() {{
  const sp = fSplit.value, dt = fDate.value, sort = fSort.value;
  let rows = CAPS.filter(c => (!sp || c.split===sp) && (!dt || c.date===dt));
  const k = KEY[sort];
  rows.sort((x,y)=>{{ const a=k(x), b=k(y); return a<b?-1:a>b?1:0; }});
  document.getElementById('count').textContent = rows.length + '캡처';
  grid.innerHTML = rows.slice(0, 1200).map(c => `
    <div class="card">
      <a href="full/${{c.id}}.jpg" target="_blank"><img loading="lazy" src="thumb/${{c.id}}.jpg"></a>
      <div class="meta">
        <span><b>${{c.date}}</b> ${{c.cap}} <span class="badge">${{c.split}}</span></span>
        <span><span class="u">U ${{c.u.toFixed(3)}}</span> · <span class="a">A ${{c.a.toFixed(3)}}</span></span>
      </div>
    </div>`).join('');
}}
[fSplit, fDate, fSort].forEach(el => el.onchange = render);
render();
</script>
</body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default="report")
    a = ap.parse_args()

    rows = list(csv.DictReader(open(os.path.join(a.report, "metrics_per_capture.csv"),
                                    encoding="utf-8")))
    by_cap = defaultdict(dict)
    for r in rows:
        by_cap[(r["date"], r["capture"], r["split"])][r["arch"]] = r

    caps = []
    for (d, c, sp), models in sorted(by_cap.items()):
        u = models.get("unet"); at = models.get("attunet")
        if not (u and at):
            continue
        caps.append(dict(
            id=f"{d}_{c}", date=d, cap=c, split=sp,
            u=float(u["iou"]), a=float(at["iou"]),
            min_iou=min(float(u["iou"]), float(at["iou"])),
            max_fp=max(int(u["fp"]), int(at["fp"])),
            max_fn=max(int(u["fn"]), int(at["fn"]))))

    # 요약 표
    import statistics
    summ = ["<table><tr><th>모델</th>"]
    splits = sorted({c["split"] for c in caps}, key=["val", "test", "train"].index)
    for sp in splits:
        summ[0] += f"<th>{sp} 중앙값</th><th>{sp} 평균</th>"
    summ[0] += "<th>n</th></tr>"
    for arch, key in [("UNet", "u"), ("Attention UNet", "a")]:
        cells = f"<tr><td>{arch}</td>"
        n = 0
        for sp in splits:
            v = [c[key] for c in caps if c["split"] == sp]
            n = max(n, len(v))
            cells += (f"<td>{statistics.median(v):.4f}</td><td>{statistics.mean(v):.4f}</td>"
                      if v else "<td>-</td><td>-</td>")
        summ.append(cells + f"<td>{n}</td></tr>")
    summ.append("</table>")

    dates = sorted({c["date"] for c in caps})
    html = HTML.format(
        subtitle="캡처 %d개 · 날짜 %d개 · 라벨 임계 NDCI −0.03 · 판정 τ는 각 모델 체크포인트 기록값"
                 % (len(caps), len(dates)),
        summary_table="".join(summ),
        split_opts="".join(f'<option>{s}</option>' for s in splits),
        date_opts="".join(f'<option>{d}</option>' for d in dates),
        caps_json=json.dumps(caps, ensure_ascii=False))

    out = os.path.join(a.report, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print("리포트:", out, "(%d캡처)" % len(caps))
    print("공유: report/ 폴더째 zip (이미지가 상대경로라 그대로 열린다)")


if __name__ == "__main__":
    main()
