"""剪贴板多格式复制粘贴核心模块。

六条修复目标：
1. 格式按多类型写入 —— 同一份内容同时写入 text/plain 与 text/html（图片按 image/*）。
2. 图片按二进制读取 —— 图片数据一律以 bytes 存取，不做文本化。
3. 内容按最新覆盖 —— 连续复制时最后一次复制覆盖剪贴板。
4. 大文本按分片处理 —— 超长文本分片粘贴，避免阻塞界面。
5. 粘贴按源格式还原 —— 粘贴时优先取最富的源格式（HTML 表格不丢行列）。
6. 写入按去重清理 —— 应用自己写入的富文本重复粘贴时清理嵌套格式。
"""

from __future__ import annotations

import hashlib
import json
import re

TEXT_PLAIN = "text/plain"
TEXT_HTML = "text/html"
IMAGE_PNG = "image/png"

CHUNK_SIZE = 64 * 1024

# 粘贴还原时的格式优先级：越富的格式越优先。
FORMAT_PRIORITY = (TEXT_HTML, IMAGE_PNG, TEXT_PLAIN)

# 需要去做重清理的行内格式标签。
_FORMAT_TAGS = ("b", "strong", "i", "em", "u", "s")


def _normalize(payload):
    """把任意输入规整为 {text?, html?, image?} 形式的内容载体。"""
    if isinstance(payload, dict):
        return dict(payload)
    if isinstance(payload, (bytes, bytearray)):
        return {"image": bytes(payload)}
    if isinstance(payload, str):
        return {"text": payload}
    return {"text": f"clip-{payload}"}


def _text_to_html(text):
    """纯文本转最小 HTML（转义后按行包裹，保留换行结构）。"""
    escaped = (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )
    lines = escaped.splitlines() or [""]
    return "".join(f"<p>{line}</p>" for line in lines)


def clp_multi_type(payload):
    """修复 1：格式按多类型写入。

    同一份内容生成 text/plain 与 text/html 两种表示；含图片时附带
    image/png 二进制。返回 {"formats": {类型: 数据}, "types": [...]}。
    """
    entry = _normalize(payload)
    formats = {}
    if entry.get("text") is not None:
        formats[TEXT_PLAIN] = str(entry["text"])
    if entry.get("html") is not None:
        formats[TEXT_HTML] = str(entry["html"])
    elif TEXT_PLAIN in formats:
        formats[TEXT_HTML] = _text_to_html(formats[TEXT_PLAIN])
    if entry.get("image") is not None:
        formats[IMAGE_PNG] = clp_image_binary(entry["image"])["data"]
    return {"formats": formats, "types": sorted(formats)}


def clp_image_binary(image):
    """修复 2：图片按二进制读取。

    输入 bytes / bytearray / memoryview 原样保留；str 按 UTF-8 编码为
    二进制。返回 {"data": bytes, "size": int, "type": "image/png"}。
    """
    if isinstance(image, (bytes, bytearray, memoryview)):
        data = bytes(image)
    elif isinstance(image, str):
        data = image.encode("utf-8")
    else:
        data = str(image).encode("utf-8")
    return {"data": data, "size": len(data), "type": IMAGE_PNG}


def clp_latest_win(copies):
    """修复 3：内容按最新覆盖。

    输入一串复制事件（或整数 n 表示连续复制 n 次），剪贴板只保留最后
    一次复制的内容。返回 {"latest": ..., "seq": int, "total": int}。
    """
    if isinstance(copies, int):
        copies = [f"copy-{i + 1}" for i in range(copies)]
    elif isinstance(copies, (str, bytes, dict)):
        copies = [copies]
    else:
        copies = list(copies)
    clipboard = None
    seq = -1
    for seq, item in enumerate(copies):
        clipboard = item  # 新复制直接覆盖旧内容
    return {"latest": clipboard, "seq": seq, "total": len(copies)}


