"""导入图入口节点。

依赖说明：``pathlib.Path`` 用于文件校验和读取；``uuid.UUID``/``uuid.uuid4``
用于复用调用方提供的规范文档 UUID，或在调用方尚未登记文档时生成 UUID；
``BaseNode`` 提供统一节点调用生命周期，``ImportGraphState`` 约束状态字段，
``logger`` 记录入口校验失败原因。
"""

from pathlib import Path
from uuid import UUID, uuid4

from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState
from wisdomhub.tool.logger import logger


class NodeStart(BaseNode):
    """校验输入文件、确定文档 ID，并分发 Markdown/PDF 处理分支。"""

    name = "node_start"  # LangGraph 中注册本节点时使用的唯一名称。

    def process(self, state: ImportGraphState) -> dict[str, object]:
        """准备导入流程的公共标识与分支输入。

        Args:
            state: 初始图状态，必须包含 ``local_file_path``；可选提供规范 UUID 格式的
                ``document_id``，以便同一文档重新导入时复用稳定标识。

        Returns:
            PDF 输入返回 ``document_id``、``file_title``、``pdf_path`` 和 PDF 分支标记；
            Markdown 输入还会直接返回 ``md_path`` 与 UTF-8 ``md_content``。

        Raises:
            ValueError: 文件路径缺失、不存在、类型不支持，或调用方提供的 UUID
                不是规范的小写 UUID 字符串时抛出。
            OSError: Markdown 文件存在但无法读取时由 ``Path.read_text`` 抛出。
        """
        local_file_path = state.get("local_file_path", "")
        if not local_file_path:
            logger.error("local_file_path is empty")
            raise ValueError("local_file_path is empty")

        local_file_path_obj = Path(local_file_path)
        if not local_file_path_obj.is_file():
            logger.error("local_file does not exist or is not a file")
            raise ValueError("local_file does not exist or is not a file")

        raw_document_id = state.get("document_id")
        if raw_document_id:
            try:
                document_id = str(UUID(raw_document_id))
            except (ValueError, AttributeError) as exc:
                raise ValueError("document_id must be a canonical UUID string") from exc
            if raw_document_id != document_id:
                raise ValueError("document_id must use canonical lowercase UUID format")
        else:
            document_id = str(uuid4())

        # 文件名只用于展示和上游图片对象路径，不承担稳定文档标识职责。
        # 去掉扩展名前意外存在的空格，避免 Windows 输出目录被系统自动改名。
        file_title = local_file_path_obj.stem.strip()
        if not file_title or file_title in {".", ".."}:
            raise ValueError("file title must not be empty, '.' or '..'")
        suffix = local_file_path_obj.suffix.lower()
        if suffix == ".pdf":
            return {
                "document_id": document_id,
                "file_title": file_title,
                "pdf_path": str(local_file_path_obj),
                "is_md_read_enabled": False,
                "is_pdf_read_enabled": True,
            }
        if suffix == ".md":
            md_content = local_file_path_obj.read_text(encoding="utf-8")
            return {
                "document_id": document_id,
                "file_title": file_title,
                "md_path": str(local_file_path_obj),
                "is_md_read_enabled": True,
                "is_pdf_read_enabled": False,
                "md_content": md_content,
            }
        logger.error("unsupported file type: %s", suffix)
        raise ValueError(f"unsupported file type: {suffix}")
