# -*- coding: utf-8 -*-
"""팀원이 칠한 X(학습 제외)를 현재 자동 초안에 병합한다.

    python apps/algae_labeler/tools/merge_team_edits.py            # 계획만 (기본)
    python apps/algae_labeler/tools/merge_team_edits.py --apply    # 실제 병합
    python apps/algae_labeler/tools/merge_team_edits.py --restore  # 되돌리기

무엇을 왜 하나
--------------
자동 초안은 물가 완충만 제외로 빼서 **2.79%** 다. 그런데 팀원들은 눈으로 보고
**9.76%** 를 뺐다. 그 차이가 "규칙은 단정하는데 사람은 판독 불가라고 본" 영역이다.
우리 라벨의 가장 큰 약점이 "애매한 곳까지 규칙이 단정한다"는 것이라 이걸 살린다.

**N(육지)은 병합하지 않는다** — 자동 초안이 이미 51.6% 를 육지로 잡고 팀원은 49~57% 라
사실상 같다. 새로 얻는 게 없다.

**A(녹조)도 병합하지 않는다** — 팀원 4,952장 중 A 를 칠한 것은 3장뿐이다(전수 확인).

촬영일 매핑을 폴더명으로 하지 않는 이유
--------------------------------------
프레임 파일명(IMG_XXXX)이 촬영일마다 겹쳐서 파일명으로는 못 가른다.
폴더명도 못 믿는다 — `20230914_수정본_구30904` 처럼 뒤섞인 것이 있고,
실제로 예전에 `30904` 가 20230914 였던 오배정을 잡은 적이 있다.

그래서 **2단 내용 판정**으로 확정했다 (2026-08-10 실측):
  ① 육지(edit==1) IoU 로 후보를 좁힌다 — 지형이라 촬영일이 맞으면 0.75~0.94
     단 3일 간격이면 지형이 같아 0919 vs 0922 를 못 가른다 (격차 0.001)
  ② 제외(edit==3) IoU 로 확정 — 사람이 그린 영역이라 **날짜 특이적**이다
     정답 날 0.09~0.22 vs 나머지 0.02~0.09 로 갈린다
아래 MAPPING 은 그 판정 결과이고, 근거 수치를 주석에 함께 남긴다.
"""
import argparse
import os
import shutil

import numpy as np

PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
LAB = os.path.join(PROJ, "data", "04_labels")
CUR = os.path.join(PROJ, "data", "02_interim")
BAK = "_edit_auto.npy"          # 병합 전 자동 초안 백업 (되돌리기용)

# (팩, 폴더) → 촬영일.  주석 = 육지IoU / 제외IoU / 2위와 격차
MAPPING = [
    ("1_팀원A_전량", "20220831", "20220831"),      # 0.906 / 0.211 / 0.211
    ("1_팀원A_전량", "20220916", "20220916"),      # 0.808 / 0.137 / 0.121
    ("1_팀원A_전량", "20221017", "20221017"),      # 0.894 / 0.104 / 0.104
    ("1_팀원A_전량", "20230904", "20230904"),      # 0.912 / 0.159 / 0.159
    ("1_팀원A_전량", "20230907", "20230907"),      # 0.890 / 0.220 / 0.220
    ("1_팀원A_전량", "20230910", "20230910"),      # 0.930 / 0.167 / 0.119
    ("2_팀원B_전량", "20220920_label", "20220920"),  # 0.938 / 0.092 / 0.092
    ("2_팀원B_전량", "20221005_label", "20221005"),  # 0.912 / 0.125 / 0.103
    ("2_팀원B_전량", "20221019_label", "20221019"),  # 0.857 / 0.117 / 0.077
    ("2_팀원B_전량", "20230914_label", "20230914"),  # 0.897 / 0.152 / 0.140
    ("2_팀원B_전량", "20230919_label", "20230919"),  # 0.934 / 0.184 / 0.130
    ("4_팀원A_재라벨", "20220831", "20220831"),     # 0.870 / 0.178 / 0.178
    ("4_팀원A_재라벨", "20221017", "20221017"),     # 0.754 / 0.139 / 0.139
    ("4_팀원A_재라벨", "20230904", "20230904"),     # 0.856 / 0.150 / 0.150
    ("4_팀원A_재라벨", "20230907", "20230907"),     # 0.888 / 0.159 / 0.159
    ("4_팀원A_재라벨", "20230910", "20230910"),     # 0.933 / 0.151 / 0.071
    ("5_팀원B_수정", "20920", "20220920"),          # 0.804 / 0.100 / 0.100
    ("5_팀원B_수정", "30919", "20230919"),          # 0.897 / 0.135 / 0.076
    ("5_팀원B_수정", "30922", "20230922"),          # 0.921 / 0.183 / 0.141
]

