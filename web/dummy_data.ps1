param(
    [ValidateSet('create', 'clean')]
    [string]$Action = 'create'
)

# This file is a development/help capture utility. The application never imports it.
# Every generated record carries dummy=true and every generated index carries source=dummy.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$data = Join-Path $repo 'greenalgae\data\ai'
$index = Join-Path $data 'index'
$alerts = Join-Path $data 'alerts'
$config = Join-Path $data 'config'
$ops = Join-Path $data 'ops'
$marker = Join-Path $data '.dummy-data.json'
$audit = Join-Path $data 'audit.jsonl'
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Save-Json([string]$Path, $Value) {
    $parent = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
    # -InputObject keeps a one-row array as JSON array; piping would unwrap it to an object.
    [IO.File]::WriteAllText($Path, (ConvertTo-Json -InputObject $Value -Depth 30), $utf8)
}

function Read-Array([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return @() }
    try { return @((Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json)) }
    catch { return @() }
}

function Keep-Real([string]$Path) {
    $rows = @(Read-Array $Path | Where-Object { -not $_.dummy })
    Save-Json $Path $rows
}

function Clean-Dummy {
    if (Test-Path -LiteralPath $marker) {
        $m = Get-Content -LiteralPath $marker -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($rel in @($m.files)) {
            $p = [IO.Path]::GetFullPath((Join-Path $data $rel))
            if ($p.StartsWith([IO.Path]::GetFullPath($data), [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $p)) {
                Remove-Item -LiteralPath $p -Force
            }
        }
        Remove-Item -LiteralPath $marker -Force
    }
    Keep-Real (Join-Path $config 'sites.json')
    Keep-Real (Join-Path $ops 'crew.json')
    Keep-Real (Join-Path $ops 'assets.json')
    Keep-Real (Join-Path $ops 'tickets.json')
    if (Test-Path -LiteralPath $audit) {
        $keep = @(Get-Content -LiteralPath $audit -Encoding UTF8 | Where-Object {
            try { -not (($_ | ConvertFrom-Json).dummy) } catch { $true }
        })
        [IO.File]::WriteAllLines($audit, $keep, $utf8)
    }
}

if ($Action -eq 'clean') {
    Clean-Dummy
    Write-Output 'Dummy data removed.'
    exit 0
}

foreach ($p in @($index, $alerts, $config, $ops)) {
    if (-not (Test-Path -LiteralPath $p)) { New-Item -ItemType Directory -Path $p | Out-Null }
}

# Never overwrite real output or real operational records.
$realIndex = @(Get-ChildItem -LiteralPath $index -Filter '*.json' -File -ErrorAction SilentlyContinue)
$realRows = @()
foreach ($p in @((Join-Path $config 'sites.json'), (Join-Path $ops 'crew.json'), (Join-Path $ops 'assets.json'), (Join-Path $ops 'tickets.json'))) {
    $realRows += @(Read-Array $p | Where-Object { -not $_.dummy })
}
if (($realIndex.Count -gt 0 -or $realRows.Count -gt 0) -and -not (Test-Path -LiteralPath $marker)) {
    throw 'Real data exists. Dummy generation stopped without changing files.'
}
if (Test-Path -LiteralPath $marker) { Clean-Dummy }

Add-Type -AssemblyName System.Drawing
function Save-Map([string]$Path, [bool]$Overlay, [int]$Seed) {
    $w = 1200; $h = 760
    $bmp = New-Object Drawing.Bitmap $w, $h
    $g = [Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
    if ($Overlay) { $g.Clear([Drawing.Color]::Transparent) } else { $g.Clear([Drawing.Color]::FromArgb(226, 234, 222)) }
    if (-not $Overlay) {
        $land = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(86, 112, 75))
        $forest = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(55, 84, 54))
        $water = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(35, 91, 110))
        $g.FillRectangle($land, 0, 0, $w, $h)
        for ($i=0; $i -lt 24; $i++) {
            $x=(($i*173+$Seed*47)%$w)-100; $y=(($i*97+$Seed*31)%$h)-80
            $g.FillEllipse($forest,$x,$y,250,170)
        }
        $lake = [Drawing.Point[]]@(
            [Drawing.Point]::new(80,460),[Drawing.Point]::new(250,350),[Drawing.Point]::new(390,380),
            [Drawing.Point]::new(510,180),[Drawing.Point]::new(660,230),[Drawing.Point]::new(760,90),
            [Drawing.Point]::new(850,280),[Drawing.Point]::new(1110,250),[Drawing.Point]::new(1000,470),
            [Drawing.Point]::new(770,520),[Drawing.Point]::new(650,700),[Drawing.Point]::new(470,560),
            [Drawing.Point]::new(260,650)
        )
        $g.FillPolygon($water,$lake)
        $land.Dispose(); $forest.Dispose(); $water.Dispose()
    } else {
        $blue = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(145, 15, 118, 225))
        $green = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(175, 41, 190, 92))
        $yellow = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(205, 244, 202, 50))
        $red = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(220, 229, 54, 72))
        $shift = ($Seed % 4) * 18
        $g.FillEllipse($blue,120+$shift,330,720,260)
        $g.FillEllipse($green,330+$shift,250,500,230)
        $g.FillEllipse($yellow,540+$shift,300,300,150)
        $g.FillEllipse($red,670+$shift,335,150,90)
        $blue.Dispose(); $green.Dispose(); $yellow.Dispose(); $red.Dispose()
    }
    $bmp.Save($Path,[Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
}

$dates = @('20260801','20260808','20260815','20260822')
$acts = @(6.8, 11.4, 18.7, 25.6)
$severes = @(0.4, 1.9, 4.8, 8.7)
$files = New-Object Collections.Generic.List[string]

for ($i=0; $i -lt $dates.Count; $i++) {
    $d=$dates[$i]; $act=$acts[$i]; $sev=$severes[$i]; $water=118.4
    $hotspots = @(
        [ordered]@{id='H1';lat=36.4348;lon=127.5848;ha=[Math]::Round($act*0.62,2);inner_ha=[Math]::Round($act*0.55,2);shore_only=$false;radius_m=180;grade=4;value=@{p50=0.24;p90=0.31;max=0.42};count_median=9;std_median=0.02;intensity=0.78;score=[Math]::Round($act*0.48,2);priority=1},
        [ordered]@{id='H2';lat=36.4391;lon=127.5768;ha=[Math]::Round($act*0.20,2);inner_ha=[Math]::Round($act*0.16,2);shore_only=$false;radius_m=85;grade=3;value=@{p50=0.15;p90=0.22;max=0.34};count_median=7;std_median=0.03;intensity=0.55;score=[Math]::Round($act*0.11,2);priority=2}
    )
    $gradeHa=@([Math]::Round($water-$act,2),2.1,3.3,[Math]::Round($act-$sev-5.4,2),$sev)
    $method=[ordered]@{id='ai';label='AI 모델 (연습)';short='AI';unit='';kind='5밴드 AI 판정';note='도움말 촬영용 더미 데이터';water_ha=$water;judged_ha=$water;grade_ha=$gradeHa;act_ha=$act;act_inner_ha=[Math]::Round($act*0.88,2);shore_share=0.12;severe_ha=$sev;value=@{p50=0.07;p90=0.21;max=0.42};grade=($i+1);hotspots=$hotspots;sites=@();png=@{'0'="${d}_ai.png";'10'="${d}_ai_s10.png"}}
    $ndci=[ordered]@{} + $method
    $ndci.id='ndci';$ndci.label='규칙식 (NDWI+NDCI)';$ndci.short='규칙식';$ndci.kind='1단계 NDWI · 2단계 NDCI';$ndci.png=@{'0'="${d}_ndci.png";'10'="${d}_ndci_s10.png"}
    $delta = if($i -eq 0){$null}else{@{days=7;act_ha=[Math]::Round($act-$acts[$i-1],2);severe_ha=[Math]::Round($sev-$severes[$i-1],2);act_pct=[Math]::Round(100*($act-$acts[$i-1])/$acts[$i-1],1);p90=0.02}}
    $idx=[ordered]@{date=$d;dummy=$true;source='dummy';region='연습 수역 · 더미 데이터';suspects=@();flight=@{start="${d}T09:10:00+09:00";end="${d}T09:34:00+09:00";frames=249};scale='fixed';res_m=1.0;water_ha=$water;quality=@{count_median=9;std_median=0.024;shore_ratio=1.08;cov_frac=0.84;frames_used=249};rgb_png="${d}_rgb.png";rgb_bounds=@(127.561,36.425,127.594,36.447);rgb_src='dummy';rgb_tiles=$false;shore_m=10.0;primary='ai';methods=@{ai=$method;ndci=$ndci};compare=@{a='ai';b='ndci';common_ha=$water;act=@{iou=0.91;a_ha=$act;b_ha=[Math]::Round($act*0.95,2);both_ha=[Math]::Round($act*0.91,2)};severe=@{iou=0.88;a_ha=$sev;b_ha=[Math]::Round($sev*0.94,2);both_ha=[Math]::Round($sev*0.88,2)}};bounds=@(127.561,36.425,127.594,36.447);prev=if($i){$dates[$i-1]}else{$null};delta=$delta}
    $jp=Join-Path $index "$d.json"; Save-Json $jp $idx; $files.Add("index/$d.json")
    foreach($suffix in @('rgb','ai','ai_s10','ndci','ndci_s10')) {
        $p=Join-Path $index "${d}_${suffix}.png"; Save-Map $p ($suffix -ne 'rgb') ($i+1); $files.Add("index/${d}_${suffix}.png")
    }
    $ev=@()
    if($i -ge 1){$ev += [ordered]@{level='1단계';rule='dummy';title="연습 구역 $([Math]::Round($act*0.2,1)) ha";detail='도움말 촬영용 더미 경보';target=@{lat=36.4391;lon=127.5768;id='H2'};hotspot='H2';id="$d-01";dummy=$true}}
    if($i -ge 2){$ev += [ordered]@{level='2단계';rule='dummy';title="심각 구역 $([Math]::Round($act*0.62,1)) ha";detail='도움말 촬영용 더미 경보';target=@{lat=36.4348;lon=127.5848;id='H1'};hotspot='H1';id="$d-02";dummy=$true}}
    $ap=Join-Path $alerts "$d.json"; Save-Json $ap @{date=$d;dummy=$true;events=$ev}; $files.Add("alerts/$d.json")
}

$sitesRows=@(
    [ordered]@{id='D-S1';name='[연습] 취수시설';group=1;lat=36.4352;lon=127.5838;radius_m=500;dummy=$true},
    [ordered]@{id='D-S2';name='[연습] 상시 감시';group=2;lat=36.4390;lon=127.5765;radius_m=350;dummy=$true}
)
$crewRows=@(
    [ordered]@{id='D-C1';name='[연습] 대응 1반';role='수거·방제';people=4;status='대기';tel='연습용';dummy=$true},
    [ordered]@{id='D-C2';name='[연습] 수질 점검반';role='채수·측정';people=2;status='대기';tel='연습용';dummy=$true}
)
$assetRows=@([ordered]@{id='D-A1';name='[연습] 조류제거선';kind='조류제거선';state='가동';dummy=$true})
$ticketRows=@([ordered]@{id='D-T001';created_at='2026-08-22T10:00:00+09:00';date='20260822';method='ai';source='연습 핫스팟 H1';lat=36.4348;lon=127.5848;ha=15.9;grade=4;radius_m=180;work='수거·방제';assignee='D-C1';memo='도움말 촬영용 더미 지시';status='대기';dummy=$true})
Save-Json (Join-Path $config 'sites.json') $sitesRows
Save-Json (Join-Path $ops 'crew.json') $crewRows
Save-Json (Join-Path $ops 'assets.json') $assetRows
Save-Json (Join-Path $ops 'tickets.json') $ticketRows
$auditRows=@(
    @{ts='2026-08-22T09:40:00+09:00';user='도움말';action='더미 데이터 생성';detail='연습 촬영일 4건';dummy=$true},
    @{ts='2026-08-22T10:00:00+09:00';user='도움말';action='출동 지시';detail='연습 핫스팟 H1';dummy=$true}
)
[IO.File]::WriteAllLines($audit, @($auditRows | ForEach-Object { $_ | ConvertTo-Json -Compress }), $utf8)
$files.Add('audit.jsonl')
Save-Json $marker @{created=(Get-Date).ToString('o');files=$files;notice='Generated only by dummy data generator.'}
Write-Output "Dummy dates created: $($dates -join ', ')"
