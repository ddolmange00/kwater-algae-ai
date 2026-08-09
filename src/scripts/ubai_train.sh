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

# ── 학습 ─────────────────────────────────────────────────────────────────
# GPU 2개를 DDP 로 묶지 않고 **A/B 실험을 각 GPU 에서 동시에** 돌린다.
# 데이터가 5,200 프레임이라 A10 하나로도 에폭당 몇 분이면 끝나고,
# 6채널 vs 5채널 비교를 한 번에 끝낼 수 있어 이쪽이 이득이다.

CUDA_VISIBLE_DEVICES=0 python src/scripts/train_seg.py \
    --data "$DATA" --out "$OUT" --name base_6ch --channels 6 \
    --epochs 40 --bs 16 --workers 12 --resume &
PID6=$!

CUDA_VISIBLE_DEVICES=1 python src/scripts/train_seg.py \
    --data "$DATA" --out "$OUT" --name base_5ch --channels 5 \
    --epochs 40 --bs 16 --workers 12 --resume &
PID5=$!

wait $PID6 $PID5
echo "=== 완료 $(date) ==="
echo "결과: $OUT/base_6ch/best.pt · $OUT/base_5ch/best.pt"
echo "※ 프로젝트 종료 시 계정·데이터가 일괄 삭제된다. best.pt 와 history.json 을 반드시 내려받을 것."
