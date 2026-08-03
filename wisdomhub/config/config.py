import os
from dotenv import load_dotenv
load_dotenv()

class Mineru_Config:
    mineru_token = os.getenv("MINERU_TOKEN")
    mineru_base_url = os.getenv("MINERU_BASE_URL")



class VL_Model_Config:
    vl_api_key = os.getenv("Qwen3_VL_PLUS_API_KEY")
    vl_base_url = os.getenv("Qwen3_VL_PLUS_URL")
    vl_model = 'qwen3-vl-plus'
    vl_model_provider = 'openai'

class Md_Image_Config:
    content_length = 300
