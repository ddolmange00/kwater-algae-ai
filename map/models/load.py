"""체크포인트 로더.

체크포인트에는 가중치뿐 아니라 **추론에 반드시 필요한 정보**가 함께 들어 있다.
그중 `mean`/`std` 를 빠뜨리면 결과가 통째로 틀어지므로 항상 같이 꺼내 쓴다.

    ck = {
      'model' : state_dict
      'opt'   : 옵티마이저 상태 (추론에는 불필요)
      'epoch' : 이 가중치가 나온 에폭
      'best'  : 그 에폭의 검증 IoU
      'arch'  : 'unet' | 'attunet'
      'base'  : 32
      'mean'  : 밴드별 평균 (5,)  ← 입력 표준화용
      'std'   : 밴드별 표준편차 (5,)
      'tau'   : 검증셋에서 고른 이진화 임계값
      'val_dates' / 'test_dates'
    }
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

import numpy as np
import torch

from .algae_unet import AlgaeUNet

# src/models/load.py → 세 단계 위가 프로젝트 루트
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CKPT_ROOT = os.path.join(_ROOT, "data", "05_models", "1차_학습결과")
# 판정 레지스트리 — 가중치는 여기로 옮겼다 (`30_unet` 처럼 표시 순서 접두어가 붙는다)
JUDGE_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "판정")


@dataclass
class LoadedModel:
    """모델과 '그 모델을 쓰는 데 필요한 모든 것'을 한 덩어리로."""

    model: AlgaeUNet
    mean: np.ndarray          # (5,)
    std: np.ndarray           # (5,)
    tau: float                # 이진화 임계값
    arch: str
    epoch: int
    val_iou: float
    val_dates: list
    test_dates: list

    def normalize(self, x: np.ndarray) -> np.ndarray:
        """(5,H,W) 상대반사율 → 학습 때와 동일한 밴드별 표준화."""
        if x.shape[0] != len(self.mean):
            raise ValueError(f"밴드 수 불일치: 입력 {x.shape[0]} ≠ 학습 {len(self.mean)}")
        return (x.astype(np.float32) - self.mean[:, None, None]) / self.std[:, None, None]

    @torch.no_grad()
    def predict_prob(self, x_norm: np.ndarray, device: str = "cuda") -> np.ndarray:
        """표준화된 (5,H,W) → 녹조 확률 (H,W)."""
        t = torch.from_numpy(np.ascontiguousarray(x_norm))[None].to(device)
        return torch.sigmoid(self.model(t))[0, 0].float().cpu().numpy()


def _find_ckpt(name: str, which: str, root: str | None) -> str:
    """체크포인트를 찾는다. 판정 레지스트리로 옮겼어도 옛 이름으로 찾을 수 있게.

    가중치는 `map/판정/30_unet/` 처럼 **표시 순서 접두어**가 붙은 폴더에 산다.
    분석 스크립트들은 예전부터 `load_model("unet")` 으로 부르므로 접두어를 무시하고 찾는다.
    """
    import glob
    cands = []
    if root:
        cands.append(os.path.join(root, name, f"{which}.pt"))
    cands.append(os.path.join(CKPT_ROOT, name, f"{which}.pt"))
    cands += sorted(glob.glob(os.path.join(JUDGE_ROOT, f"*{name}", f"{which}.pt")))
    for p in cands:
        if os.path.isfile(p):
            return p
    raise FileNotFoundError(f"체크포인트 없음: {name}/{which}.pt — 찾은 곳 {cands}")


def load_model(name: str, which: str = "best", device: str = "cuda",
               root: str | None = None) -> LoadedModel:
    """name = 'unet' | 'attunet' · which = 'best' | 'last'"""
    path = _find_ckpt(name, which, root)
    root = os.path.dirname(os.path.dirname(path))
    name = os.path.basename(os.path.dirname(path))

    # 팀이 만든 신뢰 가능한 파일이라 weights_only=False 로 연다
    # (mean/std 가 numpy 배열이라 weights_only=True 로는 로드되지 않는다)
    ck = torch.load(path, map_location="cpu", weights_only=False)

    model = AlgaeUNet(in_ch=5, base=ck["base"], attention=(ck["arch"] == "attunet"))
    # strict=True — 키 하나라도 어긋나면 여기서 실패한다. 구조 일치의 증거.
    model.load_state_dict(ck["model"], strict=True)
    model.eval().to(device)

    # ⚠ 실제 배포본에는 tau·val_dates·test_dates 가 **체크포인트에 없다**
    #   (키는 model·opt·epoch·best·arch·base·mean·std 뿐 — 2026-08-11 실측).
    #   임계값은 best.json, 분할은 dataset.json 에 따로 들어 있으므로 거기서 읽는다.
    #   없으면 조용히 0.5 로 때우지 않고 그 사실이 드러나게 둔다.
    side = {}
    for fn in ("best.json", "dataset.json"):
        fp = os.path.join(root, name, fn)
        if os.path.isfile(fp):
            try:
                side.update(json.load(open(fp, encoding="utf-8")))
            except Exception:
                pass
    tau = ck.get("tau", side.get("tau"))

    return LoadedModel(
        model=model,
        mean=np.asarray(ck["mean"], dtype=np.float32),
        std=np.asarray(ck["std"], dtype=np.float32),
        tau=(float(tau) if tau is not None else float("nan")),
        arch=ck["arch"],
        epoch=int(ck.get("epoch", side.get("epoch", -1))),
        val_iou=float(ck.get("best", side.get("iou", float("nan")))),
        val_dates=list(ck.get("val_dates", side.get("val", []))),
        test_dates=list(ck.get("test_dates", side.get("test", []))),
    )
