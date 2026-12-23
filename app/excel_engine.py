"""Zero-dependency Excel (.xlsx/.xls BIFF8/.csv) reader and styled .xlsx exporter.

Ported from jqwz2/xlsx_engine.py and tailored to the 6 standard workbook sheets:
1. 申购表 (A-J, 3-tier signature lines)
2. 月度出入库汇总表 (A-AP, 42 columns, 1..31 daily outbound matrix)
3. 处置申请单 (A-H, 4-tier signature lines + disposal record)
4. 物品领用单 (A-H, 库管/审批/监督 signature line)
5. 盘点表 (A-K, #003366 navy header)
6. 基础信息表 (A-G, discount formula)
Plus category import/export and analytics time/item exports.
"""

from __future__ import annotations

import csv
import io
import re
import struct
import zipfile
from urllib.parse import quote
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from fastapi import Response

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def xlsx_response(data: bytes, filename: str) -> Response:
    encoded = quote(filename)
    return Response(
        content=data,
        media_type=XLSX_MIME,
        headers={
            "Content-Disposition": f"attachment; filename=\"export.xlsx\"; filename*=UTF-8''{encoded}",
            "Cache-Control": "no-store",
        },
    )


def safe_float(v, default: float = 0.0) -> float:
    if v is None or v == "":
        return default
    try:
        s = (
            str(v)
            .strip()
            .replace(",", "")
            .replace("¥", "")
            .replace("￥", "")
            .replace("*", "")
            .strip()
        )
        return float(s) if s else default
    except Exception:
        return default


def parse_header_index(row: list, alias: dict[str, str]) -> dict[str, int]:
    col: dict[str, int] = {}
    for i, h in enumerate(row):
        key_txt = re.sub(r"\s+", "", str(h or "").replace("\n", ""))
        if not key_txt:
            continue
        if key_txt in alias:
            col[alias[key_txt]] = i
        else:
            for ak, av in alias.items():
                if ak in key_txt and av not in col:
                    col[av] = i
    return col


def _xstr(v) -> str:
    if v is None:
        return ""
    return _ILLEGAL_XML_RE.sub("", str(v))


def _xe(v) -> str:
    return xml_escape(_xstr(v), {'"': "&quot;", "'": "&apos;"})


def _col_letter(idx: int) -> str:
    res = []
    n = int(idx)
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res.append(chr(65 + rem))
    return "".join(reversed(res))


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        if "A" <= ch <= "Z":
            n = n * 26 + (ord(ch) - 64)
        elif "a" <= ch <= "z":
            n = n * 26 + (ord(ch) - 96)
    return n


def _fmt_num(v, decimals: int = 2):
    if v is None or v == "":
        return 0
    try:
        f = float(v)
    except Exception:
        return 0
    if abs(f - round(f)) < 1e-9:
        return int(round(f))
    return round(f, decimals)


# ======================================================================
#  Universal Spreadsheet Reader (.xlsx / .xls BIFF8 / .csv)
# ======================================================================


