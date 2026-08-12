# -*- coding: utf-8 -*-
"""검증 — 실측 Chl-a 가 없는 상태에서 품질을 판정하는 방법.

    repeatability.py   겹치는 두 캡처에서 같은 수면의 값이 일치하는가.  [구현됨]
                       실측 없이 잴 수 있는 유일한 정밀도 지표. 모든 변경을 이걸로 판정한다.
                       기준선: 20220812 상관 0.522 (원해상도) · 0.723 (2.4m 집계).
                       → baseline_20220812.json

    compare_vendor.py  업체 All.tif 와 균질패치(32px, 블록내 CV<10%) RMA 회귀 대조.  [예정]
                       픽셀 OLS 금지 — 정합오차로 기울기가 40% 이상 과소추정된다.
    physical.py        물·식생 반사율이 문헌 범위에 드는가 (정합 불필요).  [예정]

주의: 업체 All.tif 는 정답이 아니다. NIR 화소의 3.37% 가 반사율 1.0 을 초과한다.
      교차검증용 참고자료로만 쓴다. (v2/README.md ③)

사용:
    python v2/validate/repeatability.py <촬영일 폴더>
    python v2/validate/repeatability.py <촬영일 폴더> --gap 4 --only-baseline
"""
