# 시연 초기화 · 복원 — 촬영일 하나를 「산출 전」 상태로 되돌리거나 다시 채운다.
#
# 왜 있나 (2026-09-07) — 시연에서 "원본 사진 → SfM 자세 → 합성 → AI 판정 → 색인" 을
# 처음부터 보여 주려면 그 촬영일의 산출물이 **없어야** 한다. 24일이 전부 처리돼 있어
# 눌러도 「할 일이 없습니다」만 뜬다. 이 스크립트가 한 날짜의 산출물을 _시연백업/ 으로
# 옮겨 두고(지우지 않는다), 색인의 직전 비행 연결을 다시 잇는다.
#
#   tools\demo_reset.ps1                 20220831 을 산출 전으로 (기본)
#   tools\demo_reset.ps1 -Date 20230904  다른 날짜
#   tools\demo_reset.ps1 -Restore        백업에서 되돌리고 색인을 다시 굽는다
#
# 옮기는 것 (모두 되돌릴 수 있다):
#   sfm\<날짜>\                          ② 자세
#   greenalgae\out\<날짜>\               ①③④ 합성 · AI 판정
#   greenalgae\cache\prob\<날짜>\        프레임별 모델 확률 캐시 — 있으면 AI 판정이 "진짜로" 안 돈다
#   greenalgae\reflect\cache\<날짜>_warps.json   밴드정합 워프 캐시
#   greenalgae\data\ai\index\<날짜>*     색인 json · 미리보기 png
#   greenalgae\data\ai\index\by_model\*\<날짜>*  모델별 보관
#   greenalgae\data\ai\alerts\<날짜>.json 경보
#   web\_cache\frames\<날짜>\ · web\_cache\tiles\rgb\<날짜>\   화면 캐시
#
# 원본(data\raw_kwater\…\<날짜>)과 전처리 캡처(dataset\<날짜>)는 건드리지 않는다 — 시연의 입력이다.
# 서버(8014)는 폴더를 요청마다 다시 읽으므로 다시 띄우지 않아도 된다.
param(
    [string]$Date = '20220831',
    [switch]$Restore
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
$backup = Join-Path $root ('_시연백업\' + $Date)

if ($Date -notmatch '^\d{8}$') { throw "촬영일은 YYYYMMDD 여야 합니다: $Date" }
if (-not (Test-Path -LiteralPath $py)) { throw ".venv 가 없습니다: $py (설치.bat 먼저)" }

# 도는 작업이 있으면 건드리지 않는다 — 산출 도중에 폴더를 옮기면 반쯤 쓰인 파일이 남는다.
$j = $null
try { $j = Invoke-RestMethod -Uri 'http://127.0.0.1:8014/api/jobs' -TimeoutSec 3 } catch { $j = $null }   # 서버가 꺼져 있으면 그냥 진행
$serverUp = ($null -ne $j)
if ($serverUp -and $j.running -gt 0) { throw "녹조누리에서 작업이 돌고 있습니다 ($($j.running)건). 끝난 뒤 다시 하십시오." }

# 원본 위치 ↔ 백업 위치 짝. 백업 안에서는 저장소와 같은 상대 경로를 그대로 쓴다.
$items = @(
    "sfm\$Date",
    "greenalgae\out\$Date",
    "greenalgae\cache\prob\$Date",
    "greenalgae\reflect\cache\${Date}_warps.json",
    "greenalgae\data\ai\alerts\$Date.json",
    "web\_cache\frames\$Date",
    "web\_cache\tiles\rgb\$Date"
)
$items += Get-ChildItem -LiteralPath (Join-Path $root 'greenalgae\data\ai\index') -Filter "$Date*" -File -ErrorAction SilentlyContinue |
    ForEach-Object { "greenalgae\data\ai\index\" + $_.Name }
$items += Get-ChildItem -LiteralPath (Join-Path $root 'greenalgae\data\ai\index\by_model') -Directory -ErrorAction SilentlyContinue |
    ForEach-Object { $m = $_.Name; Get-ChildItem -LiteralPath $_.FullName -Filter "$Date*" -File | ForEach-Object { "greenalgae\data\ai\index\by_model\$m\" + $_.Name } }
if ($Restore) {
    # 백업 쪽에 실제로 있는 색인·모델별 보관 파일을 기준으로 (위 glob 은 저장소 쪽을 봤다)
    $items = $items | Where-Object { $_ -notlike 'greenalgae\data\ai\index\*' }
    $items += Get-ChildItem -LiteralPath (Join-Path $backup 'greenalgae\data\ai\index') -Filter "$Date*" -File -ErrorAction SilentlyContinue |
        ForEach-Object { "greenalgae\data\ai\index\" + $_.Name }
    $items += Get-ChildItem -LiteralPath (Join-Path $backup 'greenalgae\data\ai\index\by_model') -Directory -ErrorAction SilentlyContinue |
        ForEach-Object { $m = $_.Name; Get-ChildItem -LiteralPath $_.FullName -Filter "$Date*" -File | ForEach-Object { "greenalgae\data\ai\index\by_model\$m\" + $_.Name } }
}

function Move-Safe([string]$rel, [string]$fromRoot, [string]$toRoot) {
    $src = Join-Path $fromRoot $rel
    $dst = Join-Path $toRoot $rel
    if (-not (Test-Path -LiteralPath $src)) { return $false }
    if (Test-Path -LiteralPath $dst) {
        # 되돌릴 자리에 이미 뭔가 있으면(시연 때 새로 만든 산출물) 그것을 지우고 백업을 앉힌다.
        # 백업 쪽이 검증된 판이고, 시연 산출물은 다시 만들 수 있다.
        Remove-Item -LiteralPath $dst -Recurse -Force
    }
    $parent = Split-Path -Parent $dst
    if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    Move-Item -LiteralPath $src -Destination $dst -Force
    return $true
}

Write-Output ("=" * 60)
if ($Restore) {
    Write-Output "  시연 복원 — $Date 를 백업에서 되돌립니다"
    Write-Output ("=" * 60)
    if (-not (Test-Path -LiteralPath $backup)) { throw "백업이 없습니다: $backup" }
    $n = 0
    foreach ($rel in $items) { if (Move-Safe $rel $backup $root) { Write-Output "  되돌림  $rel"; $n++ } }
    Write-Output "  $n 항목 되돌림"
    # 빈 백업 폴더 정리
    if (-not (Get-ChildItem -LiteralPath $backup -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1)) {
        Remove-Item -LiteralPath $backup -Recurse -Force
    }
    Write-Output ""
    Write-Output "  색인 다시 굽기 (index.py $Date) — 직전 비행 연결·경보까지"
    $env:ALGAE_PRIMARY = 'ai'
    & $py (Join-Path $root 'greenalgae\index.py') $Date --primary ai
    if ($LASTEXITCODE -ne 0) { throw "색인 실패 (rc=$LASTEXITCODE)" }
} else {
    Write-Output "  시연 초기화 — $Date 를 「산출 전」 상태로"
    Write-Output ("=" * 60)
    $raw = Join-Path $root "data\raw_kwater\daecheong_hoenam_2022\$Date"
    if (-not (Test-Path -LiteralPath $raw)) { throw "원본이 없습니다: $raw — 이 날짜로는 시연할 수 없습니다" }
    $caps = @(Get-ChildItem -LiteralPath (Join-Path $root "dataset\$Date") -Filter '*_x.npy' -ErrorAction SilentlyContinue).Count
    if ($caps -eq 0) { throw "전처리 캡처가 없습니다: dataset\$Date — SfM 이 확인용 지도를 못 그려 죽습니다" }
    $already = Test-Path -LiteralPath $backup
    $n = 0
    foreach ($rel in $items) {
        $src = Join-Path $root $rel
        if (-not (Test-Path -LiteralPath $src)) { continue }
        if ($already -and (Test-Path -LiteralPath (Join-Path $backup $rel))) {
            # 백업이 이미 있다 = 지금 있는 것은 시연 때 새로 만든 산출물. 백업을 지키고 이것은 지운다.
            Remove-Item -LiteralPath $src -Recurse -Force
            Write-Output "  지움    $rel   (백업 보존)"
        } else {
            [void](Move-Safe $rel $root $backup)
            Write-Output "  백업    $rel"
        }
        $n++
    }
    Write-Output "  $n 항목 처리 · 백업 위치 $backup"
    Write-Output ""
    Write-Output "  색인 직전 비행 다시 이음 (index.py --relink)"
    $env:ALGAE_PRIMARY = 'ai'
    & $py (Join-Path $root 'greenalgae\index.py') --relink --primary ai
    if ($LASTEXITCODE -ne 0) { throw "색인 재연결 실패 (rc=$LASTEXITCODE)" }
    Write-Output ""
    Write-Output "  원본 $((Get-ChildItem -LiteralPath (Join-Path $raw 'Blue') -Filter '*.tif').Count) 장 · 전처리 캡처 $caps 장 — 시연 준비 끝"
    Write-Output "  녹조누리 현황에서 촬영일 고르개의 「$Date · 산출 전」 → 「이 촬영일 산출하기」"
}
Write-Output ""
if ($serverUp) { Write-Output "  서버(8014)는 그대로 — 브라우저 새로고침(F5)만 하면 반영됩니다." }