def read_spreadsheet(raw_bytes: bytes, filename: str = "", sheet_name: str | None = None):
    if not raw_bytes:
        raise ValueError("文件内容为空")
    fn = (filename or "").lower()

    if raw_bytes[:4] == b"PK\x03\x04" or fn.endswith(".xlsx"):
        sheets = _read_xlsx(raw_bytes)
    elif raw_bytes[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or fn.endswith(".xls"):
        sheets = _read_xls(raw_bytes)
    else:
        sheets = _read_csv(raw_bytes)

    if not sheets:
        raise ValueError("未解析到有效工作表")

    active = sheets[0]["rows"]
    if sheet_name:
        for s in sheets:
            if s["name"] == sheet_name:
                active = s["rows"]
                break
    return {"sheets": sheets, "active": active}


def _read_csv(raw_bytes: bytes):
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            text = raw_bytes.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        raise ValueError("CSV 编码无法识别")
    reader = csv.reader(io.StringIO(text))
    return [{"name": "Sheet1", "rows": [list(r) for r in reader]}]


def _read_xlsx(raw_bytes: bytes):
    ns_main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ns_pkg_rel = "http://schemas.openxmlformats.org/package/2006/relationships"

    def tag(ns: str, name: str) -> str:
        return f"{{{ns}}}{name}"

    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        infos = zf.infolist()
        if len(infos) > 500 or sum(i.file_size for i in infos) > 64 * 1024**2:
            raise ValueError("压缩包解压后过大")
        names = set(zf.namelist())

        sst = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(tag(ns_main, "si")):
                sst.append("".join(t.text for t in si.iter(tag(ns_main, "t")) if t.text))

        wb_xml = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_defs = []
        sheets_el = wb_xml.find(tag(ns_main, "sheets"))
        if sheets_el is not None:
            for sh in sheets_el.findall(tag(ns_main, "sheet")):
                sheet_defs.append(
                    (sh.attrib.get("name", "Sheet"), sh.attrib.get(tag(ns_rel, "id"), ""))
                )

        rel_map = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rel_xml = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rel_xml.findall(tag(ns_pkg_rel, "Relationship")):
                rel_map[rel.attrib.get("Id", "")] = rel.attrib.get("Target", "")

        result = []
        for idx, (sname, rid) in enumerate(sheet_defs, start=1):
            target = rel_map.get(rid, f"worksheets/sheet{idx}.xml")
            if target.startswith("/"):
                path = target.lstrip("/")
            elif target.startswith("xl/"):
                path = target
            else:
                path = "xl/" + target.lstrip("./")
            if path not in names:
                alt = f"xl/worksheets/sheet{idx}.xml"
                if alt in names:
                    path = alt
                else:
                    continue

            ws_root = ET.fromstring(zf.read(path))
            sd = ws_root.find(tag(ns_main, "sheetData"))
            if sd is None:
                result.append({"name": sname, "rows": []})
                continue

            row_map = {}
            max_r = max_c = 0
            for row_el in sd.findall(tag(ns_main, "row")):
                r_num = int(row_el.attrib.get("r") or (max_r + 1))
                max_r = max(max_r, r_num)
                cells = {}
                cur_c = 0
                for c_el in row_el.findall(tag(ns_main, "c")):
                    ref = c_el.attrib.get("r", "")
                    m = re.match(r"^([A-Za-z]+)(\d+)$", ref)
                    c_num = _col_index(m.group(1)) if m else cur_c + 1
                    cur_c = c_num
                    max_c = max(max_c, c_num)
                    ctype = c_el.attrib.get("t", "")
                    val = ""
                    if ctype == "s":
                        v_el = c_el.find(tag(ns_main, "v"))
                        if v_el is not None and v_el.text is not None:
                            try:
                                si_i = int(v_el.text)
                                val = sst[si_i] if 0 <= si_i < len(sst) else ""
                            except Exception:
                                val = v_el.text
                    elif ctype == "inlineStr":
                        is_el = c_el.find(tag(ns_main, "is"))
                        if is_el is not None:
                            val = "".join(t.text for t in is_el.iter(tag(ns_main, "t")) if t.text)
                    elif ctype == "b":
                        v_el = c_el.find(tag(ns_main, "v"))
                        val = "TRUE" if (v_el is not None and v_el.text == "1") else "FALSE"
                    elif ctype == "str":
                        v_el = c_el.find(tag(ns_main, "v"))
                        val = v_el.text if (v_el is not None and v_el.text is not None) else ""
                    else:
                        v_el = c_el.find(tag(ns_main, "v"))
                        if v_el is not None and v_el.text is not None:
                            txt = v_el.text.strip()
                            try:
                                f = float(txt)
                                val = int(f) if abs(f - round(f)) < 1e-10 and "." not in txt else f
                            except Exception:
                                val = txt
                    cells[c_num] = val
                row_map[r_num] = cells

            rows = [
                [row_map.get(r_i, {}).get(c_i, "") for c_i in range(1, max_c + 1)]
                for r_i in range(1, max_r + 1)
            ]
            result.append({"name": sname, "rows": rows})
        return result


def _ole2_read_workbook_stream(data: bytes) -> bytes:
    if len(data) < 512 or data[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("不是有效的 OLE2 .xls 文件")
    sec_shift = struct.unpack_from("<H", data, 30)[0]
    mini_shift = struct.unpack_from("<H", data, 32)[0]
    sec_size = 1 << sec_shift
    mini_size = 1 << mini_shift
    num_fat = struct.unpack_from("<I", data, 44)[0]
    dir_start = struct.unpack_from("<I", data, 48)[0]
    mini_cutoff = struct.unpack_from("<I", data, 56)[0]
    minifat_start = struct.unpack_from("<I", data, 60)[0]
    num_minifat = struct.unpack_from("<I", data, 64)[0]
    difat_start = struct.unpack_from("<I", data, 68)[0]
    num_difat = struct.unpack_from("<I", data, 72)[0]

    def sec_off(s):
        return 512 + s * sec_size

    difat = []
    for i in range(109):
        s = struct.unpack_from("<I", data, 76 + i * 4)[0]
        if s < 0xFFFFFFFC:
            difat.append(s)
    cur_dif = difat_start
    seen_dif = set()
    for _ in range(num_difat):
        if cur_dif >= 0xFFFFFFFC or cur_dif in seen_dif:
            break
        seen_dif.add(cur_dif)
        off = sec_off(cur_dif)
        cnt = sec_size // 4 - 1
        for i in range(cnt):
            s = struct.unpack_from("<I", data, off + i * 4)[0]
            if s < 0xFFFFFFFC:
                difat.append(s)
        cur_dif = struct.unpack_from("<I", data, off + cnt * 4)[0]

    fat = []
    for s in difat[:num_fat]:
        off = sec_off(s)
        if off + sec_size <= len(data):
            fat.extend(struct.unpack_from(f"<{sec_size // 4}I", data, off))

    def read_chain(start, size=None):
        out = bytearray()
        s = start
        seen = set()
        while s < 0xFFFFFFFC and s < len(fat) and s not in seen:
            seen.add(s)
            off = sec_off(s)
            out.extend(data[off : off + sec_size])
            if size is not None and len(out) >= size:
                break
            s = fat[s]
        return bytes(out[:size] if size is not None else out)

    dir_bytes = read_chain(dir_start)
    entries = []
    for i in range(0, len(dir_bytes), 128):
        ent = dir_bytes[i : i + 128]
        if len(ent) < 128:
            break
        nlen = struct.unpack_from("<H", ent, 64)[0]
        name = ent[: max(0, nlen - 2)].decode("utf-16-le", errors="ignore") if nlen >= 2 else ""
        entries.append((name, ent[66], struct.unpack_from("<I", ent, 116)[0], struct.unpack_from("<I", ent, 120)[0]))

    target = next((e for e in entries if e[0].lower() in ("workbook", "book")), None)
    if not target:
        raise ValueError("未在 .xls 文件中找到 Workbook 数据流")
    _, _, start, size = target
    if size >= mini_cutoff or not entries or entries[0][1] != 5:
        return read_chain(start, size)

    mini_stream = read_chain(entries[0][2], entries[0][3])
    minifat = []
    if num_minifat > 0 and minifat_start < 0xFFFFFFFC:
        mf_bytes = read_chain(minifat_start)
        minifat = list(struct.unpack_from(f"<{len(mf_bytes) // 4}I", mf_bytes, 0))
    out = bytearray()
    s = start
    seen = set()
    while s < 0xFFFFFFFC and s < len(minifat) and s not in seen:
        seen.add(s)
        off = s * mini_size
        out.extend(mini_stream[off : off + mini_size])
        if len(out) >= size:
            break
        s = minifat[s]
    return bytes(out[:size])


def _decode_rk(rk: int):
    is_div100 = bool(rk & 1)
    is_int = bool(rk & 2)
    if is_int:
        val = rk >> 2
        if rk & 0x80000000:
            val -= 0x40000000
        val = float(val)
    else:
        val = struct.unpack("<d", struct.pack("<II", 0, rk & 0xFFFFFFFC))[0]
    if is_div100:
        val /= 100.0
    return int(round(val)) if abs(val - round(val)) < 1e-10 else round(val, 6)


def _parse_biff8_sst(chunks: list[bytes]) -> list[str]:
    if not chunks:
        return []
    ci = 0
    pos = 0

    def ensure_next():
        nonlocal ci, pos
        while ci < len(chunks) and pos >= len(chunks[ci]):
            ci += 1
            pos = 0

    def read_bytes(n: int) -> bytes:
        nonlocal ci, pos
        out = bytearray()
        while n > 0:
            ensure_next()
            if ci >= len(chunks):
                break
            take = min(n, len(chunks[ci]) - pos)
            out.extend(chunks[ci][pos : pos + take])
            pos += take
            n -= take
        return bytes(out)

    hdr = read_bytes(8)
    if len(hdr) < 8:
        return []
    _, unique_count = struct.unpack_from("<II", hdr, 0)
    strings = []
    for _ in range(unique_count):
        ensure_next()
        if ci >= len(chunks):
            break
        len_b = read_bytes(2)
        if len(len_b) < 2:
            break
        cch = struct.unpack_from("<H", len_b, 0)[0]
        opt_b = read_bytes(1)
        if not opt_b:
            break
        opts = opt_b[0]
        is_utf16 = bool(opts & 0x01)
        has_ext = bool(opts & 0x04)
        has_rich = bool(opts & 0x08)
        rt_runs = struct.unpack_from("<H", read_bytes(2), 0)[0] if has_rich else 0
        ext_size = struct.unpack_from("<I", read_bytes(4), 0)[0] if has_ext else 0
        chars_left = cch
        parts = []
        while chars_left > 0:
            ensure_next()
            if ci >= len(chunks):
                break
            if pos == 0 and ci > 0:
                flag = chunks[ci][0]
                pos = 1
                is_utf16 = bool(flag & 0x01)
            avail = len(chunks[ci]) - pos
            bpc = 2 if is_utf16 else 1
            take = min(chars_left, avail // bpc)
            if take <= 0:
                ci += 1
                pos = 0
                continue
            seg = chunks[ci][pos : pos + take * bpc]
            pos += take * bpc
            chars_left -= take
            parts.append(seg.decode("utf-16-le" if is_utf16 else "latin-1", errors="replace"))
        skip = rt_runs * 4 + ext_size
        if skip > 0:
            read_bytes(skip)
        strings.append("".join(parts))
    return strings


def _read_xls(raw_bytes: bytes):
    wb = _ole2_read_workbook_stream(raw_bytes)
    n = len(wb)
    pos = 0
    sheet_defs = []
    sst_chunks = []
    in_sst = False
    bof_depth = 0
    while pos + 4 <= n:
        rec, rlen = struct.unpack_from("<HH", wb, pos)
        body = wb[pos + 4 : pos + 4 + rlen]
        pos += 4 + rlen
        if rec == 0x0809:
            bof_depth += 1
            if bof_depth > 1:
                break
            in_sst = False
        elif rec == 0x000A:
            bof_depth -= 1
            in_sst = False
            if bof_depth <= 0:
                break
        elif rec == 0x0085:
            in_sst = False
            if len(body) >= 8:
                sh_bof = struct.unpack_from("<I", body, 0)[0]
                sh_type = body[5]
                cch = body[6]
                flags = body[7]
                if sh_type == 0:
                    sname = body[8 : 8 + cch * (2 if flags & 1 else 1)].decode(
                        "utf-16-le" if flags & 1 else "latin-1", errors="replace"
                    )
                    sheet_defs.append((sname, sh_bof))
        elif rec == 0x00FC:
            sst_chunks = [body]
            in_sst = True
        elif rec == 0x003C and in_sst:
            sst_chunks.append(body)
        else:
            in_sst = False

    sst = _parse_biff8_sst(sst_chunks)
    err_map = {0: "#NULL!", 7: "#DIV/0!", 15: "#VALUE!", 23: "#REF!", 29: "#NAME?", 36: "#NUM!", 42: "#N/A"}
    result = []
    for sname, sh_bof in sheet_defs:
        pos = sh_bof
        cells = {}
        max_r = max_c = 0
        last_formula_pos = None
        while pos + 4 <= n:
            rec, rlen = struct.unpack_from("<HH", wb, pos)
            body = wb[pos + 4 : pos + 4 + rlen]
            pos += 4 + rlen
            if rec == 0x000A:
                break
            elif rec == 0x00FD and len(body) >= 10:
                r, c, _, sst_i = struct.unpack_from("<HHHI", body, 0)
                cells[(r, c)] = sst[sst_i] if 0 <= sst_i < len(sst) else ""
                max_r = max(max_r, r + 1)
                max_c = max(max_c, c + 1)
            elif rec == 0x0204 and len(body) >= 9:
                r, c, _, cch = struct.unpack_from("<HHHH", body, 0)
                is_u16 = bool(body[8] & 1)
                cells[(r, c)] = body[9 : 9 + cch * (2 if is_u16 else 1)].decode(
                    "utf-16-le" if is_u16 else "latin-1", errors="replace"
                )
                max_r = max(max_r, r + 1)
                max_c = max(max_c, c + 1)
            elif rec == 0x0203 and len(body) >= 14:
                r, c, _, num = struct.unpack_from("<HHHd", body, 0)
                cells[(r, c)] = int(round(num)) if abs(num - round(num)) < 1e-10 else round(num, 6)
                max_r = max(max_r, r + 1)
                max_c = max(max_c, c + 1)
            elif rec == 0x027E and len(body) >= 10:
                r, c, _, rk = struct.unpack_from("<HHHI", body, 0)
                cells[(r, c)] = _decode_rk(rk)
                max_r = max(max_r, r + 1)
                max_c = max(max_c, c + 1)
            elif rec == 0x00BD and len(body) >= 6:
                r, fc = struct.unpack_from("<HH", body, 0)
                lc = struct.unpack_from("<H", body, len(body) - 2)[0]
                off = 4
                for c in range(fc, lc + 1):
                    if off + 6 > len(body) - 2:
                        break
                    _, rk = struct.unpack_from("<HI", body, off)
                    off += 6
                    cells[(r, c)] = _decode_rk(rk)
                    max_c = max(max_c, c + 1)
                max_r = max(max_r, r + 1)
            elif rec == 0x0006 and len(body) >= 14:
                r, c, _ = struct.unpack_from("<HHH", body, 0)
                rb = body[6:14]
                if rb[6] == 0xFF and rb[7] == 0xFF:
                    kind = rb[0]
                    if kind == 0:
                        last_formula_pos = (r, c)
                        cells[(r, c)] = ""
                    elif kind == 1:
                        cells[(r, c)] = bool(rb[2])
                    elif kind == 2:
                        cells[(r, c)] = err_map.get(rb[2], "#ERR")
                    elif kind == 3:
                        cells[(r, c)] = ""
                else:
                    num = struct.unpack("<d", rb)[0]
                    cells[(r, c)] = int(round(num)) if abs(num - round(num)) < 1e-10 else round(num, 6)
                max_r = max(max_r, r + 1)
                max_c = max(max_c, c + 1)
            elif rec == 0x0207 and last_formula_pos is not None:
                if len(body) >= 3:
                    cch = struct.unpack_from("<H", body, 0)[0]
                    is_u16 = bool(body[2] & 1)
                    cells[last_formula_pos] = body[3 : 3 + cch * (2 if is_u16 else 1)].decode(
                        "utf-16-le" if is_u16 else "latin-1", errors="replace"
                    )
                last_formula_pos = None
            elif rec == 0x0205 and len(body) >= 8:
                r, c, _, vb, is_err = struct.unpack_from("<HHHBB", body, 0)
                cells[(r, c)] = err_map.get(vb, "#ERR") if is_err else bool(vb)
                max_r = max(max_r, r + 1)
                max_c = max(max_c, c + 1)
        result.append(
            {"name": sname, "rows": [[cells.get((r, c), "") for c in range(max_c)] for r in range(max_r)]}
        )
    return result


# ======================================================================
#  Styled OOXML (.xlsx) Builder
# ======================================================================

_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="0.00"/>
  </numFmts>
  <fonts count="8">
    <font><sz val="10"/><color rgb="FF15243A"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="15"/><color rgb="FF09284F"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="15"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="10"/><color rgb="FF09284F"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="10"/><color rgb="FF15243A"/><name val="Microsoft YaHei"/></font>
    <font><sz val="9.5"/><color rgb="FF4A5B73"/><name val="Microsoft YaHei"/></font>
    <font><b/><sz val="10"/><color rgb="FFB3261E"/><name val="Microsoft YaHei"/></font>
  </fonts>
  <fills count="7">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF003366"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF0F3D74"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFE8EFF7"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF3F6FA"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF8E6"/><bgColor indexed="64"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FF555555"/></left>
      <right style="thin"><color rgb="FF555555"/></right>
      <top style="thin"><color rgb="FF555555"/></top>
      <bottom style="thin"><color rgb="FF555555"/></bottom>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="18">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="2" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="3" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="3" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="4" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="5" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="164" fontId="5" fillId="5" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="6" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="5" fillId="6" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="7" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
  </cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


class SheetSpec:
    def __init__(self, title, landscape=False, freeze_rows=0, freeze_cols=0, fit_width=1):
        clean = re.sub(r"[:\\/?*\[\]]", "_", str(title or "Sheet"))[:31]
        self.title = clean or "Sheet"
        self.landscape = landscape
        self.freeze_rows = freeze_rows
        self.freeze_cols = freeze_cols
        self.fit_width = fit_width
        self.rows = {}
        self.row_heights = {}
        self.col_widths = {}
        self.merges = []

    def set_cell(self, r, c, val, style=0, formula=None):
        self.rows.setdefault(r, {})[c] = (val, style, formula)

    def set_row(self, r, values, style=8, height=None):
        if height is not None:
            self.row_heights[r] = height
        for idx, v in enumerate(values, start=1):
            st = style[idx - 1] if isinstance(style, (list, tuple)) else style
            self.set_cell(r, idx, v, st)

    def set_height(self, r, h):
        self.row_heights[r] = h

    def set_widths(self, widths):
        for idx, w in enumerate(widths, start=1):
            self.col_widths[idx] = w

    def merge(self, r1, c1, r2, c2, border_style=None):
        self.merges.append(f"{_col_letter(c1)}{r1}:{_col_letter(c2)}{r2}")
        if border_style is not None:
            for rr in range(r1, r2 + 1):
                for cc in range(c1, c2 + 1):
                    if rr == r1 and cc == c1:
                        continue
                    if self.rows.get(rr, {}).get(cc) is None:
                        self.set_cell(rr, cc, "", border_style)

    def to_xml(self) -> bytes:
        parts = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
            '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>',
        ]
        if self.freeze_rows > 0 or self.freeze_cols > 0:
            tl = f"{_col_letter(self.freeze_cols + 1)}{self.freeze_rows + 1}"
            pane_attrs = f'state="frozen" topLeftCell="{tl}"'
            if self.freeze_cols > 0:
                pane_attrs += f' xSplit="{self.freeze_cols}"'
            if self.freeze_rows > 0:
                pane_attrs += f' ySplit="{self.freeze_rows}"'
            active = (
                "bottomRight"
                if (self.freeze_rows > 0 and self.freeze_cols > 0)
                else ("bottomLeft" if self.freeze_rows > 0 else "topRight")
            )
            parts.append(f'<sheetViews><sheetView workbookViewId="0"><pane {pane_attrs} activePane="{active}"/></sheetView></sheetViews>')
        else:
            parts.append('<sheetViews><sheetView workbookViewId="0"/></sheetViews>')

        if self.col_widths:
            parts.append("<cols>")
            for c_idx in sorted(self.col_widths):
                parts.append(f'<col min="{c_idx}" max="{c_idx}" width="{self.col_widths[c_idx]:.2f}" customWidth="1"/>')
            parts.append("</cols>")

        parts.append("<sheetData>")
        for r in sorted(set(self.rows) | set(self.row_heights)):
            ht = self.row_heights.get(r)
            parts.append(f'<row r="{r}" ht="{ht:.2f}" customHeight="1">' if ht is not None else f'<row r="{r}">')
            cols = self.rows.get(r, {})
            for c in sorted(cols):
                val, st, formula = cols[c]
                ref = f"{_col_letter(c)}{r}"
                s_attr = f' s="{st}"' if st else ""
                if formula:
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        parts.append(f'<c r="{ref}"{s_attr}><f>{_xe(formula)}</f><v>{val}</v></c>')
                    else:
                        parts.append(f'<c r="{ref}"{s_attr} t="str"><f>{_xe(formula)}</f><v>{_xe(val)}</v></c>')
                elif isinstance(val, bool):
                    parts.append(f'<c r="{ref}"{s_attr} t="b"><v>{1 if val else 0}</v></c>')
                elif isinstance(val, (int, float)):
                    parts.append(f'<c r="{ref}"{s_attr}><v>{val}</v></c>')
                elif val is None or val == "":
                    if st:
                        parts.append(f'<c r="{ref}"{s_attr}/>')
                else:
                    parts.append(f'<c r="{ref}"{s_attr} t="inlineStr"><is><t xml:space="preserve">{_xe(val)}</t></is></c>')
            parts.append("</row>")
        parts.append("</sheetData>")

        if self.merges:
            parts.append(f'<mergeCells count="{len(self.merges)}">')
            for m in self.merges:
                parts.append(f'<mergeCell ref="{m}"/>')
            parts.append("</mergeCells>")

        orient = "landscape" if self.landscape else "portrait"
        parts.append('<pageMargins left="0.3" right="0.3" top="0.4" bottom="0.4" header="0.2" footer="0.2"/>')
        parts.append(f'<pageSetup paperSize="9" orientation="{orient}" fitToWidth="{self.fit_width}" fitToHeight="0"/>')
        parts.append("</worksheet>")
        return "".join(parts).encode("utf-8")


class XlsxBuilder:
    def __init__(self):
        self.sheets: list[SheetSpec] = []
        self._used_names: set[str] = set()

    def add_sheet(self, title, **kwargs) -> SheetSpec:
        base = re.sub(r"[:\\/?*\[\]]", "_", str(title or "Sheet"))[:27] or "Sheet"
        name = base
        i = 2
        while name in self._used_names:
            name = f"{base[:26]}_{i}"
            i += 1
        self._used_names.add(name)
        sh = SheetSpec(name, **kwargs)
        self.sheets.append(sh)
        return sh

    def to_bytes(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            ct = [
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
                '<Default Extension="xml" ContentType="application/xml"/>',
                '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
                '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
            ]
            for i in range(1, len(self.sheets) + 1):
                ct.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            ct.append("</Types>")
            zf.writestr("[Content_Types].xml", "".join(ct))

            zf.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                "</Relationships>",
            )

            wb = [
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>',
            ]
            for i, sh in enumerate(self.sheets, start=1):
                wb.append(f'<sheet name="{_xe(sh.title)}" sheetId="{i}" r:id="rId{i}"/>')
            wb.append("</sheets></workbook>")
            zf.writestr("xl/workbook.xml", "".join(wb))

            rels = [
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
            ]
            for i in range(1, len(self.sheets) + 1):
                rels.append(
                    f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                )
            rels.append(
                f'<Relationship Id="rId{len(self.sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            )
            rels.append("</Relationships>")
            zf.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
            zf.writestr("xl/styles.xml", _STYLES_XML)
            for i, sh in enumerate(self.sheets, start=1):
                zf.writestr(f"xl/worksheets/sheet{i}.xml", sh.to_xml())
        return buf.getvalue()


def _format_cn_date(date_str) -> str:
    s = str(date_str or "")[:10]
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        return f"{m.group(1)}年{m.group(2)}月{m.group(3)}日"
    return "      年   月   日"


def _sig_text(name: str | None, comment: str | None, at: str | None) -> str:
    parts = []
    if name:
        parts.append(str(name).strip())
    if comment:
        parts.append(f"意见：{str(comment).strip()}")
    if at:
        parts.append(f"({str(at)[:10]})")
    return "  ".join(parts)


# ======================================================================
#  8 Standard Exporters
# ======================================================================


def export_categories_sheet(cat_rows: list[dict], is_template: bool = False) -> bytes:
    """导出分类模板或分类树"""
    wb = XlsxBuilder()
    ws = wb.add_sheet("物资分类表", landscape=False, freeze_rows=2)
    ws.set_widths([8, 22, 34, 42])
    ws.set_cell(1, 1, "物资分类表（支持多级路径导入）", 2)
    ws.merge(1, 1, 1, 4, border_style=2)
    ws.set_height(1, 30)
    ws.set_row(2, ["序号", "分类名称", "上级分类路径", "完整路径"], style=6, height=24)

    if is_template:
        samples = [
            [1, "客房消耗品", "默认分类", "默认分类 / 客房消耗品"],
            [2, "洗漱用品", "默认分类 / 客房消耗品", "默认分类 / 客房消耗品 / 洗漱用品"],
            [3, "工程耗材", "默认分类", "默认分类 / 工程耗材"],
        ]
        for idx, s in enumerate(samples, start=3):
            ws.set_row(idx, s, style=[9, 8, 8, 8], height=20)
        ws.set_cell(7, 1, "说明：可直接填写「完整路径」（用 / 分隔），或填写「分类名称」+「上级分类路径」，导入时自动补齐缺失父分类。", 15)
        ws.merge(7, 1, 7, 4)
        ws.set_height(7, 26)
    else:
        for i, c in enumerate(cat_rows, start=1):
            ws.set_row(
                i + 2,
                [i, c.get("name", ""), c.get("parent_path", ""), c.get("path", "")],
                style=[9, 8, 8, 8],
                height=20,
            )
    return wb.to_bytes()


def export_base_materials(materials: list[dict], title: str = "2026年12月品名表格", is_template: bool = False) -> bytes:
    """严格按 Sheet 6《基础信息表》导出"""
    wb = XlsxBuilder()
    ws = wb.add_sheet("基础信息表", landscape=False, freeze_rows=2)
    ws.set_widths([8, 28, 28, 10, 12, 12, 20])
    ws.set_cell(1, 1, title, 1)
    ws.merge(1, 1, 1, 4)
    ws.set_height(1, 30)
    ws.set_row(2, ["序号", "名称", "品牌 规格", "单位", "折前定价", "折后价格", "部门"], style=6, height=24)

    if is_template:
        samples = [
            [1, "示例-A4复印纸", "晨光 70g/500张", "包", 25, 22.5, "办公用品"],
            [2, "示例-LED灯管", "三雄 18W", "根", 20, 17.0, "工程"],
            [3, "示例-白色纯棉毛巾", "40*40cm", "张", 6, 4.8, "餐厅"],
        ]
        for idx, s in enumerate(samples, start=3):
            ws.set_row(idx, s, style=[9, 8, 8, 9, 10, 10, 9], height=20)
            rate = 0.9 if "办公" in s[6] else (0.85 if "工程" in s[6] else 0.8)
            ws.set_cell(idx, 6, round(s[4] * rate, 2), 10, formula=f"E{idx}*{rate}")
        ws.set_cell(7, 1, "填写说明：部门填「办公用品」默认9折、「工程/工程部」默认8.5折、其余部门默认8折；折后价格支持公式自动计算，也可手动填值。", 15)
        ws.merge(7, 1, 7, 7)
        ws.set_height(7, 26)
    else:
        for i, m in enumerate(materials, start=1):
            r = i + 2
            list_price = float(m.get("list_price") or m.get("discount_price") or 0)
            disc = float(m.get("discount_rate") or 1.0)
            price = float(m.get("discount_price") if m.get("discount_price") is not None else round(list_price * disc, 2))
            spec_full = " ".join(x for x in [m.get("brand", ""), m.get("model", ""), m.get("spec", "")] if x).strip()
            ws.set_row(
                r,
                [i, m.get("name", ""), spec_full, m.get("unit", ""), round(list_price, 2), round(price, 2), m.get("dept_name", "") or m.get("category_name", "")],
                style=[9, 8, 8, 9, 10, 10, 9],
                height=20,
            )
            ws.set_cell(r, 6, round(price, 2), 10, formula=f"E{r}*{disc}")
    return wb.to_bytes()


def export_purchase_sheet(docs: list[dict], is_template: bool = False) -> bytes:
    """严格按 Sheet 1《申购表》导出（支持单单或多单批量多 Sheet 导出）"""
    wb = XlsxBuilder()
    if is_template:
        docs = [
            {
                "document": "申购表模板",
                "dept_label": "",
                "requester_name": "",
                "created": "",
                "reason": "",
                "lines": [
                    {
                        "name": "示例-3M百洁布",
                        "spec": "150mm*100mm/20片",
                        "unit": "盒",
                        "qty": 5,
                        "list_price": 62,
                        "est_cost": 49.6,
                        "current_stock": 2,
                        "in_catalog": True,
                    }
                ],
            }
        ]

    for idx_d, d in enumerate(docs, start=1):
        ws = wb.add_sheet(d.get("document") or f"申购表{idx_d}", landscape=True, freeze_rows=3)
        ws.set_widths([7, 24, 22, 8, 9, 10, 11, 12, 10, 14])
        ws.set_cell(1, 1, "服务中心\n低值易耗品申购表", 1)
        ws.merge(1, 1, 1, 10)
        ws.set_height(1, 44)

        dept = d.get("dept_label") or d.get("department_name") or ""
        operator = d.get("requester_name") or ""
        fdate = _format_cn_date(d.get("created"))
        ws.set_cell(
            2,
            1,
            f" 中心（物业）申购部门：{dept}     具体经办人：{operator}     填表时间：{fdate}     单位：元",
            3,
        )
        ws.merge(2, 1, 2, 10)
        ws.set_height(2, 24)

        ws.set_row(
            3,
            ["序号", "物资名称", "规格型号", "单位", "数量", "报价", "折后单价", "折后总价", "库存量", "清单内（是/否）"],
            style=7,
            height=26,
        )

        lines = d.get("lines") or []
        min_rows = max(9, len(lines))
        total_amt = 0.0
        for i in range(min_rows):
            r = 4 + i
            ws.set_height(r, 22)
            if i < len(lines):
                it = lines[i]
                qty = float(it.get("qty") or it.get("effective_qty") or it.get("requested_qty") or 0)
                est_p = float(it.get("est_cost") or 0)
                list_p = float(it.get("list_price") or est_p)
                amt = round(qty * est_p, 2)
                total_amt += amt
                in_cat = "是" if it.get("in_catalog", True) else "否"
                ws.set_row(
                    r,
                    [
                        i + 1,
                        it.get("name", ""),
                        it.get("spec", ""),
                        it.get("unit", ""),
                        _fmt_num(qty),
                        round(list_p, 2),
                        round(est_p, 2),
                        amt,
                        _fmt_num(it.get("current_stock") or 0),
                        in_cat,
                    ],
                    style=[9, 8, 8, 9, 11, 10, 10, 10, 11, 9],
                )
                ws.set_cell(r, 8, amt, 10, formula=f"E{r}*G{r}")
            else:
                ws.set_row(r, [""] * 10, style=[9, 8, 8, 9, 11, 10, 10, 10, 11, 9])

        tot_r = 4 + min_rows
        ws.set_row(
            tot_r,
            ["折后合计", "", "", "", "", "", "", round(total_amt, 2), "", ""],
            style=[12, 12, 12, 12, 12, 12, 12, 13, 12, 12],
            height=24,
        )
        ws.set_cell(tot_r, 8, round(total_amt, 2), 13, formula=f"SUM(H4:H{tot_r - 1})")

        reason_r = tot_r + 1
        ws.set_cell(reason_r, 1, "申请\n理由", 12)
        ws.set_cell(reason_r, 2, d.get("reason", ""), 14)
        ws.merge(reason_r, 2, reason_r, 10, border_style=14)
        ws.set_height(reason_r, 42)

        op1 = _sig_text(d.get("first_approver_name"), d.get("first_comment"), d.get("first_approved_at"))
        op2 = _sig_text(d.get("vice_approver_name"), d.get("vice_comment"), d.get("vice_approved_at"))
        op3 = _sig_text(d.get("final_approver_name"), d.get("final_comment"), d.get("final_approved_at"))
        for offset, label, opinion in [
            (1, "中心内设部门负责人（物业公司负责人）：", op1),
            (2, "中心分管内设部门负责人：", op2),
            (3, "中心主要负责人：", op3),
        ]:
            rr = reason_r + offset
            ws.set_cell(rr, 1, label + opinion, 14)
            ws.merge(rr, 1, rr, 10, border_style=14)
            ws.set_height(rr, 32)

        note_r = reason_r + 4
        ws.set_cell(note_r, 1, "备注：本申购单严格适用零星低值货物、服务、工程等采购。", 15)
        ws.merge(note_r, 1, note_r, 10)
        ws.set_height(note_r, 22)
    return wb.to_bytes()


def export_monthly_summary(month: str, dept_name: str, check_date: str, checker: str, supervisor: str, rows: list[dict]) -> bytes:
    """严格按 Sheet 2《月度出入库汇总表》（42 列 A~AP）导出"""
    wb = XlsxBuilder()
    m_num = month.split("-")[1].lstrip("0") if "-" in str(month) else str(month)
    ws = wb.add_sheet("月度出入库汇总表", landscape=True, freeze_rows=4, freeze_cols=5)
    ws.set_widths([6, 22, 18, 7, 9, 10, 10, 9] + [4.6] * 31 + [9, 10, 18])

    ws.set_cell(1, 1, f"服务中心低值易耗品盘点表({m_num}月)", 1)
    ws.merge(1, 1, 1, 40)
    ws.set_height(1, 32)

    cdate = _format_cn_date(check_date) if check_date else "   月    日"
    ws.set_cell(
        2,
        1,
        f"盘点部门：{dept_name or '全部部门'}          盘点日期：{cdate}          盘点人：{checker or ''}          监盘人：{supervisor or ''}",
        3,
    )
    ws.merge(2, 1, 2, 42)
    ws.set_height(2, 22)

    for col, txt in [(1, "序号"), (2, "名称"), (3, "规格型号"), (4, "单位"), (5, "单价"), (6, "本月入库数"), (7, "上月结余数"), (8, "总数")]:
        ws.set_cell(3, col, txt, 7)
        ws.merge(3, col, 4, col, border_style=7)
    ws.set_cell(3, 9, "本月出库数量", 7)
    ws.merge(3, 9, 3, 39, border_style=7)
    for d in range(1, 32):
        ws.set_cell(4, 8 + d, d, 7)
    for col, txt in [(40, "结余"), (41, "实盘数量"), (42, "差异原因")]:
        ws.set_cell(3, col, txt, 7)
        ws.merge(3, col, 4, col, border_style=7)
    ws.set_height(3, 22)
    ws.set_height(4, 20)

    sum_in = sum_prev = sum_tot = sum_bal = 0.0
    daily_totals = [0.0] * 31
    for idx, item in enumerate(rows, start=1):
        r = 4 + idx
        in_q = float(item.get("in_qty") or 0)
        prev_q = float(item.get("prev_balance") or 0)
        total_q = round(in_q + prev_q, 4)
        days = item.get("daily_out") or [0] * 31
        out_sum = sum(float(x or 0) for x in days)
        bal_q = round(total_q - out_sum, 4)
        sum_in += in_q
        sum_prev += prev_q
        sum_tot += total_q
        sum_bal += bal_q

        ws.set_cell(r, 1, idx, 9)
        ws.set_cell(r, 2, item.get("name", ""), 8)
        ws.set_cell(r, 3, item.get("spec", ""), 8)
        ws.set_cell(r, 4, item.get("unit", ""), 9)
        ws.set_cell(r, 5, round(float(item.get("price") or 0), 2), 10)
        ws.set_cell(r, 6, _fmt_num(in_q, 4), 11)
        ws.set_cell(r, 7, _fmt_num(prev_q, 4), 11)
        ws.set_cell(r, 8, _fmt_num(total_q, 4), 11, formula=f"F{r}+G{r}")
        for di in range(31):
            dv = float(days[di] or 0) if di < len(days) else 0
            daily_totals[di] += dv
            ws.set_cell(r, 9 + di, _fmt_num(dv, 4) if dv != 0 else "", 9)
        ws.set_cell(r, 40, _fmt_num(bal_q, 4), 11, formula=f"H{r}-SUM(I{r}:AM{r})")
        act = item.get("actual_qty")
        ws.set_cell(r, 41, _fmt_num(act, 4) if act not in (None, "") else "", 9)
        ws.set_cell(r, 42, item.get("diff_reason", ""), 8)
        ws.set_height(r, 20)

    tr = 5 + len(rows)
    ws.set_cell(tr, 1, "合计", 12)
    ws.merge(tr, 1, tr, 5, border_style=12)
    ws.set_cell(tr, 6, _fmt_num(sum_in, 4), 12)
    ws.set_cell(tr, 7, _fmt_num(sum_prev, 4), 12)
    ws.set_cell(tr, 8, _fmt_num(sum_tot, 4), 12)
    for di in range(31):
        ws.set_cell(tr, 9 + di, _fmt_num(daily_totals[di], 4) if daily_totals[di] else "", 12)
    ws.set_cell(tr, 40, _fmt_num(sum_bal, 4), 12)
    ws.set_cell(tr, 41, "", 12)
    ws.set_cell(tr, 42, "", 12)
    ws.set_height(tr, 22)
    return wb.to_bytes()


def export_scrap_sheet(docs: list[dict]) -> bytes:
    """严格按 Sheet 3《处置申请单》导出"""
    wb = XlsxBuilder()
    for idx_d, d in enumerate(docs, start=1):
        ws = wb.add_sheet(d.get("document") or f"处置申请单{idx_d}", landscape=False, freeze_rows=4)
        ws.set_widths([7, 22, 20, 8, 9, 14, 24, 14])
        ws.set_cell(1, 1, "金泉办案服务中心低值易耗品报废处置申请单", 1)
        ws.merge(1, 1, 1, 8)
        ws.set_height(1, 36)
        ws.set_height(2, 10)

        ws.set_cell(3, 1, "申请部门：", 3)
        ws.merge(3, 1, 3, 2)
        ws.set_cell(3, 3, d.get("dept_name") or d.get("warehouse_name") or "", 3)
        ws.merge(3, 3, 3, 5)
        ws.set_cell(3, 6, "申请日期：", 3)
        ws.set_cell(3, 7, str(d.get("created", ""))[:10], 3)
        ws.merge(3, 7, 3, 8)
        ws.set_height(3, 24)

        ws.set_row(4, ["序号", "物资品名", "规格型号", "单位", "数量", "购置时间", "报废原因", "备注"], style=7, height=26)
        items = d.get("lines") or []
        min_rows = max(6, len(items))
        for i in range(min_rows):
            r = 5 + i
            ws.set_height(r, 24)
            if i < len(items):
                it = items[i]
                ws.set_row(
                    r,
                    [
                        i + 1,
                        it.get("name", ""),
                        it.get("spec", ""),
                        it.get("unit", ""),
                        _fmt_num(it.get("qty", 0), 4),
                        it.get("purchase_date", ""),
                        it.get("reason") or d.get("reason", ""),
                        it.get("note") or (d.get("dispose_method", "") if i == 0 else ""),
                    ],
                    style=[9, 8, 8, 9, 11, 9, 8, 8],
                )
            else:
                ws.set_row(r, [i + 1, "", "", "", "", "", "", ""], style=[9, 8, 8, 9, 11, 9, 8, 8])

        br = 5 + min_rows
        for offset, label, val in [
            (0, "物业负责人核实意见", _sig_text(d.get("property_approver_name"), d.get("property_comment"), d.get("property_approved_at"))),
            (1, "中心归口部门、财务资产部\n核验意见", _sig_text(d.get("verify_approver_name"), d.get("verify_comment"), d.get("verify_approved_at"))),
            (2, "中心分管领导审核意见", _sig_text(d.get("vice_approver_name"), d.get("vice_comment"), d.get("vice_approved_at"))),
            (3, "中心主要领导审批意见", _sig_text(d.get("director_approver_name"), d.get("director_comment"), d.get("director_approved_at"))),
            (4, "处置结果记录", d.get("dispose_result") or _sig_text(d.get("disposer_name"), "", d.get("disposed_at"))),
        ]:
            rr = br + offset
            ws.set_cell(rr, 1, label, 12)
            ws.merge(rr, 1, rr, 2, border_style=12)
            ws.set_cell(rr, 3, val, 14)
            ws.merge(rr, 3, rr, 8, border_style=14)
            ws.set_height(rr, 36)

        nr = br + 5
        for i, nt in enumerate([
            "说明：1. 本表由物业各级库管员填报，经归口部门双人现场核验实物后提交审批；",
            "      2. 回收款项全额上缴财政，任何部门和个人不得私自收取处置费用；",
            "      3. 处置完成后及时核销台账，全流程资料归档保存不低于3年。",
        ]):
            ws.set_cell(nr + i, 1, nt, 15)
            ws.merge(nr + i, 1, nr + i, 8)
            ws.set_height(nr + i, 20)
    return wb.to_bytes()


def export_outbound_sheet(docs: list[dict]) -> bytes:
    """严格按 Sheet 4《物品领用单》导出"""
    wb = XlsxBuilder()
    for idx_d, d in enumerate(docs, start=1):
        ws = wb.add_sheet(d.get("document") or f"物品领用单{idx_d}", landscape=False, freeze_rows=2)
        ws.set_widths([22, 20, 8, 9, 12, 18, 22, 14])
        ws.set_cell(1, 1, "服务中心\n物品领用单", 1)
        ws.merge(1, 1, 1, 8)
        ws.set_height(1, 44)
        ws.set_row(2, ["物资名称", "规格型号", "单位", "数量", "领用人", "领用时间", "领用用途", "备注"], style=7, height=26)

        items = d.get("lines") or []
        min_rows = max(9, len(items))
        def_recv = d.get("recipient_name", "")
        def_time = str(d.get("occurred") or d.get("created") or "")[:16].replace("T", " ")
        def_purp = d.get("purpose", "")
        for i in range(min_rows):
            r = 3 + i
            ws.set_height(r, 22)
            if i < len(items):
                it = items[i]
                ws.set_row(
                    r,
                    [
                        it.get("name", ""),
                        it.get("spec", ""),
                        it.get("unit", ""),
                        _fmt_num(it.get("qty", 0), 4),
                        it.get("recipient_name") or def_recv,
                        it.get("use_time") or def_time,
                        it.get("purpose") or def_purp,
                        it.get("note", ""),
                    ],
                    style=[8, 8, 9, 11, 9, 9, 8, 8],
                )
            else:
                ws.set_row(r, [""] * 8, style=[8, 8, 9, 11, 9, 9, 8, 8])

        sr = 3 + min_rows
        ws.set_cell(sr, 1, "库管：" + _sig_text(d.get("keeper_name"), d.get("keeper_comment"), d.get("issued_at")), 3)
        ws.merge(sr, 1, sr, 3)
        ws.set_cell(sr, 4, "审批：" + _sig_text(d.get("approver_name"), d.get("approve_comment"), d.get("approved_at")), 3)
        ws.merge(sr, 4, sr, 6)
        ws.set_cell(sr, 7, "监督：" + _sig_text(d.get("supervisor_name"), d.get("supervise_comment"), d.get("supervised_at")), 3)
        ws.merge(sr, 7, sr, 8)
        ws.set_height(sr, 28)
    return wb.to_bytes()


def export_inventory_detail(unit_name: str, check_time: str, rows: list[dict]) -> bytes:
    """严格按 Sheet 5《盘点表》（低值易耗品库存明细表，#003366 深蓝标题与表头）导出"""
    wb = XlsxBuilder()
    ws = wb.add_sheet("盘点表", landscape=True, freeze_rows=3)
    ws.set_widths([7, 15, 18, 13, 16, 24, 22, 10, 10, 22, 16])
    ws.set_cell(1, 1, "低值易耗品库存明细表", 2)
    ws.merge(1, 1, 1, 11, border_style=2)
    ws.set_height(1, 34)
    ws.set_cell(2, 1, f"   单位：{unit_name or ''}          盘点时间：{check_time or ''}", 4)
    ws.merge(2, 1, 2, 11, border_style=4)
    ws.set_height(2, 24)
    ws.set_row(
        3,
        ["序号", "归口部门", "库房/存放地点", "资产类别", "资产/物资编号（）", "物资名称", "规格型号", "计量单位", "库存数量", "库存状态（正常/闲置/损毁/报废）", "备注"],
        style=6,
        height=30,
    )
    for i, item in enumerate(rows, start=1):
        qty_val = item.get("actual_qty") if item.get("actual_qty") not in (None, "") else item.get("qty", 0)
        ws.set_row(
            3 + i,
            [
                i,
                item.get("dept_name", ""),
                item.get("location_label") or item.get("warehouse_name", ""),
                item.get("category_name", ""),
                item.get("asset_code") or item.get("code", ""),
                item.get("name", ""),
                item.get("spec", ""),
                item.get("unit", ""),
                _fmt_num(qty_val, 4),
                item.get("stock_status") or "正常",
                item.get("note", ""),
            ],
            style=[9, 9, 8, 9, 9, 8, 8, 9, 11, 9, 8],
            height=20,
        )
    return wb.to_bytes()


def export_analytics_by_time(filter_desc: str, rows: list[dict]) -> bytes:
    """数据分析：按出入库时间导出出入库明细"""
    wb = XlsxBuilder()
    ws = wb.add_sheet("按时间出入库明细", landscape=True, freeze_rows=3)
    ws.set_widths([7, 19, 16, 11, 16, 14, 22, 20, 8, 10, 10, 12, 12, 14, 20])
    ws.set_cell(1, 1, "低值易耗品出入库明细分析表（按时间）", 2)
    ws.merge(1, 1, 1, 15, border_style=2)
    ws.set_height(1, 32)
    ws.set_cell(2, 1, f"筛选条件：{filter_desc}    共 {len(rows)} 条记录", 4)
    ws.merge(2, 1, 2, 15, border_style=4)
    ws.set_height(2, 22)
    ws.set_row(
        3,
        ["序号", "出入库时间", "单据编号", "业务类型", "库房", "部门/分类", "物资名称", "规格型号", "单位", "变动数量", "单价(元)", "金额(元)", "领用人/经办人", "操作人", "用途/备注"],
        style=5,
        height=26,
    )
    sum_in = sum_out = sum_in_amt = sum_out_amt = 0.0
    for i, m in enumerate(rows, start=1):
        q = float(m.get("qty") or 0)
        p = float(m.get("cost") or 0)
        amt = float(m.get("abs_amount") if m.get("abs_amount") is not None else abs(float(m.get("amount") or 0)))
        if q >= 0:
            sum_in += q
            sum_in_amt += amt
        else:
            sum_out += abs(q)
            sum_out_amt += amt
        ws.set_row(
            3 + i,
            [
                i,
                m.get("time", ""),
                m.get("document", ""),
                m.get("kind", ""),
                m.get("warehouse_name", ""),
                m.get("dept_name") or m.get("category_name", ""),
                m.get("name", ""),
                m.get("spec", ""),
                m.get("unit", ""),
                _fmt_num(q, 4),
                round(p, 2),
                round(amt, 2),
                m.get("recipient", ""),
                m.get("operator", ""),
                m.get("purpose") or m.get("note", ""),
            ],
            style=[9, 9, 9, 9, 8, 9, 8, 8, 9, 11, 10, 10, 9, 9, 8],
            height=20,
        )
    tr = 4 + len(rows)
    ws.set_cell(
        tr,
        1,
        f"汇总：入库总量 {_fmt_num(sum_in, 4)}（{sum_in_amt:.2f}元） / 出库总量 {_fmt_num(sum_out, 4)}（{sum_out_amt:.2f}元） / 净变动 {_fmt_num(sum_in - sum_out, 4)}",
        12,
    )
    ws.merge(tr, 1, tr, 15, border_style=12)
    ws.set_height(tr, 24)
    return wb.to_bytes()


def export_analytics_by_item(filter_desc: str, summary_rows: list[dict], detail_rows: list[dict]) -> bytes:
    """数据分析：按品名导出出入情况（双 Sheet：汇总 + 逐笔明细）"""
    wb = XlsxBuilder()
    ws = wb.add_sheet("按品名出入汇总", landscape=True, freeze_rows=3)
    ws.set_widths([7, 13, 24, 22, 8, 14, 10, 11, 13, 11, 13, 11, 11, 10])
    ws.set_cell(1, 1, "低值易耗品按品名出入库汇总表", 2)
    ws.merge(1, 1, 1, 14, border_style=2)
    ws.set_height(1, 32)
    ws.set_cell(2, 1, f"筛选条件：{filter_desc}    涉及品名 {len(summary_rows)} 种", 4)
    ws.merge(2, 1, 2, 14, border_style=4)
    ws.set_height(2, 22)
    ws.set_row(
        3,
        ["序号", "物资编码", "品名", "规格型号", "单位", "部门/分类", "参考单价", "入库总量", "入库金额(元)", "出库总量", "出库金额(元)", "净变动", "当前总库存", "流水笔数"],
        style=5,
        height=26,
    )
    for i, s in enumerate(summary_rows, start=1):
        ws.set_row(
            3 + i,
            [
                i,
                s.get("code", ""),
                s.get("name", ""),
                s.get("spec", ""),
                s.get("unit", ""),
                s.get("dept_name") or s.get("category_name", ""),
                round(float(s.get("price") or 0), 2),
                _fmt_num(s.get("in_qty", 0), 4),
                round(float(s.get("in_amount") or 0), 2),
                _fmt_num(s.get("out_qty", 0), 4),
                round(float(s.get("out_amount") or 0), 2),
                _fmt_num(s.get("net_qty", 0), 4),
                _fmt_num(s.get("current_stock", 0), 4),
                int(s.get("tx_count") or 0),
            ],
            style=[9, 9, 8, 8, 9, 9, 10, 11, 10, 11, 10, 11, 11, 9],
            height=20,
        )

    ws2 = wb.add_sheet("所选品名出入明细", landscape=True, freeze_rows=3)
    ws2.set_widths([7, 19, 16, 11, 16, 22, 20, 8, 10, 10, 12, 12, 20])
    ws2.set_cell(1, 1, "所选品名出入库逐笔明细", 2)
    ws2.merge(1, 1, 1, 13, border_style=2)
    ws2.set_height(1, 32)
    ws2.set_cell(2, 1, f"筛选条件：{filter_desc}    共 {len(detail_rows)} 条明细", 4)
    ws2.merge(2, 1, 2, 13, border_style=4)
    ws2.set_height(2, 22)
    ws2.set_row(
        3,
        ["序号", "时间", "单据编号", "业务类型", "库房", "品名", "规格型号", "单位", "变动数量", "单价(元)", "金额(元)", "领用/操作人", "用途/备注"],
        style=5,
        height=26,
    )
    for i, m in enumerate(detail_rows, start=1):
        q = float(m.get("qty") or 0)
        p = float(m.get("cost") or 0)
        amt = float(m.get("abs_amount") if m.get("abs_amount") is not None else abs(float(m.get("amount") or 0)))
        ws2.set_row(
            3 + i,
            [
                i,
                m.get("time", ""),
                m.get("document", ""),
                m.get("kind", ""),
                m.get("warehouse_name", ""),
                m.get("name", ""),
                m.get("spec", ""),
                m.get("unit", ""),
                _fmt_num(q, 4),
                round(p, 2),
                round(amt, 2),
                m.get("recipient") or m.get("operator", ""),
                m.get("purpose") or m.get("note", ""),
            ],
            style=[9, 9, 9, 9, 8, 8, 8, 9, 11, 10, 10, 9, 8],
            height=20,
        )
    return wb.to_bytes()
