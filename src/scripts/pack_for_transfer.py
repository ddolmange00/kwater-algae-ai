# -*- coding: utf-8 -*-
"""데이터 패키지 전송 준비 — 라벨을 압축하고 무결성 검사표를 만든다.

    python src/scripts/pack_for_transfer.py                     # 이 PC 에서: 압축 + 검사표
    python src/scripts/pack_for_transfer.py --unpack            # 서버에서: 복원 + 검증
    python src/scripts/pack_for_transfer.py --verify            # 검증만

왜 라벨만 압축하나 (실측)
------------------------
    y.u8    2.5%  → 5.49GB 가 140MB       ← 값이 0/1/255 세 개뿐이라 극단적으로 잘 줄어든다
    x.f16  80.1%  → 55GB 가 44GB          ← 압축에 20분, 유선 전송 절감은 2분. 손해다

**라벨 임계는 아직 확정 중이다.** 바뀌면 y 만 다시 만들어 보내면 되는데,
140MB 면 wifi 로도 몇 초다. 이게 x/y 를 분리 저장한 이유의 실현이다.
"""
import argparse
import gzip
import hashlib
import json
import os
import shutil
import sys
import time

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT = os.path.join(PROJ, "data", "06_dataset", "algae_v1")

# gzip 해서 보낼 것 — 라벨은 값이 0/1/255 셋뿐이라 1.9% 로 줄어든다.
# 임계 4벌(y_p95/p90/p85/p80.u8)도 자동으로 잡는다: 각 5.5GB → 105MB.
# **x.f16 55GB 는 4벌이 공유하므로 한 번만 보내면 된다.**
def gz_targets(d):
    return sorted(f for f in os.listdir(d)
                  if f.startswith("y") and f.endswith(".u8")) if os.path.isdir(d) else ["y.u8"]

# 그대로 보낼 것 (없으면 건너뜀). stats.f32 를 빼면 학습이 느린 경로로 돈다 (실측 2배).
RAW_TARGETS = ["x.f16", "index.json", "stats.f32", "variants.json",
               "threshold_variants.json", "hf_cache.zip"]
CHECKFILE = "MANIFEST.json"
WEIGHTS_ZIP = "hf_cache.zip"


def head_tail_hash(path, chunk=8 << 20):
    """앞·뒤 8MB 와 크기로 지문을 만든다.

    55GB 전체 해시는 5분 넘게 걸린다. 전송 사고는 대부분 **잘림**이라
    크기 + 양끝이면 실질적으로 잡힌다. (완전 검증이 필요하면 --full)
    """
    n = os.path.getsize(path)
    h = hashlib.sha256()
    h.update(str(n).encode())
    with open(path, "rb") as f:
        h.update(f.read(chunk))
        if n > chunk * 2:
            f.seek(-chunk, os.SEEK_END)
            h.update(f.read(chunk))
    return n, h.hexdigest()[:32]