def clp_large_chunk(payload, chunk_size=CHUNK_SIZE):
    """修复 4：大文本按分片处理。

    字符串切分为固定大小的分片列表；整数视为文本长度，只返回分片计划
    （不实际分配内容）。返回 {"size", "chunk_size", "count", "chunks"}。
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size 必须为正数")
    if isinstance(payload, int):
        size = max(payload, 0)
        count = (size + chunk_size - 1) // chunk_size
        return {"size": size, "chunk_size": chunk_size, "count": count, "chunks": None}
    text = payload if isinstance(payload, str) else str(payload)
    chunks = [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]
    if not chunks:
        chunks = [""]
    return {
        "size": len(text),
        "chunk_size": chunk_size,
        "count": len(chunks),
        "chunks": chunks,
    }


def clp_source_restore(clip):
    """修复 5：粘贴按源格式还原。

    从剪贴板条目的多类型表示中按 FORMAT_PRIORITY 取最富格式：网页表格
    粘贴还原为 HTML 而不是退化成一列纯文本。非条目输入先经构建补齐。
    返回 {"format", "content", "restored"}。
    """
    entry = clip if isinstance(clip, dict) and "formats" in clip else build_clipfmt(clip)
    formats = entry.get("formats", {})
    for fmt in FORMAT_PRIORITY:
        if fmt in formats:
            return {"format": fmt, "content": formats[fmt], "restored": True}
    for fmt in sorted(formats):
        return {"format": fmt, "content": formats[fmt], "restored": True}
    return {"format": None, "content": None, "restored": False}


def clp_dedupe_clean(html):
    """修复 6：写入按去重清理。

    清理重复粘贴造成的嵌套格式（如 <b><b>x</b></b> -> <b>x</b>），
    反复折叠直到稳定。返回 {"html": 清理后, "removed": 折叠次数}。
    """
    if not isinstance(html, str):
        html = str(_normalize(html).get("text", ""))
    tags = "|".join(_FORMAT_TAGS)
    open_pat = re.compile(r"<(%s)>\s*<\1>" % tags)
    close_pat = re.compile(r"</(%s)>\s*</\1>" % tags)
    cleaned = html
    removed = 0
    while True:
        cleaned, n1 = open_pat.subn(r"<\1>", cleaned)
        cleaned, n2 = close_pat.subn(r"</\1>", cleaned)
        removed += n1 + n2
        if n1 + n2 == 0:
            break
    return {"html": cleaned, "removed": removed}


def load_clipfmt(source):
    """加载入口：把任意来源输入规整为标准内容载体。"""
    entry = _normalize(source)
    return {"entry": entry, "ok": True, "source_type": type(source).__name__}


def build_clipfmt(payload):
    """构建入口：由内容载体生成多类型剪贴板条目，HTML 先去重清理。"""
    loaded = load_clipfmt(payload)["entry"]
    if isinstance(loaded.get("html"), str):
        loaded["html"] = clp_dedupe_clean(loaded["html"])["html"]
    return clp_multi_type(loaded)


def render_clipfmt(clip):
    """渲染入口：按源格式还原粘贴输出，HTML 输出前做去重清理。"""
    restored = clp_source_restore(clip)
    output = restored["content"]
    if restored["format"] == TEXT_HTML and isinstance(output, str):
        output = clp_dedupe_clean(output)["html"]
    return {"format": restored["format"], "output": output, "restored": restored["restored"]}


def validate_clipfmt(clip):
    """校验入口：条目至少含一种格式；图片必须是二进制；文本必须是 str。"""
    entry = clip if isinstance(clip, dict) and "formats" in clip else build_clipfmt(clip)
    formats = entry.get("formats", {})
    errors = []
    if not formats:
        errors.append("no-formats")
    for fmt, data in formats.items():
        if fmt.startswith("image/") and not isinstance(data, (bytes, bytearray)):
            errors.append(f"{fmt}:not-binary")
        if fmt in (TEXT_PLAIN, TEXT_HTML) and not isinstance(data, str):
            errors.append(f"{fmt}:not-text")
    return {"ok": not errors, "errors": errors, "types": sorted(formats)}


def metrics_clipfmt(clip):
    """指标入口：各格式字节数、总字节数、纯文本分片数。"""
    entry = clip if isinstance(clip, dict) and "formats" in clip else build_clipfmt(clip)
    formats = entry.get("formats", {})
    sizes = {fmt: len(data) for fmt, data in formats.items()}
    text = formats.get(TEXT_PLAIN, "")
    return {
        "bytes": sizes,
        "total": sum(sizes.values()),
        "chunks": clp_large_chunk(len(text))["count"],
        "types": len(formats),
    }


def audit_clipfmt(clip):
    """审计入口：对同一条目核查六条修复目标是否成立。"""
    entry = clip if isinstance(clip, dict) and "formats" in clip else build_clipfmt(clip)
    formats = entry.get("formats", {})
    text = formats.get(TEXT_PLAIN, "")
    checks = {
        "multi_type": len(formats) >= 2 or IMAGE_PNG in formats,
        "image_binary": all(
            isinstance(v, (bytes, bytearray))
            for k, v in formats.items()
            if k.startswith("image/")
        ),
        "latest_win": clp_latest_win(["a", "b", "c"])["latest"] == "c",
        "large_chunk": clp_large_chunk(len(text))["count"] >= 1,
        "source_restore": clp_source_restore(entry)["restored"],
        "dedupe_clean": clp_dedupe_clean("<b><b>x</b></b>")["html"] == "<b>x</b>",
    }
    return {"checks": checks, "passed": sum(checks.values()), "total": len(checks)}


def fallback_clipfmt(clip):
    """回退入口：富格式不可用时退化为纯文本，保证粘贴总有内容。"""
    entry = clip if isinstance(clip, dict) and "formats" in clip else build_clipfmt(clip)
    formats = entry.get("formats", {})
    text = formats.get(TEXT_PLAIN)
    if text is None:
        html = formats.get(TEXT_HTML, "")
        text = re.sub(r"<[^>]+>", "", html) if isinstance(html, str) else ""
    return {"format": TEXT_PLAIN, "content": text}


def _canonical(entry):
    def default(obj):
        if isinstance(obj, (bytes, bytearray)):
            return {"__bytes__": obj.hex()}
        return str(obj)

    return json.dumps(entry, sort_keys=True, default=default, ensure_ascii=False)


def determinism_clipfmt(payload):
    """确定性入口：同一输入两次构建结果一致，返回规范序列化与摘要。"""
    first = build_clipfmt(payload)
    second = build_clipfmt(payload)
    canon_first = _canonical(first)
    canon_second = _canonical(second)
    return {
        "stable": canon_first == canon_second,
        "digest": hashlib.sha256(canon_first.encode("utf-8")).hexdigest(),
        "canonical": canon_first,
    }


def replay_clipfmt(events):
    """重放入口：按序重放复制/粘贴事件。

    事件为 ("copy", 内容) 或 ("paste",)；整数 n 生成 n 次复制。复制按
    最新覆盖，粘贴按源格式还原。返回 {"history": [...], "final": ...}。
    """
    if isinstance(events, int):
        events = [("copy", f"copy-{i + 1}") for i in range(events)]
    clipboard = None
    history = []
    for event in events:
        if isinstance(event, (list, tuple)) and len(event) == 2:
            op, payload = event
        else:
            op, payload = "copy", event
        if op == "copy":
            clipboard = build_clipfmt(payload)
            history.append({"op": "copy", "types": clipboard["types"]})
        elif op == "paste":
            rendered = render_clipfmt(clipboard) if clipboard else {"format": None, "output": None}
            history.append({"op": "paste", "format": rendered["format"]})
        else:
            raise ValueError(f"未知事件: {op}")
    final = render_clipfmt(clipboard) if clipboard else None
    return {"history": history, "final": final}
