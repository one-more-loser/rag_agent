from pathlib import Path

from modelscope.hub.snapshot_download import snapshot_download


project_root = Path(__file__).resolve().parents[2]
cache_dir = project_root / "ai_models" / "modelscope_cache" / "models"
cache_dir.mkdir(parents=True, exist_ok=True)

model_dir = snapshot_download("BAAI/bge-m3", cache_dir=str(cache_dir))
print(f"模型已下载到: {model_dir}")
