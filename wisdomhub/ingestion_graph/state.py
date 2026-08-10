"""LangGraph 文档导入流程共享的状态类型。

依赖说明：``TypedDict`` 描述字典字段类型，``NotRequired`` 表示字段由流程中的
某个节点按阶段生成，``Any`` 用于尚未固定 Milvus/来源元数据细节的字典值。
"""

from typing import Any, NotRequired, TypedDict


class ImportGraphState(TypedDict):
    """描述各导入节点逐步读取和写入的字段。

    ``SectionNode``、Block 和局部 ChunkDraft 是文档切分节点的运行时中间结构，
    因此不在 State 中声明。图执行过程中才生成的字段使用 ``NotRequired`` 标记。
    """

    task_id: NotRequired[str]  # 导入任务 ID，用于日志追踪和任务状态查询。
    document_id: NotRequired[str]  # 稳定文档 UUID；入口节点生成或校验后写入。

    is_md_read_enabled: NotRequired[bool]  # 是否进入 Markdown 直接读取分支。
    is_pdf_read_enabled: NotRequired[bool]  # 是否进入 PDF 转 Markdown 分支。

    local_dir: NotRequired[str]  # PDF 转换结果等流程文件使用的工作根目录。
    local_file_path: NotRequired[str]  # 用户提交的原始 PDF 或 Markdown 文件路径。
    file_title: NotRequired[str]  # 原始文件名去除扩展名后的展示标题。
    pdf_path: NotRequired[str]  # PDF 分支使用的原始 PDF 路径。
    md_path: NotRequired[str]  # 直接输入或 PDF 转换后得到的 Markdown 文件路径。

    md_content: NotRequired[str]  # 图片处理后、等待切分的 Markdown 全文。
    chunks: NotRequired[list[dict[str, Any]]]  # 文档切分节点生成的最终 Chunk 列表。

    item_name: NotRequired[str]  # 主体名称识别结果，例如产品或设备名称。
    embeddings_content: NotRequired[
        list[dict[str, Any]]
    ]  # 待写入 Milvus 的向量化结果。
