"""配置管理：路径、默认配置、旧版兼容读取。"""
import json
import os
import tempfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent


def _resolve_data_dir():
    env = os.environ.get("AIRBOX_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return APP_DIR / "data"


DATA_DIR = _resolve_data_dir()
CONFIG_PATH = DATA_DIR / "config.json"
DB_PATH = DATA_DIR / "index.db"

DEFAULT_EXCLUDE_DIRS = [
    ".git", ".venv", "venv", "node_modules", "__pycache__",
    ".workbuddy", ".cache", ".idea", ".vscode", "site-packages",
    "dist", "build", ".pytest_cache", ".next", ".nuxt",
]

DEFAULT_TEXT_EXTS = [
    ".txt", ".md", ".markdown", ".py", ".js", ".jsx", ".ts", ".tsx",
    ".html", ".htm", ".css", ".scss", ".json", ".yaml", ".yml",
    ".toml", ".xml", ".csv", ".tsv", ".log", ".sql", ".sh", ".bat",
    ".ps1", ".ini", ".cfg", ".rst", ".vue", ".svelte", ".go", ".rs",
]

# 注意：全新安装不预置任何作者目录；watch_roots 仅用于兼容旧版配置迁移。
DEFAULT_CONFIG = {
    "watch_roots": [],
    "pinned_folders": [],
    "exclude_dirs": DEFAULT_EXCLUDE_DIRS,
    "text_exts": DEFAULT_TEXT_EXTS,
    "max_text_size_kb": 512,
    "hotkey": "ctrl+shift+space",
    "auto_index_on_start": True,
    "preview_max_chars": 20000,
    "index_interval_sec": 60,
    "setup_done": False,
    "theme": "dark",
    "config_version": 2,
}


def load_config():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                merged = dict(DEFAULT_CONFIG)
                merged.update(saved)
                return merged
        except Exception:
            pass
    cfg = dict(DEFAULT_CONFIG)
    save_config(cfg)
    return cfg


def save_config(cfg):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    data = dict(cfg)
    data["config_version"] = 2
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(DATA_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, CONFIG_PATH)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def reset_config():
    cfg = dict(DEFAULT_CONFIG)
    save_config(cfg)
    return cfg
