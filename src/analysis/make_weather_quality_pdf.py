# -*- coding: utf-8 -*-
"""대청호 날씨별 Sentinel-2/드론 관측 품질 최종 PDF를 만든다.

실행은 PDF/문서용 번들 Python을 사용한다.

    <bundled-python> src/analysis/make_weather_quality_pdf.py

기상청 ASOS 시간자료와 Earth Search STAC를 실행 시 다시 조회해 동일 날짜 후보와
강우 시점을 갱신한다. 비교 영상과 품질 수치는
``weather_satellite_drone_compare.py``의 산출물을 사용한다.
"""

from __future__ import annotations

import csv
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle


ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "03_derived"
WEATHER_DIR = DERIVED / "weather_satellite_drone"
OUTPUT = ROOT / "output" / "pdf" / "대청호_날씨별_위성_드론_품질비교.pdf"
ASOS = "https://apis.data.go.kr/1360000/AsosHourlyInfoService/getWthrDataList"
STAC = "https://earth-search.aws.element84.com/v1/search"
STATION = "226"
W, H = A4

NAVY = colors.HexColor("#17324D")
BLUE = colors.HexColor("#2563EB")
ORANGE = colors.HexColor("#E07A1F")
INK = colors.HexColor("#20242B")
MUTED = colors.HexColor("#5B6472")
LIGHT = colors.HexColor("#F3F6FA")
GRID = colors.HexColor("#D8DEE8")


def register_fonts():
    regular = Path(r"C:\Windows\Fonts\malgun.ttf")
    bold = Path(r"C:\Windows\Fonts\malgunbd.ttf")
    if not regular.exists() or not bold.exists():
        raise FileNotFoundError("맑은 고딕 폰트를 찾을 수 없습니다")
    pdfmetrics.registerFont(TTFont("Malgun", str(regular)))
    pdfmetrics.registerFont(TTFont("MalgunBold", str(bold)))
    pdfmetrics.registerFontFamily("Malgun", normal="Malgun", bold="MalgunBold")


