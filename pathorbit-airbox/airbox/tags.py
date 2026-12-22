"""自动标签与摘要：基于扩展名、路径和内容生成轻量元数据。"""
import re
from collections import Counter

CATEGORY_EXT = {
    "image": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico", ".tif", ".tiff"},
    "document": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf", ".epub", ".odt"},
    "code": {".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".htm", ".css", ".scss", ".json",
             ".yaml", ".yml", ".toml", ".xml", ".sql", ".sh", ".bat", ".ps1", ".go", ".rs",
             ".java", ".c", ".cpp", ".h", ".vue", ".svelte", ".ini", ".cfg"},
    "data": {".csv", ".tsv", ".db", ".sqlite", ".sqlite3", ".parquet", ".log"},
    "media": {".mp3", ".wav", ".m4a", ".mp4", ".mov", ".webm", ".avi", ".mkv"},
    "text": {".txt", ".md", ".markdown", ".rst"},
}

TYPE_LABEL = {
    ".md": "笔记", ".markdown": "笔记", ".txt": "文本", ".pdf": "PDF",
    ".docx": "Word", ".doc": "Word", ".xlsx": "表格", ".xls": "表格",
    ".pptx": "演示", ".ppt": "演示", ".py": "Python", ".js": "JavaScript",
    ".ts": "TypeScript", ".html": "网页", ".css": "样式", ".json": "配置",
    ".csv": "数据", ".png": "图片", ".jpg": "图片", ".jpeg": "图片",
    ".webp": "图片", ".gif": "动图", ".svg": "矢量图", ".mp4": "视频",
}

STOPWORDS = set("""的 了 和 是 在 我 有 不 这 中 大 为 上 个 国 人 也 就 要 以 会 后 能 对
都 一个 我们 你们 他们 它 其 之 与 或 但 而 且 则 该 此 已 可 很 更 最 无 从 到 把 被 让 使
方式 方法 通过 进行 使用 可以 需要 应该 可能 这样 那样 一下 一些 什么 怎么 为什么 如果 因为
所以 然后 以及 并且 或者 一个 一种 一部分 相关 关于 内容 文件 目录 项目 生成 创建""".split())


def detect_category(ext):
    ext = ext.lower()
    for cat, exts in CATEGORY_EXT.items():
        if ext in exts:
            return cat
    return "other"


def _keywords(text, limit=6):
    """中英文混合的轻量关键词提取，不依赖分词库。"""
    # 英文/数字词
    en = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{2,}", text)
    # 中文连续串切成 2-4 字候选
    zh_blocks = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    zh = []
    for block in zh_blocks:
        for size in (2, 3, 4):
            for i in range(len(block) - size + 1):
                piece = block[i:i + size]
                if piece not in STOPWORDS:
                    zh.append(piece)
    counter = Counter([w.lower() for w in en if w.lower() not in STOPWORDS] + zh)
    # 抑制过短的纯单字噪声
    result = []
    for word, count in counter.most_common(limit * 4):
        if count < 2 and len(word) < 3:
            continue
        result.append(word)
        if len(result) >= limit:
            break
    return result


def make_meta(name, folder, ext, content):
    """返回 (tags_json, summary)。"""
    ext = ext.lower()
    cat = detect_category(ext)
    tags = []
    t = TYPE_LABEL.get(ext)
    if t:
        tags.append(t)
    tags.append({
        "image": "图片", "document": "文档", "code": "代码",
        "data": "数据", "media": "音视频", "text": "文本", "other": "其他",
    }[cat])

    if folder and not re.fullmatch(r"\d{4}-\d{2}-\d{2}-.*", folder):
        tags.append(folder[:12])

    stem = re.sub(r"[_\-.]+", " ", Path(name).stem if hasattr(Path(name), "stem") else name.rsplit(".", 1)[0])
    if content:
        tags.extend(_keywords(stem + " " + content[:4000]))

    # 去重保序
    seen, unique = set(), []
    for tag in tags:
        if tag and tag not in seen:
            seen.add(tag)
            unique.append(tag)

    if content:
        clean = " ".join(content.split())[:180]
        summary = clean
    else:
        summary = f"{name} · {cat} · 来自 {folder or '根目录'}"
    return unique[:10], summary


from pathlib import Path  # noqa: E402  (放在此处避免上方逻辑阅读干扰)
