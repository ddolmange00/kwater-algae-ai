# 녹조누리 공개 링크 지킴이 — 본체(8014)와 관문(8090)이 죽으면 다시 띄운다.
#
#   바깥 18014 →(공유기)→ 관문 0.0.0.0:8090 (GET 만) → 본체 127.0.0.1:8014
#
# 왜 필요한가 — 두 서버는 콘솔 창에 매여 있어 창을 닫거나 로그아웃하면 링크가 죽는다.
# 이 스크립트는 30초마다 둘의 응답을 확인하고, 안 뜨면 창 없이(Hidden) 다시 띄운다.
# 작업 스케줄러에 「로그온 시 실행」으로 걸어 두면(공개링크_지킴이_등록.ps1) 재부팅 뒤에도 산다.
#
# 로그: 배포\지킴이.log (1 MB 넘으면 새로 시작)
$ErrorActionPreference = 'Continue'
$Root = "C:\Users\ddolm\kwater-algae-ai"
$T    = "$Root\.worktrees\team-final"
$PY   = "$T\.venv\Scripts\python.exe"
$Gate = "$Root\배포\readonly_gate.py"
$Log  = "$Root\배포\지킴이.log"

function Log($m) {
    if ((Test-Path $Log) -and (Get-Item $Log).Length -gt 1MB) { Remove-Item $Log -Force }
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Add-Content -Encoding UTF8 $Log
}
function Alive($url) {
    try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 8 $url; return $r.StatusCode -eq 200 } catch { return $false }
}
function Listening($port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
}

# 지킴이는 하나만 — 이미 돌고 있으면 조용히 끝낸다
$me = $PID
$others = Get-CimInstance Win32_Process -Filter "name='pwsh.exe' OR name='powershell.exe'" |
    Where-Object { $_.ProcessId -ne $me -and $_.CommandLine -match '공개링크_지킴이\.ps1' }
if ($others) { exit 0 }

Log "지킴이 시작 (pid $me)"
$fails = @{ app = 0; gate = 0 }

while ($true) {
    # ── 본체 8014 ──────────────────────────────────────────────
    if (-not (Alive "http://127.0.0.1:8014/api/config")) {
        $fails.app++
        if ($fails.app -ge 2) {          # 1회는 재시작 중일 수 있어 봐 준다
            Log "본체 8014 응답 없음 — 다시 띄운다"
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$T\web\stop_stale.ps1" -Root $T -Port 8014 | Out-Null
            Start-Process -FilePath $PY -ArgumentList "web\serve.py", "--no-open" -WorkingDirectory $T -WindowStyle Hidden
            $fails.app = 0
            Start-Sleep -Seconds 15
        }
    } else { $fails.app = 0 }

    # ── 관문 8090 ──────────────────────────────────────────────
    if (-not (Listening 8090) -or -not (Alive "http://127.0.0.1:8090/api/config")) {
        $fails.gate++
        if ($fails.gate -ge 2) {
            Log "관문 8090 응답 없음 — 다시 띄운다"
            Get-CimInstance Win32_Process -Filter "name='python.exe'" |
                Where-Object { $_.CommandLine -match 'readonly_gate\.py' } |
                ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
            $env:GATE_HOST = "0.0.0.0"; $env:GATE_PORT = "8090"; $env:GATE_UPSTREAM = "http://127.0.0.1:8014"; $env:GATE_FULL_OPEN = "1"
            Start-Process -FilePath $PY -ArgumentList $Gate -WorkingDirectory "$Root\배포" -WindowStyle Hidden
            $fails.gate = 0
            Start-Sleep -Seconds 5
        }
    } else { $fails.gate = 0 }

    Start-Sleep -Seconds 30
}
