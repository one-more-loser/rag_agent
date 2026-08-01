from __future__ import annotations

import json
import os
import re
import secrets
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

import requests
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials


MINERU_API_URL = os.getenv("MINERU_API_URL", "http://127.0.0.1:6006").rstrip("/")
DOWNLOAD_DIR = Path(
    os.getenv("DOWNLOAD_DIR", "/root/autodl-tmp/mineru-downloads")
).resolve()
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "500"))
DOWNLOAD_RETENTION_HOURS = int(os.getenv("DOWNLOAD_RETENTION_HOURS", "72"))
WRAPPER_USERNAME = os.getenv("WRAPPER_USERNAME", "")
WRAPPER_PASSWORD = os.getenv("WRAPPER_PASSWORD", "")

ALLOWED_BACKENDS = {"hybrid-engine", "vlm-engine", "pipeline"}
ALLOWED_EFFORTS = {"medium", "high"}
TASK_ID_PATTERN = re.compile(r"^[0-9a-fA-F-]{36}$")
CHUNK_SIZE = 1024 * 1024

DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="MinerU Download Wrapper",
    version="1.0.0",
    description="Submit MinerU tasks and return real browser-downloadable ZIP files.",
)
security = HTTPBasic(auto_error=False)


def require_auth(
    credentials: HTTPBasicCredentials | None = Depends(security),
) -> None:
    """Enable HTTP Basic authentication when both credential env vars are set."""
    if not WRAPPER_USERNAME or not WRAPPER_PASSWORD:
        return
    valid = bool(credentials) and secrets.compare_digest(
        credentials.username.encode("utf-8"), WRAPPER_USERNAME.encode("utf-8")
    ) and secrets.compare_digest(
        credentials.password.encode("utf-8"), WRAPPER_PASSWORD.encode("utf-8")
    )
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Basic"},
        )


