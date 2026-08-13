"""把已经生成混合向量的 Chunk 持久化到 Milvus。"""

from typing import Any

from pymilvus import DataType

from wisdomhub.config.config import MilvusConfig
from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState
from wisdomhub.tool.milvus_client_tool import get_milvus_client


class NodeImportMilvus(BaseNode):
    """创建 Chunk 集合，并按文档执行幂等覆盖写入。"""

    name = "node_import_milvus"

    @staticmethod
    def get_chunks(
        state: ImportGraphState,
    ) -> tuple[list[dict[str, Any]], int, str, str, str]:
        """取得向量化 Chunk 及创建集合、幂等删除所需的文档字段。"""
        chunks = state.get("chunks")
        if not chunks:
            raise ValueError("导入 Milvus 时 chunks 不能为空")

        first_chunk = chunks[0]
        dim = len(first_chunk["dense_vector"])
        document_id = first_chunk["document_id"]
        file_title = state.get("file_title")
        document_subject = state.get("document_subject")
        if not file_title:
            raise ValueError("导入 Milvus 时 file_title 不能为空")
        if not document_subject:
            raise ValueError("导入 Milvus 时 document_subject 不能为空")
        return chunks, dim, document_id, file_title, document_subject

    @staticmethod
    def create_milvus_collection(dim: int):
        """创建同时支持稠密检索和稀疏检索的 Chunk 集合。"""
        milvus_client = get_milvus_client()
        collection_name = MilvusConfig.chunks_collection

        if not milvus_client.has_collection(collection_name):
            schema = milvus_client.create_schema(auto_id=True)

            # 与老师的数据库字段不同：我们的切分节点生成稳定 document_id 和
            # chunk_id，后续可直接定位原文 Chunk，不依赖 Milvus 自增主键。
            schema.add_field(
                field_name="id",
                datatype=DataType.INT64,
                is_primary=True,
            ).add_field(
                field_name="document_id",
                datatype=DataType.VARCHAR,
                max_length=36,
            ).add_field(
                field_name="chunk_id",
                datatype=DataType.VARCHAR,
                max_length=100,
            ).add_field(
                field_name="chunk_index",
                datatype=DataType.INT64,
            ).add_field(
                field_name="section_id",
                datatype=DataType.VARCHAR,
                max_length=100,
            ).add_field(
                field_name="file_title",
                datatype=DataType.VARCHAR,
                max_length=500,
            ).add_field(
                field_name="document_subject",
                datatype=DataType.VARCHAR,
                max_length=100,
            )

            # 与老师单个 title 字段不同：title_path 保存完整标题层级；前后 Chunk
            # 和父章节 Chunk 的引用用于后续扩展上下文，而不只返回孤立切片。
            schema.add_field(
                field_name="title_path",
                datatype=DataType.ARRAY,
                element_type=DataType.VARCHAR,
                max_capacity=32,
                max_length=500,
            ).add_field(
                field_name="prev_chunk_id",
                datatype=DataType.VARCHAR,
                max_length=100,
            ).add_field(
                field_name="next_chunk_id",
                datatype=DataType.VARCHAR,
                max_length=100,
            ).add_field(
                field_name="parent_section_chunk_ids",
                datatype=DataType.ARRAY,
                element_type=DataType.VARCHAR,
                max_capacity=256,
                max_length=100,
            ).add_field(
                field_name="content",
                datatype=DataType.VARCHAR,
                max_length=65535,
            ).add_field(
                field_name="chunk_type",
                datatype=DataType.VARCHAR,
                max_length=30,
            ).add_field(
                field_name="assembly_type",
                datatype=DataType.VARCHAR,
                max_length=30,
            ).add_field(
                field_name="token_count",
                datatype=DataType.INT64,
            ).add_field(
                field_name="group_id",
                datatype=DataType.VARCHAR,
                max_length=100,
            ).add_field(
                field_name="part_index",
                datatype=DataType.INT64,
            ).add_field(
                field_name="part_count",
                datatype=DataType.INT64,
            ).add_field(
                field_name="metadata",
                datatype=DataType.JSON,
            ).add_field(
                field_name="dense_vector",
                datatype=DataType.FLOAT_VECTOR,
                dim=dim,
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
    def insert_data(
        chunks: list[dict[str, Any]],
        collection_name: str,
        document_id: str,
        file_title: str,
        document_subject: str,
        milvus_client: Any,
    ) -> None:
        """删除同一文档的旧 Chunk，再写入本次完整向量化结果。"""
        milvus_client.load_collection(collection_name=collection_name)

        # 与老师按 file_title 删除不同：document_id 是稳定 UUID，同名文件不会
        # 互相覆盖；同一 document_id 再次导入时仍能保证幂等。
        safe_document_id = document_id.replace("\\", "\\\\").replace("'", "\\'")
        milvus_client.delete(
            collection_name=collection_name,
            filter=f"document_id == '{safe_document_id}'",
        )

        data = []
        for chunk in chunks:
            data.append(
                {
                    "document_id": chunk["document_id"],
                    "chunk_id": chunk["chunk_id"],
                    "chunk_index": chunk["chunk_index"],
                    "section_id": chunk["section_id"],
                    "file_title": file_title,
                    "document_subject": document_subject,
                    "title_path": chunk["title_path"],
                    # Milvus VARCHAR 不保存 None；空字符串表示没有前驱、后继或分组。
                    "prev_chunk_id": chunk["prev_chunk_id"] or "",
                    "next_chunk_id": chunk["next_chunk_id"] or "",
                    "parent_section_chunk_ids": chunk["parent_section_chunk_ids"],
                    "content": chunk["content"],
                    "chunk_type": chunk["chunk_type"],
                    "assembly_type": chunk["assembly_type"],
                    "token_count": chunk["token_count"],
                    "group_id": chunk["group_id"] or "",
                    "part_index": chunk["part_index"],
                    "part_count": chunk["part_count"],
                    "metadata": chunk["metadata"],
                    "dense_vector": chunk["dense_vector"],
                    "sparse_vector": chunk["sparse_vector"],
                }
            )

        result = milvus_client.insert(
            collection_name=collection_name,
            data=data,
        )
        inserted_ids = result.get("ids", [])
        if len(inserted_ids) != len(chunks):
            raise RuntimeError(
                "Milvus returned a primary-key count different from the inserted chunks"
            )

        # 老师回填字段名 id；我们保留业务 chunk_id，并把数据库主键明确命名为
        # milvus_id，避免后续代码混淆两种 ID。
        for chunk, milvus_id in zip(chunks, inserted_ids):
            chunk["milvus_id"] = milvus_id

    def process(self, state: ImportGraphState) -> dict[str, Any]:
        """执行 Chunk 集合创建、幂等删除和批量写入。"""
        chunks, dim, document_id, file_title, document_subject = self.get_chunks(state)
        collection_name, milvus_client = self.create_milvus_collection(dim)
        self.insert_data(
            chunks,
            collection_name,
            document_id,
            file_title,
            document_subject,
            milvus_client,
        )

        return {"chunks": chunks}
