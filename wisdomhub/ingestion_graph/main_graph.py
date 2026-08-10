"""WisdomHub 文档导入 LangGraph 的节点注册和执行入口。"""

from typing import Any

from langgraph.constants import END, START
from langgraph.graph import StateGraph

from wisdomhub.config.config import BGEModelConfig
from wisdomhub.ingestion_graph.nodes.node_bge_embedding import NodeBGEEmbedding
from wisdomhub.ingestion_graph.nodes.node_document_split import NodeDocumentSplit
from wisdomhub.ingestion_graph.nodes.node_import_milvus import NodeImportMilvus
from wisdomhub.ingestion_graph.nodes.node_item_name_recognition import (
    NodeItemNameRecognition,
)
from wisdomhub.ingestion_graph.nodes.node_md_img import NodeMDImg
from wisdomhub.ingestion_graph.nodes.node_pdf2md import NodePDF2MD
from wisdomhub.ingestion_graph.nodes.node_start import NodeStart
from wisdomhub.ingestion_graph.state import ImportGraphState


class MainGraph:
    """创建并运行完整的文档导入图。"""

    def __init__(self) -> None:
        """创建 StateGraph，并完成节点与边的注册。"""
        self.builder = StateGraph(state_schema=ImportGraphState)
        self.add_nodes()
        self.add_edges()
        self.graph = None

    def add_nodes(self) -> None:
        """注册所有节点，并共享同一个 BGE Tokenizer 实例。

        ``NodeBGEEmbedding`` 是 Tokenizer 的生命周期所有者；切分节点只接收其
        ``count_tokens`` 方法，因此不依赖 transformers 或具体模型名称。
        """
        bge_node = NodeBGEEmbedding()
        document_split_node = NodeDocumentSplit(
            token_counter=bge_node.count_tokens,
            hard_chunk_tokens=BGEModelConfig.hard_chunk_tokens,
            target_chunk_tokens=BGEModelConfig.target_chunk_tokens,
        )

        self.builder.add_node(NodeStart.name, NodeStart())
        self.builder.add_node(NodePDF2MD.name, NodePDF2MD())
        self.builder.add_node(NodeMDImg.name, NodeMDImg())
        self.builder.add_node(NodeDocumentSplit.name, document_split_node)
        self.builder.add_node(
            NodeItemNameRecognition.name,
            NodeItemNameRecognition(),
        )
        self.builder.add_node(NodeBGEEmbedding.name, bge_node)
        self.builder.add_node(NodeImportMilvus.name, NodeImportMilvus())

    def add_edges(self) -> None:
        """按照导入阶段顺序连接节点和入口路由。"""
        self.builder.add_edge(START, NodeStart.name)
        self.builder.add_conditional_edges(NodeStart.name, self.start_router)
        self.builder.add_edge(NodePDF2MD.name, NodeMDImg.name)
        self.builder.add_edge(NodeMDImg.name, NodeDocumentSplit.name)
        self.builder.add_edge(NodeDocumentSplit.name, NodeItemNameRecognition.name)
        self.builder.add_edge(NodeItemNameRecognition.name, NodeBGEEmbedding.name)
        self.builder.add_edge(NodeBGEEmbedding.name, NodeImportMilvus.name)
        self.builder.add_edge(NodeImportMilvus.name, END)

    def start_router(self, state: ImportGraphState) -> str:
        """根据入口状态选择 Markdown 或 PDF 处理分支。"""
        if state.get("is_md_read_enabled", False):
            return NodeMDImg.name
        if state.get("is_pdf_read_enabled", False):
            return NodePDF2MD.name
        return END

    def run(self, state: ImportGraphState) -> dict[str, Any]:
        """惰性编译导入图并同步执行一次任务。"""
        if self.graph is None:
            self.graph = self.builder.compile()
        return self.graph.invoke(state)

    @classmethod
    def create_and_run(cls, state: ImportGraphState) -> dict[str, Any]:
        """创建临时 MainGraph 并执行一次导入任务。"""
        return cls().run(state)