def env_value(name: str) -> str:
    with (ROOT / ".env").open(encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == name:
                return value.strip().strip('"').strip("'")
    raise RuntimeError(f"{name} 설정이 없습니다")


def fetch_asos(date: str, key: str) -> dict:
    params = {
        "serviceKey": key, "pageNo": 1, "numOfRows": 24, "dataType": "JSON",
        "dataCd": "ASOS", "dateCd": "HR", "startDt": date, "startHh": "00",
        "endDt": date, "endHh": "23", "stnIds": STATION,
    }
    with urllib.request.urlopen(ASOS + "?" + urllib.parse.urlencode(params), timeout=90) as r:
        payload = json.load(r)
    header = payload["response"]["header"]
    if header["resultCode"] != "00":
        raise RuntimeError(f"ASOS 조회 실패: {header['resultMsg']}")
    rows = payload["response"]["body"].get("items", {}).get("item", [])
    if isinstance(rows, dict):
        rows = [rows]
    hourly = []
    for row in rows:
        value = row.get("rn")
        hourly.append({
            "hour": int(row["tm"][-5:-3]),
            "rain_mm": 0.0 if value in (None, "") else float(value),
            "cloud": None if row.get("dc10Tca") in (None, "") else float(row["dc10Tca"]),
        })
    cloud = [x["cloud"] for x in hourly if x["cloud"] is not None]
    return {
        "rain_mm": round(sum(x["rain_mm"] for x in hourly), 1),
        "rainy_hours": sum(x["rain_mm"] > 0 for x in hourly),
        "cloud_mean": round(sum(cloud) / len(cloud), 1) if cloud else None,
        "hourly": hourly,
    }


def search_scene(date: str, bbox: list[float]) -> dict:
    iso = f"{date[:4]}-{date[4:6]}-{date[6:]}"
    body = json.dumps({
        "collections": ["sentinel-2-l2a"], "bbox": bbox,
        "datetime": f"{iso}T00:00:00Z/{iso}T23:59:59Z", "limit": 20,
    }).encode()
    req = urllib.request.Request(STAC, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        items = json.load(r).get("features", [])
    if not items:
        raise RuntimeError(f"{date}: Sentinel-2 장면 없음")
    items.sort(key=lambda x: x["properties"].get("eo:cloud_cover", 999))
    item = items[0]
    acquired = datetime.fromisoformat(item["properties"]["datetime"].replace("Z", "+00:00"))
    return {
        "id": item["id"],
        "cloud_pct": round(float(item["properties"].get("eo:cloud_cover", -1)), 2),
        "kst": acquired.hour + 9 + acquired.minute / 60,
        "kst_label": acquired.replace(tzinfo=None).strftime("%H:%M"),
    }


def load_capture_times() -> dict[str, dict]:
    with (DERIVED / "capture_times.csv").open(encoding="utf-8-sig", newline="") as f:
        return {row["date"]: row for row in csv.DictReader(f)}


def pstyle(size=10, leading=None, color=INK, bold=False, align=TA_LEFT, space=0):
    return ParagraphStyle(
        name=f"s{size}{bold}{align}", fontName="MalgunBold" if bold else "Malgun",
        fontSize=size, leading=leading or size * 1.45, textColor=color,
        alignment=align, spaceAfter=space,
    )


def para(c, text, x, y_top, width, style, height=100):
    p = Paragraph(text, style)
    _, h = p.wrap(width, height)
    p.drawOn(c, x, y_top - h)
    return y_top - h


def header(c, title, subtitle=None):
    c.setFillColor(NAVY)
    c.rect(0, H - 33 * mm, W, 33 * mm, fill=1, stroke=0)
    c.setFont("MalgunBold", 19)
    c.setFillColor(colors.white)
    c.drawString(18 * mm, H - 18 * mm, title)
    if subtitle:
        c.setFont("Malgun", 8.8)
        c.setFillColor(colors.HexColor("#DCE8F4"))
        c.drawString(18 * mm, H - 25.5 * mm, subtitle)


def footer(c, page):
    c.setStrokeColor(GRID)
    c.line(17 * mm, 14 * mm, W - 17 * mm, 14 * mm)
    c.setFont("Malgun", 7.5)
    c.setFillColor(MUTED)
    c.drawString(17 * mm, 8.5 * mm, "대청호 날씨별 관측 품질 비교 | 2026-08-15")
    c.drawRightString(W - 17 * mm, 8.5 * mm, str(page))


def section(c, text, y):
    c.setFont("MalgunBold", 14)
    c.setFillColor(NAVY)
    c.drawString(18 * mm, y, text)
    c.setStrokeColor(BLUE)
    c.setLineWidth(2.2)
    c.line(18 * mm, y - 3.2 * mm, 45 * mm, y - 3.2 * mm)
    return y - 10 * mm


def metric_card(c, x, y, w, h, label, value, note, accent):
    c.setFillColor(LIGHT)
    c.setStrokeColor(GRID)
    c.roundRect(x, y, w, h, 3 * mm, fill=1, stroke=1)
    c.setFillColor(accent)
    c.rect(x, y, 2.2 * mm, h, fill=1, stroke=0)
    c.setFont("Malgun", 8)
    c.setFillColor(MUTED)
    c.drawString(x + 6 * mm, y + h - 8 * mm, label)
    c.setFont("MalgunBold", 20)
    c.setFillColor(INK)
    c.drawString(x + 6 * mm, y + h - 19 * mm, value)
    c.setFont("Malgun", 7.5)
    c.setFillColor(MUTED)
    c.drawString(x + 6 * mm, y + 5.5 * mm, note)


def draw_image_fit(c, path: Path, x, y, w, h, border=True):
    with Image.open(path) as im:
        iw, ih = im.size
    scale = min(w / iw, h / ih)
    dw, dh = iw * scale, ih * scale
    dx, dy = x + (w - dw) / 2, y + (h - dh) / 2
    if border:
        c.setFillColor(colors.HexColor("#EEF2F7"))
        c.setStrokeColor(GRID)
        c.rect(x, y, w, h, fill=1, stroke=1)
    c.drawImage(str(path), dx, dy, dw, dh, preserveAspectRatio=True, mask="auto")


def draw_rain_timeline(c, weather, title, sat_hour, drone_hour, x, y, w, h):
    c.setFont("MalgunBold", 9.5)
    c.setFillColor(INK)
    c.drawString(x, y + h + 4 * mm, title)
    chart_y = y + 7 * mm
    chart_h = h - 9 * mm
    max_rain = max([v["rain_mm"] for v in weather["hourly"]] + [1.0])
    bw = w / 24
    c.setStrokeColor(GRID)
    c.line(x, chart_y, x + w, chart_y)
    for rec in weather["hourly"]:
        bh = rec["rain_mm"] / max_rain * chart_h
        c.setFillColor(BLUE)
        c.rect(x + rec["hour"] * bw + 0.4, chart_y, max(bw - 0.8, 0.5), bh, fill=1, stroke=0)
    for hour, color, label in ((sat_hour, ORANGE, "S2"), (drone_hour, NAVY, "드론")):
        xx = x + hour / 24 * w
        c.setStrokeColor(color)
        c.setLineWidth(1.4)
        c.line(xx, chart_y, xx, chart_y + chart_h)
        c.setFont("MalgunBold", 6.5)
        c.setFillColor(color)
        c.drawCentredString(xx, chart_y + chart_h + 1.5 * mm, label)
    c.setFont("Malgun", 6.2)
    c.setFillColor(MUTED)
    for hour in (0, 6, 12, 18, 23):
        c.drawCentredString(x + (hour + 0.5) * bw, y + 1.2 * mm, f"{hour:02d}시")


def make_pdf():
    register_fonts()
    results_path = WEATHER_DIR / "results.json"
    with results_path.open(encoding="utf-8") as f:
        result = json.load(f)
    days = result["days"]
    bbox = result["comparison"]["roi_bbox_wgs84"]
    with (DERIVED / "sentinel2" / "커버리지.json").open(encoding="utf-8") as f:
        same_dates = json.load(f)["같은날"]
    captures = load_capture_times()
    api_key = env_value("DATA_GO_KR_KEY")

    candidates = []
    for date in same_dates:
        weather = fetch_asos(date, api_key)
        scene = search_scene(date, bbox)
        capture = captures[date]
        drone_hour = int(capture["kst_start"][:2]) + int(capture["kst_start"][3:]) / 60
        rain_before_sat = round(sum(x["rain_mm"] for x in weather["hourly"] if x["hour"] <= scene["kst"]), 1)
        rain_before_drone = round(sum(x["rain_mm"] for x in weather["hourly"] if x["hour"] <= drone_hour), 1)
        candidates.append({
            "date": date, "weather": weather, "scene": scene, "capture": capture,
            "drone_hour": drone_hour, "rain_before_sat": rain_before_sat,
            "rain_before_drone": rain_before_drone,
        })
    candidates.sort(key=lambda x: x["date"])
    cand = {x["date"]: x for x in candidates}

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(OUTPUT), pagesize=A4, pageCompression=1)
    c.setTitle("대청호 날씨별 위성-드론 관측 품질 비교")
    c.setAuthor("K-water 녹조 탐지 프로젝트")

    # 1. Executive summary
    header(c, "대청호 날씨별 위성-드론 관측 품질 비교",
           "비강우일 2022-10-19 vs 강우 후 흐림 2023-09-14 | Sentinel-2 L2A와 드론 RGB")
    y = section(c, "Executive Summary", H - 45 * mm)
    bullets = [
        "<b>강우일에는 Sentinel-2의 대청호 관측이 사실상 중단됐다.</b> 2023-09-14 ROI 가림률은 100%, 유효 관측률은 0%였다.",
        "<b>드론은 비가 그친 뒤 구름 아래에서 정상적으로 촬영했다.</b> 같은 날 15:24-15:48에 촬영했고 프레임 재구성률은 98.2%였다.",
        "<b>비교일은 임의로 고르지 않았다.</b> 위성과 드론이 같은 날 존재하는 4일 중, 위성 촬영 전에 실제 강수가 온 날은 2023-09-14가 유일했다.",
    ]
    for text in bullets:
        c.setFillColor(BLUE)
        c.circle(21 * mm, y - 2.5 * mm, 1.2 * mm, fill=1, stroke=0)
        y = para(c, text, 27 * mm, y, W - 47 * mm, pstyle(10.2, leading=15, space=0)) - 4 * mm

    card_y = y - 46 * mm
    gap = 4 * mm
    cw = (W - 36 * mm - gap * 3) / 4
    metric_card(c, 18 * mm, card_y, cw, 38 * mm, "맑은 날 S2 유효 관측", "100%", "ROI 가림 0%", BLUE)
    metric_card(c, 18 * mm + (cw + gap), card_y, cw, 38 * mm, "강우일 S2 유효 관측", "0%", "ROI 가림 100%", ORANGE)
    metric_card(c, 18 * mm + 2 * (cw + gap), card_y, cw, 38 * mm, "강우일 드론 재구성", "98.2%", "265프레임 사용", BLUE)
    metric_card(c, 18 * mm + 3 * (cw + gap), card_y, cw, 38 * mm, "공간해상도", "10:1", "S2 10m / 드론 1m", ORANGE)

    y = section(c, "판단", card_y - 15 * mm)
    para(c,
         "광학위성은 비 자체보다 비구름 때문에 수면 신호를 잃는다. 따라서 <b>맑은 날에는 위성으로 넓게 감시하고, 강우가 멈춘 뒤에는 드론으로 국소 수면을 확인하는 역할 분담</b>이 타당하다. 드론은 강우 중 비행한 것이 아니며, 안전하게 비가 그친 뒤 투입한 결과다.",
         18 * mm, y, W - 36 * mm, pstyle(10.4, leading=16))
    footer(c, 1); c.showPage()

    # 2. Date selection and rainfall timing
    header(c, "왜 이 날짜를 선택했나",
           "동일 날짜 Sentinel-2와 드론이 모두 존재하는 후보 4일을 기상청 시간 강수로 검증")
    y = section(c, "후보 날짜 전수 비교", H - 45 * mm)
    intro = "2023-09-14는 일강수량만 보고 고른 날짜가 아니다. 위성 촬영 11:27 이전에 6.4 mm가 내렸고, 촬영 당시 구름이 남아 있던 사례다. 2023-10-09도 일강수는 있었지만 비가 20-21시에 내려 위성과 드론 촬영 이후이므로 강우 비교일에서 제외했다."
    y = para(c, intro, 18 * mm, y, W - 36 * mm, pstyle(9.7, leading=14.5)) - 5 * mm

    table_data = [["날짜", "일강수", "S2 전 강수", "S2 구름", "드론 촬영", "판정"]]
    for row in candidates:
        date = row["date"]
        if date == "20221019": verdict = "맑은 기준일"
        elif date == "20230914": verdict = "강우 비교일"
        elif date == "20230919": verdict = "무강수 흐림"
        else: verdict = "비가 촬영 후"
        table_data.append([
            f"{date[:4]}-{date[4:6]}-{date[6:]}", f"{row['weather']['rain_mm']:.1f} mm",
            f"{row['rain_before_sat']:.1f} mm", f"{row['scene']['cloud_pct']:.2f}%",
            f"{row['capture']['kst_start']}-{row['capture']['kst_end']}", verdict,
        ])
    t = Table(table_data, colWidths=[28*mm, 21*mm, 24*mm, 22*mm, 32*mm, 30*mm], rowHeights=10*mm)
    t.setStyle(TableStyle([
        ("FONT", (0,0), (-1,0), "MalgunBold", 8.2), ("FONT", (0,1), (-1,-1), "Malgun", 8.2),
        ("BACKGROUND", (0,0), (-1,0), NAVY), ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("BACKGROUND", (0,1), (-1,-1), colors.white), ("BACKGROUND", (0,2), (-1,2), colors.HexColor("#FFF3E8")),
        ("GRID", (0,0), (-1,-1), 0.5, GRID), ("ALIGN", (1,1), (-2,-1), "CENTER"),
        ("VALIGN", (0,0), (-1,-1), "MIDDLE"), ("LEFTPADDING", (0,0), (-1,-1), 4),
    ]))
    tw, th = t.wrap(W - 36*mm, 80*mm)
    t.drawOn(c, 18*mm, y - th)
    y = y - th - 16*mm

    r914 = cand["20230914"]
    r1009 = cand["20231009"]
    draw_rain_timeline(c, r914["weather"], "2023-09-14 시간별 강수: 오전 강우 후 위성 11:27, 드론 15:24",
                       r914["scene"]["kst"], r914["drone_hour"], 22*mm, y - 47*mm, W-44*mm, 38*mm)
    y -= 66*mm
    draw_rain_timeline(c, r1009["weather"], "2023-10-09 시간별 강수: 위성·드론 촬영 후 20-21시에 비",
                       r1009["scene"]["kst"], r1009["drone_hour"], 22*mm, y - 47*mm, W-44*mm, 38*mm)
    c.setFont("Malgun", 7.8); c.setFillColor(MUTED)
    c.drawString(18*mm, 21*mm, "강수 파란 막대 | 주황선 S2 촬영 | 남색선 드론 촬영 | 관측소: 보은 ASOS 226")
    footer(c, 2); c.showPage()

    # 3. Satellite raw evidence
    header(c, "위성 원본이 보여주는 차이",
           "동일 ROI, 동일 화면 크기, 대비 보정과 구름 마스크 오버레이 없음")
    y = section(c, "맑은 날은 수면, 강우일은 구름을 촬영했다", H - 45*mm)
    y = para(c,
             "왼쪽은 대청호 수면과 주변 지형이 식별된다. 오른쪽의 흰 화면은 오류나 결측 이미지가 아니라 Sentinel-2가 실제로 받은 구름 윗면이다. 오른쪽 아래 지표가 일부 비치지만 SCL 기준 ROI 전체가 구름 영향권이어서 수면 분석에는 사용할 수 없다.",
             18*mm, y, W-36*mm, pstyle(9.8, leading=14.5)) - 5*mm
    draw_image_fit(c, WEATHER_DIR / "위성원본_20221019_20230914.png", 18*mm, 80*mm, W-36*mm, y-85*mm)
    para(c,
         "<b>의미:</b> 강우일 위성의 문제는 해상도가 조금 낮아지는 것이 아니라, 수면 관측 자체가 중단된다는 점이다.",
         18*mm, 68*mm, W-36*mm, pstyle(10, leading=15))
    footer(c, 3); c.showPage()

    # 4. Full comparison visual
    header(c, "위성과 드론을 함께 보면",
           "위성 원본 TCI, 드론 RGB, Sentinel ROI 유효 관측률과 드론 프레임 재구성률")
    y = section(c, "강우 후 드론은 수면 세부를 유지했다", H - 45*mm)
    y = para(c,
             "강우일 Sentinel-2는 유효 관측률이 0%였지만, 같은 날 오후 드론은 98.2%의 프레임을 재구성했다. 아래 그림의 드론 RGB는 같은 지리 범위를 보여주며, 수면과 호안 구조가 남아 있다.",
             18*mm, y, W-36*mm, pstyle(9.8, leading=14.5)) - 4*mm
    draw_image_fit(c, WEATHER_DIR / "비교_20221019_20230914.png", 30*mm, 35*mm, W-60*mm, y-38*mm, border=False)
    footer(c, 4); c.showPage()

    # 5. Implications, questions and caveats
    header(c, "운영 해석과 다음 단계", "관측 가용성, 품질 지표의 경계, 추가 검증 과제")
    y = section(c, "권고", H - 45*mm)
    recs = [
        "<b>맑은 날:</b> Sentinel-2로 넓은 수역을 우선 감시한다.",
        "<b>강우 후:</b> 비행 안전조건을 확인한 뒤 드론으로 관심 구역을 신속 매핑한다.",
        "<b>평가 지표:</b> 드론 품질은 프레임 재구성률, 겹침, 정합 잔차, 고정 AOI 유효면적으로 판단한다.",
    ]
    for i, text in enumerate(recs, 1):
        c.setFillColor(BLUE); c.circle(22*mm, y-2.4*mm, 2.4*mm, fill=1, stroke=0)
        c.setFont("MalgunBold", 8); c.setFillColor(colors.white); c.drawCentredString(22*mm, y-3.4*mm, str(i))
        y = para(c, text, 29*mm, y, W-49*mm, pstyle(10, leading=15)) - 5*mm

    y = section(c, "추가로 확인할 질문", y - 4*mm)
    questions = [
        "회남 현장 강우계 기준으로도 보은 ASOS와 같은 강우 시점이 확인되는가?",
        "강우 후 몇 시간부터 드론 비행과 수면 반사율 측정이 안정되는가?",
        "강우 전후 탁도 변화가 녹조 RGB/NDCI 판정에 어떤 편향을 만드는가?",
    ]
    for q in questions:
        c.setFillColor(ORANGE); c.circle(21*mm, y-2.3*mm, 1.1*mm, fill=1, stroke=0)
        y = para(c, q, 27*mm, y, W-47*mm, pstyle(9.7, leading=14.5)) - 3.5*mm

    y = section(c, "해석상 주의", y - 2*mm)
    caveats = (
        "이 비교는 빗속 드론 비행이 아니라 <b>오전 강우 후 흐린 조건</b>의 비교다. 기상은 회남 현장 관측이 아닌 인근 보은 ASOS 자료다. Sentinel RGB는 10 m, 드론 지도 RGB는 1 m 산출물이다. "
        "기존 메타의 '지도 커버리지 47.8-50.6%'는 촬영 대상 충족률이 아니라 불규칙한 모자이크를 감싼 직사각형의 채움률이므로 품질 점수에서 제외했다. 실제 드론 촬영 유효면적은 2022-10-19 1.981 km², 2023-09-14 3.224 km²다."
    )
    y = para(c, caveats, 18*mm, y, W-36*mm, pstyle(9.5, leading=14.5)) - 8*mm

    y = section(c, "데이터 출처", y)
    sources = [
        "기상청 지상 종관기상관측 ASOS 시간자료 조회서비스, 보은 226",
        "Element84 Earth Search STAC, Sentinel-2 L2A TCI 및 SCL",
        "프로젝트 드론 RGB map_rgb.tif, 촬영시각 capture_times.csv, 파이프라인 meta.json",
    ]
    for s in sources:
        c.setFont("Malgun", 8.3); c.setFillColor(MUTED); c.drawString(22*mm, y, "- " + s); y -= 5*mm
    footer(c, 5); c.showPage()

    c.save()
    print(OUTPUT)


if __name__ == "__main__":
    make_pdf()