# 판정 근거가 약해 **일부러 뺀** 것 — 잘못 붙이면 엉뚱한 날의 제외가 들어가 조용히 라벨을 망친다
EXCLUDED = [
    ("5_팀원B_수정", "20230914_수정본_구30904", "육지IoU 0.000 · 9프레임 — 내용이 안 맞음"),
    ("4_팀원A_재라벨", "20220916", "20230831 로 판정되고 제외IoU 0.021 — 폴더명과 불일치"),
    ("5_팀원B_수정", "21005", "제외IoU 0.002 — 근거 부족"),
    ("5_팀원B_수정", "21019", "제외IoU 0.069 · 2위차 0.069 — 경계"),
    ("2_팀원B_전량", "20230922_label", "같은 날을 30922 가 더 강하게 잡음 (0.183 vs 0.104)"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="실제로 병합한다 (기본은 계획만)")
    ap.add_argument("--restore", action="store_true", help="병합 전 자동 초안으로 되돌린다")
    a = ap.parse_args()

    if a.restore:
        n = 0
        for d in sorted(os.listdir(CUR)):
            p = os.path.join(CUR, d)
            if not os.path.isdir(p):
                continue
            for f in os.listdir(p):
                if f.endswith(BAK):
                    src = os.path.join(p, f)
                    dst = src[:-len(BAK)] + "_edit.npy"
                    shutil.move(src, dst)
                    n += 1
        print(f"[되돌림] {n:,} 프레임을 자동 초안으로 복구했다.")
        print("  ※ 라벨을 다시 만들어야 반영된다:  python apps/algae_labeler/tools/rebuild_labels.py")
        return

    print(f"{'촬영일':<10}{'프레임':>7}{'자동 X%':>9}{'병합 X%':>9}{'증가':>8}   출처")
    print("-" * 68)
    tot_fr = 0
    stats = {}
    for pack, sub, date in MAPPING:
        fp = os.path.join(LAB, pack, sub)
        dp = os.path.join(CUR, date)
        if not os.path.isdir(fp) or not os.path.isdir(dp):
            print(f"  [없음] {pack}/{sub} → {date}")
            continue
        caps = sorted(f[:-len("_edit.npy")] for f in os.listdir(fp) if f.endswith("_edit.npy"))
        n_done = a_before = a_after = px = 0
        for c in caps:
            tp = os.path.join(fp, c + "_edit.npy")
            cp = os.path.join(dp, c + "_edit.npy")
            if not os.path.exists(cp):
                continue
            bp = os.path.join(dp, c + BAK)
            # 원본(자동 초안)은 백업본이 있으면 그걸 기준으로 — 두 번 돌려도 결과가 같다
            base = np.load(bp) if os.path.exists(bp) else np.load(cp)
            team = np.load(tp)
            if base.shape != team.shape:
                continue
            merged = base.copy()
            # 팀원이 제외(3)한 곳 중 **자동이 '판단 보류(0)' 였던 화소만** 제외로 바꾼다.
            # 자동이 이미 육지(1)로 확정한 곳은 건드리지 않는다 — 육지는 확실한 음성이라
            # 제외로 빼면 학습 기회만 잃는다.
            merged[(team == 3) & (base == 0)] = 3
            a_before += int((base == 3).sum())
            a_after += int((merged == 3).sum())
            px += base.size
            n_done += 1
            if a.apply:
                if not os.path.exists(bp):
                    shutil.copyfile(cp, bp)          # 자동 초안 백업 (최초 1회)
                np.save(cp, merged)
        if not px:
            continue
        tot_fr += n_done
        prev = stats.get(date, (0, 0, 0, 0, []))
        stats[date] = (prev[0] + n_done, prev[1] + a_before, prev[2] + a_after,
                       prev[3] + px, prev[4] + [f"{pack.split('_')[1]}"])

    for date in sorted(stats):
        n, b, af, px, src = stats[date]
        print(f"{date:<10}{n:>7}{b/px*100:>9.2f}{af/px*100:>9.2f}{(af-b)/px*100:>+8.2f}   {'·'.join(sorted(set(src)))}")

    tb = sum(v[1] for v in stats.values()); ta = sum(v[2] for v in stats.values())
    tp_ = sum(v[3] for v in stats.values())
    print("-" * 68)
    print(f"{'합계':<10}{tot_fr:>7}{tb/tp_*100:>9.2f}{ta/tp_*100:>9.2f}{(ta-tb)/tp_*100:>+8.2f}")
    print(f"\n커버 {len(stats)}일 / 24일 · 나머지 {24-len(stats)}일은 자동 초안 그대로")

    print(f"\n[판정 근거 부족으로 뺀 것 {len(EXCLUDED)}개]")
    for pack, sub, why in EXCLUDED:
        print(f"  {pack}/{sub:<24} {why}")

    if a.apply:
        print(f"\n[적용됨] 자동 초안은 *{BAK} 로 백업됐다. --restore 로 되돌릴 수 있다.")
        print("  다음 단계 — 라벨을 다시 만들어야 반영된다:")
        print("    python apps/algae_labeler/tools/rebuild_labels.py")
    else:
        print("\n(계획만 출력했다. 실제로 병합하려면 --apply)")


if __name__ == "__main__":
    main()
