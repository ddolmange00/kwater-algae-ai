# chla_v2 — 차세대 Chl-a 교차비행 모델 (설계·구현)

> **개발: 팀원** · 2026-07-13 · 설계문서 = `docs/설계문서_ChlaV2_교차비행_20260713.md`
> **상태**: 자료조사(6트랙)+브레인스토밍 종합 **설계·구현 완료. 로컬 미실행** — 팀원이 실행/검증.

## 왜 v2 — 풀려는 문제
v1은 **within-flight R²0.81**이지만 **새 비행(cross-flight) R²≈0**. 원인 = 비행별 radiometric offset.
v2는 이 offset을 **4개 전선에서 동시 공격**한다:

| 전선 | 방법 | 파일 |
|---|---|---|
| ① 원천 제거(물리) | 비행별 패널 empirical-line 보정 + DOS(탁수 NIR>0) | `radiometric.py` |
| ② 강건 특징 | NDCI·2-band(곱셈불변) + red-edge 미분(가법불변) + SAM | `features.py` |
| ③ 불변 학습 | 합성 offset 증강(가상비행 생성, 범위=패널분산 실측) | `augment.py` |
| ④ 우회 출력 | 비행-내 rank → few-shot 앵커 절대화 | `train_v2.py` |

## 실행 (팀원용)
```bash
# 1) LOFO-CV로 설계 효과 검증 (매칭표만 필요, 프레임 불필요) — 핵심
python src/scripts/chla_v2/train_v2.py
#    → 베이스라인 → ②강건특징 → ③합성증강 → ④앵커1·2점 순으로
#      LOFO-CV(새 비행 통째 held-out) R²이 오르는지 확인. 결과 chla_v2/lofo_results.json

# 2) 새 비행 프레임 → Chl-a 분포도 + 불확실성 (패널 필요)
export ALGAE_FRAMES=/프레임경로
python src/scripts/chla_v2/map_v2.py 20220819 0104 --panel 0000 0001 0002
```

## ✅ 선결 실측 완료 (2026-07-13, XMP 확인) — 둘 다 해결
1. **DLS irradiance = 존재.** 프레임 XMP에 `DLS:HorizontalIrradiance` 전밴드(예 145.6/131.6/114.0/86.9/69.1) +
   RadiometricCalibration·Vignetting·DarkRow·SolarElevation 전부. → `radiometric.reflectance_from_dls`로 **ρ=π·L/Ed 정식 반사율**(비행별+비행내 조도 원천 정규화). 파서 `read_micasense_meta`/`dls_irradiance_per_band` 실측 검증됨.
2. **패널 반사율**: DLS가 조도 직접 제공 → 패널 필수 아님(절대 크로스체크용, 명목 0.5 충분). 정식 인증값은 정밀화 옵션.
그 외: Gons·DroneWQ 계수는 타 수역값 → 우리 점정답으로 재적합(load-bearing 금지).

## 이식 근거 레포 (MIT/Apache만)
DroneWQ(패널·deglint·chl) · micasense/imageprocessing(패널보정) · tick-tick-bloom 2위(region-conditional GBM) · HyperCoast(반사율→Chl-a) · WaterDetect(물마스킹). ⛔ GPL/무라이선스(acolite·HydroColor·IoannisNasios)는 방법만 참조.

## 정직한 한계
- LOFO-CV **정량 개선치는 실행 전 미확정**(로컬 미실행). 패널 정규화(①)만으로도 R²이 0→양수 기대(Agent1 가설).
- 16비행은 여전히 소표본(③이 완화). DLS 없으면 조도드리프트 잔존.
