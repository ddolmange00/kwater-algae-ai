@echo off
chcp 65001 >nul
title 시연 최적화 - Ollama · 자동매매 자동화 종료
rem 시연·전처리 속도를 위해 GPU/CPU 를 쓰는 다른 자동화를 끈다. (2026-09-07 대표님 지시)
rem   Ollama(llama-server 가 GPU 8GB·96%% 점유) · orca 자동매매(crypto/stockbot-v3/control/replay/agent-os)
rem 로그온할 때마다 시작프로그램(Run 키)이 다시 띄우므로, 재부팅/재로그온 뒤에는 한 번 더 누른다.
echo.
echo  Ollama · 자동매매 자동화를 종료합니다...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$t = Get-CimInstance Win32_Process | Where-Object { ($_.Name -match '^ollama|llama-server|^Orca\.exe') -or ($_.CommandLine -match 'orca\\|auto_trade|trade\.infra|marketdata\.|control\.orchestrator|control\.web|replay\.server|surface\.discord|dashboard\.app|stock_analysis|toss_position|crypto_desk|agent-os|coupangwings') } | Where-Object { $_.Name -notmatch 'claude|pwsh|powershell|explorer|cmd' };" ^
  "$t | ForEach-Object { Write-Output ('  종료  {0,-6} {1}' -f $_.ProcessId, $_.Name); Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue };" ^
  "Start-Sleep 5; $left = @(Get-CimInstance Win32_Process | Where-Object { ($_.Name -match '^ollama|llama-server') -or ($_.CommandLine -match 'orca\\|auto_trade|trade\.infra|control\.|replay\.server|crypto_desk') } | Where-Object { $_.Name -notmatch 'claude|pwsh|powershell|explorer|cmd' });" ^
  "Write-Output ('  남은 것: {0}개' -f $left.Count); nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader"
echo.
pause
