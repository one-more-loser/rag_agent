from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState





class NodeBGEEmbedding(BaseNode):
    """
    混合向量化节点：使用 BGE-M3 模型将文本转换为向量
    """

    name = "node_bge_embedding"

    def process(self, state: ImportGraphState):


        return state