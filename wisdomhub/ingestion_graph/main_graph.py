from wisdomhub.ingestion_graph.nodes.node_bge_embedding import NodeBGEEmbedding
from wisdomhub.ingestion_graph.nodes.node_document_split import NodeDocumentSplit
from wisdomhub.ingestion_graph.nodes.node_import_milvus import NodeImportMilvus
from wisdomhub.ingestion_graph.nodes.node_item_name_recognition import NodeItemNameRecognition
from wisdomhub.ingestion_graph.nodes.node_md_img import NodeMDImg
from wisdomhub.ingestion_graph.nodes.node_pdf2md import NodePDF2MD
from wisdomhub.ingestion_graph.nodes.node_start import NodeStart
from wisdomhub.ingestion_graph.state import ImportGraphState
from langgraph.graph import StateGraph
from langgraph.constants import START, END

class MainGraph:
    def __init__(self):
        self.builder  = StateGraph(state_schema = ImportGraphState)
        self.add_nodes()
        self.add_edges()
        self.graph = None

    def add_nodes(self):
        self.builder.add_node(NodeStart.name, NodeStart())
        self.builder.add_node(NodePDF2MD.name, NodePDF2MD())
        self.builder.add_node(NodeMDImg.name, NodeMDImg())
        self.builder.add_node(NodeDocumentSplit.name, NodeDocumentSplit())
        self.builder.add_node(NodeItemNameRecognition.name, NodeItemNameRecognition())
        self.builder.add_node(NodeBGEEmbedding.name, NodeBGEEmbedding())
        self.builder.add_node(NodeImportMilvus.name, NodeImportMilvus())


    def add_edges(self):
        self.builder.add_edge(START, NodeStart.name)
        self.builder.add_conditional_edges(NodeStart.name, self.start_router)
        self.builder.add_edge(NodePDF2MD.name, NodeMDImg.name)
        self.builder.add_edge(NodeMDImg.name, NodeDocumentSplit.name)
        self.builder.add_edge(NodeDocumentSplit.name, NodeItemNameRecognition.name)
        self.builder.add_edge(NodeItemNameRecognition.name, NodeBGEEmbedding.name)
        self.builder.add_edge(NodeBGEEmbedding.name, NodeImportMilvus.name)
        self.builder.add_edge(NodeImportMilvus.name, END)

    def start_router(self, state):
        is_md_read_enabled = state.get("is_md_read_enabled", False)
        is_pdf_read_enabled = state.get("is_pdf_read_enabled", False)

        if is_md_read_enabled:
            return NodeMDImg.name
        elif is_pdf_read_enabled:
            return NodePDF2MD.name
        else:
            return END

    def run(self,state):
        if not self.graph:
            self.graph = self.builder.compile()
        return self.graph.invoke(state)

    @classmethod
    def create_and_run(cls,state):
        return cls().run(state)
