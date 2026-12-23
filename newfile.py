# -*- coding: utf-8 -*-
"""在桌面上"新建"一个空文件 —— 文件夹 / 文本文档 / Word / Excel / ZIP / BMP / RTF。

为什么自己生成内容，而不是拷系统模板：
- 系统的「新建」菜单里，Office / 压缩包的模板是 WPS、360 之类软件注册的，
  这台机器有、换台机器就没了；
- 这里写的是**最小的合法文件**：.docx / .xlsx 是标准 OOXML 包，Word / WPS /
  Excel 打开都正常；.zip 是合法的空压缩包；.bmp 是 16×16 白图。

命名沿用中文 Windows 的习惯（"新建文本文档.txt"…），重名自动加 (2)。
"""
import os
import struct
import zipfile

import winapi

# (类型 key, 显示名, 默认文件名, 后缀)
# 顺序/文案照 Windows 桌面「新建」子菜单（这台机器上装了腾讯文档/WPS/360）
KINDS = [
    ("folder", "文件夹", "新建文件夹", ""),
    ("shortcut", "快捷方式(S)", "新建快捷方式", ".lnk"),
    ("tdoc_doc", "腾讯文档-文档", "腾讯文档-文档", ".docx"),
    ("tdoc_sheet", "腾讯文档-表格", "腾讯文档-表格", ".xlsx"),
    ("tdoc_slide", "腾讯文档-幻灯片", "腾讯文档-幻灯片", ".pptx"),
    ("tdoc_mind", "腾讯文档-思维导图", "腾讯文档-思维导图", ".txt"),
    ("tdoc_flow", "腾讯文档-流程", "腾讯文档-流程", ".txt"),
    ("doc", "DOC 文档", "新建 DOC 文档", ".doc"),
    ("docx", "DOCX 文档", "新建 DOCX 文档", ".docx"),
    ("pdf", "WPS PDF 文档", "新建 PDF 文档", ".pdf"),
    ("ppt", "PPT 演示文稿", "新建 PPT 演示文稿", ".ppt"),
    ("pptx", "PPTX 演示文稿", "新建 PPTX 演示文稿", ".pptx"),
    ("wps_ai_ppt", "WPS AI 生成 PPT", "WPS AI 生成 PPT", ".pptx"),
    ("rtf", "RTF 文件", "新建 RTF 文件", ".rtf"),
    ("xls", "XLS 工作表", "新建 XLS 工作表", ".xls"),
    ("xlsx", "XLSX 工作表", "新建 XLSX 工作表", ".xlsx"),
    ("zip", "360压缩 ZIP 文件", "新建压缩包", ".zip"),
    ("txt", "文本文档", "新建文本文档", ".txt"),
]

# 给菜单图标用的"假文件名"：系统图标提供器按后缀给图标，跟桌面右键一致
ICON_HINT = {
    "folder": "folder",
    "shortcut": "demo.lnk",
    "tdoc_doc": "demo.docx",
    "tdoc_sheet": "demo.xlsx",
    "tdoc_slide": "demo.pptx",
    "tdoc_mind": "demo.txt",
    "tdoc_flow": "demo.txt",
    "doc": "demo.doc",
    "docx": "demo.docx",
    "pdf": "demo.pdf",
    "ppt": "demo.ppt",
    "pptx": "demo.pptx",
    "wps_ai_ppt": "demo.pptx",
    "rtf": "demo.rtf",
    "xls": "demo.xls",
    "xlsx": "demo.xlsx",
    "zip": "demo.zip",
    "txt": "demo.txt",
}

_LABEL = {k: (label, name, ext) for k, label, name, ext in KINDS}

# ---------------------------------------------------------------- OOXML
# 最小可用的 docx：只有 [Content_Types]、包关系、正文三部分
_DOCX_PARTS = {
    "[Content_Types].xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        'content-types">'
        '<Default Extension="rels" ContentType="application/'
        'vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"'
        '/></Types>'),
    "_rels/.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'),
    "word/document.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body><w:p/>'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800" '
        'w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>'
        '</w:body></w:document>'),
}

_XLSX_PARTS = {
    "[Content_Types].xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        'content-types">'
        '<Default Extension="rels" ContentType="application/'
        'vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType='
        '"application/vnd.openxmlformats-officedocument.spreadsheetml.'
        'worksheet+xml"/></Types>'),
    "_rels/.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'),
    "xl/workbook.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
        '2006/main" xmlns:r="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships">'
        '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'),
    "xl/_rels/workbook.xml.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'),
    "xl/worksheets/sheet1.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
        '2006/main"><sheetData/></worksheet>'),
}


