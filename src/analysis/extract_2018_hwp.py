# -*- coding: utf-8 -*-
"""2018 보고서 부록2 의 HWP 본문 → 텍스트 추출.

    python src/analysis/extract_2018_hwp.py

우리에게는 03·04·05장 본문 텍스트만 있었고 **02-과업개요·06-참고문헌 등은 없었다.**
HWP 5.0 은 OLE 복합문서이고 본문은 `BodyText/SectionN` 에 zlib 압축되어 들어 있다.
레코드 구조에서 문단 텍스트(HWPTAG_PARA_TEXT = 0x43)만 뽑는다.

※ 표·그림은 별도 레코드라 순서가 완벽히 보존되지는 않는다. 수치를 인용할 때는
   반드시 원본(hwp)이나 우리가 이미 가진 03/04/05 txt 와 대조할 것.
"""

import os
import re
import struct
import warnings
import zlib

import olefile

warnings.filterwarnings("ignore")

from _paths import ROOT  # noqa: E402

SRC = os.path.join(ROOT, "data", "00_reference", "2018_부록", "부록2")
OUT = os.path.join(ROOT, "문서", "참고자료", "2018_낙동강", "본문_텍스트")

TAG_PARA_TEXT = 0x43
# 본문에 섞이는 제어문자 (표·그림·필드 등 확장 제어는 8바이트를 더 먹는다)
EXT_CTRL = set(range(1, 32)) - {10, 13}


def sections(ole):
    names = ["/".join(s) for s in ole.listdir()]
    secs = sorted(n for n in names if n.startswith("BodyText/Section"))
    return secs, ("FileHeader" in names or "/FileHeader" in names)


def is_compressed(ole):
    hdr = ole.openstream("FileHeader").read()
    return bool(struct.unpack_from("<I", hdr, 36)[0] & 1)


def para_texts(data):
    """HWP 레코드 스트림에서 문단 텍스트만 뽑는다."""
    out, i, n = [], 0, len(data)
    while i + 4 <= n:
        header = struct.unpack_from("<I", data, i)[0]
        tag = header & 0x3FF
        size = (header >> 20) & 0xFFF
        i += 4
        if size == 0xFFF:                       # 확장 크기
            size = struct.unpack_from("<I", data, i)[0]
            i += 4
        chunk = data[i:i + size]
        i += size
        if tag != TAG_PARA_TEXT:
            continue
        # UTF-16LE, 단 제어문자는 건너뛴다
        s, j = [], 0
        while j + 2 <= len(chunk):
            c = struct.unpack_from("<H", chunk, j)[0]
            j += 2
            if c in EXT_CTRL:
                # 확장 제어문자는 뒤에 12바이트(총 16) 더 붙는다
                if c in (1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23):
                    j += 14
                continue
            if 0xD800 <= c <= 0xDFFF:      # 서로게이트 — UTF-8 로 못 쓴다
                continue
            s.append(chr(c))
        t = "".join(s).strip()
        if t:
            out.append(t)
    return out


def extract(path):
    ole = olefile.OleFileIO(path)
    secs, _ = sections(ole)
    comp = is_compressed(ole)
    texts = []
    for s in secs:
        raw = ole.openstream(s).read()
        if comp:
            raw = zlib.decompress(raw, -15)
        texts += para_texts(raw)
    ole.close()
    return texts


def main():
    os.makedirs(OUT, exist_ok=True)
    files = sorted(f for f in os.listdir(SRC) if f.lower().endswith(".hwp"))
    print(f"HWP {len(files)}개\n")
    for f in files:
        p = os.path.join(SRC, f)
        mb = os.path.getsize(p) / 1024**2
        try:
            ts = extract(p)
        except Exception as e:
            print(f"  {f:<42} {mb:>7.1f}MB  실패: {type(e).__name__}: {e}")
            continue
        body = "\n".join(ts)
        name = re.sub(r"\.hwp$", "", f)
        dst = os.path.join(OUT, f"{name}.txt")
        with open(dst, "w", encoding="utf-8") as fp:
            fp.write(f"# 2018 보고서 부록2 — {name}\n"
                     f"# 원본 {mb:.1f}MB · 문단 {len(ts):,}개 · {len(body):,}자\n\n" + body)
        print(f"  {f:<42} {mb:>7.1f}MB  문단 {len(ts):>6,}  {len(body):>9,}자")
    print(f"\n저장: {OUT}")


if __name__ == "__main__":
    main()
