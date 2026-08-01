# MinerU 浏览器下载包装服务

这个服务位于浏览器和 `mineru-api` 之间：

1. 浏览器将 PDF 上传到包装服务；
2. 包装服务使用 `response_format_zip=true` 提交 MinerU 异步任务；
3. 浏览器轮询任务状态；
4. 任务完成后，包装服务缓存真实 ZIP，并用正确的下载响应头返回；
5. 对于以前以默认参数提交、只返回 JSON 的旧任务，服务会把其中的 `md_content` 自动打包成 ZIP。

## 一、上传到 AutoDL

把整个 `mineru_wrapper` 文件夹上传到：

```text
/root/autodl-tmp/mineru-wrapper
```

然后进入终端：

```bash
cd /root/autodl-tmp/mineru-wrapper

uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt \
  -i https://mirrors.aliyun.com/pypi/simple

cp .env.example .env
```

编辑 `.env`，必须把 `WRAPPER_PASSWORD` 换成长随机密码。随后加载配置：

```bash
set -a
source .env
set +a
mkdir -p "$DOWNLOAD_DIR"
```

## 二、先前台验证

保留当前运行在 `127.0.0.1:6006` 的 MinerU 服务，然后启动包装服务：

```bash
.venv/bin/uvicorn app:app --host 0.0.0.0 --port 8448 --workers 1
```

另开一个终端验证：

```bash
curl http://127.0.0.1:8448/health
```

健康检查成功后，在 AutoDL 控制台新增公网映射：

```text
公网端口 -> 容器端口 8448
```

建议让公网只访问包装服务，不再把 MinerU 的 6006 端口直接暴露出去。打开包装服务公网根地址，浏览器会弹出 HTTP Basic 登录框，然后显示上传页面。

## 三、验证旧任务下载

当前旧任务也可以通过包装服务下载：

```text
https://包装服务公网地址/download/f8437e69-fcd2-4b1d-88ba-f6862ca49b20
```

包装服务会识别该任务返回的是 JSON，并把 `book1.md` 和 `manifest.json` 放入一个真正的 ZIP。

旧任务在 MinerU 的保留期限过后会变成 404，所以应尽快完成第一次下载。包装服务第一次生成 ZIP 后，会把它保存到：

```text
/root/autodl-tmp/mineru-downloads/<task_id>.zip
```

默认保留 72 小时，可通过 `DOWNLOAD_RETENTION_HOURS` 修改。

## 四、后台运行

先用 `screen` 验证：

```bash
screen -S mineru-wrapper
cd /root/autodl-tmp/mineru-wrapper
set -a
source .env
set +a
.venv/bin/uvicorn app:app --host 0.0.0.0 --port 8448 --workers 1
```

按 `Ctrl+A`、再按 `D` 脱离。查看服务：

```bash
screen -r mineru-wrapper
```

`screen` 不是开机自启方案。功能验证完成后，再把 MinerU 主服务和包装服务一起交给 AutoDL 已有的 Supervisor 管理。

## 五、接口

- `GET /`：浏览器上传页面
- `POST /upload`：提交 PDF
- `GET /status/{task_id}`：查询状态
- `GET /download/{task_id}`：下载真实 ZIP
- `GET /health`：检查包装服务和 MinerU 上游状态

## 注意事项

- 公网部署不要清空 `WRAPPER_USERNAME` 和 `WRAPPER_PASSWORD`，否则任何人都能消耗你的 GPU。
- 当前设置只接受 PDF，单文件默认最大 500MB。
- 包装服务使用一个 Uvicorn worker 即可；真正的解析并发由 MinerU 管理。
- MinerU 任务状态只保存在运行进程中，重启 MinerU 后未缓存的任务链接会失效。
- 生产环境还应增加 HTTPS、上传审计、磁盘配额和定时备份策略。

