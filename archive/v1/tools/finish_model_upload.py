# -*- coding: utf-8 -*-
"""서버가 올린 모델을 로컬로 받고 repo 를 정리한다 (로컬 PC 에서 실행).

    python v1/tools/finish_model_upload.py

서버 업로드가 어느 경로로 됐든 알아서 처리한다:
  - <arch>/best.pt 가 있으면            → 그대로 다운로드
  - best.pt.part000... 조각만 있으면    → 조각 다운로드 → sha256 검증 → 재조립
                                          → 정식 best.pt 업로드(로컬은 스토리지 됨) → 조각 삭제
받은 파일은 runs/<arch>/ 에 두므로 곧바로 eval_all.py --runs runs 가 돈다.
"""
import hashlib
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")     # Windows DLL 차단 우회
from huggingface_hub import HfApi, hf_hub_download

REPO = "Haejyn/kwater-drone-algae-models"
ARCHS = ["unet", "attunet"]
V1 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # v1/ — greenalgae import 용
ROOT = os.path.dirname(V1)                                          # 리포 루트 — runs/ 는 버전 공용


def fetch(api, repo_path, dst):
    p = hf_hub_download(REPO, repo_path, repo_type="model")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(p, "rb") as s, open(dst, "wb") as d:
        d.write(s.read())
    return dst


def main():
    api = HfApi()
    files = set(api.list_repo_files(REPO, repo_type="model"))
    print("repo 파일 %d개" % len(files))

    for a in ARCHS:
        out_dir = os.path.join(ROOT, "runs", a)
        # 작은 파일들
        for f in ["best.json", "metrics.csv", "config.json"]:
            rp = f"{a}/{f}"
            if rp in files:
                fetch(api, rp, os.path.join(out_dir, f))

        dst = os.path.join(out_dir, "best.pt")
        if f"{a}/best.pt" in files:
            print(f"[{a}] best.pt 존재 → 다운로드")
            fetch(api, f"{a}/best.pt", dst)
        elif f"{a}/best.pt.manifest.json" in files:
            mf = json.loads(open(fetch(api, f"{a}/best.pt.manifest.json",
                                       dst + ".manifest.json"), "rb").read())
            print(f"[{a}] 조각 {mf['n_parts']}개 재조립")
            blob = b""
            for i in range(mf["n_parts"]):
                blob += open(fetch(api, f"{a}/best.pt.part%03d" % i,
                                   dst + ".part%03d" % i), "rb").read()
            assert len(blob) == mf["size"], f"{a}: 크기 불일치"
            assert hashlib.sha256(blob).hexdigest() == mf["sha256"], f"{a}: sha256 불일치"
            open(dst, "wb").write(blob)
            print(f"[{a}] 검증 OK ({len(blob)/1048576:.1f}MB) → 정식 best.pt 업로드")
            api.upload_file(path_or_fileobj=dst, path_in_repo=f"{a}/best.pt",
                            repo_id=REPO, repo_type="model",
                            commit_message=f"assemble {a}/best.pt from parts")
            # 조각·매니페스트·로컬 임시 정리
            for i in range(mf["n_parts"]):
                api.delete_file(f"{a}/best.pt.part%03d" % i, REPO, repo_type="model",
                                commit_message="cleanup parts")
                os.remove(dst + ".part%03d" % i)
            api.delete_file(f"{a}/best.pt.manifest.json", REPO, repo_type="model",
                            commit_message="cleanup manifest")
            os.remove(dst + ".manifest.json")
            print(f"[{a}] repo 정리 완료")
        else:
            raise SystemExit(f"{a}: best.pt 도 조각도 없다 — 서버 업로드 확인")

        # 로드 검증
        import torch
        sys.path.insert(0, V1)
        from greenalgae.model import get_model
        ck = torch.load(dst, map_location="cpu", weights_only=False)
        m = get_model(ck.get("arch", a), 5, ck.get("base", 32))
        m.load_state_dict(ck["model"])
        print(f"[{a}] 로드 검증 OK — best ep{ck['epoch']} val IoU {ck['best']:.4f} "
              f"tau {ck.get('tau', 0.5):.2f}")

    print("\n전부 완료. 다음:")
    print("  python v1/tools/eval_all.py --data ./dataset --runs runs --out report")
    print("  python v1/tools/make_report.py --report report")


if __name__ == "__main__":
    main()
