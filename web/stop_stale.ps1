# 남아 있는 녹조누리 서버를 내린다 — 띄우기 전에 한 번.
#
# 왜 필요한가 (2026-09-04) — 저장소 구조를 개편(v9 → web)한 뒤에도 개편 전에 띄운
# 서버가 죽지 않고 8014 를 잡고 있었다. 코드는 메모리에 남아 **API 는 200 인데
# 화면만 404** 가 나서 앱이 깨진 것처럼 보였다 (화면 파일을 찾던 v9/app/ 이 없어졌다).
# 프로세스가 열 개까지 쌓여 있었다.
#
# 두 겹인 것에 주의 — `serve.py` 는 감독 프로세스가 실제 서버를 자식으로 띄운다
# (web/serve.py:supervise). 자식만 죽이면 감독이 남고, 감독만 죽이면 자식이 포트를
# 계속 문다. **감독부터, 그다음 자식** 순서로 내린다.
#
# 이 앱의 것만 고른다 — 명령줄이 web/serve.py · v9/serve.py(옛 이름)이거나 이 저장소
# 경로를 담은 python 만. 남의 프로젝트 serve.py 는 건드리지 않는다.
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [int]$Port = 0
)

$ErrorActionPreference = 'SilentlyContinue'
$rootEsc = [regex]::Escape($Root.TrimEnd('\', '/'))
# 앞에 구분자가 없을 수도 있다 — `python web/serve.py` 처럼 상대경로로 띄운다
$pat = '(^|[\\/\s"])(web|v9)[\\/]serve\.py'

function Get-Mine {
    Get-CimInstance Win32_Process -Filter "name='python.exe' OR name='pythonw.exe'" |
        Where-Object { $_.CommandLine -and ($_.CommandLine -match $pat -or $_.CommandLine -match $rootEsc) }
}

$mine = @(Get-Mine)
if ($mine.Count -eq 0) {
    Write-Output '   남아 있는 서버 없음'
} else {
    # 감독(부모가 이 목록에 없는 것) 먼저 — 자식을 다시 띄우지 못하게
    $ids = @($mine | ForEach-Object { $_.ProcessId })
    $head = @($mine | Where-Object { $ids -notcontains $_.ParentProcessId })
    $tail = @($mine | Where-Object { $ids -contains $_.ParentProcessId })
    $order = @() + $head + $tail
    foreach ($p in $order) {
        $ver = if ($p.CommandLine -match '[\\/]v9[\\/]serve\.py') { 'v9(옛 구조)' } else { 'web' }
        $tag = if ($p.CommandLine -match '[\\/]dist[\\/]') { ' 패키징본' } else { '' }
        $role = if ($ids -contains $p.ParentProcessId) { '서버' } else { '감독' }
        Write-Output ("   내림  pid {0,-6} {1} {2}{3}" -f $p.ProcessId, $role, $ver, $tag)
        Stop-Process -Id $p.ProcessId -Force
    }
    Start-Sleep -Milliseconds 900
    $left = @(Get-Mine)
    if ($left.Count -gt 0) {
        foreach ($p in $left) {
            Write-Output ("   내림  pid {0,-6} (다시 뜬 것)" -f $p.ProcessId)
            Stop-Process -Id $p.ProcessId -Force
        }
        Start-Sleep -Milliseconds 600
    }
}

# 그래도 포트를 물고 있으면 그 임자까지. 우리 것이 아니면 알리기만 한다.
if ($Port -gt 0) {
    foreach ($h in @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) {
        $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($h.OwningProcess)"
        if ($p.CommandLine -match 'serve\.py') {
            Write-Output ("   내림  pid {0,-6} ({1} 포트를 잡고 있었다)" -f $p.ProcessId, $Port)
            Stop-Process -Id $p.ProcessId -Force
            Start-Sleep -Milliseconds 600
        } else {
            Write-Output ("   ! {0} 포트를 다른 것이 쓰고 있습니다 — pid {1} {2}" -f $Port, $p.ProcessId, $p.Name)
            Write-Output '     그대로 두었습니다. 그 프로그램을 끄거나 다른 포트를 쓰십시오.'
        }
    }
    if (-not (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) {
        Write-Output ("   {0} 포트 비었음" -f $Port)
    }
}
