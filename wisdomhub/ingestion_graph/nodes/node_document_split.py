from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState



class NodeDocumentSplit(BaseNode):

    name = 'node_document_split'

    def process(self,state:ImportGraphState):

        pass
        # Implement document splitting logic here