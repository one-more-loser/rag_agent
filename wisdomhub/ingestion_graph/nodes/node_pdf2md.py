
from pathlib import Path
import io

from wisdomhub.config.config import Mineru_Config
from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.tool.logger import logger


class NodePDF2MD(BaseNode):

    name = 'PDF2MD'

    def check_file_path(self,state) -> tuple:
        # 同样的,防御性编程
        pdf_path = state.get('pdf_path','')
        pdf_path_obj = Path(pdf_path)
        if not pdf_path_obj.exists():
            logger.error(f'{pdf_path} does not exist')
            raise ValueError(f'{pdf_path} does not exist')

        root_path = state.get('local_dir','')
        root_path_obj = Path(root_path)
        if not root_path_obj.exists():
            logger.error(f'{root_path} does not exist')
            raise ValueError(f'{root_path} does not exist')

        return  pdf_path_obj , root_path_obj

    def send_request(self,pdf_path_obj) -> str:
        import requests
        token = Mineru_Config.mineru_token
        url  = f'{Mineru_Config.mineru_base_url}/file-urls/batch'
        header = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}"
        }
        data = {
            "files": [
                {"name": f"{str(pdf_path_obj.name)}", "data_id": "abcd"}
            ],
            "model_version": "vlm"
        }
        file_path = [f"{str(pdf_path_obj)}"]

        response = requests.post(url, headers=header, json=data)
        if response.status_code != 200:
            logger.error(f'{response.status_code} response is not correct')
            raise ValueError(f'{response.status_code} response is not correct')
        result = response.json()
        if result["code"] != 0:
            logger.error(f'{result["code"]} data is not correct')
            raise ValueError(f'{result["code"]} data is not correct')
        batch_id = result["data"]["batch_id"]
        logger.info(f'{batch_id} is created')
        # 这里只上传了一个文件,所以不用考虑批量的问题

        # 如果是上传多个文件,那么需要考虑批量的问题
        # 批量代码如下
        urls = result["data"]["file_urls"]
        for i in range(0, len(urls)):
            with open(file_path[i], 'rb') as f:
                res_upload = requests.put(urls[i], data=f)
                if res_upload.status_code == 200:
                    logger.info(f"{urls[i]}上传成功")
                else:
                    logger.error(f"{urls[i]}上传失败")

        return batch_id

    def get_download_url(self,batch_id) -> str:
        import requests
        import time

        token = Mineru_Config.mineru_token
        url = f"{Mineru_Config.mineru_base_url}/extract-results/batch/{batch_id}"
        header = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}"
        }

        # 轮询查看
        stock_time = 300
        while stock_time > 0:
            start_time = time.time()
            try :
                response = requests.get(url, headers=header)
                if response.status_code != 200:
                    logger.error(f'{response.status_code} no response')
                    raise Exception(f'{response.status_code} no response')
                result = response.json()
                result_code = result["code"]
                if result_code != 0:
                    logger.error(f'{result_code} data is not correct')
                    raise Exception(f'{result_code} data is not correct')
                result_date = result["data"]["extract_result"][0]
                if  result_date["state"] != "done":
                    logger.info('data is not done')
                    raise Exception("data is not done")

                download_url = result_date["full_zip_url"]
                logger.info(f'{download_url} is created')
                return download_url
            except Exception as e:
                end_time = time.time()
                logger.error(f'{e}')
                stock_time = stock_time - (end_time - start_time)
                time.sleep(2)
                continue


    def handle_download_zip(self,download_url,pdf_path_obj,root_path_obj) :
        # 下载
        import requests
        import zipfile
        import shutil
        download_response = requests.get(download_url)
        if download_response.status_code != 200:
            logger.error(f'{download_response.status_code} no response')
            raise Exception(f'{download_response.status_code} no response')
        zip_content = download_response.content
        # 保存 download zip
        # download_path_obj = root_path_obj/"data"/"download"/f"{str(pdf_path_obj.stem)}"
        # if download_path_obj.exists():
        #     shutil.rmtree(download_path_obj)
        # download_path_obj.parent.mkdir(parents=True,exist_ok=True)  # 确保目录存在
        # with open(download_path_obj, 'wb') as f:
        #     f.write(zip_content)
        #
        # # 解压
        # unzip_content = zipfile.ZipFile(download_path_obj)
        # unzip_path_obj = root_path_obj/"data"/"unzip"/f"{str(pdf_path_obj.stem)}"
        # # 清空旧解析目录，并重新建立一个干净的解压目录。
        # if unzip_path_obj.exists():
        #     shutil.rmtree(unzip_path_obj)
        # unzip_path_obj.mkdir(parents=True, exist_ok=True)
        # unzip_content.extractall(unzip_path_obj)

        unzip_path_obj = root_path_obj / "data" / "unzip" / pdf_path_obj.stem

        if unzip_path_obj.exists():
            shutil.rmtree(unzip_path_obj)

        unzip_path_obj.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(io.BytesIO(zip_content)) as unzip_content:
            unzip_content.extractall(unzip_path_obj)

        # rename  full.md
        pdf2md_path_obj = unzip_path_obj/"full.md"
        pdf2md_path_obj = pdf2md_path_obj.rename(unzip_path_obj/ f"{pdf_path_obj.stem}.md")

        with open(pdf2md_path_obj , 'r' , encoding='utf-8') as f:
            md_content = f.read()

        return md_content , pdf2md_path_obj


    def process(self,state):
        # 1. 防御性检查
        pdf_path_obj , root_path_obj = self.check_file_path(state)

        # 2. 发送请求,回去batch_id
        batch_id = self.send_request(pdf_path_obj)

        # 3. 循环轮询 获取 download_url
        download_url = self.get_download_url(batch_id)

        # 4. 下载zip文件  解压  rename  full.md  save to state['md_content']
        md_content ,  pdf2md_path_obj = self.handle_download_zip(download_url,pdf_path_obj,root_path_obj)

        return {
            'md_content': md_content,
            'md_path': str(pdf2md_path_obj)
        }

if __name__ == "__main__":
    init_state = {
        "pdf_path": r"D:\codex_project\rag_agent\data\src\hak180产品安全手册.pdf",
        "local_dir": r"D:\codex_project\rag_agent",
    }

    node = NodePDF2MD()
    result = node(init_state)

    logger.info(f"Markdown路径：{result['md_path']}")
    logger.info(f"Markdown内容长度：{len(result['md_content'])}")
