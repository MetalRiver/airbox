"""空投箱诊断脚本（只读，不修改配置与索引，不输出个人路径）。

用法：
    .venv\\Scripts\\python.exe diagnose.py
退出码 0 = 基本自检通过；1 = 有需要处理的项。
"""
import json
import os
import shutil
import sqlite3
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
DATA = os.path.join(BASE, "data")

problems = []
notes = []


def line(ok, text):
    print(("  [OK]   " if ok else "  [!!]   ") + text)
    if not ok:
        problems.append(text)


def main():
    print("空投箱诊断（只读）")
    print("1) 运行环境")
    py_ok = sys.version_info >= (3, 9)
    line(py_ok, "Python %d.%d.%d（需要 3.9+）" % sys.version_info[:3])
    for mod, label in (("pystray", "pystray 托盘库"), ("PIL", "Pillow 图像库")):
        try:
            __import__(mod)
            line(True, label + " 已安装")
        except Exception:
            line(False, label + " 缺失：请运行 .venv\\Scripts\\python.exe -m pip install -r requirements.txt")

    print("2) 面板浏览器（Edge 应用模式）")
    edge = ""
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            cand = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
            if os.path.isfile(cand):
                edge = cand
                break
    if not edge:
        edge = shutil.which("msedge") or ""
    line(bool(edge), "已找到 Microsoft Edge" if edge else "未找到 Microsoft Edge（面板需要它）")

    print("3) 程序文件")
    for rel in ("airbox/main.py", "airbox/indexer.py", "airbox/server.py", "airbox/dragdrop.py",
                "airbox/watcher.py", "web/index.html", "web/app.js", "web/style.css"):
        line(os.path.isfile(os.path.join(BASE, rel)), rel + (" 存在" if os.path.isfile(os.path.join(BASE, rel)) else " 缺失"))
    try:
        import airbox.indexer  # noqa: F401
        import airbox.server  # noqa: F401
        import airbox.dragdrop  # noqa: F401
        line(True, "核心模块可导入")
    except Exception as e:
        line(False, "核心模块导入失败：%s" % str(e)[:80])

    print("4) 数据目录（相对本目录的 data/）")
    cfg_path = os.path.join(DATA, "config.json")
    db_path = os.path.join(DATA, "index.db")
    cfg = {}
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
            line(True, "config.json 可读：setup_done=%s，hotkey=%s，index_interval_sec=%s" % (
                bool(cfg.get("setup_done")), cfg.get("hotkey", "ctrl+shift+space"), cfg.get("index_interval_sec", 60)))
        except Exception as e:
            line(False, "config.json 无法解析：%s" % str(e)[:80])
    else:
        notes.append("尚未首次运行（首次启动会生成 data/ 并进入候选来源选择页）")
        print("  [--]   尚无 config.json（首次启动时生成）")

    if os.path.isfile(db_path):
        size_mb = round(os.path.getsize(db_path) / 1048576.0, 2)
        try:
            conn = sqlite3.connect("file:" + db_path.replace("\\", "/") + "?mode=ro", uri=True, timeout=3)
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            cols = {r[1] for r in conn.execute("PRAGMA table_info(files)")}
            n_files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] if "files" in tables else 0
            n_src = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] if "sources" in tables else 0
            n_pin = conn.execute("SELECT COUNT(*) FROM pins").fetchone()[0] if "pins" in tables else 0
            n_sens = conn.execute("SELECT COUNT(*) FROM files WHERE sensitive=1").fetchone()[0] if "sensitive" in cols else 0
            conn.close()
            line("sources" in tables and "rel_path" in cols, "index.db 结构为新版（来源 %d 个，索引文件 %d 个，置顶 %d 个，凭据类仅元数据 %d 个，%.2f MB）" % (
                n_src, n_files, n_pin, n_sens, size_mb))
            if "files_fts" in tables:
                line(False, "检测到旧版全文索引表 files_fts：建议在设置里执行「清空并重建索引」以清除旧缓存")
        except Exception as e:
            line(False, "index.db 读取失败（可退出程序后删除 data/index.db 让空投箱重建）：%s" % str(e)[:80])
    else:
        print("  [--]   尚无 index.db（首次索引后生成）")

    print("5) 候选来源检测")
    try:
        from airbox import discover
        items = discover.detect_candidates([])
        tools = sorted({it.get("tool_label") or it.get("tool") or "" for it in items})
        line(True, "可检测的候选：%d 个（类型：%s）。候选只读本机明确配置与系统下载目录，不扫全盘。" % (
            len(items), "、".join(tools) if tools else "无"))
    except Exception as e:
        line(False, "候选检测失败：%s" % str(e)[:80])

    print("6) 运行状态提示")
    print("  [--]   若面板无响应：先看托盘图标是否存在；热键默认 Ctrl+Shift+Space，被占用会自动回退并在托盘标题提示。")
    print("  [--]   同一数据目录只允许一个实例；重复启动会直接唤出已有面板。")
    print("  [--]   退出请在托盘图标右键选择「退出」，会释放热键与目录监听。")
    if notes:
        print("备注：" + "；".join(notes))
    if problems:
        print("结论：发现 %d 项需要处理（见上方 [!!] 行）。" % len(problems))
        return 1
    print("结论：自检通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
