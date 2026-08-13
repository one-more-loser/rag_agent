"""调用 MinerU 在线 VLM，把 PDF 转换为本地 Markdown。"""

import io
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

import requests

from wisdomhub.config.config import Mineru_Config
from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState
from wisdomhub.tool.logger import logger


class NodePDF2MD(BaseNode):
    """提交单个 PDF、等待解析完成并保存 MinerU 结果。"""

    name = "PDF2MD"

    @staticmethod
    def check_file_path(state: ImportGraphState) -> tuple[Path, Path, str]:
        """取得 PDF、工作根目录和当前文档 ID。"""
        pdf_path_obj = Path(state.get("pdf_path", ""))
        if not pdf_path_obj.is_file():
            raise ValueError(f"pdf_path does not exist or is not a file: {pdf_path_obj}")

        root_path_obj = Path(state.get("local_dir", ""))
        if not root_path_obj.is_dir():
            raise ValueError(f"local_dir does not exist or is not a directory: {root_path_obj}")

        document_id = state.get("document_id")
        if not isinstance(document_id, str) or not document_id:
            raise ValueError("document_id is required for MinerU parsing")
        return pdf_path_obj, root_path_obj, document_id

    @staticmethod
    def send_request(pdf_path_obj: Path, document_id: str) -> str:
        """申请上传地址、上传 PDF，并返回 MinerU batch_id。"""
        url = f"{Mineru_Config.mineru_base_url}/file-urls/batch"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {Mineru_Config.mineru_token}",
        }
        data = {
            "files": [{"name": pdf_path_obj.name, "data_id": document_id}],
            "model_version": "vlm",
        }

        response = requests.post(
            url,
            headers=headers,
            json=data,
            timeout=Mineru_Config.request_timeout,
        )
        response.raise_for_status()
        result = response.json()
        if result.get("code") != 0:
            raise RuntimeError(
                f"MinerU 创建任务失败: code={result.get('code')}, msg={result.get('msg')}"
            )

        batch_id = result["data"]["batch_id"]
        upload_urls = result["data"]["file_urls"]
        if len(upload_urls) != 1:
            raise RuntimeError("MinerU did not return exactly one upload URL")

        with pdf_path_obj.open("rb") as pdf_file:
            upload_response = requests.put(
                upload_urls[0],
                data=pdf_file,
                timeout=Mineru_Config.request_timeout,
            )
        upload_response.raise_for_status()
        logger.info("MinerU PDF 上传成功，batch_id=%s", batch_id)
        return batch_id

    @staticmethod
    def get_download_url(batch_id: str) -> str:
        """轮询单文件批次；失败立即报错，超时明确抛出 TimeoutError。"""
        url = f"{Mineru_Config.mineru_base_url}/extract-results/batch/{batch_id}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {Mineru_Config.mineru_token}",
        }
        pending_states = {"waiting-file", "pending", "running", "converting"}
        deadline = time.monotonic() + Mineru_Config.poll_timeout
        last_request_error: Exception | None = None

        while time.monotonic() < deadline:
            try:
                response = requests.get(
                    url,
                    headers=headers,
                    timeout=Mineru_Config.request_timeout,
                )
                response.raise_for_status()
            except requests.HTTPError as exc:
                raise RuntimeError(
                    f"MinerU 状态查询 HTTP 失败: {exc.response.status_code}"
                ) from exc
            except (requests.ConnectionError, requests.Timeout) as exc:
                # 短暂网络波动可在总轮询时限内重试；最终仍会给出明确超时异常。
                last_request_error = exc
                logger.warning("MinerU 状态查询失败，将继续重试: %s", exc)
                time.sleep(Mineru_Config.poll_interval)
                continue

            result = response.json()
            if result.get("code") != 0:
                raise RuntimeError(
                    f"MinerU 查询任务失败: code={result.get('code')}, msg={result.get('msg')}"
                )
            extract_results = result.get("data", {}).get("extract_result", [])
            if len(extract_results) != 1:
                raise RuntimeError("MinerU task result does not contain exactly one file")

            extract_result = extract_results[0]
            state = extract_result.get("state")
            if state == "done":
                download_url = extract_result.get("full_zip_url")
                if not download_url:
                    raise RuntimeError("MinerU completed without full_zip_url")
                return download_url
            if state == "failed":
                raise RuntimeError(
                    f"MinerU 解析失败: {extract_result.get('err_msg') or 'unknown error'}"
                )
            if state not in pending_states:
                raise RuntimeError(f"MinerU returned an unknown task state: {state}")

            logger.info("MinerU 正在处理，batch_id=%s，state=%s", batch_id, state)
            time.sleep(Mineru_Config.poll_interval)

        message = f"MinerU polling timed out after {Mineru_Config.poll_timeout:g} seconds"
        if last_request_error is not None:
            message += f"; last request error: {last_request_error}"
        raise TimeoutError(message)

    @staticmethod
    def handle_download_zip(
        download_url: str,
        pdf_path_obj: Path,
        root_path_obj: Path,
    ) -> tuple[str, Path]:
        """下载结果压缩包，在受控目录解压并返回 Markdown。"""
        response = requests.get(
            download_url,
            timeout=Mineru_Config.request_timeout,
        )
        response.raise_for_status()

        safe_file_stem = pdf_path_obj.stem.strip()
        output_root = (root_path_obj / "data" / "unzip").resolve()
        unzip_path_obj = (output_root / safe_file_stem).resolve()
        # 此目录随后会递归清理，必须保证它正好是 output_root 的直接子目录。
        if unzip_path_obj.parent != output_root:
            raise ValueError("invalid PDF output directory")

        if unzip_path_obj.exists():
            shutil.rmtree(unzip_path_obj)
        unzip_path_obj.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            # MinerU 返回外部 ZIP；禁止成员路径越过当前文档的解压目录。
            for member in archive.infolist():
                member_path = (unzip_path_obj / member.filename).resolve()
                if member_path != unzip_path_obj and unzip_path_obj not in member_path.parents:
                    raise ValueError(f"unsafe path in MinerU ZIP: {member.filename}")
            archive.extractall(unzip_path_obj)

        full_md_path = unzip_path_obj / "full.md"
        if not full_md_path.is_file():
            raise FileNotFoundError("MinerU ZIP does not contain full.md")
        pdf2md_path_obj = full_md_path.rename(unzip_path_obj / f"{safe_file_stem}.md")
        md_content = pdf2md_path_obj.read_text(encoding="utf-8")
        if not md_content.strip():
            raise ValueError("MinerU returned empty Markdown")
        return md_content, pdf2md_path_obj

    def process(self, state: ImportGraphState) -> dict[str, Any]:
        """完成 PDF 到 Markdown 的整个节点流程。"""
        pdf_path_obj, root_path_obj, document_id = self.check_file_path(state)
        batch_id = self.send_request(pdf_path_obj, document_id)
        download_url = self.get_download_url(batch_id)
        md_content, pdf2md_path_obj = self.handle_download_zip(
            download_url,
            pdf_path_obj,
            root_path_obj,
        )
        return {"md_content": md_content, "md_path": str(pdf2md_path_obj)}
