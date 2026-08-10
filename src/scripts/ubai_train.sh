#!/bin/bash
# UBAI(서울시립대 도시과학빅데이터AI연구원) GPU 클러스터 학습 잡
#
#   sbatch --reservation=ai_project_3 src/scripts/ubai_train.sh
#
# ※ --reservation 을 빼면 전용 노드에 붙지 못하고 작업이 제출되지 않는다.
#   (팀별 예약명은 배정 메일 참조. 기전기전 = ai_project_3 / n053 / gpu2)
# ※ gate 노드(gate1,gate2)에서는 계산을 돌리지 말 것 — 게이트웨이 전용이다.
#
# 배정 자원: CPU 28코어 · GPU A10 2개 · 스토리지 1TB · 작업당 최대 48시간

#SBATCH --job-name=algae_seg
#SBATCH --output=./output/%j.out
#SBATCH --error=./output/%j.err
#SBATCH --partition=gpu2
#SBATCH --nodelist=n053
#SBATCH --nodes=1
#SBATCH --cpus-per-task=28
#SBATCH --gres=gpu:2
#SBATCH --time=48:00:00

set -euo pipefail
mkdir -p ./output

echo "=== $(date) · $(hostname) ==="
nvidia-smi --query-gpu=index,name,memory.total --format=csv,noheader || true

# ── 환경 ─────────────────────────────────────────────────────────────────
# module 이름은 서버마다 다르다. 처음 한 번 `module avail` 로 확인하고 아래를 맞출 것.
# module load cuda/12.1 || true
source "$HOME/miniconda3/etc/profile.d/conda.sh" 2>/dev/null || true
conda activate algae 2>/dev/null || echo "(conda env 'algae' 없음 — 시스템 python 사용)"

python -c "import torch;print('torch',torch.__version__,'cuda',torch.cuda.is_available(),
'gpus',torch.cuda.device_count())"

DATA="${DATA:-$HOME/algae_v1}"
OUT="${OUT:-$HOME/runs}"

# ── 학습: 임계 4벌 비교 ──────────────────────────────────────────────────
# 임계를 하나 고르면 "그 숫자 근거가 뭐냐"를 답해야 하는데, NDCI·greenalgae
# 두 번 다 그 질문에서 무너졌다. **4벌을 각각 학습해 비교**하면 답이
# "비교했고 결과는 이렇다"가 된다.
#
#   y_p95.u8  상위  5%  (현행)      y_p85.u8  상위 15%
#   y_p90.u8  상위 10%              y_p80.u8  상위 20%
#
# GPU 2개에 2벌씩 붙여 순차로 돌린다 (DDP 로 묶지 않음 — 4벌 비교가 목적이라
# 벌당 속도보다 4개를 다 끝내는 게 중요하다).
#
# ⚠️ **IoU 를 그대로 비교하면 안 된다.** 라벨이 다르면 잣대가 다르다 —
#    "판정영역 전부 양성" 예측기의 IoU = 그 라벨의 유병률(항등식)이라
#    상위 20% 라벨은 아무것도 안 해도 IoU 가 높다.
#    비교는 ①사소한 예측기 대비 배수 ②AI Hub 실측점 기준으로 한다.
#    상세 = 문서/설계/실행계획_20260810.md §2-1

EPOCHS="${EPOCHS:-40}"

run_pair () {   # $1,$2 = 변형 이름
    CUDA_VISIBLE_DEVICES=0 python src/scripts/train_seg.py \
        --data "$DATA" --out "$OUT" --name "$1" --labels "y_$1.u8" \
        --channels 6 --epochs "$EPOCHS" --bs 16 --workers 12 --resume &
    local A=$!
    CUDA_VISIBLE_DEVICES=1 python src/scripts/train_seg.py \
        --data "$DATA" --out "$OUT" --name "$2" --labels "y_$2.u8" \
        --channels 6 --epochs "$EPOCHS" --bs 16 --workers 12 --resume &
    local B=$!
    wait $A $B
    echo "--- $1 · $2 완료 $(date +%H:%M:%S) ---"
}

run_pair p95 p90
run_pair p85 p80

echo "=== 완료 $(date) ==="
for v in p95 p90 p85 p80; do
    echo "  $OUT/$v/best.pt · history.json"
done
echo "※ 프로젝트 종료 시 계정·데이터가 일괄 삭제된다. best.pt 와 history.json 을 반드시 내려받을 것."
echo "※ 비교는 IoU 절대값이 아니라 '사소한 예측기 대비 배수'로 — 실행계획 §2-1 참조."
