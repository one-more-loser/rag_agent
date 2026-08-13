"""根据文档切片识别整篇文档的核心主题。"""

from typing import Any

from langchain.chat_models import init_chat_model
from pymilvus import DataType

from wisdomhub.config.config import DocumentSubjectConfig, MilvusConfig
from wisdomhub.config.prompt import (
    DOCUMENT_SUBJECT_SYSTEM_PROMPT,
    DOCUMENT_SUBJECT_USER_PROMPT_TEMPLATE,
)
from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState
from wisdomhub.tool.bgem3_client_tool import get_bge_m3_embedding
from wisdomhub.tool.milvus_client_tool import get_milvus_client


class NodeItemNameRecognition(BaseNode):
    """拼接代表性 Chunk，调用大模型识别通用文档主题并回填结果。

    类名和节点名沿用原有图结构；识别结果不是产品名称，而是通用的文档主题。
    """

    name = "node_item_name_recognition"

    @staticmethod
    def get_chunks(
        state: ImportGraphState,
    ) -> tuple[list[dict[str, Any]], str, str]:
        """校验并返回切分节点生成的 Chunks、文档标题与文档 ID。"""
        chunks = state.get("chunks")
        file_title = state.get("file_title")
        document_id = state.get("document_id")
        if not isinstance(chunks, list) or not chunks:
            raise ValueError("chunks is required for document subject recognition")
        if not all(isinstance(chunk, dict) for chunk in chunks):
            raise TypeError("every chunk must be a dict")
        if not isinstance(file_title, str) or not file_title.strip():
            raise ValueError("file_title is required for document subject recognition")
        if not isinstance(document_id, str) or not document_id:
            raise ValueError("document_id is required for document subject recognition")
        if any(chunk.get("document_id") != document_id for chunk in chunks):
            raise ValueError("chunk document_id does not match state document_id")
        return chunks, file_title.strip(), document_id

    def get_chunks_content(self, chunks: list[dict[str, Any]]) -> str:
        """拼接用于主题识别的 Chunk 上下文。

        老师使用段落 title；当前 Chunk 使用信息更完整的 title_path。
        每个切片组合标题路径、内容类型和正文，并限制最终字符串长度。
        """
        sections: list[str] = []
        current_length = 0

        for index, chunk in enumerate(chunks[: DocumentSubjectConfig.max_chunks],start=1,):
            content = chunk.get("content")
            if not isinstance(content, str) or not content.strip():
                continue

            # 将标题路径列表转换为适合放入提示词的层级字符串。
            title_path = " > ".join(chunk["title_path"])
            chunk_type = chunk.get("chunk_type", "text")
            if not isinstance(chunk_type, str) or not chunk_type.strip():
                chunk_type = "text"
            prefix = (f"[切片{index}]\n"f"标题路径：{title_path}\n"f"内容类型：{chunk_type.strip()}\n""正文：")
            separator_length = 2 if sections else 0 # 每个切片之间用\n\n分隔
            remaining = (
                DocumentSubjectConfig.max_chars
                - current_length
                - separator_length
                - len(prefix)
            )
            if remaining <= 0:
                break

            normalized_content = content.strip()
            section = f"{prefix}{normalized_content[:remaining]}"#拼接头部和正文主体
            sections.append(section)
            current_length += separator_length + len(section)
            if len(normalized_content) > remaining:
                break

        if not sections:
            raise ValueError("chunks do not contain usable content")
        return "\n\n".join(sections)  #拼接多个section(切片)内容, 通过\n\n分隔

    def get_document_subject(self, context: str, file_title: str) -> str:
        """调用大模型得到单个主题短语，空响应时回退为文件标题。"""
        llm = init_chat_model(
            model=DocumentSubjectConfig.model,
            model_provider=DocumentSubjectConfig.model_provider,
            api_key=DocumentSubjectConfig.api_key,
            base_url=DocumentSubjectConfig.base_url,
            temperature=DocumentSubjectConfig.temperature,
        )
        messages = [
            {"role": "system", "content": DOCUMENT_SUBJECT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": DOCUMENT_SUBJECT_USER_PROMPT_TEMPLATE.format(
                    file_title=file_title,
                    context=context,
                ),
            },
        ]
        response = llm.invoke(input=messages)
        subject = " ".join(response.content.split())
        subject = subject.strip(" \t\r\n\"'`，,。；;")
        return subject or file_title

    def create_milvus_collection(self):
        """创建文档主题向量集合；已经存在时直接复用。"""
        milvus_client = get_milvus_client()
        collection_name = MilvusConfig.document_subject_collection

        if not milvus_client.has_collection(collection_name):
            schema = milvus_client.create_schema(auto_id=False)
            schema.add_field(
                # 一条主题向量对应一篇文档，直接用稳定 UUID 保证唯一关联。
                field_name="document_id",
                datatype=DataType.VARCHAR,
                max_length=36,
                is_primary=True,
            ).add_field(
                field_name="document_subject",
                datatype=DataType.VARCHAR,
                max_length=100,
            ).add_field(
                field_name="file_title",
                datatype=DataType.VARCHAR,
                max_length=100,
            ).add_field(
                field_name="dense_vector",
                datatype=DataType.FLOAT_VECTOR,
                dim=1024,
            ).add_field(
                field_name="sparse_vector",
                datatype=DataType.SPARSE_FLOAT_VECTOR,
            )

            index_params = milvus_client.prepare_index_params()
            index_params.add_index(
                field_name="dense_vector",
                index_type="IVF_FLAT",
                metric_type="COSINE",
                params={"nlist": 128, "nprobe": 10},
            )
            index_params.add_index(
                field_name="sparse_vector",
                index_type="SPARSE_INVERTED_INDEX",
                metric_type="IP",
                params={
                    "inverted_index_algo": "DAAT_MAXSCORE",
                    "normalize": True,
                    "quantization": "none",
                },
            )
            milvus_client.create_collection(
                collection_name=collection_name,
                schema=schema,
                index_params=index_params,
            )

        return collection_name, milvus_client

    @staticmethod
    def insert_data_backup(
        chunks: list[dict[str, Any]],
        collection_name: str,
        document_id: str,
        file_title: str,
        document_subject: str,
        milvus_client: Any,
    ) -> None:
        """幂等写入主题向量，并把主题回填到每个 Chunk。"""
        milvus_client.load_collection(collection_name=collection_name)
        safe_document_id = document_id.replace("\\", "\\\\").replace(
            "'", "\\'"
        )
        milvus_client.delete(
            collection_name=collection_name,
            filter=f"document_id == '{safe_document_id}'",
        )

        embedding = get_bge_m3_embedding([document_subject])
        milvus_client.insert(
            collection_name=collection_name,
            data={
                "document_id": document_id,
                "document_subject": document_subject,
                "file_title": file_title,
                "dense_vector": embedding["dense"][0],
                "sparse_vector": embedding["sparse"][0],
            },
        )

        for chunk in chunks:
            chunk["document_subject"] = document_subject

    def process(self, state: ImportGraphState) -> dict[str, Any]:
        """执行主题识别、主题向量入库，并把主题回填到全部 Chunk。"""
        chunks, file_title, document_id = self.get_chunks(state)
        context = self.get_chunks_content(chunks)
        document_subject = self.get_document_subject(context, file_title)
        updated_chunks = [dict(chunk) for chunk in chunks]
        collection_name, milvus_client = self.create_milvus_collection()
        self.insert_data_backup(
            updated_chunks,
            collection_name,
            document_id,
            file_title,
            document_subject,
            milvus_client,
        )
        return {
            "document_subject": document_subject,
            "chunks": updated_chunks,
        }
