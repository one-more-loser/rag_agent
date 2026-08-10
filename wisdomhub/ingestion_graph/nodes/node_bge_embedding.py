"""BGE Embedding 节点及其共享 Tokenizer 接口。

本轮只完成 Tokenizer 的单例加载和精确 Token 计数边界，向量模型推理仍由该
节点后续实现。``MainGraph`` 会把同一个节点实例的 ``count_tokens`` 注入文档
切分节点，从而保证切分和最终 Embedding 校验使用相同 Tokenizer。
"""

import logging
from typing import Any

from transformers import AutoTokenizer

from wisdomhub.config.config import BGEModelConfig
from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState


class NodeBGEEmbedding(BaseNode):
    """持有 BGE Tokenizer，并在后续负责生成混合向量。"""

    name = "node_bge_embedding"

    def __init__(self,tokenizer: Any | None = None,tokenizer_name_or_path: str | None = None,) -> None:
        """加载一次 Tokenizer，或接收测试/部署环境预先创建的实例。

        Args:
            tokenizer: 可选的 Hugging Face 兼容 Tokenizer。传入时不会访问模型仓库。
            tokenizer_name_or_path: 可选模型仓库 ID 或本地目录；未传入时使用配置。

        Raises:
            OSError: Tokenizer 文件不存在、无法下载或无法加载。
        """
        super().__init__()
        # 项目根 Logger 是 DEBUG；避免模型仓库 HTTP/filelock 逐请求日志污染任务日志。
        for logger_name in ("filelock", "httpcore", "httpx", "huggingface_hub"):
            logging.getLogger(logger_name).setLevel(logging.WARNING)
        if tokenizer is None:
            self._tokenizer = AutoTokenizer.from_pretrained(
                tokenizer_name_or_path or BGEModelConfig.tokenizer_name_or_path,
                use_fast=True,
                local_files_only=BGEModelConfig.tokenizer_local_files_only,
            )
        else:
            self._tokenizer = tokenizer

    def count_tokens(self, text: str) -> int:
        """返回文本在 BGE Tokenizer 下、不含模型特殊 Token 的精确长度。

        Args:
            text: 切分候选正文或最终 Embedding 输入。

        Returns:
            ``input_ids`` 的数量。该调用不执行 truncation，因而不会隐藏超限内容。
        """
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        return len(
            self._tokenizer.encode(
                text,
                add_special_tokens=False,
                truncation=False,
            )
        )

    def process(self, state: ImportGraphState) -> dict[str, Any]:
        """保留当前图行为，等待后续实现真实 BGE 向量生成。

        Args:
            state: 已包含 ``chunks`` 和 ``item_name`` 的导入图状态。

        Returns:
            当前 State 的浅拷贝。本轮不伪造向量，也不修改 Chunk。

        Notes:
            后续实现必须使用 ``self._tokenizer`` 和配置模板做最终 Token 校验，
            且不能静默截断 Chunk 正文。
        """
        return dict(state)
