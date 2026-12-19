"""统一配置中心：从根目录的 .env 文件或环境变量里安全读取参数。"""

import os
from pathlib import Path

from dotenv import dotenv_values
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 自动定位到项目根目录（D:\harness-ray）里的 .env 文件，不管从哪启动都能找到
REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE_PATH = Path(os.environ.get("HARNESSRAY_ENV_FILE", REPO_ROOT / ".env"))


class Settings(BaseSettings):
    """HarnessRay 运行参数。普通参数默认以 HARNESSRAY_ 开头。"""

    host: str = "127.0.0.1"  # 仅本机可访问，安全第一
    port: int = 8787  # 门卫室门牌号
    upstream_base_url: str = "https://api.deepseek.com"  # 默认对接 DeepSeek
    upstream_timeout_seconds: float = 120.0  # 等待大模型回复的最长秒数
    deepseek_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("HARNESSRAY_DEEPSEEK_API_KEY", "DEEPSEEK_API_KEY"),
    )  # 可选兜底密钥：如果来访的 AI 助手没带钥匙，就用这里本地配置的钥匙
    db_path: str = "data/harnessray.db"  # Day 3 本地账本路径
    mode: str = "xray-readonly"  # 每次启动都默认只看不改
    allow_env_hot_reload: bool = True  # 允许保存 .env 后免重启立即读取新密钥

    model_config = SettingsConfigDict(
        env_prefix="HARNESSRAY_",
        env_file=str(ENV_FILE_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def resolve_deepseek_api_key(self) -> str:
        """获取当前生效的 DeepSeek 密钥；若刚在 .env 里保存新密钥，无需重启也能立刻生效。"""
        if self.deepseek_api_key.strip():
            return self.deepseek_api_key.strip()
        if self.allow_env_hot_reload and ENV_FILE_PATH.exists():
            values = dotenv_values(ENV_FILE_PATH)
            fresh = values.get("HARNESSRAY_DEEPSEEK_API_KEY") or values.get("DEEPSEEK_API_KEY") or ""
            return str(fresh).strip()
        return ""


settings = Settings()
