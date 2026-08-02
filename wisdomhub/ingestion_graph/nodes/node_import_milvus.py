from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState


class NodeImportMilvus(BaseNode):

    name = 'node_import_milvus'

    def process(self, state:ImportGraphState):

        pass