def full_hash(path, chunk=64 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return os.path.getsize(path), h.hexdigest()[:32]


def gz(src, dst):
    t0 = time.time()
    n = os.path.getsize(src)
    with open(src, "rb") as fi, gzip.open(dst, "wb", compresslevel=1) as fo:
        shutil.copyfileobj(fi, fo, 64 << 20)
    m = os.path.getsize(dst)
    print(f"  {os.path.basename(src)} → {os.path.basename(dst)}  "
          f"{n/1e9:.2f}GB → {m/1e9:.3f}GB ({m/n*100:.1f}%, {time.time()-t0:.0f}s)")


def gunz(src, dst):
    t0 = time.time()
    with gzip.open(src, "rb") as fi, open(dst, "wb") as fo:
        shutil.copyfileobj(fi, fo, 64 << 20)
    print(f"  {os.path.basename(src)} → {os.path.basename(dst)}  "
          f"{os.path.getsize(dst)/1e9:.2f}GB ({time.time()-t0:.0f}s)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=DEFAULT)
    ap.add_argument("--unpack", action="store_true", help="서버에서 .gz 를 풀고 검증한다")
    ap.add_argument("--verify", action="store_true", help="검증만 한다")
    ap.add_argument("--full", action="store_true", help="전체 해시 (느리지만 완전)")
    ap.add_argument("--no-weights", action="store_true",
                    help="사전학습 가중치를 패키지에 넣지 않는다")
    a = ap.parse_args()

    d = a.data
    hasher = full_hash if a.full else head_tail_hash
    mpath = os.path.join(d, CHECKFILE)

    if a.unpack:
        print(f"[복원] {d}")
        # 복원은 **받은 .gz 를 기준**으로 한다 (보낸 쪽 목록을 모르므로)
        for f in sorted(os.listdir(d)):
            if f.startswith("y") and f.endswith(".u8.gz"):
                gunz(os.path.join(d, f), os.path.join(d, f[:-3]))
        zp = os.path.join(d, WEIGHTS_ZIP)
        if os.path.exists(zp):
            home = os.path.join(d, "hf_home")
            shutil.unpack_archive(zp, home)
            print(f"  {WEIGHTS_ZIP} → hf_home/hub/")
            print(f"\n  ※ 사전학습 가중치를 쓰려면:  export HF_HOME={home}")
        a.verify = True

    if a.verify:
        if not os.path.exists(mpath):
            print(f"[오류] {CHECKFILE} 가 없다. 보내는 쪽에서 먼저 만들어야 한다.")
            sys.exit(1)
        man = json.load(open(mpath, encoding="utf-8"))
        print(f"[검증] 기준 {man['created']} · {'전체' if man['full'] else '앞뒤'} 해시")
        bad = 0
        for name, rec in man["files"].items():
            p = os.path.join(d, name)
            if not os.path.exists(p):
                print(f"  ✗ {name:<14} 파일 없음")
                bad += 1
                continue
            n, h = (full_hash if man["full"] else head_tail_hash)(p)
            ok = (n == rec["bytes"] and h == rec["hash"])
            print(f"  {'✓' if ok else '✗'} {name:<14} {n/1e9:8.3f}GB"
                  + ("" if ok else f"  ← 기준 {rec['bytes']/1e9:.3f}GB / 해시 불일치"))
            bad += (not ok)
        print(f"\n{'[통과] 모든 파일 일치' if not bad else f'[실패] {bad}건 불일치 — 다시 전송할 것'}")
        sys.exit(1 if bad else 0)

    # ── 보내는 쪽: 압축 + 검사표 ──────────────────────────────────────────
    print(f"[준비] {d}")
    targets = gz_targets(d)          # y.u8 + 임계 4벌(y_p*.u8) 자동 수집
    for t in targets:
        src = os.path.join(d, t)
        if os.path.exists(src):
            gz(src, src + ".gz")

    # 사전학습 가중치를 같이 넣는다.
    # UBAI 는 교내망 전용이라 huggingface 에 못 나갈 수 있고, 그러면
    # encoder_weights="imagenet" 이 서버에서 실패한다. 미리 들고 간다.
    if not a.no_weights:
        cache = os.environ.get("HF_HOME") or os.path.join(
            os.path.expanduser("~"), ".cache", "huggingface")
        hub = os.path.join(cache, "hub")
        if os.path.isdir(hub):
            tmp = os.path.join(d, "_hf_tmp", "hub")
            shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
            shutil.copytree(hub, tmp, ignore=shutil.ignore_patterns(".locks"))
            zp = os.path.join(d, WEIGHTS_ZIP)
            if os.path.exists(zp):
                os.remove(zp)
            shutil.make_archive(zp[:-4], "zip", os.path.dirname(tmp))
            shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
            print(f"  사전학습 가중치 → {WEIGHTS_ZIP}  {os.path.getsize(zp)/1e6:.0f} MB "
                  f"(서버에서 풀고 HF_HOME 지정 → 인터넷 없이 로드)")
        else:
            print("  [주의] huggingface 캐시가 없다. 서버에서 인터넷이 안 되면 "
                  "--pretrained none 으로만 학습 가능하다")

    files, tot = {}, 0
    for name in [t + ".gz" for t in targets] + RAW_TARGETS:
        p = os.path.join(d, name)
        if not os.path.exists(p):
            continue
        n, h = hasher(p)
        files[name] = {"bytes": n, "hash": h}
        tot += n
    json.dump({"created": time.strftime("%Y-%m-%d %H:%M:%S"),
               "full": a.full, "files": files},
              open(mpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print(f"\n[전송 목록] 총 {tot/1e9:.2f} GB")
    for name, rec in files.items():
        print(f"  {name:<14} {rec['bytes']/1e9:8.3f} GB")
    print(f"  {CHECKFILE:<14} {os.path.getsize(mpath)/1e3:8.1f} KB")
    print(f"\n※ 전송 후 서버에서:  python pack_for_transfer.py --data <경로> --unpack")


if __name__ == "__main__":
    main()
