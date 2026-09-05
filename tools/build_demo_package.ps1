param(
    [string]$OutputDir = "dist",
    [switch]$RefreshDownloads,
    [switch]$SkipDownloads
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$cache = Join-Path $repo 'packaging\cache'
$wheelCache = Join-Path $cache 'wheels'
$pythonInstaller = Join-Path $cache 'python-3.11.9-amd64.exe'
$lock = Join-Path $repo 'packaging\requirements-windows-cpu.lock'
$dist = [IO.Path]::GetFullPath((Join-Path $repo $OutputDir))
$stage = Join-Path $dist 'Nokjonuri-Windows-x64'
$zip = Join-Path $dist 'Nokjonuri-Windows-x64.zip'

function Assert-Under([string]$Path, [string]$Parent) {
    $p = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $r = [IO.Path]::GetFullPath($Parent).TrimEnd('\')
    if (-not $p.StartsWith($r + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Unsafe path: $p is not under $r"
    }
}
function Copy-Tree([string]$From, [string]$To) {
    if (Test-Path -LiteralPath $From) { Copy-Item -LiteralPath $From -Destination $To -Recurse -Force }
}

New-Item -ItemType Directory -Force -Path $cache, $wheelCache, $dist | Out-Null

if (-not $SkipDownloads) {
    if ($RefreshDownloads -or -not (Test-Path -LiteralPath $pythonInstaller)) {
        Write-Host '[1/7] Python 3.11.9 Windows x64 설치 파일 다운로드'
        Invoke-WebRequest 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe' -OutFile $pythonInstaller
    }
    if ($RefreshDownloads -or -not (Get-ChildItem -LiteralPath $wheelCache -Filter 'torch-2.5.1+cpu-*.whl' -ErrorAction SilentlyContinue)) {
        Write-Host '[2/7] PyTorch CPU wheel 다운로드'
        python -m pip download --dest $wheelCache --only-binary=:all: --platform win_amd64 --python-version 311 --implementation cp --abi cp311 --no-deps --index-url https://download.pytorch.org/whl/cpu 'torch==2.5.1+cpu'
        if ($LASTEXITCODE) { throw 'PyTorch wheel download failed' }
    }
    Write-Host '[3/7] 나머지 Windows wheel 다운로드'
    $tmpLock = Join-Path $cache 'requirements-pypi.lock'
    Get-Content -LiteralPath $lock -Encoding UTF8 | Where-Object { $_ -notmatch '^\s*torch==' } | Set-Content -LiteralPath $tmpLock -Encoding UTF8
    python -m pip download --dest $wheelCache --only-binary=:all: --platform win_amd64 --python-version 311 --implementation cp --abi cp311 -r $tmpLock
    if ($LASTEXITCODE) { throw 'Windows wheel download failed' }
}

if (-not (Test-Path -LiteralPath $pythonInstaller)) { throw "Missing: $pythonInstaller" }
if (-not (Get-ChildItem -LiteralPath $wheelCache -Filter '*.whl' -ErrorAction SilentlyContinue)) { throw "No wheels: $wheelCache" }

Write-Host '[4/7] 깨끗한 스테이징 폴더 구성'
if (Test-Path -LiteralPath $stage) {
    Assert-Under $stage $dist
    Remove-Item -LiteralPath $stage -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Copy-Tree (Join-Path $repo 'greenalgae') $stage
Copy-Tree (Join-Path $repo 'web') $stage
Copy-Tree (Join-Path $repo 'config') $stage
Copy-Tree (Join-Path $repo 'packaging') $stage
New-Item -ItemType Directory -Force -Path (Join-Path $stage 'docs') | Out-Null
foreach ($doc in @('DEMO_PACKAGE_PLAN.md')) {
    $p = Join-Path $repo ('docs\' + $doc)
    if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination (Join-Path $stage 'docs') -Force }
}
foreach ($f in @('녹조누리.bat','설치.bat','더미 데이터 생성.bat','README.md','DATA.md','pyproject.toml')) {
    $p = Join-Path $repo $f; if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination $stage -Force }
}

# 개발 PC의 config/regions.json에는 사용자가 고른 절대 경로가 들어갈 수 있다.
# 배포본은 그 파일을 그대로 가져가면 개발 PC의 데이터가 보이거나 다른 PC에서
# 존재하지 않는 폴더를 가리킨다. 배포본 전용 설정은 저장소 내부 상대 경로만 쓰며,
# 실측 날짜/농도 같은 표본 메타데이터도 넣지 않는다.
$portableRegions = @'
{
  "regions_root": "regions",
  "active": "daecheong_hoenam",
  "regions": [
    {
      "id": "daecheong_hoenam",
      "name": "\ub300\uccad\ud638 \ud68c\ub0a8\uc218\uc5ed",
      "mode": "custom",
      "center": [36.436, 127.579],
      "zoom": 14,
      "algae": {},
      "raw": "data/raw_kwater/daecheong_hoenam_2022",
      "sfm": "sfm",
      "out": "greenalgae/out",
      "data": "greenalgae/data",
      "dataset": ["dataset", "dataset_pending", "dataset_archive"],
      "fixed": "greenalgae/scum/fixed/daecheong_hoenam"
    }
  ]
}
'@
Set-Content -LiteralPath (Join-Path $stage 'config\regions.json') -Value $portableRegions -Encoding ASCII

# 런타임/학습/산출 데이터는 스테이징에서만 제거한다.
foreach ($rel in @('greenalgae\data','greenalgae\out','greenalgae\cache','greenalgae\reflect\cache','web\_cache','packaging\cache')) {
    $p = Join-Path $stage $rel
    if (Test-Path -LiteralPath $p) { Assert-Under $p $stage; Remove-Item -LiteralPath $p -Recurse -Force }
}
Get-ChildItem -LiteralPath $stage -Directory -Force | Where-Object { $_.Name -like 'dataset*' -or $_.Name -eq 'runs' -or $_.Name -eq 'sfm' } | Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $stage -Recurse -Directory -Force | Where-Object { $_.Name -in @('__pycache__','.pytest_cache','.git') } | Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $stage -Recurse -File -Force | Where-Object {
    $_.Extension -in @('.pyc','.pyo','.npy','.npz','.tif','.tiff','.pt','.ckpt') -and
    $_.FullName -notlike "*\greenalgae\scum\fixed\*"
} | Remove-Item -Force

Write-Host '[5/7] 학습한 모델 전부와 오프라인 설치 파일 배치'
# 모델을 **전부** 넣는다 — 받는 쪽이 모델 목록에서 갈아 끼워 견줄 수 있어야 한다.
# 하나만 넣으면 「결과 비교」 화면이 빈 채로 뜬다.
# 어느 것이 걸려 있는지는 runs/active.txt 가 그대로 말한다 (이름을 박지 않는다 —
# 예전에는 옛 2-클래스 모델 이름이 박혀 있어 그 모델이 없어지자 배포가 실패했다).
$activeTxt = Join-Path $repo 'runs\active.txt'
if (-not (Test-Path -LiteralPath $activeTxt)) { throw 'runs/active.txt 가 없습니다' }
$activePt = (Get-Content -LiteralPath $activeTxt -Raw).Trim()
if (-not [IO.Path]::IsPathRooted($activePt)) { $activePt = Join-Path $repo $activePt }
if (-not (Test-Path -LiteralPath $activePt)) { throw "걸린 모델이 없습니다: $activePt" }
$activeName = Split-Path -Leaf (Split-Path -Parent $activePt)
$n = 0
foreach ($m in (Get-ChildItem -LiteralPath (Join-Path $repo 'runs') -Directory)) {
    $pt = Join-Path $m.FullName 'best.pt'
    if (-not (Test-Path -LiteralPath $pt)) { continue }
    $d = Join-Path $stage ("runs\$($m.Name)")
    New-Item -ItemType Directory -Force -Path $d | Out-Null
    Copy-Item -LiteralPath $pt -Destination $d
    $js = Join-Path $m.FullName 'best.json'
    if (Test-Path -LiteralPath $js) { Copy-Item -LiteralPath $js -Destination $d }
    $n++
}
if ($n -eq 0) { throw 'runs 아래에 모델이 없습니다' }
Set-Content -LiteralPath (Join-Path $stage 'runs\active.txt') -Value "runs/$activeName/best.pt" -Encoding ASCII
Write-Host "      모델 $n 개 · 걸린 것 $activeName"
$offline = Join-Path $stage 'offline'; New-Item -ItemType Directory -Force -Path (Join-Path $offline 'wheels') | Out-Null
Copy-Item -LiteralPath $pythonInstaller -Destination $offline
Copy-Item -LiteralPath $lock -Destination $offline
Copy-Item -Path (Join-Path $wheelCache '*.whl') -Destination (Join-Path $offline 'wheels') -Force
Copy-Item -LiteralPath (Join-Path $repo 'packaging\데모 설치.bat') -Destination (Join-Path $stage '데모 설치.bat')
foreach ($rel in @('greenalgae\data\ai\index','greenalgae\data\ai\alerts','greenalgae\data\ai\config','greenalgae\data\ai\ops','greenalgae\data\ai\members')) {
    New-Item -ItemType Directory -Force -Path (Join-Path $stage $rel) | Out-Null
}

Write-Host '[6/7] 금지 데이터·모델 개수 검사와 MANIFEST 생성'
python (Join-Path $stage 'packaging\verify_package.py')
if ($LASTEXITCODE) { throw 'Package verification failed' }
$files = Get-ChildItem -LiteralPath $stage -Recurse -File | ForEach-Object {
    [ordered]@{ path=$_.FullName.Substring($stage.Length+1).Replace('\','/'); bytes=$_.Length; sha256=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLower() }
}
$manifest = [ordered]@{ product='녹조누리'; target='Windows 10/11 x64'; built=(Get-Date).ToString('o'); commit=(git -C $repo rev-parse HEAD); files=$files }
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $stage 'MANIFEST.json') -Encoding UTF8

Write-Host '[7/7] ZIP 생성 및 해시 기록'
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Compress-Archive -LiteralPath $stage -DestinationPath $zip -CompressionLevel Optimal
$hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower()
Set-Content -LiteralPath "$zip.sha256" -Value "$hash  $([IO.Path]::GetFileName($zip))" -Encoding ASCII
Write-Host "DONE: $zip"
Write-Host "SHA256: $hash"
