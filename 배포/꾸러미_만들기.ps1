# 서버에 올릴 것만 골라 하나로 묶는다.
#
#   powershell -ExecutionPolicy Bypass -File 꾸러미_만들기.ps1
#
# 무엇을 넣고 무엇을 빼나 (실측 기준)
#   넣음  web/(api·app)  greenalgae/(코드)  config/       ~12 MB   화면과 서버 코드
#         greenalgae/data/                               촬영일당 ~4 MB   색인·판정 PNG
#         web/_cache/tiles/                              촬영일당 ~25 MB  드론 RGB 배경 타일
#         greenalgae/out/*/map_rgb_view.tif              촬영일당 ~45 MB  ★ 아래 이유
#         greenalgae/out/*/meta.json                     굽기 정보
#   뺌    greenalgae/out/ 의 나머지 tif (ai·score·chla·map_rgb·map_rgb_best)
#         greenalgae/cache/ 3.9 GB   프레임 확률 캐시 — 판정에만 쓴다
#
# ★ map_rgb_view.tif 를 왜 넣나 (2026-09-05 실측)
#   타일 캐시만 올리면 `/api/rgbtile` 이 404 를 낸다. `rgbtiles.py:39 view_path()` 가
#   `out/<날짜>/map_rgb_view.tif` 의 존재를 먼저 확인하기 때문이다 — 캐시가 있어도
#   원본이 없으면 안 내준다. 그래서 드론 RGB 배경이 통째로 사라진다.
#   같은 이유로 서버에도 rasterio 가 필요하다 (bounds_wgs84 가 쓴다).
#         dataset/          20 GB    학습셋 — 서버는 학습 안 한다
#         data/raw_kwater/  100 GB   원본 사진 — 서버는 굽기 안 한다
#         runs/                      모델 체크포인트 — 서버는 판정 안 한다
#         sfm/                       자세 — 굽기용
#
# 서버는 **보여주기만** 한다. 굽기·판정·학습은 전부 이 PC 에서 하고 결과만 올린다.

$ErrorActionPreference = "Stop"

$Src = "C:\Users\ddolm\kwater-algae-ai\.worktrees\team-final"
$Out = "C:\Users\ddolm\kwater-algae-ai\배포\꾸러미"
$Tar = "$Out\algae-viewer.tar.gz"

if (-not (Test-Path $Src)) { throw "설치본을 못 찾았습니다: $Src" }
New-Item -ItemType Directory -Force -Path $Out | Out-Null

Write-Host "묶는 중 — $Src"
Write-Host ""

# tar.exe 는 Windows 10 이상에 기본 포함. --exclude 는 소스 기준 상대경로.
$args = @(
  "-czf", $Tar,
  "-C", $Src,
  # out/ 은 map_rgb_view.tif 와 meta.json 만 남기고 나머지 큰 tif 를 뺀다
  "--exclude=greenalgae/out/*/ai.tif",
  "--exclude=greenalgae/out/*/ai_prob.tif",
  "--exclude=greenalgae/out/*/ai_meta.json",
  "--exclude=greenalgae/out/*/score.tif",
  "--exclude=greenalgae/out/*/chla.tif",
  "--exclude=greenalgae/out/*/map_rgb.tif",
  "--exclude=greenalgae/out/*/map_rgb_best.tif",
  "--exclude=greenalgae/out/*/scum.tif",
  "--exclude=greenalgae/out/*/scum_meta.json",
  "--exclude=greenalgae/cache",
  "--exclude=greenalgae/__pycache__",
  "--exclude=*/__pycache__",
  "--exclude=*.pyc",
  "--exclude=web/_cache/frames",
  "web", "greenalgae", "config"
)
# 주의: greenalgae/out 이 없으면 tar 가 죽지 않게 — 굽기 전이면 그럴 수 있다
if (-not (Test-Path "$Src\greenalgae\out")) {
  Write-Host "  (굽기 결과가 없습니다 — 드론 RGB 배경 없이 묶습니다)"
}
& tar.exe @args
if ($LASTEXITCODE -ne 0) { throw "묶기 실패 (tar 종료코드 $LASTEXITCODE)" }

# 서버 쪽 설정 파일도 같이 넣는다
Copy-Item "$PSScriptRoot\readonly_gate.py"       $Out -Force
Copy-Item "$PSScriptRoot\algae-app.service"      $Out -Force
Copy-Item "$PSScriptRoot\algae-gate.service"     $Out -Force
Copy-Item "$PSScriptRoot\Caddyfile"              $Out -Force
Copy-Item "$PSScriptRoot\서버_설치.sh"            $Out -Force

$mb = [math]::Round((Get-Item $Tar).Length / 1MB, 1)
Write-Host ""
Write-Host "됐습니다 — $Tar  ($mb MB)"
Write-Host "같은 폴더에 서버 설정 파일 5개도 있습니다."
Write-Host ""
Write-Host "다음: 서버 주소를 받으면"
Write-Host "  scp `"$Out\*`" 계정@서버:/tmp/algae/"
Write-Host "  ssh 계정@서버 'bash /tmp/algae/서버_설치.sh'"
