"""使用本地 BGE-M3 为文档 Chunk 生成稠密向量和稀疏向量。"""

import logging
from typing import Any

from transformers import AutoTokenizer

from wisdomhub.config.config import BGEModelConfig
from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState
from wisdomhub.tool.bgem3_client_tool import get_bge_m3_embedding


class NodeBGEEmbedding(BaseNode):
    """共享 BGE Tokenizer，并把主题识别后的 Chunk 转换为混合向量。"""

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
        """分批生成向量，并把向量按原顺序回填到对应 Chunk。"""
        chunks = state.get("chunks")
        document_subject = state.get("document_subject")
        if not chunks:
            raise ValueError("chunks不能为空")
        if not document_subject:
            raise ValueError("document_subject不能为空")

        # 与老师只拼接 item_name + content 不同：我们的主题不限于产品，因此把
        # document_subject、title_path、chunk_type 和正文统一放入检索文本。
        embedding_contents: list[str] = []
        for chunk in chunks:
            title_path = " > ".join(chunk["title_path"])
            embedding_content = BGEModelConfig.embedding_template.format(
                document_subject=document_subject,
                title_path=title_path,
                chunk_type=chunk["chunk_type"],
                content=chunk["content"],
            )

            # 切分节点只控制正文长度；加入主题和标题路径后还要做最终 Token 校验，
            # 超限时直接报错，不能静默截断正文导致向量内容与数据库正文不一致。
            if self.count_tokens(embedding_content) > BGEModelConfig.model_max_tokens:
                raise ValueError(
                    f"Chunk {chunk['chunk_id']} 的最终 Embedding 内容超过 Token 上限"
                )
            embedding_contents.append(embedding_content)

        # 沿用老师每批 3 条的处理方式，避免一次向显存送入过多 Chunk。
        for start in range(0, len(chunks), 3):
            chunk_batch = chunks[start : start + 3]
            content_batch = embedding_contents[start : start + 3]
            embedding = get_bge_m3_embedding(content_batch)
            if (
                len(embedding["dense"]) != len(chunk_batch)
                or len(embedding["sparse"]) != len(chunk_batch)
            ):
                raise RuntimeError("BGE returned a vector count different from the input batch")

            # dense 和 sparse 的顺序与输入文本一致，因此按批内索引一一回填。
            for index, chunk in enumerate(chunk_batch):
                chunk["dense_vector"] = embedding["dense"][index]
                chunk["sparse_vector"] = embedding["sparse"][index]

        # 与老师不同：不写入固定磁盘路径的 JSON 备份，结果直接交给 Milvus 节点。
        return {"chunks": chunks}
