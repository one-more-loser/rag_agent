"""Markdown 标题树解析和 Chunk 构建组件。

本模块只服务于 :mod:`node_document_split`，不直接读写 LangGraph State：

* ``markdown-it-py`` 负责 CommonMark/GFM 块级解析和原文行号映射；
* ``beautifulsoup4`` 负责 HTML 表格 DOM 解析及普通 HTML 可见文本提取；
* ``SectionNode`` 是切分期间唯一的树节点类型；
* ``ChunkBuilder`` 使用注入的 Token 计数函数完成短合、长切和关系构建。

标题树、Block、局部 ChunkDraft 都是单次调用的运行时对象，不会进入最终 State。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt
from markdown_it.token import Token

JsonDict = dict[str, Any]
TokenCounter = Callable[[str], int]

# 项目根 Logger 目前是 DEBUG；屏蔽第三方解析器逐 token 调试日志，避免污染任务日志。
logging.getLogger("markdown_it").setLevel(logging.WARNING)

_ADMONITION_RE = re.compile(
    r"^\s*\[!(note|warning|important|tip|caution)\]",
    re.IGNORECASE,
)
_BLOCK_FORMULA_RE = re.compile(
    r"^(?:\$\$[\s\S]*\$\$|\\\[[\s\S]*\\\])$",
)
_HTML_TABLE_RE = re.compile(r"^\s*<table\b", re.IGNORECASE)
_CODE_BOUNDARY_RE = re.compile(
    r"^\s*(?:(?:async\s+)?def\s+|class\s+|function\s+|"
    r"(?:export\s+)?(?:public\s+|private\s+|protected\s+)?class\s+)",
    re.IGNORECASE,
)


def force_split_text(text: str,token_counter: TokenCounter,limit: int,) -> list[str]:
    """把单个超限字符串按字符边界拆成不超过 ``limit`` 的连续片段。

    Args:
        text: 需要切分的完整字符串。
        token_counter: 接收字符串并返回 Token 数的精确计数函数。调用方可以传入
            包含代码围栏等包装开销的闭包。
        limit: 每个结果允许的最大 Token 数，必须大于零。

    Returns:
        按原始顺序排列的非空片段。连接所有片段可恢复输入文本。

    Raises:
        ValueError: ``limit`` 非法，或单个字符连同调用方包装仍超过上限。

    Notes:
        二分查找只负责快速寻找候选边界；每个输出片段都会再次实际计数。该函数
        不理解 Markdown 类型，也不删除、替换或重新排序字符。
    """
    if limit <= 0:
        raise ValueError("limit must be greater than 0")
    if not text:
        return []
    if token_counter(text) <= limit:
        return [text]

    parts: list[str] = []
    start = 0
    while start < len(text):
        low, high = start + 1, len(text)
        best = start

        while low <= high:
            middle = (low + high) // 2
            candidate = text[start:middle]
            if token_counter(candidate) <= limit:
                best = middle
                low = middle + 1
            else:
                high = middle - 1

        if best == start:
            raise ValueError("A single character exceeds the configured Token limit")

        part = text[start:best]
        if token_counter(part) > limit:
            raise ValueError("force_split_text produced an oversized part")
        parts.append(part)
        start = best

    return parts


@dataclass(slots=True)
class SectionNode:
    """Markdown 标题树中的一个运行时节点。

    Attributes:
        section_id: 当前标题的稳定机器 ID，按标题原文顺序生成。
        title: 当前标题文本；合成根节点为空字符串。
        level: Markdown 标题级别；合成根节点固定为 0。
        title_path: 顶层标题到当前标题的可读路径。
        blocks: 当前标题自己的直属内容块，不包含子标题内容。
        children: 当前标题的直接子标题，保持原文顺序。
    """

    section_id: str
    title: str
    level: int
    title_path: list[str]
    blocks: list[JsonDict] = field(default_factory=list)
    children: list[SectionNode] = field(default_factory=list)


class MarkdownSectionParser:
    """使用 markdown-it-py 将 Markdown 转换为 ``SectionNode`` 标题树。

    Parser 只识别结构并产生 Block，不计算 Token，也不生成 Chunk。列表、引用等
    Markdown 容器使用显式栈记录上下文，不建立第二棵业务树。
    """

    _TRACKED_OPEN_TYPES: ClassVar[frozenset[str]] = frozenset(
        {
            "bullet_list_open",
            "ordered_list_open",
            "list_item_open",
            "blockquote_open",
        }
    )
    _TRACKED_CLOSE_TYPES: ClassVar[frozenset[str]] = frozenset(
        {
            "bullet_list_close",
            "ordered_list_close",
            "list_item_close",
            "blockquote_close",
        }
    )
    _BLOCK_START_TYPES: ClassVar[frozenset[str]] = frozenset(
        {
            "paragraph_open",
            "table_open",
            "fence",
            "code_block",
            "html_block",
            "hr",
        }
    )

    def __init__(self) -> None:
        """初始化可跨文档复用的 CommonMark/GFM 解析器。

        ``html=True`` 保留 HTML block，``table`` 规则让 GFM 管道表格形成独立
        token 组。Parser 不在实例上保存某篇文档的 token 或标题栈。
        """
        self._markdown = MarkdownIt("commonmark", {"html": True}).enable("table")

    def build_tree(self, markdown: str) -> SectionNode:
        """解析 Markdown 并构建只包含标题、Block 和 children 的标题树。

        Args:
            markdown: 已统一为 LF 换行的完整 Markdown。

        Returns:
            合成根节点。首个标题前的正文属于根节点。

        Raises:
            ValueError: 解析器生成不配对的业务容器 token 时抛出。

        Processing:
            1. markdown-it-py 生成带 source map 的线性 token；
            2. ``heading_stack`` 维护 H1～H6 标题关系；
            3. ``container_stack`` 只维护 list/list_item/blockquote 上下文；
            4. ``_read_block`` 一次消费一个完整逻辑内容块。
        """
        source_lines = markdown.splitlines(keepends=True)
        tokens = self._markdown.parse(markdown)
        root = SectionNode("section_root", "", 0, [])
        heading_stack = [root]
        container_stack: list[JsonDict] = []
        section_counter = 0
        list_item_counter = 0
        index = 0

        while index < len(tokens):
            token = tokens[index]

            # 只有业务容器之外的标题才能改变 SectionNode 树。
            if token.type == "heading_open" and not container_stack:
                inline = tokens[index + 1] if index + 1 < len(tokens) else None
                title = inline.content.strip() if inline is not None else ""
                level = int(token.tag[1:]) if token.tag.startswith("h") else 1

                while heading_stack[-1].level >= level:
                    heading_stack.pop()
                parent = heading_stack[-1]
                section_counter += 1
                section = SectionNode(
                    section_id=f"section_{section_counter:06d}",
                    title=title,
                    level=level,
                    title_path=[*parent.title_path, title],
                )
                parent.children.append(section)
                heading_stack.append(section)

                index += 1
                while index < len(tokens) and tokens[index].type != "heading_close":
                    index += 1
                index += 1
                continue

            # table_open/paragraph_open 是完整逻辑块起点，不能压入业务容器栈。
            is_nested_heading = token.type == "heading_open" and bool(container_stack)
            if (
                token.type in self._BLOCK_START_TYPES
                or is_nested_heading
                or (token.nesting == 0 and token.map is not None)
            ):
                blocks, index = self._read_block(
                    tokens,
                    index,
                    source_lines,
                    container_stack,
                )
                if not blocks:
                    continue

                current_section = heading_stack[-1]
                for block in blocks:
                    # 同一个顶层列表项的连续普通 list 内容聚合；特殊块会自然打断。
                    if block["block_type"] == "list" and current_section.blocks:
                        previous = current_section.blocks[-1]
                        current_key = block["metadata"].get("_top_list_item_key")
                        previous_key = previous["metadata"].get("_top_list_item_key")
                        if (
                            previous["block_type"] == "list"
                            and current_key == previous_key
                        ):
                            previous["content"] = (
                                f"{previous['content']}\n{block['content']}"
                            )
                            previous["units"].extend(block["units"])
                            continue
                    current_section.blocks.append(block)
                continue

            if token.type in self._TRACKED_OPEN_TYPES:
                context: JsonDict = {
                    "container_type": token.type.removesuffix("_open"),
                    "top_list_item_key": None,
                    "admonition_type": None,
                }
                if token.type == "list_item_open":
                    list_depth = sum(
                        item["container_type"] in {"bullet_list", "ordered_list"}
                        for item in container_stack
                    )
                    inherited_key = next(
                        (
                            item.get("top_list_item_key")
                            for item in reversed(container_stack)
                            if item["container_type"] == "list_item"
                        ),
                        None,
                    )
                    if list_depth <= 1:
                        list_item_counter += 1
                        context["top_list_item_key"] = list_item_counter
                    else:
                        context["top_list_item_key"] = inherited_key
                container_stack.append(context)
                index += 1
                continue

            if token.type in self._TRACKED_CLOSE_TYPES:
                expected_type = token.type.removesuffix("_close")
                if (
                    not container_stack
                    or container_stack[-1]["container_type"] != expected_type
                ):
                    raise ValueError(f"Unbalanced Markdown container: {token.type}")
                container_stack.pop()
                index += 1
                continue

            index += 1

        if container_stack:
            raise ValueError("Unclosed Markdown container tokens")
        return root

    def _read_block(self,tokens: list[Token],index: int,source_lines: list[str],container_stack: list[JsonDict],) -> tuple[list[JsonDict], int]:
        """消费一个完整 token 组并返回其中0到多个有序逻辑 Block。

        Args:
            tokens: markdown-it-py 为整篇文档生成的 token 列表。
            index: 当前逻辑块起始 token 的下标。
            source_lines: 保留换行符的 Markdown 原文行。
            container_stack: 当前 list/list_item/blockquote 上下文。读取 admonition
                标记时允许更新最近一层 blockquote 的类型，但不会 push/pop。

        Returns:
            ``(blocks, next_index)``。一个 paragraph 中夹有多个块级公式时会拆成
            说明/公式交替的多个 Block；没有可检索正文时列表为空。
            ``next_index`` 总是指向第一个尚未消费的 token。
        """
        token = tokens[index]
        next_index = index + 1

        if token.nesting == 1:
            close_type = token.type.removesuffix("_open") + "_close"
            cursor = index + 1
            while cursor < len(tokens) and tokens[cursor].type != close_type:
                cursor += 1
            next_index = min(cursor + 1, len(tokens))

        if token.map is not None:
            start_line, end_line = token.map
            raw_content = "".join(source_lines[start_line:end_line]).rstrip("\n")
        else:
            raw_content = token.content.rstrip("\n")

        inline_token = next(
            (item for item in tokens[index:next_index] if item.type == "inline"),
            None,
        )
        inline_content = inline_token.content.strip() if inline_token else ""
        metadata: JsonDict = {}

        # 特殊内容优先于外层 list/blockquote 类型。
        if token.type in {"fence", "code_block"}:
            info = token.info.strip() if token.type == "fence" else ""
            language = info.split(maxsplit=1)[0] if info else None
            metadata = {
                "language": language,
                "_code_body": token.content,
                "_code_info": info,
                "_fence_markup": token.markup or "```",
            }
            return [
                {
                    "block_type": "code",
                    "content": raw_content or token.content,
                    "units": [],
                    "metadata": metadata,
                }
            ], next_index

        if token.type == "table_open" or (token.type == "html_block" and _HTML_TABLE_RE.match(raw_content)):
            table_format = "gfm" if token.type == "table_open" else "html"
            return [
                {
                    "block_type": "table",
                    "content": raw_content,
                    "units": [],
                    "metadata": {"table_format": table_format},
                }
            ], next_index

        if token.type == "html_block":
            soup = BeautifulSoup(raw_content, "html.parser")
            for unwanted in soup(["style", "script"]):
                unwanted.decompose()
            visible_lines = [
                line.strip()
                for line in soup.get_text("\n").splitlines()
                if line.strip()
            ]
            raw_content = "\n".join(visible_lines)
            inline_content = raw_content.strip()
            if not raw_content:
                return [], next_index

        formula_candidate = inline_content or raw_content.strip()
        if _BLOCK_FORMULA_RE.fullmatch(formula_candidate):
            return [
                {
                    "block_type": "formula",
                    "content": formula_candidate,
                    "units": [],
                    "metadata": {"content_kind": "formula"},
                }
            ], next_index

        if inline_token is not None and inline_token.children:
            meaningful_children = [
                child
                for child in inline_token.children
                if not (child.type == "text" and not child.content.strip())
                and child.type not in {"softbreak", "hardbreak"}
            ]
            images = [child for child in meaningful_children if child.type == "image"]
            if len(images) == 1 and len(meaningful_children) == 1:
                image = images[0]
                source_url = image.attrGet("src") or ""
                summary = image.content.strip() or raw_content.strip() or source_url
                if not summary:
                    return [], next_index
                return [
                    {
                        "block_type": "image_summary",
                        "content": summary,
                        "units": [],
                        "metadata": {"source_url": source_url},
                    }
                ], next_index

        admonition_match = _ADMONITION_RE.match(inline_content)
        if admonition_match:
            for context in reversed(container_stack):
                if context["container_type"] == "blockquote":
                    context["admonition_type"] = admonition_match.group(1).lower()
                    break

        admonition_type = next(
            (
                context.get("admonition_type")
                for context in reversed(container_stack)
                if context["container_type"] == "blockquote"
                and context.get("admonition_type")
            ),
            None,
        )
        list_item_key = next(
            (
                context.get("top_list_item_key")
                for context in reversed(container_stack)
                if context["container_type"] == "list_item"
            ),
            None,
        )

        content = raw_content.strip("\n")
        if not content.strip():
            return [], next_index
        if admonition_type:
            block_type = "warning"
            metadata = {"_admonition_type": admonition_type}
        elif list_item_key is not None:
            block_type = "list"
            metadata = {"_top_list_item_key": list_item_key}
        else:
            block_type = "paragraph"

        # CommonMark 会把没有空行分隔的“说明 + $$公式$$ + 说明”保存在同一个
        # paragraph token 中。这里按完整公式定界行拆成多个 Block，同时保留普通
        # 说明的原始 Markdown 行和相对顺序。
        raw_lines = content.splitlines()
        logical_lines: list[str] = []
        for raw_line in raw_lines:
            logical_line = raw_line.strip()
            logical_line = re.sub(
                r"^(?:[-+*]|\d+[.)])\s+",
                "",
                logical_line,
                count=1,
            )
            while logical_line.startswith(">"):
                logical_line = logical_line[1:].lstrip()
            logical_lines.append(logical_line)

        split_blocks: list[JsonDict] = []
        plain_start = 0
        cursor = 0
        while cursor < len(logical_lines):
            opener = logical_lines[cursor]
            if opener not in {"$$", r"\["}:
                cursor += 1
                continue
            closer = "$$" if opener == "$$" else r"\]"
            close_index = cursor + 1
            while (
                close_index < len(logical_lines)
                and logical_lines[close_index] != closer
            ):
                close_index += 1
            if close_index >= len(logical_lines):
                cursor += 1
                continue

            plain_content = "\n".join(raw_lines[plain_start:cursor]).strip("\n")
            if plain_content.strip():
                split_blocks.append(
                    {
                        "block_type": block_type,
                        "content": plain_content,
                        "units": [plain_content],
                        "metadata": dict(metadata),
                    }
                )
            formula_content = "\n".join(logical_lines[cursor : close_index + 1])
            split_blocks.append(
                {
                    "block_type": "formula",
                    "content": formula_content,
                    "units": [],
                    "metadata": {"content_kind": "formula"},
                }
            )
            cursor = close_index + 1
            plain_start = cursor

        if split_blocks:
            trailing_content = "\n".join(raw_lines[plain_start:]).strip("\n")
            if trailing_content.strip():
                split_blocks.append(
                    {
                        "block_type": block_type,
                        "content": trailing_content,
                        "units": [trailing_content],
                        "metadata": dict(metadata),
                    }
                )
            return split_blocks, next_index

        return [
            {
                "block_type": block_type,
                "content": content,
                "units": [content],
                "metadata": metadata,
            }
        ], next_index


class ChunkBuilder:
    """按 Token 预算遍历标题树并直接生成最终 Chunk。

    Builder 保存全局 Chunk/group 计数器，因此一个实例只能处理一篇文档。标题树
    使用显式工作栈父先子后遍历；当前标题的局部草稿转成最终 Chunk 后立即释放。
    """

    _ORDINARY_BLOCK_TYPES: ClassVar[frozenset[str]] = frozenset(
        {"paragraph", "list", "warning"}
    )

    def __init__(self,token_counter: TokenCounter,hard_chunk_tokens: int,target_chunk_tokens: int,table_processor: TableProcessor) -> None:
        """保存精确 Token 依赖和当前文档计数器。

        Args:
            token_counter: 与 Embedding 节点共享的精确 Token 计数函数。
            hard_chunk_tokens: 任意最终 Chunk content 的绝对上限。
            target_chunk_tokens: 普通短块合并的软目标。
            table_processor: 无标题树状态的表格处理器。
        """
        if not callable(token_counter):
            raise TypeError("token_counter must be callable")
        if hard_chunk_tokens <= 0:
            raise ValueError("hard_chunk_tokens must be greater than 0")
        if not 0 < target_chunk_tokens <= hard_chunk_tokens:
            raise ValueError(
                "target_chunk_tokens must be between 1 and hard_chunk_tokens"
            )
        self._token_counter = token_counter
        self._hard = hard_chunk_tokens
        self._target = target_chunk_tokens
        self._table_processor = table_processor
        self._next_chunk_index = 0
        self._next_group_index = 0
        self._built = False

    def build_chunks(self, root: SectionNode, document_id: str) -> list[JsonDict]:
        """单次父先子遍历标题树并构建最终 Chunk 列表。

        Args:
            root: 已由 ``MarkdownSectionParser`` 构建完成的合成根节点。
            document_id: 用于构造 Chunk/group 全局 ID 的规范文档 UUID。

        Returns:
            按 Markdown 原文顺序排列的最终 Chunk 字典。

        Raises:
            RuntimeError: 同一个 Builder 被重复用于多篇文档。
        """
        if self._built:
            raise RuntimeError("ChunkBuilder instances cannot be reused")
        self._built = True

        result: list[JsonDict] = []
        work_stack: list[tuple[SectionNode, tuple[str, ...]]] = [(root, ())]

        while work_stack:
            section, parent_chunk_ids = work_stack.pop()
            drafts: list[JsonDict] = []
            short_buffer: list[JsonDict] = []

            for block in section.blocks:
                parts = self._split_block(block)
                is_ordinary = block["block_type"] in self._ORDINARY_BLOCK_TYPES
                is_short_single = (
                    is_ordinary
                    and len(parts) == 1
                    and parts[0]["assembly_type"] == "single"
                    and parts[0]["token_count"] <= self._target
                )

                if is_short_single:
                    candidate_items = [*short_buffer, parts[0]]
                    candidate = "\n\n".join(item["content"] for item in candidate_items)
                    if (
                        not short_buffer
                        or self._token_counter(candidate) <= self._target
                    ):
                        short_buffer.append(parts[0])
                        continue

                flushed = self._flush_short_buffer(short_buffer)
                if flushed is not None:
                    drafts.append(flushed)
                    short_buffer.clear()

                if is_short_single:
                    short_buffer.append(parts[0])
                else:
                    drafts.extend(parts)

            flushed = self._flush_short_buffer(short_buffer)
            if flushed is not None:
                drafts.append(flushed)

            local_ids = [
                f"{document_id}::{self._next_chunk_index + offset:06d}"
                for offset in range(len(drafts))
            ]
            for local_index, draft in enumerate(drafts):
                chunk_index = self._next_chunk_index
                group_index = draft["group_index"]
                result.append(
                    {
                        "document_id": document_id,
                        "chunk_id": local_ids[local_index],
                        "chunk_index": chunk_index,
                        "section_id": section.section_id,
                        "title_path": list(section.title_path),
                        "prev_chunk_id": (
                            local_ids[local_index - 1] if local_index > 0 else None
                        ),
                        "next_chunk_id": (
                            local_ids[local_index + 1]
                            if local_index + 1 < len(local_ids)
                            else None
                        ),
                        "parent_section_chunk_ids": list(parent_chunk_ids),
                        "content": draft["content"],
                        "chunk_type": draft["chunk_type"],
                        "assembly_type": draft["assembly_type"],
                        "token_count": draft["token_count"],
                        "group_id": (
                            f"{document_id}::group::{group_index:06d}"
                            if group_index is not None
                            else None
                        ),
                        "part_index": draft["part_index"],
                        "part_count": draft["part_count"],
                        "metadata": dict(draft["metadata"]),
                    }
                )
                self._next_chunk_index += 1

            child_parent_ids = tuple(local_ids)
            for child in reversed(section.children):
                work_stack.append((child, child_parent_ids))

        return result

    def _split_block(self, block: JsonDict) -> list[JsonDict]:
        """按 Block 类型分派切分策略并补齐局部 ChunkDraft 字段。

        Args:
            block: Parser 生成的一个直属内容块。

        Returns:
            一个或多个有序 ChunkDraft。普通短块仍可能在 ``build_chunks`` 中
            与相邻普通短块合并。
        """
        block_type = block["block_type"]
        if block_type in self._ORDINARY_BLOCK_TYPES:
            raw_parts = self._split_text(block)
            chunk_type = "text"
            persistent_metadata: JsonDict = {}
        elif block_type == "code":
            raw_parts = self._split_code(block)
            chunk_type = "code"
            persistent_metadata = {"language": block["metadata"].get("language")}
        elif block_type == "table":
            raw_parts = self._table_processor.split_table(
                block,
                self._token_counter,
                self._hard,
                self._target,
            )
            chunk_type = "table"
            persistent_metadata = {"table_format": block["metadata"]["table_format"]}
        elif block_type == "image_summary":
            content = block["content"]
            if self._token_counter(content) <= self._hard:
                raw_parts = [{"content": content, "is_long_split": False}]
            else:
                raw_parts = [
                    {"content": part, "is_long_split": True}
                    for part in force_split_text(
                        content,
                        self._token_counter,
                        self._hard,
                    )
                ]
            chunk_type = "image_summary"
            persistent_metadata = {
                "source_url": block["metadata"].get("source_url", "")
            }
        elif block_type == "formula":
            content = block["content"]
            if self._token_counter(content) <= self._hard:
                raw_parts = [{"content": content, "is_long_split": False}]
            else:
                raw_parts = [
                    {"content": part, "is_long_split": True}
                    for part in force_split_text(
                        content,
                        self._token_counter,
                        self._hard,
                    )
                ]
            chunk_type = "text"
            persistent_metadata = {"content_kind": "formula"}
        else:
            raise ValueError(f"Unsupported block_type: {block_type}")

        if not raw_parts:
            raise ValueError(f"Block produced no content: {block_type}")
        is_long_split = any(part["is_long_split"] for part in raw_parts)
        if is_long_split and not all(part["is_long_split"] for part in raw_parts):
            raise ValueError("A block cannot mix single and long_split parts")

        group_index: int | None = None
        if is_long_split:
            group_index = self._next_group_index
            self._next_group_index += 1

        part_count = len(raw_parts)
        return [
            {
                "content": part["content"],
                "chunk_type": chunk_type,
                "assembly_type": "long_split" if is_long_split else "single",
                "token_count": self._token_counter(part["content"]),
                "group_index": group_index,
                "part_index": part_index if is_long_split else 0,
                "part_count": part_count if is_long_split else 1,
                "metadata": dict(persistent_metadata),
            }
            for part_index, part in enumerate(raw_parts)
        ]

    def _split_text(self, block: JsonDict) -> list[JsonDict]:
        """保留普通 Markdown 原文并只对超过 hard 的 Block 执行长切。

        完整块未超过 hard 时原样返回，即使它超过 target。长块优先在换行和
        中英文句末边界处分割；单个单位仍超限时由 ``force_split_text`` 降级。
        """
        content = block["content"]
        if self._token_counter(content) <= self._hard:
            return [{"content": content, "is_long_split": False}]

        units: list[str] = []
        start = 0
        # 中文句末通常不跟空格，应直接形成边界；ASCII 标点仍要求空白或文本结尾，
        # 避免把版本号、小数等内容中的句点误判为句界。
        for match in re.finditer(
            r"\n+|[。！？；][ \t]*|[.!?;](?:[ \t]+|$)",
            content,
        ):
            end = match.end()
            if end > start:
                units.append(content[start:end])
                start = end
        if start < len(content):
            units.append(content[start:])
        if not units:
            units = [content]

        return [
            {"content": part, "is_long_split": True}
            for part in self._pack_units(units, "", self._hard)
        ]

    def _split_code(self, block: JsonDict) -> list[JsonDict]:
        """按结构边界切分长代码，并把围栏开销纳入最终 Token 计数。

        短代码保留输入中的原始围栏或缩进。长代码优先在函数/类声明和空行
        处分段，其次按完整代码行装箱，最后才按字符强切。
        """
        content = block["content"]
        if self._token_counter(content) <= self._hard:
            return [{"content": content, "is_long_split": False}]

        metadata = block["metadata"]
        body = str(metadata.get("_code_body", ""))
        info = str(metadata.get("_code_info", ""))
        original_markup = str(metadata.get("_fence_markup", "```"))
        fence_char = "~" if original_markup.startswith("~") else "`"
        longest_run = max(
            (
                len(match.group(0))
                for match in re.finditer(f"{re.escape(fence_char)}+", body)
            ),
            default=0,
        )
        fence = fence_char * max(3, len(original_markup), longest_run + 1)
        prefix = f"{fence}{info}\n"
        suffix = f"\n{fence}"

        # 极端情况下围栏本身就超限，只能保留原始字符并使用通用强切。
        if self._token_counter(prefix + suffix) > self._hard:
            return [
                {"content": part, "is_long_split": True}
                for part in force_split_text(
                    content,
                    self._token_counter,
                    self._hard,
                )
            ]

        units: list[str] = []
        current: list[str] = []
        for line in body.splitlines(keepends=True):
            if current and _CODE_BOUNDARY_RE.match(line):
                units.append("".join(current))
                current = []
            current.append(line)
            if not line.strip():
                units.append("".join(current))
                current = []
        if current:
            units.append("".join(current))
        if not units:
            units = [body]

        return [{"content": part, "is_long_split": True}for part in self._pack_units( units, "",self._hard, prefix=prefix,suffix=suffix,)


            ]

    def _pack_units(self,units: list[str],separator: str,limit: int,prefix: str = "",suffix: str = "",) -> list[str]:
        """按真实最终字符串装箱有序语义单元。

        Args:
            units: 已按原文顺序排列的文本、句子或代码段。
            separator: 单元之间实际写入结果的分隔符。
            limit: 完整结果的 Token 上限。
            prefix: 每个结果都需要补充的前缀，例如代码开围栏。
            suffix: 每个结果都需要补充的后缀，例如代码闭围栏。

        Returns:
            已补齐 prefix/suffix 的非空结果。每个结果都经过精确 Token 校验。
        """
        packed: list[str] = []
        current = ""

        for unit in units:
            if not unit and len(units) > 1:
                continue
            candidate_body = unit if not current else f"{current}{separator}{unit}"
            candidate = f"{prefix}{candidate_body}{suffix}"
            if self._token_counter(candidate) <= limit:
                current = candidate_body
                continue

            if current:
                packed.append(f"{prefix}{current}{suffix}")
                current = ""

            wrapped_counter = lambda value: self._token_counter( f"{prefix}{value}{suffix}" )

            if wrapped_counter(unit) <= limit:
                current = unit
                continue

            forced_parts = force_split_text(unit, wrapped_counter, limit)
            packed.extend(f"{prefix}{part}{suffix}" for part in forced_parts)

        if current or (not packed and units):
            packed.append(f"{prefix}{current}{suffix}")
        if not packed:
            raise ValueError("No content remained after packing units")
        if any(self._token_counter(part) > limit for part in packed):
            raise ValueError("Packed content exceeds the configured Token limit")
        return packed

    def _flush_short_buffer(self, buffer: list[JsonDict]) -> JsonDict | None:
        """把连续普通短块转换成一个 single 或 short_merge 草稿。

        Args:
            buffer: 同标题下已确认不超过 target 的连续普通单块草稿。

        Returns:
            空缓冲区返回 ``None``；一个来源块返回 ``single``；两个及以上来源块
            使用两个换行拼接并返回 ``short_merge``。
        """
        if not buffer:
            return None
        content = "\n\n".join(item["content"] for item in buffer)
        return {
            "content": content,
            "chunk_type": "text",
            "assembly_type": "single" if len(buffer) == 1 else "short_merge",
            "token_count": self._token_counter(content),
            "group_index": None,
            "part_index": 0,
            "part_count": 1,
            "metadata": {},
        }


class TableProcessor:
    """解析 HTML/GFM 表格并按完整逻辑行生成可检索文本 Part。

    本类无文档级状态。GFM 和 HTML 解析最终统一为 ``headers + rows``，再把每行
    转换成“列名：值”。解析失败时保留原始表格并按 hard 强切，不丢弃内容。
    """

    def split_table(self,block: JsonDict,token_counter: TokenCounter,hard: int,target: int,) -> list[JsonDict]:
        """统一执行表格解析、跨度展开、规范化和 Token 装箱。

        Args:
            block: ``block_type=table`` 的运行时 Block。
            token_counter: 与 Embedding 节点共享的精确计数函数。
            hard: 任意最终表格 Part 的绝对 Token 上限。
            target: 长表按行装箱时的软目标。

        Returns:
            包含 ``content/is_long_split`` 的有序 Part 列表。
        """
        raw_table = block["content"]
        table_format = block["metadata"]["table_format"]
        try:
            if table_format == "gfm":
                headers, rows = self._parse_gfm(raw_table)
            elif table_format == "html":
                raw_rows, header_row_count = self._parse_html(raw_table)
                headers, rows = self._expand_spans(raw_rows, header_row_count)
            else:
                raise ValueError(f"Unsupported table format: {table_format}")
            contents = self._pack_rows(headers, rows, token_counter, hard, target)
            is_long_split = len(contents) > 1
            return [
                {"content": content, "is_long_split": is_long_split}
                for content in contents
            ]
        except (AttributeError, TypeError, ValueError):
            if token_counter(raw_table) <= hard:
                return [{"content": raw_table, "is_long_split": False}]
            return [
                {"content": part, "is_long_split": True}
                for part in force_split_text(raw_table, token_counter, hard)
            ]

    def _parse_gfm(self, raw_table: str) -> tuple[list[str], list[list[str]]]:
        """把 GFM 管道表格解析为表头和数据行。

        解析过程识别反斜杠转义的竖线，并验证第二行是合法的 GFM 分隔行。
        """
        lines = [line.strip() for line in raw_table.splitlines() if line.strip()]
        if len(lines) < 2:
            raise ValueError("GFM table requires a header and delimiter row")

        parsed_rows: list[list[str]] = []
        for line in lines:
            cells: list[str] = []
            current: list[str] = []
            position = 0
            while position < len(line):
                char = line[position]
                if (char == "\\"and position + 1 < len(line) and line[position + 1] == "|"):
                    current.append("|")
                    position += 2
                    continue
                if char == "|":
                    cells.append("".join(current).strip())
                    current = []
                else:
                    current.append(char)
                position += 1
            cells.append("".join(current).strip())
            if cells and not cells[0]:
                cells.pop(0)
            if cells and not cells[-1]:
                cells.pop()
            parsed_rows.append(cells)

        delimiter = parsed_rows[1]
        if not delimiter or not all( re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in delimiter):
            raise ValueError("Invalid GFM table delimiter row")

        headers = parsed_rows[0]
        data_rows = parsed_rows[2:]
        width = max([len(headers), *(len(row) for row in data_rows)], default=0)
        if width == 0:
            raise ValueError("GFM table has no cells")
        headers = [
            headers[index]
            if index < len(headers) and headers[index]
            else f"column_{index + 1}"
            for index in range(width)
        ]
        rows = [
            [row[index] if index < len(row) else "" for index in range(width)]
            for row in data_rows
        ]
        return headers, rows

    def _parse_html(self, raw_table: str) -> tuple[list[list[JsonDict]], int]:
        """解析 HTML table，保留跨度和表头属性供后续展开。

        Returns:
            ``(raw_rows, header_row_count)``。每个单元格保存
            ``text/rowspan/colspan/is_header``。
        """
        soup = BeautifulSoup(raw_table, "html.parser")
        table = soup.find("table")
        if table is None or table.name != "table":
            raise ValueError("HTML content does not contain a table")

        raw_rows: list[list[JsonDict]] = []
        header_flags: list[bool] = []
        for row_tag in table.find_all("tr"):
            # 嵌套 table 的 tr 由其自身表格处理，不能重复进入外层网格。
            if row_tag.find_parent("table") is not table:
                continue
            cells: list[JsonDict] = []
            cell_tags = row_tag.find_all(["th", "td"], recursive=False)
            for cell_tag in cell_tags:
                text_lines = [
                    line.strip()
                    for line in cell_tag.get_text("\n").splitlines()
                    if line.strip()
                ]
                try:
                    rowspan = max(1, int(cell_tag.get("rowspan", 1)))
                    colspan = max(1, int(cell_tag.get("colspan", 1)))
                except (TypeError, ValueError):
                    rowspan = colspan = 1
                cells.append(
                    {
                        "text": "\n".join(text_lines),
                        "rowspan": rowspan,
                        "colspan": colspan,
                        "is_header": cell_tag.name == "th",
                    }
                )
            if cells:
                raw_rows.append(cells)
                in_thead = row_tag.find_parent("thead") is not None
                header_flags.append(
                    in_thead or all(cell["is_header"] for cell in cells)
                )

        if not raw_rows:
            raise ValueError("HTML table has no rows")
        header_row_count = 0
        for is_header in header_flags:
            if not is_header:
                break
            header_row_count += 1
        if header_row_count == 0:
            header_row_count = 1
        return raw_rows, header_row_count

    def _expand_spans(self,raw_rows: list[list[JsonDict]],header_row_count: int,) -> tuple[list[str], list[list[str]]]:
        """展开 HTML rowspan/colspan 并把多行表头压成一维列名。

        Args:
            raw_rows: ``_parse_html`` 返回的原始单元格网格。
            header_row_count: 从表格开头算起的表头行数。

        Returns:
            ``(headers, data_rows)``，所有数据行已补齐到相同列宽。
        """
        grid: list[list[str]] = []
        active_spans: dict[int, tuple[int, str]] = {}

        for raw_row in raw_rows:
            row: list[str] = []
            column = 0
            for cell in raw_row:
                while column in active_spans:
                    remaining, value = active_spans[column]
                    row.append(value)
                    if remaining <= 1:
                        del active_spans[column]
                    else:
                        active_spans[column] = (remaining - 1, value)
                    column += 1

                value = str(cell["text"])
                rowspan = int(cell["rowspan"])
                colspan = int(cell["colspan"])
                for offset in range(colspan):
                    row.append(value)
                    if rowspan > 1:
                        active_spans[column + offset] = (rowspan - 1, value)
                column += colspan

            if active_spans:
                last_active_column = max(active_spans)
                while column <= last_active_column:
                    if column in active_spans:
                        remaining, value = active_spans[column]
                        row.append(value)
                        if remaining <= 1:
                            del active_spans[column]
                        else:
                            active_spans[column] = (remaining - 1, value)
                    else:
                        row.append("")
                    column += 1
            grid.append(row)

        width = max((len(row) for row in grid), default=0)
        if width == 0:
            raise ValueError("Expanded HTML table has no cells")
        grid = [row + [""] * (width - len(row)) for row in grid]
        header_row_count = min(max(1, header_row_count), len(grid))
        header_rows = grid[:header_row_count]
        data_rows = grid[header_row_count:]

        headers: list[str] = []
        for column in range(width):
            values: list[str] = []
            for header_row in header_rows:
                value = header_row[column].strip()
                if value and value not in values:
                    values.append(value)
            headers.append(" / ".join(values) or f"column_{column + 1}")
        return headers, data_rows

    def _pack_rows(self,headers: list[str],rows: list[list[str]],token_counter: TokenCounter,hard: int,target: int,) -> list[str]:
        """把逻辑行渲染为“列名：值”并按 target/hard 装箱。

        完整规范化表格未超过 hard 时保持为一个 Part；长表才按完整逻辑行使用
        target 装箱。单行超过 hard 时先按列拆分，单列仍超限时再强切值文本。
        """
        if not headers:
            raise ValueError("Table headers cannot be empty")

        if rows:
            row_texts = [" | ".join(f"{headers[index]}：{row[index] if index < len(row) else ''}" for index in range(len(headers)) )for row in rows]
        else:
            row_texts = [" | ".join(f"列名：{header}" for header in headers)]

        full_table = "\n".join(row_texts)
        if token_counter(full_table) <= hard:
            return [full_table]

        safe_rows: list[str] = []
        for row_index, row_text in enumerate(row_texts):
            if token_counter(row_text) <= hard:
                safe_rows.append(row_text)
                continue

            source_row = rows[row_index] if row_index < len(rows) else headers
            fields = [f"{headers[index]}：{source_row[index] if index < len(source_row) else ''}" for index in range(len(headers))]

            current_fields: list[str] = []
            for field_index, field_text in enumerate(fields):
                candidate = " | ".join([*current_fields, field_text])
                if token_counter(candidate) <= hard:
                    current_fields.append(field_text)
                    continue
                if current_fields:
                    safe_rows.append(" | ".join(current_fields))
                    current_fields = []

                if token_counter(field_text) <= hard:
                    current_fields.append(field_text)
                    continue

                header = headers[field_index]
                value = source_row[field_index] if field_index < len(source_row) else ""
                wrapped_counter = lambda part, name=header: token_counter(f"{name}：{part}")

                if wrapped_counter("") > hard:
                    safe_rows.extend(force_split_text(field_text, token_counter, hard))
                else:
                    safe_rows.extend(
                        f"{header}：{part}"
                        for part in force_split_text(value, wrapped_counter, hard)
                    )
            if current_fields:
                safe_rows.append(" | ".join(current_fields))

        parts: list[str] = []
        current_rows: list[str] = []
        for row_text in safe_rows:
            candidate = "\n".join([*current_rows, row_text])
            if not current_rows or token_counter(candidate) <= target:
                current_rows.append(row_text)
                continue
            parts.append("\n".join(current_rows))
            current_rows = [row_text]
        if current_rows:
            parts.append("\n".join(current_rows))

        if not parts or any(token_counter(part) > hard for part in parts):
            raise ValueError("Table row packing failed to satisfy hard Token limit")
        return parts
