"""LangGraph Markdown 文档切分节点。

依赖边界：

* ``NodeDocumentSplit`` 只负责 State 输入、流程编排和最终结构校验；
* ``document_split_support`` 负责标题树、Markdown Block、表格和 Chunk 构建；
* Token 计数函数由外部注入，必须与后续 Embedding 节点使用同一 Tokenizer；
* 本节点不加载 MinerU JSON、不生成摘要、不执行 Embedding，也不写入 Milvus。
"""

from pathlib import Path
from typing import Any, ClassVar
from uuid import UUID

from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.nodes.document_split_support import (
    ChunkBuilder,
    MarkdownSectionParser,
    SectionNode,
    TableProcessor,
    TokenCounter,
)
from wisdomhub.ingestion_graph.state import ImportGraphState


class NodeDocumentSplit(BaseNode):
    """把规范化 Markdown 确定性地转换为最终 Chunk 列表。

    ``process`` 的固定顺序是“读取输入 → 构建标题树 → 单次父先子遍历生成
    Chunk → 校验 → 返回”。标题树、Block 和局部草稿都不会写入 State。
    """

    name = "node_document_split"  # LangGraph 注册节点时使用的唯一名称。

    _REQUIRED_CHUNK_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {
            "document_id",
            "chunk_id",
            "chunk_index",
            "section_id",
            "title_path",
            "prev_chunk_id",
            "next_chunk_id",
            "parent_section_chunk_ids",
            "content",
            "chunk_type",
            "assembly_type",
            "token_count",
            "group_id",
            "part_index",
            "part_count",
            "metadata",
        }
    )

    def __init__(
        self,
        token_counter: TokenCounter,
        hard_chunk_tokens: int,
        target_chunk_tokens: int,
    ) -> None:
        """接收共享 Token 计数依赖并初始化无文档状态的解析组件。

        Args:
            token_counter: ``Callable[[str], int]``，必须使用与 BGE Embedding
                相同的 Tokenizer，并且不自动截断输入。
            hard_chunk_tokens: 任意最终 Chunk ``content`` 的绝对 Token 上限。
            target_chunk_tokens: 普通短块合并的软目标，不能大于 hard。

        Raises:
            TypeError: Token 计数依赖不可调用。
            ValueError: Token 预算不是正数，或 target 大于 hard。
        """
        super().__init__()
        if not callable(token_counter):
            raise TypeError("token_counter must be callable")
        if hard_chunk_tokens <= 0:
            raise ValueError("hard_chunk_tokens must be greater than 0")
        if not 0 < target_chunk_tokens <= hard_chunk_tokens:
            raise ValueError(
                "target_chunk_tokens must be between 1 and hard_chunk_tokens"
            )

        self._token_counter = token_counter  # 与 BGE 共享的精确 Token 计数入口。
        self._hard_chunk_tokens = hard_chunk_tokens  # Chunk 正文硬上限。
        self._target_chunk_tokens = target_chunk_tokens  # 普通短合软目标。
        self._parser = MarkdownSectionParser()  # 无单篇状态，可跨 process 复用。
        self._table_processor = TableProcessor()  # 无标题树状态，可复用。

    def process(self, state: ImportGraphState) -> dict[str, Any]:
        """执行一次完整 Markdown 切分并只返回 ``chunks`` 增量。

        Args:
            state: 必须提供规范 UUID ``document_id``，并提供非空 ``md_content``；
                没有内存内容时可使用可读取的 ``md_path``。

        Returns:
            ``{"chunks": list[dict]}``。LangGraph 负责将其合并回 State。

        Raises:
            ValueError: 输入、解析结果或最终 Chunk 关系不符合契约。
            OSError: Markdown 文件存在但读取失败。
        """
        document_id, markdown = self._load_input(state)
        section_tree = self._parser.build_tree(markdown)

        # Builder 带有单篇文档计数器，必须在每次 process 内重新创建。
        builder = ChunkBuilder(
            token_counter=self._token_counter,
            hard_chunk_tokens=self._hard_chunk_tokens,
            target_chunk_tokens=self._target_chunk_tokens,
            table_processor=self._table_processor,
        )
        chunks = builder.build_chunks(section_tree, document_id)
        self._validate_chunks(section_tree, chunks, document_id)
        return {"chunks": chunks}

    @staticmethod
    def _load_input(state: ImportGraphState) -> tuple[str, str]:
        """校验 State 并返回规范化的 ``(document_id, markdown)``。

        输入优先级是非空 ``md_content`` 高于 ``md_path``。Markdown 会去除 UTF-8
        BOM，并把 CRLF/CR 统一成 LF。本函数不解析 Markdown，也不读取任何 MinerU
        辅助 JSON。
        """
        raw_document_id = state.get("document_id")
        if not isinstance(raw_document_id, str) or not raw_document_id:
            raise ValueError("document_id is required")
        try:
            document_id = str(UUID(raw_document_id))
        except (AttributeError, ValueError) as exc:
            raise ValueError("document_id must be a canonical UUID string") from exc
        if raw_document_id != document_id:
            raise ValueError("document_id must use canonical lowercase UUID format")

        raw_content = state.get("md_content")
        if isinstance(raw_content, str) and raw_content.strip():
            markdown = raw_content
        else:
            raw_path = state.get("md_path")
            if not isinstance(raw_path, str) or not raw_path:
                raise ValueError("md_content or md_path is required")
            md_path = Path(raw_path)
            if not md_path.is_file():
                raise ValueError(f"md_path does not exist or is not a file: {md_path}")
            markdown = md_path.read_text(encoding="utf-8")

        markdown = markdown.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
        if not markdown.strip():
            raise ValueError("Markdown content must not be empty")
        return document_id, markdown

    def _validate_chunks(
        self,
        section_tree: SectionNode,
        chunks: list[dict[str, Any]],
        document_id: str,
    ) -> None:
        """校验最终 Chunk 的字段、Token 和全部持久化关系。

        Args:
            section_tree: 仍存活的运行时标题树，用于核对标题归属和直接父关系。
            chunks: ``ChunkBuilder`` 生成的最终有序列表。
            document_id: 本次输入的规范文档 UUID。

        Raises:
            ValueError: 任意字段、ID、顺序、Token、metadata 或关系不一致。

        Notes:
            本函数只检查可由标题树和最终 Chunk 推导的结构不变量，不修改结果。
            字符级内容覆盖由 Parser 回退规则和测试样例保证。
        """
        if not chunks:
            raise ValueError("Document splitting produced no chunks")

        section_by_id: dict[str, SectionNode] = {}
        parent_by_section: dict[str, str | None] = {}
        section_stack: list[tuple[SectionNode, str | None]] = [(section_tree, None)]
        while section_stack:
            section, parent_id = section_stack.pop()
            if section.section_id in section_by_id:
                raise ValueError(f"Duplicate section_id: {section.section_id}")
            section_by_id[section.section_id] = section
            parent_by_section[section.section_id] = parent_id
            for child in reversed(section.children):
                section_stack.append((child, section.section_id))

        chunks_by_section: dict[str, list[dict[str, Any]]] = {
            section_id: [] for section_id in section_by_id
        }
        groups: dict[str, list[dict[str, Any]]] = {}
        seen_chunk_ids: set[str] = set()

        for expected_index, chunk in enumerate(chunks):
            if set(chunk) != self._REQUIRED_CHUNK_FIELDS:
                missing = self._REQUIRED_CHUNK_FIELDS - set(chunk)
                extra = set(chunk) - self._REQUIRED_CHUNK_FIELDS
                raise ValueError(
                    f"Invalid Chunk fields; missing={sorted(missing)}, extra={sorted(extra)}"
                )
            if chunk["document_id"] != document_id:
                raise ValueError("Chunk document_id does not match input document_id")
            if chunk["chunk_index"] != expected_index:
                raise ValueError("chunk_index must be zero-based and continuous")
            expected_chunk_id = f"{document_id}::{expected_index:06d}"
            if chunk["chunk_id"] != expected_chunk_id:
                raise ValueError("chunk_id does not match document_id/chunk_index")
            if chunk["chunk_id"] in seen_chunk_ids:
                raise ValueError(f"Duplicate chunk_id: {chunk['chunk_id']}")
            seen_chunk_ids.add(chunk["chunk_id"])

            section_id = chunk["section_id"]
            if section_id not in section_by_id:
                raise ValueError(f"Unknown section_id: {section_id}")
            section = section_by_id[section_id]
            if chunk["title_path"] != section.title_path:
                raise ValueError("Chunk title_path does not match its SectionNode")
            chunks_by_section[section_id].append(chunk)

            content = chunk["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Chunk content must be a non-empty string")
            actual_token_count = self._token_counter(content)
            if (
                not isinstance(actual_token_count, int)
                or isinstance(actual_token_count, bool)
                or actual_token_count < 0
            ):
                raise TypeError("TokenCounter must return a non-negative integer")
            if chunk["token_count"] != actual_token_count:
                raise ValueError("Chunk token_count does not match TokenCounter")
            if actual_token_count > self._hard_chunk_tokens:
                raise ValueError("Chunk content exceeds hard_chunk_tokens")

            chunk_type = chunk["chunk_type"]
            assembly_type = chunk["assembly_type"]
            if chunk_type not in {"text", "code", "table", "image_summary"}:
                raise ValueError(f"Invalid chunk_type: {chunk_type}")
            if assembly_type not in {"single", "short_merge", "long_split"}:
                raise ValueError(f"Invalid assembly_type: {assembly_type}")

            metadata = chunk["metadata"]
            if not isinstance(metadata, dict):
                raise TypeError("Chunk metadata must be a dict")
            if chunk_type == "code":
                if set(metadata) != {"language"} or not (
                    metadata["language"] is None
                    or isinstance(metadata["language"], str)
                ):
                    raise ValueError("Code metadata must contain only language")
            elif chunk_type == "table":
                if metadata not in (
                    {"table_format": "gfm"},
                    {"table_format": "html"},
                ):
                    raise ValueError("Table metadata must contain a valid table_format")
            elif chunk_type == "image_summary":
                if set(metadata) != {"source_url"} or not isinstance(
                    metadata["source_url"], str
                ):
                    raise ValueError("Image metadata must contain only source_url")
            elif metadata not in ({}, {"content_kind": "formula"}):
                raise ValueError("Text metadata contains unsupported keys")

            group_id = chunk["group_id"]
            if assembly_type == "long_split":
                if not isinstance(group_id, str):
                    raise ValueError("long_split Chunk requires group_id")
                groups.setdefault(group_id, []).append(chunk)
            elif (
                group_id is not None
                or chunk["part_index"] != 0
                or chunk["part_count"] != 1
            ):
                raise ValueError("Non-long Chunk cannot contain group/part relations")

        own_ids = {
            section_id: [chunk["chunk_id"] for chunk in section_chunks]
            for section_id, section_chunks in chunks_by_section.items()
        }
        for section_id, section_chunks in chunks_by_section.items():
            parent_id = parent_by_section[section_id]
            expected_parent_ids = own_ids[parent_id] if parent_id is not None else []
            for position, chunk in enumerate(section_chunks):
                expected_prev = (
                    section_chunks[position - 1]["chunk_id"] if position > 0 else None
                )
                expected_next = (
                    section_chunks[position + 1]["chunk_id"]
                    if position + 1 < len(section_chunks)
                    else None
                )
                if chunk["prev_chunk_id"] != expected_prev:
                    raise ValueError(
                        "prev_chunk_id must reference the same SectionNode"
                    )
                if chunk["next_chunk_id"] != expected_next:
                    raise ValueError(
                        "next_chunk_id must reference the same SectionNode"
                    )
                if chunk["parent_section_chunk_ids"] != expected_parent_ids:
                    raise ValueError(
                        "parent_section_chunk_ids must contain direct-parent own Chunk IDs"
                    )

        for expected_group_index, (group_id, group_chunks) in enumerate(groups.items()):
            expected_group_id = f"{document_id}::group::{expected_group_index:06d}"
            if group_id != expected_group_id:
                raise ValueError("group_id must be zero-based and continuous")
            part_count = len(group_chunks)
            if [chunk["part_index"] for chunk in group_chunks] != list(
                range(part_count)
            ):
                raise ValueError("part_index must be zero-based and continuous")
            if any(chunk["part_count"] != part_count for chunk in group_chunks):
                raise ValueError("part_count does not match group size")
            chunk_indexes = [chunk["chunk_index"] for chunk in group_chunks]
            if chunk_indexes != list(
                range(chunk_indexes[0], chunk_indexes[0] + part_count)
            ):
                raise ValueError("long_split parts must be adjacent in document order")
            if len({chunk["section_id"] for chunk in group_chunks}) != 1:
                raise ValueError(
                    "A long_split group cannot cross SectionNode boundaries"
                )
