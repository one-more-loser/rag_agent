from typing import TypedDict, List, NotRequired, Any


class RetrievalGraphState(TypedDict):
    """
        查询流程图状态
        包含整个查询流程中传递的所有数据。
        """
    session_id : str   # 会话ID
    message_id : NotRequired[Any]   # 消息ID

    original_query : str  # 原始问题

    # 检索过程的中间数据
    embedding_chunks : list   # 普通向量检索回来的切片
    hyde_embedding_chunks: list  # 已向量化的假设性问题切片
    web_search_docs: list  # 网络搜索回来的文档

    # 排序过程中的数据
    rrf_chunks: list  # RRF 融合排序后的切片
    reranked_docs: list  # 重排序后的最终 Top-K 文档

    # 生成过程中的数据
    prompt: str  # 组装好的 Prompt
    answer: str  # 最终生成的答案

    # 辅助信息
    document_subjects: List[str]  # 从当前问题和历史会话中识别出的文档主题
    rewritten_query: str  # 改写后的问题
    history: list  # 历史对话记录
