# -*- coding: utf-8 -*-
"""학습 산출물 보관 — 정답지가 바뀌면 옛 결과를 **지우지 않고 옮긴다**.

노트북 두 곳(`v1/10_fetch_data`, `v1/20_train`)이 같이 쓴다. 표준 라이브러리만 쓰므로
venv 가 아닌 커널에서 임포트해도 된다.

    import sys; sys.path.insert(0, str(PROJECT / 'v1'))
    from tools.runs_archive import sha_of, stow, tidy

판단 기준은 `runs/<arch>/dataset.json` 에 적힌 **데이터 커밋 해시**다. 학습을 시작할 때
`20_train` 이 그 파일을 남기고, 다음 실행이 그걸 읽어 "같은 정답지인가"를 본다.
옛 학습에는 이 파일이 없으므로 None 이 나오고, 그러면 다른 정답지로 취급한다.
"""
import json
import os
import shutil
import time
from pathlib import Path


def sha_of(run_dir):
    """그 학습이 쓴 데이터 커밋. 파일이 없으면 None (= 재라벨링 이전 학습)."""
    f = Path(run_dir) / "dataset.json"
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("sha")
    except Exception:
        return None


def dir_mb(p):
    t = 0
    for r, _, fs in os.walk(p):
        for f in fs:
            try:
                t += os.path.getsize(os.path.join(r, f))
            except OSError:
                pass
    return t / 1024 ** 2


def stow(p, why, archive_root, stamp=None, quiet=False):
    """지우지 말고 <archive_root>/prerelabel_<stamp>/ 로 옮긴다."""
    p = Path(p)
    if not p.exists():
        return None
    stamp = stamp or time.strftime("%Y%m%d_%H%M")
    dst = Path(archive_root) / ("prerelabel_" + stamp) / p.name
    n = 1
    while dst.exists():
        dst = dst.with_name("%s_%d" % (p.name, n))
        n += 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    mb = dir_mb(p)
    shutil.move(str(p), str(dst))
    if not quiet:
        print("  %-12s -> archive/%s/%s   (%.0f MB · %s)"
              % (p.name, dst.parent.name, dst.name, mb, why))
    return dst


def tidy(project, runs, log_dir, data_sha, archs=("unet", "attunet"), stamp=None):
    """다른 정답지로 돈 산출물을 전부 옮긴다. 옮긴 경로 목록을 돌려준다."""
    project, runs, log_dir = Path(project), Path(runs), Path(log_dir)
    archive = project / "archive"
    stamp = stamp or time.strftime("%Y%m%d_%H%M")
    moved = []
    for a in archs:
        p = runs / a
        if not p.exists():
            continue
        s = sha_of(p)
        if s == data_sha:
            print("  %-12s 같은 데이터로 돈 결과 -> 그대로 둔다 (이어서 학습)" % a)
            continue
        moved.append(stow(p, "옛 정답지" if s is None else "데이터 %s" % s[:8],
                          archive, stamp))
    # 로그·평가 산출물도 옛 라벨 기준이다. 학습 결과를 옮겼을 때만 같이 옮긴다.
    if moved:
        for p in (log_dir, project / "report", project / "preds"):
            if p.exists() and any(p.iterdir()):
                moved.append(stow(p, "옛 라벨 기준 산출물", archive, stamp))
    runs.mkdir(exist_ok=True)
    log_dir.mkdir(exist_ok=True)
    if not moved:
        print("  옮길 것 없음 — 깨끗한 상태에서 시작한다")
    else:
        print()
        print("%d개를 archive/prerelabel_%s/ 로 옮겼다. 지우지 않았다." % (len(moved), stamp))
        print("재라벨링 전후 비교에 그대로 쓸 수 있다.")
    return moved


def record(run_dir, **fields):
    """이 학습이 어느 정답지로 돌았는지 남긴다 (다음 실행이 이걸 읽는다)."""
    p = Path(run_dir)
    p.mkdir(parents=True, exist_ok=True)
    (p / "dataset.json").write_text(
        json.dumps(fields, ensure_ascii=False, indent=1), encoding="utf-8")
