import os

from dotenv import load_dotenv

load_dotenv()


class Mineru_Config:
    mineru_token = os.getenv("MINERU_TOKEN")
    mineru_base_url = os.getenv("MINERU_BASE_URL")
    request_timeout = float(os.getenv("MINERU_REQUEST_TIMEOUT", "60"))
    poll_timeout = float(os.getenv("MINERU_POLL_TIMEOUT", "900"))
    poll_interval = float(os.getenv("MINERU_POLL_INTERVAL", "2"))


if Mineru_Config.request_timeout <= 0:
    raise ValueError("MINERU_REQUEST_TIMEOUT must be greater than 0")
if Mineru_Config.poll_timeout <= 0:
    raise ValueError("MINERU_POLL_TIMEOUT must be greater than 0")
if Mineru_Config.poll_interval <= 0:
    raise ValueError("MINERU_POLL_INTERVAL must be greater than 0")


class VL_Model_Config:
    vl_api_key = os.getenv("Qwen3_VL_PLUS_API_KEY")
    vl_base_url = os.getenv("Qwen3_VL_PLUS_URL")
    vl_model = "qwen3-vl-plus"
    vl_model_provider = "openai"


class Md_Image_Config:
    content_length = 300


class DocumentSubjectConfig:
    """文档主题识别专用的模型连接参数与上下文预算。"""

    api_key = os.getenv("DOCUMENT_SUBJECT_API_KEY")
    base_url = os.getenv("DOCUMENT_SUBJECT_BASE_URL") or None
    model_provider = os.getenv("DOCUMENT_SUBJECT_MODEL_PROVIDER", "openai")
    model = os.getenv("DOCUMENT_SUBJECT_MODEL", "gpt-5.6-terra")
    temperature = float(os.getenv("DOCUMENT_SUBJECT_TEMPERATURE", "0"))
    max_chunks = int(os.getenv("DOCUMENT_SUBJECT_MAX_CHUNKS", "10"))
    max_chars = int(os.getenv("DOCUMENT_SUBJECT_MAX_CHARS", "10000"))


if DocumentSubjectConfig.max_chunks <= 0:
    raise ValueError("DOCUMENT_SUBJECT_MAX_CHUNKS must be greater than 0")
if DocumentSubjectConfig.max_chars <= 0:
    raise ValueError("DOCUMENT_SUBJECT_MAX_CHARS must be greater than 0")


class EmbeddingConfig:
    bge_m3_path = os.getenv("BGE_M3_PATH")
    bge_m3 = os.getenv("BGE_M3")
    bge_device = os.getenv("BGE_DEVICE")
    bge_fp16 = os.getenv("BGE_FP16") in ("True", "1")


class MilvusConfig:
    milvus_url = os.getenv("MILVUS_URL")
    chunks_collection = os.getenv("CHUNKS_COLLECTION")
    document_subject_collection = os.getenv("DOCUMENT_SUBJECT_COLLECTION")


class BGEModelConfig:
    """BGE Tokenizer、Embedding 模板和文档切分预算配置。

    ``model_max_tokens`` 是本项目选择的单次 Embedding 输入上限，可以低于模型
    理论上限。切分节点只使用派生后的正文 hard/target，不感知模型名称或模板。
    """

    model_name = os.getenv("BGE_MODEL_NAME", "BAAI/bge-m3")
    tokenizer_name_or_path = os.getenv(
        "BGE_TOKENIZER_NAME_OR_PATH",
        model_name,
    )
    tokenizer_local_files_only = (
        os.getenv("BGE_TOKENIZER_LOCAL_FILES_ONLY", "false").lower() == "true"
    )

    # 项目级输入上限及模板；真实 document_subject/title_path 由后续节点填充。
    model_max_tokens = int(os.getenv("BGE_MODEL_MAX_TOKENS", "1024"))
    embedding_template = os.getenv(
        "BGE_EMBEDDING_TEMPLATE",
        "document_subject: {document_subject}\ntitle_path: {title_path}\n"
        "chunk_type: {chunk_type}\ncontent: {content}",
    )

    # 为模板、文档名、标题链、特殊 Token 和估算误差预留空间。
    chunk_prefix_reserved_tokens = int(
        os.getenv("BGE_CHUNK_PREFIX_RESERVED_TOKENS", "128")
    )
    chunk_safety_margin = int(os.getenv("BGE_CHUNK_SAFETY_MARGIN", "64"))
    chunk_target_ratio = float(os.getenv("BGE_CHUNK_TARGET_RATIO", "0.6"))

    hard_chunk_tokens = (
        model_max_tokens - chunk_prefix_reserved_tokens - chunk_safety_margin
    )
    target_chunk_tokens = int(hard_chunk_tokens * chunk_target_ratio)


if BGEModelConfig.model_max_tokens <= 0:
    raise ValueError("BGE_MODEL_MAX_TOKENS must be greater than 0")
if BGEModelConfig.chunk_prefix_reserved_tokens < 0:
    raise ValueError("BGE_CHUNK_PREFIX_RESERVED_TOKENS cannot be negative")
if BGEModelConfig.chunk_safety_margin < 0:
    raise ValueError("BGE_CHUNK_SAFETY_MARGIN cannot be negative")
if BGEModelConfig.hard_chunk_tokens <= 0:
    raise ValueError("BGE Chunk reservations leave no room for Chunk content")
if not 0 < BGEModelConfig.chunk_target_ratio <= 1:
    raise ValueError("BGE_CHUNK_TARGET_RATIO must be between 0 and 1")
if BGEModelConfig.target_chunk_tokens <= 0:
    raise ValueError("Derived target_chunk_tokens must be greater than 0")


class MinIoConfig:
    minio_endpoint = os.getenv("MINIO_ENDPOINT")
    minio_access_key = os.getenv("MINIO_ACCESS_KEY")
    minio_secret_key = os.getenv("MINIO_SECRET_KEY")
    minio_bucket_name = os.getenv("MINIO_BUCKET_NAME")
    minio_img_dir = os.getenv("MINIO_IMG_DIR")

class MongoConfig:
    mongo_url = os.getenv("MONGO_URL")
    mongo_db_name = os.getenv("MONGO_DB_NAME")
