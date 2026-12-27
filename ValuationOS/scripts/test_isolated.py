"""在项目旁的短路径副本中运行后端测试。只复制项目资源和公开行情缓存。"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    workspace = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="vos-", dir=workspace) as tmp:
        root = Path(tmp).resolve()
        if root.parent != workspace or not root.name.startswith("vos-"):
            raise ValueError("测试目录异常")
        for rel in ("ValuationOS/backend/app", "ValuationOS/backend/resources",
                    "ValuationOS/backend/tests", "ValuationOS/backend/data/cache",
                    "ValuationOS/backend/data/national_team", "ValuationOS/scripts",
                    "ValuationOS/skills", "ValuationOS/frontend/dist", "ValuationOS/frontend/src"):
            if (workspace / rel).is_dir():
                shutil.copytree(workspace / rel, root / rel, ignore=shutil.ignore_patterns("__pycache__", "*.log"))
        # 新 vault 布局：只复制 research（研究产物）与 library（研究资产）到临时根，
        # vault_root 指向临时根，等价于真实布局 {vault_root}/research 与 {vault_root}/library。
        for rel, dest in (("ValuationOS/vault/research", "research"),
                          ("ValuationOS/vault/library", "library")):
            if (workspace / rel).is_dir():
                shutil.copytree(workspace / rel, root / dest,
                                ignore=shutil.ignore_patterns("__pycache__", "*.log"))
        be = root / "ValuationOS/backend"
        shutil.copyfile(workspace / "ValuationOS/backend/pytest.ini", be / "pytest.ini")
        (be / "data").mkdir(exist_ok=True)
        (be / "data/config.json").write_text(
            json.dumps({"vault_root": str(root), "config_version": 3}), encoding="utf-8")
        return subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "--basetemp",
                               str(root / "t"), "-q", "--tb=short", *sys.argv[1:]], cwd=be).returncode


if __name__ == "__main__":
    sys.exit(main())
