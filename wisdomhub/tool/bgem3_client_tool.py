from typing import List

from pymilvus.model.hybrid import BGEM3EmbeddingFunction

from wisdomhub.config.config import EmbeddingConfig


bge_m3_model = None


def get_bge_m3_model():
    global bge_m3_model
    if not bge_m3_model:
        bge_m3_model = BGEM3EmbeddingFunction(
            model_name=EmbeddingConfig.bge_m3_path,
            devices=EmbeddingConfig.bge_device,
            use_fp16=EmbeddingConfig.bge_fp16,
        )
    return bge_m3_model


def get_bge_m3_embedding(texts: List[str]):
    '''
    把 embedding 得到的两个向量转换成列表的形式
    '''
    bge_m3_model = get_bge_m3_model()
    embedding = bge_m3_model.encode_documents(texts)
    return {
        "dense": [dense_item.tolist() for dense_item in embedding.get("dense")],
        "sparse": [
            dict(zip(sparse_item.indices.tolist(), sparse_item.data.tolist()))
            for sparse_item in embedding.get("sparse")
        ],
    }
