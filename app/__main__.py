"""本地启动入口：python -m app。配置来自环境变量或 SECRETS_FILE 指向的 JSON 文件。"""
import os

import uvicorn

from .config import load_settings


def main():
    # 启动时就校验配置，缺密钥直接报错退出，不带病运行
    load_settings()
    uvicorn.run(
        "app.main:build_app",
        factory=True,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8787")),
    )


if __name__ == "__main__":
    main()
