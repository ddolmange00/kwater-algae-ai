# 지킴이를 작업 스케줄러에 건다 — 로그온할 때마다 창 없이 시작하고, 죽으면 1분 뒤 다시 시작.
#   실행:  pwsh -File 공개링크_지킴이_등록.ps1
#   해제:  Unregister-ScheduledTask -TaskName "녹조누리 공개링크 지킴이" -Confirm:$false
$ErrorActionPreference = 'Stop'
$name   = "녹조누리 공개링크 지킴이"
$script = "C:\Users\ddolm\kwater-algae-ai\배포\공개링크_지킴이.ps1"
$pwsh   = (Get-Command powershell.exe).Source

$action   = New-ScheduledTaskAction -Execute $pwsh -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
            -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $name
Start-Sleep -Seconds 3
Get-ScheduledTask -TaskName $name | Select-Object TaskName, State
