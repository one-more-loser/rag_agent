from typing import Any

from langgraph.constants import END
from langgraph.graph import StateGraph

from wisdomhub.retrieval_graph.nodes.node_answer_output import NodeAnswerOutput
from wisdomhub.retrieval_graph.nodes.node_document_subject_confirm import (
    NodeDocumentSubjectConfirm,
)
from wisdomhub.retrieval_graph.nodes.node_rerank import NodeRerank
from wisdomhub.retrieval_graph.nodes.node_rrf import NodeRrf
from wisdomhub.retrieval_graph.nodes.node_search_embedding import (
    NodeSearchEmbedding,
)
from wisdomhub.retrieval_graph.nodes.node_search_embedding_hyde import (
    NodeSearchEmbeddingHyde,
)
from wisdomhub.retrieval_graph.nodes.node_web_search_mcp import NodeWebSearchMcp
from wisdomhub.retrieval_graph.state import RetrievalGraphState


class MainGraphRunner:
    """创建并运行知识库查询工作流。"""

    def __init__(self) -> None:
        self.builder = StateGraph(state_schema=RetrievalGraphState)
        self.add_nodes()
        self.add_edges()
        self.graph = None

    def add_nodes(self) -> None:
        """注册查询理解、召回、排序和答案生成节点。"""
        self.builder.add_node(NodeDocumentSubjectConfirm.name,NodeDocumentSubjectConfirm())

        self.builder.add_node(NodeSearchEmbedding.name,NodeSearchEmbedding())

        self.builder.add_node(NodeSearchEmbeddingHyde.name,NodeSearchEmbeddingHyde())

        self.builder.add_node(NodeWebSearchMcp.name,NodeWebSearchMcp())

        self.builder.add_node(NodeRrf.name, NodeRrf())
        self.builder.add_node(NodeRerank.name, NodeRerank())
        self.builder.add_node(NodeAnswerOutput.name, NodeAnswerOutput())

    def add_edges(self) -> None:
        """连接主题确认、三路并行召回、融合重排和答案生成流程。"""
        self.builder.set_entry_point(NodeDocumentSubjectConfirm.name)
        self.builder.add_conditional_edges(
            NodeDocumentSubjectConfirm.name,
            self.after_confirm_router,
            [
                NodeAnswerOutput.name,
                NodeSearchEmbedding.name,
                NodeSearchEmbeddingHyde.name,
                NodeWebSearchMcp.name,
            ],
        )

        # 三路召回并行执行；全部完成后再统一进入 RRF。
        self.builder.add_edge(
            [
                NodeSearchEmbedding.name,
                NodeSearchEmbeddingHyde.name,
                NodeWebSearchMcp.name,
            ],
            NodeRrf.name,
        )
        self.builder.add_edge(NodeRrf.name, NodeRerank.name)
        self.builder.add_edge(NodeRerank.name, NodeAnswerOutput.name)
        self.builder.add_edge(NodeAnswerOutput.name, END)

    @staticmethod
    def after_confirm_router(
        state: RetrievalGraphState,
    ) -> str | list[str]:
        """已有澄清答复时直接输出，否则启动三路并行召回。"""
        if state.get("answer", ""):
            return NodeAnswerOutput.name

        return [
            NodeSearchEmbedding.name,
            NodeSearchEmbeddingHyde.name,
            NodeWebSearchMcp.name,
        ]

    def run(self, state: RetrievalGraphState) -> dict[str, Any]:
        """惰性编译查询图并同步执行一次查询。"""
        if self.graph is None:
            self.graph = self.builder.compile()
        return self.graph.invoke(state)

    @classmethod
    def create_and_run(
        cls,
        state: RetrievalGraphState,
    ) -> dict[str, Any]:
        """创建临时查询图并执行一次查询。"""
        return cls().run(state)