# 最小可用的 pptx：一张空白幻灯片
_PPTX_PARTS = {
    "[Content_Types].xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        'content-types">'
        '<Default Extension="rels" ContentType="application/'
        'vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/ppt/presentation.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"'
        '/><Override PartName="/ppt/slides/slide1.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.presentationml.slide+xml"/></Types>'),
    "_rels/.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships"><Relationship Id="rId1" Type="http://schemas.'
        'openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="ppt/presentation.xml"/></Relationships>'),
    "ppt/presentation.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/'
        'drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships" xmlns:p="http://schemas.'
        'openxmlformats.org/presentationml/2006/main">'
        '<p:sldMasterIdLst/><p:sldIdLst><p:sldId id="256" r:id="rId1"/>'
        '</p:sldIdLst><p:sldSz cx="9144000" cy="6858000"/>'
        '<p:notesSz cx="6858000" cy="9144000"/></p:presentation>'),
    "ppt/_rels/presentation.xml.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships"><Relationship Id="rId1" Type="http://schemas.'
        'openxmlformats.org/officeDocument/2006/relationships/slide" '
        'Target="slides/slide1.xml"/></Relationships>'),
    "ppt/slides/slide1.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/'
        'main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships" xmlns:p="http://schemas.openxmlformats.org/'
        'presentationml/2006/main"><p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/>'
        '<p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
        '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'),
}


def _pdf_bytes(text: str = "New Document") -> bytes:
    """一张只有一行的合法 PDF（xref 偏移现算，打开不会报损坏）。"""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
        + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs)+1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


def _write_zip(path, parts):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        # [Content_Types].xml 放第一个：Word/Excel 解析更快，也更像正规包
        for name, xml in parts.items():
            z.writestr(name, xml)


def _bmp_bytes(size: int = 16) -> bytes:
    """一张 size×size 的白图（24 位，每行按 4 字节对齐）。"""
    stride = (size * 3 + 3) // 4 * 4
    row = b"\xFF\xFF\xFF" * size + b"\x00" * (stride - size * 3)
    data = row * size
    info = struct.pack("<IiiHHIIiiII", 40, size, size, 1, 24, 0,
                       len(data), 2835, 2835, 0, 0)
    head = b"BM" + struct.pack("<IHHI", 14 + len(info) + len(data), 0, 0,
                               14 + len(info))
    return head + info + data


def default_name(directory: str, kind: str) -> str:
    """给"新建"对话框的默认名：已经避开重名（有同名就自动 (2)、(3)…）。"""
    if kind not in _LABEL:
        return ""
    _label, base, ext = _LABEL[kind]
    if kind == "folder":
        return os.path.basename(winapi.unique_path(directory, base))
    return os.path.basename(winapi.unique_path(directory, base + ext))


def create(directory: str, kind: str, name: str = ""):
    """在 directory 里新建一个 kind 类型的空文件，返回路径（失败返回 ""）。

    name 为空就用默认名；带后缀的会被换成该类型自己的后缀（选了"Word 文档"
    就不该产出 .md），重名由 unique_path 自动加 (2)。
    """
    if kind not in _LABEL:
        return ""
    _label, base, ext = _LABEL[kind]
    nm = str(name or "").strip() or base
    if kind == "folder":
        return winapi.make_folder(directory, nm)
    if ext:
        stem = os.path.splitext(nm)[0] if os.path.splitext(nm)[1] else nm
        nm = (stem or base) + ext
    path = winapi.unique_path(directory, nm)
    try:
        if kind == "shortcut":
            return ""          # 快捷方式走的是"选目标"对话框，不在这里建空文件
        if kind in ("docx", "tdoc_doc"):
            _write_zip(path, _DOCX_PARTS)
        elif kind in ("xlsx", "tdoc_sheet", "xls"):
            _write_zip(path, _XLSX_PARTS)
        elif kind in ("ppt", "pptx", "tdoc_slide", "wps_ai_ppt"):
            _write_zip(path, _PPTX_PARTS)
        elif kind == "pdf":
            with open(path, "wb") as f:
                f.write(_pdf_bytes())
        elif kind == "zip":
            with zipfile.ZipFile(path, "w"):
                pass
        elif kind == "bmp":
            with open(path, "wb") as f:
                f.write(_bmp_bytes())
        elif kind in ("rtf", "doc"):
            with open(path, "wb") as f:
                f.write(b"{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Calibri;}}"
                        b"\\viewkind4\\uc1\\pard\\f0\\fs24 }")
        else:                                   # txt / 腾讯文档思维导图 / 流程
            with open(path, "wb") as f:
                f.write(b"")
    except OSError:
        return ""
    return path


def label_of(kind: str) -> str:
    return _LABEL.get(kind, ("", "", ""))[0]