def validate_task_id(task_id: str) -> str:
    if not TASK_ID_PATTERN.fullmatch(task_id):
        raise HTTPException(status_code=400, detail="Invalid task ID")
    try:
        return str(uuid.UUID(task_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid task ID") from exc


def safe_stem(value: str, fallback: str) -> str:
    value = re.split(r"[\\/]", value)[-1]
    value = Path(value).stem
    value = re.sub(r"[^0-9A-Za-z._\-\u4e00-\u9fff]+", "_", value).strip("._")
    return value[:100] or fallback


def request_upstream(method: str, path: str, **kwargs: Any) -> requests.Response:
    try:
        response = requests.request(
            method,
            f"{MINERU_API_URL}{path}",
            timeout=kwargs.pop("timeout", (10, 300)),
            **kwargs,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"MinerU API unavailable: {exc}") from exc

    if response.status_code >= 400:
        try:
            detail: Any = response.json()
        except ValueError:
            detail = response.text[:1000]
        response.close()
        raise HTTPException(
            status_code=response.status_code,
            detail={"upstream_error": detail},
        )
    return response


def get_task_status(task_id: str) -> dict[str, Any]:
    response = request_upstream("GET", f"/tasks/{task_id}", timeout=(10, 30))
    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="MinerU returned invalid task status") from exc
    finally:
        response.close()


def cleanup_expired_downloads() -> None:
    cutoff = time.time() - DOWNLOAD_RETENTION_HOURS * 3600
    for path in DOWNLOAD_DIR.glob("*.zip"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except FileNotFoundError:
            pass


def write_json_result_zip(payload: dict[str, Any], destination: Path) -> None:
    """Fallback for old tasks submitted without response_format_zip=true."""
    results = payload.get("results")
    if not isinstance(results, dict) or not results:
        raise HTTPException(status_code=502, detail="MinerU JSON contains no results")

    manifest = {
        "backend": payload.get("backend"),
        "version": payload.get("version"),
        "files": list(results.keys()),
    }
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        for index, (name, result) in enumerate(results.items(), start=1):
            if not isinstance(result, dict):
                continue
            stem = safe_stem(str(name), f"result_{index}")
            markdown = result.get("md_content")
            if isinstance(markdown, str):
                archive.writestr(f"{stem}.md", markdown.encode("utf-8"))


def cache_result_zip(task_id: str) -> tuple[Path, str]:
    task = get_task_status(task_id)
    task_status = task.get("status")
    if task_status != "completed":
        if task_status == "failed":
            raise HTTPException(status_code=422, detail=task.get("error") or "Task failed")
        raise HTTPException(
            status_code=409,
            detail={"message": "Task is not completed", "status": task_status},
        )

    names = task.get("file_names") or []
    archive_stem = safe_stem(str(names[0]), task_id) if len(names) == 1 else task_id
    destination = DOWNLOAD_DIR / f"{task_id}.zip"
    if destination.exists() and destination.stat().st_size > 0:
        return destination, f"{archive_stem}.zip"

    temporary = DOWNLOAD_DIR / f".{task_id}.{uuid.uuid4().hex}.part"
    response = request_upstream(
        "GET",
        f"/tasks/{task_id}/result",
        stream=True,
        timeout=(10, 1800),
    )
    try:
        content_type = response.headers.get("Content-Type", "").lower()
        chunks = response.iter_content(CHUNK_SIZE)
        first_chunk = next(chunks, b"")
        is_zip_response = "zip" in content_type or first_chunk.startswith(b"PK")
        if is_zip_response:
            with temporary.open("wb") as output:
                output.write(first_chunk)
                for chunk in chunks:
                    if chunk:
                        output.write(chunk)
        else:
            try:
                body = first_chunk + b"".join(chunk for chunk in chunks if chunk)
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Unexpected MinerU result type: {content_type or 'unknown'}",
                ) from exc
            write_json_result_zip(payload, temporary)

        if not zipfile.is_zipfile(temporary):
            raise HTTPException(status_code=502, detail="MinerU result is not a valid ZIP")
        os.replace(temporary, destination)
    finally:
        response.close()
        temporary.unlink(missing_ok=True)

    return destination, f"{archive_stem}.zip"


@app.get("/health")
def health() -> dict[str, Any]:
    response = request_upstream("GET", "/health", timeout=(5, 15))
    try:
        upstream = response.json()
    except ValueError:
        upstream = {"status": "reachable"}
    finally:
        response.close()
    return {
        "status": "ok",
        "mineru_api_url": MINERU_API_URL,
        "download_dir": str(DOWNLOAD_DIR),
        "upstream": upstream,
    }


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
def upload_page() -> str:
    return """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>MinerU 文档解析</title>
  <style>
    body { max-width: 720px; margin: 48px auto; padding: 0 20px; font-family: system-ui, sans-serif; }
    form { display: grid; gap: 16px; padding: 24px; border: 1px solid #ddd; border-radius: 12px; }
    button { padding: 10px 16px; cursor: pointer; }
    #status { white-space: pre-wrap; margin-top: 20px; }
  </style>
</head>
<body>
  <h1>MinerU 文档解析</h1>
  <form id="upload-form">
    <label>选择 PDF：<input name="file" type="file" accept=".pdf,application/pdf" required></label>
    <label>解析强度：
      <select name="effort"><option value="medium">medium（推荐）</option><option value="high">high</option></select>
    </label>
    <button type="submit">上传并开始解析</button>
  </form>
  <div id="status"></div>
  <script>
    const form = document.getElementById('upload-form');
    const output = document.getElementById('status');
    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

    async function readJson(response) {
      const data = await response.json();
      if (!response.ok) throw new Error(JSON.stringify(data));
      return data;
    }

    form.addEventListener('submit', async event => {
      event.preventDefault();
      output.textContent = '正在上传……';
      try {
        const submitted = await readJson(await fetch('/upload', {method: 'POST', body: new FormData(form)}));
        output.textContent = `任务已提交：${submitted.task_id}`;
        while (true) {
          await wait(3000);
          const current = await readJson(await fetch(submitted.status_url));
          output.textContent = `任务：${submitted.task_id}\n状态：${current.status}`;
          if (current.status === 'completed') {
            output.innerHTML += `<br><a href="${submitted.download_url}">下载 ZIP</a>`;
            break;
          }
          if (current.status === 'failed') throw new Error(current.error || '解析失败');
        }
      } catch (error) {
        output.textContent = `错误：${error.message}`;
      }
    });
  </script>
</body>
</html>"""


@app.post("/upload", dependencies=[Depends(require_auth)])
def upload(
    file: UploadFile = File(...),
    effort: str = Form("medium"),
    backend: str = Form("hybrid-engine"),
) -> dict[str, Any]:
    cleanup_expired_downloads()
    filename = re.split(r"[\\/]", file.filename or "document.pdf")[-1]
    if Path(filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")
    if backend not in ALLOWED_BACKENDS:
        raise HTTPException(status_code=400, detail="Unsupported backend")
    if effort not in ALLOWED_EFFORTS:
        raise HTTPException(status_code=400, detail="Unsupported effort")

    file.file.seek(0, os.SEEK_END)
    file_size = file.file.tell()
    file.file.seek(0)
    if file_size <= 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if file_size > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File exceeds {MAX_UPLOAD_MB} MB")

    response = request_upstream(
        "POST",
        "/tasks",
        files={"files": (filename, file.file, file.content_type or "application/pdf")},
        data={
            "backend": backend,
            "effort": effort,
            "return_md": "true",
            "return_images": "true",
            "response_format_zip": "true",
        },
        timeout=(10, 300),
    )
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="MinerU returned invalid submit response") from exc
    finally:
        response.close()

    task_id = validate_task_id(str(payload.get("task_id", "")))
    return {
        "task_id": task_id,
        "status": payload.get("status", "pending"),
        "queued_ahead": payload.get("queued_ahead"),
        "status_url": f"/status/{task_id}",
        "download_url": f"/download/{task_id}",
    }


@app.get("/status/{task_id}", dependencies=[Depends(require_auth)])
def task_status(task_id: str) -> dict[str, Any]:
    return get_task_status(validate_task_id(task_id))


@app.get("/download/{task_id}", dependencies=[Depends(require_auth)])
def download(task_id: str) -> FileResponse:
    cleanup_expired_downloads()
    task_id = validate_task_id(task_id)
    path, filename = cache_result_zip(task_id)
    return FileResponse(path, media_type="application/zip", filename=filename)
