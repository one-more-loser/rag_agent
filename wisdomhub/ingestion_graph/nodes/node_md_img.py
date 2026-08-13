import base64
import mimetypes
import time
from collections import deque
from pathlib import Path
import re
from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.config.config import Md_Image_Config, VL_Model_Config, MinIoConfig
from langchain.chat_models import init_chat_model
from urllib.parse import quote
from wisdomhub.tool import minIO_client_tool


class NodeMDImg(BaseNode):
    '''
    1. 从state里面读取md_content   通过正则表达式,提取出图片在content中的位置,拿到图片的上下文,然后放入一个列表字典当中
        [{},{}...]
    2. 图片转码,连带上下文一起发送给大模型,这时候就可以把上下文的内容换成摘要,因为模型的线上api是有输入限制的
       所以,需要做一个限制算法,既要保证发送给模型的token不会超过限制,也要保证模型的输出速度
    3.这时候就可以把摘要放入![]image.name 里面的[]中,然后返回 md_content,生成新的md文件,更新md_path,

    '''

    name = "node_md_img"

    def __init__(self):
        super().__init__()
        # 同一个图实例连续导入多篇文档时，共享一分钟内的请求记录。
        self._request_timestamps = deque(maxlen=30)

    def prepare_images_context(self,state):
        md_path_obj = Path(state.get("md_path",""))
        md_content = state.get("md_content","")
        images_content_list = []
        image_pattern = re.compile( r"!\[(?P<alt>[^\]]*)\]\((?P<src>[^)]+)\)")

        for image_index, match in enumerate(image_pattern.finditer(md_content)):
            image_alt = match.group("alt")  # []中的内容
            image_src = match.group("src")  # ()中的内容
            image_src_content = match.group()    # 所有内容
            image_path_obj = md_path_obj.parent/image_src  # 获取image的路径
            if not image_path_obj.is_file():
                raise FileNotFoundError(f"Markdown image does not exist: {image_path_obj}")
            image_name = image_path_obj.name  # 获取image的名称
            image_start = match.start()    # 图片开始的位置
            image_end = match.end()        # 图片结束的位置

            before_image_content = md_content[max(0,image_start-Md_Image_Config.content_length):image_start] # 图片开始之前的内容
            after_image_content = md_content[image_end:min(len(md_content),image_end+Md_Image_Config.content_length)] # 图片结束之后的内容
            image_content = before_image_content + image_src_content + after_image_content

            images_content_list.append({"image_index": image_index,
                                        "image_name": image_name,  # 图片名称
                                        "image_alt":image_alt,
                                        "image_src": image_src,
                                        "image_path_obj":image_path_obj,
                                        "image_start":image_start,
                                        "image_end":image_end,
                                        "before_image_content":before_image_content,
                                        "after_image_content":after_image_content,
                                        "image_content":image_content,
                                        })
        if not images_content_list:
            return None
        file_title = state.get("file_title")
        document_id = state.get("document_id")
        if not file_title:
            raise ValueError("file_title is required for image processing")
        if not document_id:
            raise ValueError("document_id is required for image processing")
        return images_content_list, md_content, md_path_obj, document_id


    def llm_abstract(self,dq ,llm , image_content_dict):
        current_time = time.time()
        while dq and current_time - dq[0] > 60:
            dq.popleft()

        if dq and len(dq) == dq.maxlen:
            wait_time = 60 - (current_time - dq[0])
            if wait_time > 0:
                time.sleep(wait_time)
                current_time = time.time()
                while dq and (current_time - dq[0]) > 60:
                    dq.popleft()

        dq.append(current_time)
        with open(image_content_dict.get("image_path_obj"), "rb") as f:
            image_data = f.read()
            image_base64 = base64.b64encode(image_data).decode("utf-8")

        mime_type = (mimetypes.guess_type(image_content_dict.get("image_name"))[0] or "image/jpeg")
        image_url = (f"data:{mime_type};base64,{image_base64}")

        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            # 这个格式就是base64在使用的时候的规定
                            "url": image_url,
                        },
                    },
                    {"type": "text", "text": f"""
                                                            这是一张图片，图片上文部分为"{image_content_dict.get("before_image_content")}"，
                                                            下文部分为"{image_content_dict.get("after_image_content")}"，
                                                            请用中文简要总结这张图片的摘要,字数在50字以内。"""
                     },
                ],
            },
        ]

        res = llm.invoke(messages)

        # 图片摘要会写入 Markdown 的 []，因此压平换行并移除会破坏语法的方括号。
        return " ".join(res.content.split()).replace("[", "").replace("]", "")

    def images_upload2minio(self,image_content_dict,document_id,minio_client,bucket_name):
        image_name = image_content_dict.get("image_name")
        image_index = image_content_dict.get("image_index")
        # 文档 UUID 隔离同名文档，顺序编号隔离同一文档内的同名图片。
        object_name = f"{document_id}/{image_index:04d}_{image_name}"

        content_type = (mimetypes.guess_type(image_name)[0] or "application/octet-stream")


        minio_client.fput_object(
                bucket_name = bucket_name,
                object_name = object_name,
                content_type=content_type,
                file_path = str(image_content_dict.get("image_path_obj")),
        )
        encoded_object_name = quote(object_name, safe="/")
        image_url = f"http://{MinIoConfig.minio_endpoint}/{bucket_name}/{encoded_object_name}"

        return image_url

    def images_context2abstract(self,images_content_list: list[dict],document_id:str) -> list[dict]:
        '''
        限制算法`  打包上下文内容+图片转换为base64   通过大模型拿到abstract，然后把abstract的内容放入[]中，然后返回md_content
        '''

        llm = init_chat_model(
            model=VL_Model_Config.vl_model,
            api_key=VL_Model_Config.vl_api_key,
            base_url=VL_Model_Config.vl_base_url,
            model_provider=VL_Model_Config.vl_model_provider,
        )
        minio_client = minIO_client_tool.minio_client_init()
        bucket_name = MinIoConfig.minio_bucket_name
        for image_content_dict in images_content_list:
            res_content  = self.llm_abstract(self._request_timestamps,llm,image_content_dict)
            minIO_url = self.images_upload2minio(image_content_dict,document_id,minio_client,bucket_name)
            image_content_dict.update({
                "image_alt" : res_content,
                "image_src" : minIO_url,
            })
        return  images_content_list


    def new_md_content(self,md_content,md_path_obj,images_content_list: list[dict]) -> tuple[str,str]:
        '''
        把摘要 和 minIO 的 url放入![摘要]image_url中，然后更新/插入到 md_content,生成新的md文件,更新md_path,
        '''
        images_content_list = sorted(images_content_list,key=lambda image: image.get("image_start"),reverse=True)

        for image_content_dict in images_content_list:
            image_start = image_content_dict.get("image_start")
            image_end = image_content_dict.get("image_end")
            image_alt = image_content_dict.get("image_alt")
            image_src = image_content_dict.get("image_src")

            new_image_content = (f"![{image_alt}]({image_src})")
            md_content = (md_content[:image_start] + new_image_content + md_content[image_end:])

        new_md_path_obj = md_path_obj.with_name(f"{md_path_obj.stem}_new{md_path_obj.suffix}")
        with open(new_md_path_obj,"w",encoding="utf-8") as file:
            file.write(md_content)

        return str(new_md_path_obj), md_content


    def process(self,state):
        res = self.prepare_images_context(state)
        if res is None:
            return {}
        else:
            images_content_list, md_content, md_path_obj, document_id = res
            images_content_list = self.images_context2abstract(images_content_list, document_id)

            md_path, md_content = self.new_md_content(md_content, md_path_obj, images_content_list)

            return {
                "md_path": md_path,
                "md_content": md_content
            }







