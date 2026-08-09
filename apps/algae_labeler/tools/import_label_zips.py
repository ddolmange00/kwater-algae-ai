# -*- coding: utf-8 -*-
"""팀이 공유한 라벨 zip 을 `data/04_labels/` 로 풀어 넣는다 (label·edit 만).

    python tools/import_label_zips.py            # 실행
    python tools/import_label_zips.py --dry      # 계획만 출력

왜 스크립트인가
---------------
- 공유 zip 이 **중첩 zip**(zip 안에 촬영일별 zip)인 것과 평면인 것이 섞여 있다
- `_draft.npy` `_valid.npy` 까지 든 것이 있는데(2.5GB) **이미 `data/02_interim` 에 있으므로 받을 필요가 없다**
- **덮어쓰기 순서가 중요하다** — 전량본을 먼저, 재라벨·수정본을 나중에 풀어야
  최신 교정이 살아남는다. 폴더 이름 앞의 숫자가 그 순서다
  (`restore_labels.py` 가 `sorted()` 로 훑으며 뒤에 온 것이 앞을 덮는다)

받은 뒤에는 `restore_labels.py` 를 돌려 `data/02_interim` 으로 반입한다.
"""
import argparse
import io
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DST = os.path.join(PROJ, "data", "04_labels")

KEEP = ("_label.npy", "_edit.npy")     # draft·valid 는 02_interim 에 이미 있다

# (zip 파일명, 풀어 넣을 폴더명) — 폴더명 앞 숫자 = 덮어쓰기 순서(작을수록 먼저)
SOURCES = [
    ("22,23 라벨링 팀원A.zip",            "1_팀원A_전량"),
    ("22,23년도 라벨링 정리 팀원B.zip",    "2_팀원B_전량"),
    ("2022_라벨링_edit_label_20260805.zip", "3_원본_20260805"),
    ("2023_라벨링_edit_label_20260805.zip", "3_원본_20260805"),
    ("녹조_재라벨링_팀원A.zip",            "4_팀원A_재라벨"),
    ("22,23년도 라벨링 수정 팀원B.zip",    "5_팀원B_수정"),
]


def _write(dst_dir, name, data, dry):
    """zip 안 경로(name)에서 촬영일 폴더를 살려 저장한다."""
    parts = [p for p in name.replace("\\", "/").split("/") if p and p not in (".", "..")]
    if not parts:
        return 0
    rel = os.path.join(*parts)                 # 예: 20230904/IMG_0012_label.npy
    out = os.path.join(dst_dir, rel)
    if not dry:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as f:
            f.write(data)
    return 1


def extract(zf, dst_dir, dry):
    """평면 zip + 중첩 zip 을 함께 처리. label·edit 만 꺼낸다."""
    n = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        nm = info.filename
        if nm.endswith(KEEP):
            n += _write(dst_dir, nm, zf.read(info), dry)
        elif nm.lower().endswith(".zip"):       # 중첩 zip → 한 겹 더 들어간다
            with zipfile.ZipFile(io.BytesIO(zf.read(info))) as inner:
                for i2 in inner.infolist():
                    if not i2.is_dir() and i2.filename.endswith(KEEP):
                        n += _write(dst_dir, i2.filename, inner.read(i2), dry)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="풀지 않고 개수만 센다")
    ap.add_argument("--src", default=PROJ, help="zip 이 있는 폴더 (기본: 프로젝트 루트)")
    a = ap.parse_args()

    print(f"{'zip':<40}{'→ 폴더':<20}{'label+edit':>12}")
    print("-" * 74)
    total = 0
    for fname, folder in SOURCES:
        p = os.path.join(a.src, fname)
        if not os.path.isfile(p):
            print(f"{fname:<40}{'(없음)':<20}{'-':>12}")
            continue
        dst_dir = os.path.join(DST, folder)
        with zipfile.ZipFile(p) as zf:
            n = extract(zf, dst_dir, a.dry)
        total += n
        print(f"{fname:<40}{folder:<20}{n:>12,}")
    print("-" * 74)
    print(f"{'합계':<60}{total:>12,}  (프레임 {total // 2:,}장)")
    if a.dry:
        print("(--dry 였다. 실제로는 아무것도 쓰지 않았다)")
    else:
        print(f"\n다음:  python tools/restore_labels.py    # → data/02_interim 반입")


if __name__ == "__main__":
    main()
