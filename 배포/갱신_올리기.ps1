# 새로 구운 촬영일만 서버로 올린다. 코드는 안 건드리고 데이터만 바꾼다.
#
#   powershell -ExecutionPolicy Bypass -File 갱신_올리기.ps1 -Server 계정@서버주소
#   powershell -ExecutionPolicy Bypass -File 갱신_올리기.ps1 -Server 계정@서버주소 -Dates 20230831,20230904
#
# Dates 를 생략하면 **서버에 없는 촬영일 전부**를 올린다.
#
# 굽기는 이 PC 에서, 보여주기는 서버에서 — 그 사이를 잇는 것이 이 스크립트다.
# 촬영일 하나가 색인 ~4 MB + RGB 타일 ~25 MB 다.

param(
  [Parameter(Mandatory = $true)][string]$Server,
  [string[]]$Dates,
  [string]$Remote = "/opt/algae"
)

$ErrorActionPreference = "Stop"
$Src = "C:\Users\ddolm\kwater-algae-ai\.worktrees\team-final"
$Idx = "$Src\greenalgae\data\ai\index"
$Til = "$Src\web\_cache\tiles\rgb"
$Out = "$Src\greenalgae\out"

if (-not (Test-Path $Idx)) { throw "색인을 못 찾았습니다: $Idx" }

# 올릴 촬영일 정하기
if (-not $Dates) {
  $local = Get-ChildItem $Idx -Filter "*.json" |
           ForEach-Object { $_.BaseName } |
           Where-Object { $_ -match '^\d{8}$' }
  Write-Host "서버에 이미 있는 촬영일 확인 중..."
  $remoteList = (ssh $Server "ls $Remote/greenalgae/data/ai/index/*.json 2>/dev/null | xargs -n1 basename 2>/dev/null | sed 's/.json//'") -split "`n" |
                ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^\d{8}$' }
  $Dates = $local | Where-Object { $remoteList -notcontains $_ }
}

if (-not $Dates -or $Dates.Count -eq 0) {
  Write-Host "올릴 것이 없습니다 — 서버가 이미 최신입니다."
  exit 0
}

Write-Host "올릴 촬영일: $($Dates -join ', ')"
Write-Host ""

$stage = Join-Path $env:TEMP ("algae_up_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
New-Item -ItemType Directory -Force -Path "$stage\greenalgae\data\ai\index" | Out-Null
New-Item -ItemType Directory -Force -Path "$stage\web\_cache\tiles\rgb" | Out-Null
New-Item -ItemType Directory -Force -Path "$stage\greenalgae\out" | Out-Null

foreach ($d in $Dates) {
  $n = 0
  Get-ChildItem $Idx -Filter "$d*" -ErrorAction SilentlyContinue | ForEach-Object {
    Copy-Item $_.FullName "$stage\greenalgae\data\ai\index\"; $n++
  }
  if (Test-Path "$Til\$d") {
    Copy-Item "$Til\$d" "$stage\web\_cache\tiles\rgb\" -Recurse -Force
  }
  # 드론 RGB 배경 — 타일만 올리면 rgbtiles.view_path() 가 404 를 낸다 (원본 존재를 먼저 본다)
  $view = "$Out\$d\map_rgb_view.tif"
  if (Test-Path $view) {
    New-Item -ItemType Directory -Force -Path "$stage\greenalgae\out\$d" | Out-Null
    Copy-Item $view "$stage\greenalgae\out\$d\"
    if (Test-Path "$Out\$d\meta.json") { Copy-Item "$Out\$d\meta.json" "$stage\greenalgae\out\$d\" }
  }
  Write-Host ("  {0}  색인 {1}개{2}{3}" -f $d, $n,
    $(if (Test-Path "$Til\$d") { " + RGB 타일" } else { " (타일 없음 — 화면에서 그 날짜를 한 번 열면 생깁니다)" }),
    $(if (Test-Path $view) { " + 배경 원본" } else { "" }))
}

# recur.json 은 전체 이력이라 늘 같이 올린다
if (Test-Path "$Idx\recur.json") { Copy-Item "$Idx\recur.json" "$stage\greenalgae\data\ai\index\" }

$tar = "$stage.tar.gz"
& tar.exe -czf $tar -C $stage "greenalgae" "web"
if ($LASTEXITCODE -ne 0) { throw "묶기 실패" }
$mb = [math]::Round((Get-Item $tar).Length / 1MB, 1)
Write-Host ""
Write-Host "올리는 중 — $mb MB"

scp $tar "${Server}:/tmp/algae_up.tar.gz"
if ($LASTEXITCODE -ne 0) { throw "전송 실패" }

ssh $Server "sudo tar -xzf /tmp/algae_up.tar.gz -C $Remote && sudo chown -R algae:algae $Remote/greenalgae/data $Remote/web/_cache && rm /tmp/algae_up.tar.gz && sudo systemctl restart algae-app && sleep 2 && curl -s -o /dev/null -w '서버 응답 %{http_code}\n' http://127.0.0.1:8090/"
if ($LASTEXITCODE -ne 0) { throw "서버 적용 실패" }

Remove-Item $tar, $stage -Recurse -Force -ErrorAction SilentlyContinue
Write-Host ""
Write-Host "됐습니다. 링크를 새로고침하면 새 촬영일이 보입니다."
