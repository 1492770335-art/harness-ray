"""主动瘦身阀。只有成功保存原文后才替换消息。"""

from __future__ import annotations

from hashlib import sha256
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from harnessray.config import REPO_ROOT

logger = logging.getLogger("harnessray.valve")


class ValveConfig(BaseModel):
    """每次替换整份配置，正在转发的请求沿用开始时的设置。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: bool = False
    stabilize_tools: bool = True
    offload_large_tool_outputs: bool = True
    offload_char_threshold: int = Field(default=2500, gt=0)


def _tool_name(tool: Any) -> str:
    if not isinstance(tool, dict):
        return ""
    function = tool.get("function")
    name = function.get("name") if isinstance(function, dict) else tool.get("name")
    return name if isinstance(name, str) else ""


class CompactionValve:
    """每个应用独立持有一个开关，重启后恢复只读。"""

    def __init__(self, offload_dir: Path = REPO_ROOT / "data" / "offload") -> None:
        self.offload_dir = offload_dir
        self.config = ValveConfig()

    def update(self, patch: ValveConfig) -> ValveConfig:
        """仅更新调用方明确提交的字段，切换总开关时保留各项策略。"""
        self.config = self.config.model_copy(update=patch.model_dump(exclude_unset=True))
        return self.config

    def _offload(self, content: str) -> str:
        # 相同日志跨轮复用同一取件码，避免占位文本本身打断缓存。
        raw = content.encode("utf-8")
        code = sha256(raw).hexdigest()[:32]
        placeholder = f"[工具日志已保存在本机，取件码：{code}]\n原文预览：{content[:200]}"
        if len(placeholder) >= len(content):
            return content

        self.offload_dir.mkdir(parents=True, exist_ok=True)
        target = self.offload_dir / f"{code}.txt"
        if target.exists():
            # 文件若被手动改动，保留本次完整消息，避免引用错误内容。
            return placeholder if target.read_bytes() == raw else content

        # 在同一目录写完再原子替换，并发请求不会读到半份日志。
        temp = NamedTemporaryFile(dir=self.offload_dir, delete=False)
        try:
            with temp:
                temp.write(raw)
            Path(temp.name).replace(target)
        finally:
            Path(temp.name).unlink(missing_ok=True)
        return placeholder

    def apply(
        self, body: dict[str, Any], config: ValveConfig | None = None
    ) -> tuple[dict[str, Any], int]:
        """返回转发内容和净减少的字符数。没有变化时返回原对象。"""
        config = config or self.config
        if not config.enabled:
            return body, 0

        result = body
        saved = 0
        tools = body.get("tools")
        if config.stabilize_tools and isinstance(tools, list):
            ordered = sorted(tools, key=_tool_name)
            if ordered != tools:
                result = {**body, "tools": ordered}

        messages = body.get("messages")
        if config.offload_large_tool_outputs and isinstance(messages, list):
            updated = messages.copy()
            for index, message in enumerate(messages[:-1]):
                if not isinstance(message, dict) or message.get("role") != "tool":
                    continue
                content = message.get("content")
                if not isinstance(content, str) or len(content) <= config.offload_char_threshold:
                    continue
                try:
                    replacement = self._offload(content)
                except (OSError, UnicodeError):
                    logger.warning("工具日志保存失败，本条消息保留原文")
                    continue
                if replacement != content:
                    updated[index] = {**message, "content": replacement}
                    saved += len(content) - len(replacement)
            if saved:
                result = {**result, "messages": updated}
        return result, saved
