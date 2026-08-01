# 掌柜智库环境安装复盘与复用指南

> 用途：交给下一位 Codex 作为本次会话的交接文档，也可用于给同学重复部署同一套环境。
>
> 原始课程文档：`C:\Users\27997\Desktop\尚硅谷上课内容\11、掌柜智库01\课件\02【掌柜智库】环境准备.md`
>
> 本指南记录的是 2026-07-31 在本机实际验证过的结果。给另一台电脑安装时，不要照抄 IP、网卡名和代理端口，必须先检查实际环境。

## 1. 给下一位 Codex 的交接说明

1. 优先以课程文档为主线，本指南负责补充课程文档没有展开的操作和已踩过的坑。
2. 用户希望一步一步执行，并根据实际输出确认后再继续。不要把“预期输出”说成“截图里已经出现的输出”。
3. 不要默认使用 Computer Use。用户明确要求通过命令和手动界面步骤完成。
4. 涉及 IP、端口、文件位置时，先读取当前机器的真实配置，不要机械复制老师的示例。
5. 安装命令前说明：在哪个目录执行、会改哪些文件、安装到哪里、如何验证。
6. 当前 Python 项目根目录是：`D:\codex_project\rag_agent`。
7. `.env` 可能包含真实 API Key，检查时只报告键名和是否为空，不要输出密钥值。

## 2. 当前已验证状态

### 2.1 Windows、VMware 与 CentOS

| 项目 | 本机实际值 | 状态 |
|---|---:|---|
| VMware 网络模式 | NAT / VMnet8 | 已验证 |
| VMnet8 网段 | `192.168.10.0/24` | 已验证 |
| Windows VMnet8 地址 | `192.168.10.1` | 已验证 |
| VMware NAT 网关 | `192.168.10.2` | 已验证 |
| VMnet8 DHCP 池 | `192.168.10.128-192.168.10.254` | 已验证 |
| CentOS 固定 IP | `192.168.10.100/24` | 已验证 |
| CentOS 网卡 | `ens33` | 已验证 |
| CentOS 主机名 | `centos_7` | 已验证 |
| CentOS 版本 | CentOS Linux 7 Core | 已验证 |
| Linux 内核 | `3.10.0-1160.el7.x86_64` | 已验证 |
| 虚拟磁盘 | 50 GiB | 已验证 |
| 登录用户 | `root` | 已验证 |
| firewalld | stopped + disabled | 已验证 |

### 2.2 Docker 与中间件

| 组件 | 版本/地址 | 状态 |
|---|---|---|
| Docker Engine | `26.1.4` | 已安装并运行 |
| Docker Compose | `v2.27.1` | 已安装 |
| Docker 开机自启 | enabled | 已验证 |
| Docker Hub 拉取 | `hello-world` | 已验证 |
| MinIO | `RELEASE.2024-12-18T13-15-44Z` | 已运行 |
| MinIO API | `192.168.10.100:9000` | 已验证 |
| MinIO Console | `http://192.168.10.100:9001` | 已验证 |
| Milvus | `v2.5.5` | 已运行 |
| Milvus API | `192.168.10.100:19530` | 已部署 |
| Attu | `v2.5.10` | 已运行 |
| Attu UI | `http://192.168.10.100:7000` | 已验证 |
| MongoDB | 课程 `mongo:latest` | 已运行并通过 `mongosh` 验证 |
| MongoDB | `mongodb://192.168.10.100:27017` | 已部署 |

### 2.3 Python 项目

| 项目 | 当前状态 |
|---|---|
| 项目根目录 | `D:\codex_project\rag_agent` |
| Python | CPython 3.11 |
| 虚拟环境 | `D:\codex_project\rag_agent\.venv` |
| `pyproject.toml` | 已生成 |
| `uv.lock` | 已生成 |
| `.env` | 已生成，`OPENAI_API_KEY` 当前为空 |
| `.env.example` | 已生成 |
| `.gitignore` | 已生成 |
| `python-dotenv` | `1.2.2`，已安装 |
| 文档第 4 章其余依赖 | 尚未确认安装 |

当前 `pyproject.toml` 只确认包含：

```toml
dependencies = [
    "python-dotenv>=1.2.2",
]
```

## 3. 每台电脑安装前必须重新确认的参数

不要先写 CentOS 固定 IP。先在 Windows 宿主机确认 VMnet8：

```powershell
Get-NetAdapter | Where-Object {
    $_.Name -match 'VMnet8' -or $_.InterfaceDescription -match 'VMnet8'
}

Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
    $_.InterfaceAlias -match 'VMnet8'
}
```

也可以打开 VMware 的“编辑 -> 虚拟网络编辑器”，查看：

- VMnet8 子网地址；
- 子网掩码；
- NAT 网关；
- DHCP 地址池。

为每台机器填写一份参数表：

```text
VMNET8_SUBNET=
WINDOWS_VMNET8_IP=
VMWARE_NAT_GATEWAY=
VMNET8_DHCP_RANGE=
CENTOS_STATIC_IP=
CENTOS_INTERFACE=
CLASH_MIXED_PORT=
```

本机示例：

```text
VMNET8_SUBNET=192.168.10.0/24
WINDOWS_VMNET8_IP=192.168.10.1
VMWARE_NAT_GATEWAY=192.168.10.2
VMNET8_DHCP_RANGE=192.168.10.128-192.168.10.254
CENTOS_STATIC_IP=192.168.10.100
CENTOS_INTERFACE=ens33
CLASH_MIXED_PORT=7890
```

### IP 选择规则

以 `192.168.10.0/24` 为例：

```text
192 . 168 . 10 . 100
 第1   第2   第3   第4段
```

- 第三段 `10` 是 VMnet8 网段的一部分，不能在只修改 CentOS 的情况下改成 `111`。
- 第四段才是当前 `/24` 网段内的主机号。
- 避开 `.0`（网络地址）、`.255`（广播地址）、`.1`（Windows VMnet8）、`.2`（NAT 网关）。
- 避开 DHCP 池和已经被其他虚拟机使用的地址。
- 本机选择 `.100`，因为 DHCP 池从 `.128` 开始，冲突概率较低。
- 如果一定要使用 `192.168.111.100`，必须先把整个 VMnet8 改成 `192.168.111.0/24`，并同步修改网关、DNS和所有虚拟机。

## 4. CentOS 安装阶段

### 4.1 PXE 启动报错

曾出现：

```text
Network boot from Intel E1000
PXE-EA0: Network boot canceled by keystroke
PXE-M0F: Exiting Intel PXE ROM
```

含义不是 CentOS 网络配置错误，而是虚拟机没有找到可启动硬盘或 ISO，最后退回到 PXE 网络启动。

处理：

1. 关闭虚拟机。
2. VMware -> 虚拟机设置 -> CD/DVD。
3. 选择 CentOS 7 ISO。
4. 勾选“已连接”和“启动时连接”。
5. 确认虚拟硬盘 `.vmdk` 存在。

### 4.2 安装目标与用户

- 安装目标中选中 50 GiB 虚拟硬盘。
- 使用“自动配置分区”。
- 课程环境只要求设置 ROOT 密码，不要求创建普通用户。
- 登录名是小写 `root`。
- 输入密码时控制台不显示字符或星号，这是正常的。

### 4.3 GRUB 启动菜单

选择第一项正常内核：

```text
CentOS Linux (3.10.0-1160.el7.x86_64) 7 (Core)
```

不要选择包含 `rescue` 的救援模式，除非系统损坏或需要重置密码。

## 5. 网络配置：最容易踩坑的部分

### 5.1 初次查看

```bash
ip a
```

如果 `ens33` 下面只有 `link/ether`，没有 `inet`，说明网卡存在但没有 IPv4 地址。

### 5.2 为什么不能一开始就用 Xshell

Xshell 必须先知道 CentOS 的 IPv4 地址。没有 IP 时无法建立 SSH 连接。

最省事的引导方案：先用 DHCP 临时联网，只需要：

```ini
BOOTPROTO=dhcp
ONBOOT=yes
```

修改文件：

```bash
vi /etc/sysconfig/network-scripts/ifcfg-ens33
```

然后：

```bash
systemctl restart network
ip -4 addr show ens33
```

本机曾临时获得：

```text
192.168.10.129/24
```

随后使用这个临时 IP 连接 Xshell，在 Xshell 中复制粘贴固定 IP 配置。

### 5.3 固定 IP 配置

保留原文件中的 `TYPE`、`NAME`、`UUID`、`DEVICE` 等字段，修改或增加：

```ini
BOOTPROTO=none
ONBOOT=yes
IPADDR=192.168.10.100
GATEWAY=192.168.10.2
NETMASK=255.255.255.0
DNS1=192.168.10.2
DNS2=8.8.8.8
DNS3=114.114.114.114
```

应用：

```bash
systemctl restart network
```

该命令会让当前 Xshell 连接断开，这是正常现象。将 Xshell 会话地址改为新的固定 IP 后重新连接。

验证：

```bash
ip -4 addr show ens33
```

预期：

```text
inet 192.168.10.100/24
valid_lft forever preferred_lft forever
```

### 5.4 vi 编辑失败的典型证据

原配置文件是 15 行。曾在保存后仍看到：

```text
"ifcfg-ens33" 15L, ... written
```

这表示新配置行并没有真正加入。常见原因：

- 没有按 `i` 进入 `-- INSERT --`；
- 误按 `Ctrl+V` 进入 `VISUAL BLOCK`；
- 只保存了原文件；
- 修改了 `BOOTPROTO=none`，却没有写入 `IPADDR/GATEWAY`，导致 `network.service` 启动失败。

发现异常时先看真实文件，不要反复重启：

```bash
cat /etc/sysconfig/network-scripts/ifcfg-ens33
systemctl status network.service -l --no-pager
```

### 5.5 拼写错误

曾误输：

```text
systemctl restart networkl
```

因多了一个字母 `l`，出现：

```text
Unit not found
```

正确命令：

```bash
systemctl restart network
```

## 6. 主机名和防火墙

课程示例主机名是 `kb`，本机最终使用 `centos_7`：

```bash
hostnamectl set-hostname centos_7
hostname
```

关闭课程实验环境防火墙：

```bash
systemctl stop firewalld
systemctl disable firewalld
systemctl status firewalld
systemctl is-enabled firewalld
```

预期：

```text
Active: inactive (dead)
disabled
```

只建议在隔离的课程虚拟机中关闭防火墙；生产服务器应配置最小端口放行。

## 7. 配置 yum 源并安装 Docker

### 7.1 课程资料路径

CentOS repo 文件：

```text
C:\Users\27997\Desktop\尚硅谷上课内容\11、掌柜智库01\资料\01-CentOS\CentOS-Base.repo
```

备份服务器原文件：

```bash
mv /etc/yum.repos.d/CentOS-Base.repo \
   /etc/yum.repos.d/CentOS-Base.repo.backup
```

使用 Xftp 把课程文件上传为：

```text
/etc/yum.repos.d/CentOS-Base.repo
```

更新缓存：

```bash
yum clean all
yum makecache
yum -y update
```

安装工具：

```bash
yum install -y lrzsz vim wget yum-utils
```

### 7.2 按课程文档添加 Docker 软件源

```bash
yum-config-manager --add-repo \
  http://mirrors.aliyun.com/docker-ce/linux/centos/docker-ce.repo
```

安装：

```bash
yum install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
```

启动并设置开机自启：

```bash
systemctl start docker
systemctl enable docker
```

验证：

```bash
docker -v
docker compose version
systemctl status docker
```

本机实际结果：

```text
Docker version 26.1.4
Docker Compose version v2.27.1
Active: active (running)
```

## 8. Docker 镜像代理：SSH 反向隧道

### 8.1 为什么选择反向隧道

课程文档在 1.3.4 引用了“利用 ssh 反向隧道进行镜像加速”。

它比开放 Clash 局域网代理更适合课程环境：

- 不需要把 Clash 端口开放给局域网；
- 不需要修改 Windows 防火墙；
- Clash 继续只监听 Windows 的 `127.0.0.1:7890`。

代价：Xshell 断开后隧道消失。执行 `docker pull` 时必须保持 Xshell 会话连接。

### 8.2 不要误开 Sub-Store 的开关

Clash Party 的 Sub-Store 区域也有“允许局域网访问”，但它只控制局域网访问 Sub-Store，不是 Docker 所需的代理入口。

本机实际使用 Clash Party 的混合端口：

```text
127.0.0.1:7890
```

本机还曾同时运行 FlClash。重复部署时最好只保留一个代理客户端，避免端口和内核混淆。

### 8.3 Xshell 隧道字段

Xshell 会话属性 -> 连接 -> SSH -> 隧道 -> 添加：

```text
类型：Remote（远程端口转移）
源主机：127.0.0.1
侦听端口：7890
目标主机：127.0.0.1
目标端口：7890
说明：docker-clash
```

如果有“仅接受本地连接”，保持勾选。保存后断开并重新连接 Xshell。

链路：

```text
CentOS 127.0.0.1:7890
  -> Xshell SSH 反向隧道
  -> Windows 127.0.0.1:7890
  -> Clash Party
```

验证远端端口：

```bash
ss -lntp | grep 7890
```

验证 Docker Registry：

```bash
curl -I -x http://127.0.0.1:7890 \
  https://registry-1.docker.io/v2/
```

返回 `401 Unauthorized` 反而表示已经到达 Docker Registry，只是该接口要求认证。

注意：`ping` 不使用 HTTP 代理，不能用 `ping google.com` 判断此代理是否成功。

### 8.4 Docker 守护进程代理

终端中的代理变量不会自动传给 Docker 守护进程，必须给 systemd 服务单独配置。

```bash
mkdir -p /etc/systemd/system/docker.service.d
vi /etc/systemd/system/docker.service.d/http-proxy.conf
```

内容：

```ini
[Service]
Environment="HTTP_PROXY=http://127.0.0.1:7890"
Environment="HTTPS_PROXY=http://127.0.0.1:7890"
Environment="NO_PROXY=localhost,127.0.0.1,::1,192.168.10.0/24"
```

应用：

```bash
systemctl daemon-reload
systemctl restart docker
systemctl show --property=Environment --no-pager docker
```

如果 `systemctl show` 进入分页器，按 `q` 退出。终端过窄时可能看起来像 `NO_PROXY=` 为空，应再检查真实文件：

```bash
cat /etc/systemd/system/docker.service.d/http-proxy.conf
```

最终验证：

```bash
docker pull hello-world
docker run --rm hello-world
```

出现 `Hello from Docker!`，才证明“Docker 安装、守护进程、代理隧道、Docker Hub 拉取、容器运行”整条链路成功。

## 9. 安装 MinIO

课程锁定版本：

```text
quay.io/minio/minio:RELEASE.2024-12-18T13-15-44Z
```

原因：课程文档认为该版本是保留完整社区版 Web UI 管理功能的稳定版本。

固定工作目录，避免不清楚 `$(pwd)` 指向哪里：

```bash
cd /root
pwd
```

启动：

```bash
docker run -d --name minio \
  --restart always \
  -p 9000:9000 \
  -p 9001:9001 \
  -e "MINIO_ROOT_USER=minioadmin" \
  -e "MINIO_ROOT_PASSWORD=minioadmin" \
  -v "$(pwd)/volumes/minio/data:/data" \
  quay.io/minio/minio:RELEASE.2024-12-18T13-15-44Z server /data \
  --console-address ":9001"
```

数据位置：

```text
/root/volumes/minio/data
```

验证：

```bash
docker ps --filter name=minio
docker logs --tail 50 minio
```

浏览器：

```text
http://192.168.10.100:9001
```

课程默认账号密码：

```text
minioadmin / minioadmin
```

生产环境必须修改，不要照搬默认凭据。

## 10. 安装 Milvus、etcd、Milvus MinIO 和 Attu

课程修改版 Compose：

```text
C:\Users\27997\Desktop\尚硅谷上课内容\11、掌柜智库01\资料\03-镜像\milvus-v2.5.5配合attu-v2.5.10\docker-compose.yml
```

上传为：

```text
/root/docker-compose.yml
```

课程还提供四个 tar 镜像包：

- `attu.tar`
- `milvus-etcd.tar`
- `milvus-minio.tar`
- `milvus.tar`

合计约 2.4 GB。SSH 隧道稳定时可以按文档跳过 tar，直接在线拉取。

启动：

```bash
cd /root
docker compose up -d
```

检查：

```bash
docker compose ps
```

服务和端口：

| 服务 | 容器 | 端口 |
|---|---|---:|
| etcd | `milvus-etcd` | 内部 2379 |
| Milvus 专用 MinIO | `milvus-minio` | 9002 API / 9003 Console |
| Milvus | `milvus-standalone` | 19530 / 9091 |
| Attu | `milvus-attu` | 7000 |

Attu：

```text
http://192.168.10.100:7000
```

进入 Attu 并连接成功，才算 Milvus + Attu 完整验证。

常用命令：

```bash
docker compose stop
docker compose restart
docker compose logs milvus-standalone
```

注意：课程文档中的以下命令会删除 Compose 容器和卷，属于破坏性操作，不要随意执行：

```bash
docker compose down --volumes --remove-orphans
```

## 11. 安装 MongoDB

课程命令：

```bash
docker run -d --name mongo --restart always -p 27017:27017 mongo
```

验证：

```bash
docker ps | grep mongo
docker exec -it mongo mongosh
```

进入后：

```javascript
db.runCommand({ ping: 1 })
```

返回 `ok: 1` 后：

```javascript
quit
```

课程资料中的 `mongo.tar` 被检查为：

```text
RepoTags: mongo:latest
MONGO_MAJOR=8.2
MONGO_VERSION=8.2.6
```

复现时应注意：`mongo:latest` 会随时间变化。若需要与课程完全一致，应加载课程 tar，或明确使用课程对应版本，而不是长期依赖 `latest`。

课程 MongoDB 命令的两个限制：

1. 没有认证，局域网内可直接访问 27017；
2. 没有挂载 `/data/db`，删除容器会丢失容器内数据。

因此它只适用于课程实验环境。

## 12. Python uv 项目

项目根目录：

```text
D:\codex_project\rag_agent
```

当前 `.venv\pyvenv.cfg` 已确认：

```text
implementation = CPython
version_info = 3.11
include-system-site-packages = false
prompt = rag_agent
```

### 12.1 环境配置文件

`.env` 当前包含以下键，真实 API Key 不应写进本指南：

```properties
OPENAI_API_KEY=
MY_KEY=dotenv_val

MINIO_ENDPOINT=192.168.10.100:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin
MINIO_BUCKET_NAME=knowledge-base

MILVUS_URL=http://192.168.10.100:19530
CHUNKS_COLLECTION=kb_chunks
ITEM_NAME_COLLECTION=kb_item_names
MILVUS_METRIC_TYPE=COSINE
MILVUS_MIN_COSINE_SCORE=0.75

MONGO_URL=mongodb://192.168.10.100:27017
MONGO_DB_NAME=kb001
```

`.env.example` 使用相同结构，但必须使用 API Key 占位符。

`.gitignore` 当前包含：

```gitignore
.env
.venv/
__pycache__/
*.pyc
.idea/
```

### 12.2 python-dotenv

已执行：

```powershell
uv add python-dotenv
```

已验证安装：

```text
python-dotenv==1.2.2
```

读取 `.env` 的测试命令：

```powershell
uv run python -c "import os; from dotenv import load_dotenv; load_dotenv(); print(os.getenv('MY_KEY'))"
```

预期：

```text
dotenv_val
```

### 12.3 uv hardlink 警告

曾出现：

```text
Failed to hardlink files; falling back to full copy
```

这不是安装失败。uv 已自动改用复制，只是性能和磁盘占用略有下降。

若希望在 Windows PowerShell 当前会话中关闭警告：

```powershell
$env:UV_LINK_MODE="copy"
```

或者单条命令使用：

```powershell
uv add --link-mode=copy <package>
```

### 12.4 文档第 4 章仍待安装的依赖

截至本指南生成时，`pyproject.toml` 只确认登记了 `python-dotenv`。以下命令尚未通过输出确认：

```powershell
uv add numpy langgraph grandalf fastapi minio langchain-openai langchain langchain-text-splitters pymongo colorlog
```

执行位置：

```text
D:\codex_project\rag_agent
```

安装目标：

```text
D:\codex_project\rag_agent\.venv
```

会修改：

```text
pyproject.toml
uv.lock
```

验证：

```powershell
uv tree
```

## 13. 完整验收清单

### CentOS 网络

```bash
ip -4 addr show ens33
ip route
ping -c 4 baidu.com
```

### 系统服务

```bash
systemctl is-enabled firewalld
systemctl is-active firewalld
systemctl is-enabled docker
systemctl is-active docker
```

### Docker 与代理

```bash
ss -lntp | grep 7890
systemctl show --property=Environment --no-pager docker
docker run --rm hello-world
```

### 容器

```bash
docker ps
docker compose -f /root/docker-compose.yml ps
```

浏览器：

```text
MinIO: http://192.168.10.100:9001
Attu:  http://192.168.10.100:7000
```

MongoDB：

```bash
docker exec -it mongo mongosh
```

```javascript
db.runCommand({ ping: 1 })
```

### Python 项目

```powershell
cd D:\codex_project\rag_agent
uv run python --version
uv tree
uv run python -c "import os; from dotenv import load_dotenv; load_dotenv(); print(os.getenv('MY_KEY'))"
```

## 14. 当前明确未验证的边界

以下内容不能因为“环境已安装”就声称成功：

1. 文档第 4 章全部 Python 依赖尚未从 `pyproject.toml` 确认。
2. `OPENAI_API_KEY` 当前为空，尚未进行真实模型 API 调用。
3. 尚未从 Python 代码实际连接 MinIO、Milvus、MongoDB。
4. 尚未运行掌柜智库应用的端到端流程。
5. SSH 反向隧道依赖 Xshell 会话；断开 Xshell 后，新的国外镜像拉取会失败。
6. CentOS 7 已结束生命周期，只适合复现课程，不建议作为新的生产服务器基础系统。

## 15. 给同学部署时的推荐节奏

不要一次性执行所有命令。按以下检查点推进：

1. VMware 能从 ISO 启动。
2. CentOS 能用 root 登录。
3. `ip a` 能看到临时 DHCP 地址。
4. Xshell 能登录临时地址。
5. 固定 IP 生效，Xshell 能重新连接固定地址。
6. yum 缓存能成功构建。
7. Docker 服务为 `active (running)`。
8. SSH 反向隧道监听 `127.0.0.1:7890`。
9. `docker run --rm hello-world` 成功。
10. MinIO 9001 页面能登录。
11. Attu 7000 页面能连接 Milvus。
12. MongoDB `db.runCommand({ ping: 1 })` 返回成功。
13. uv 环境能读取 `.env`。
14. 最后再安装完整 Python 依赖和运行应用。

每完成一个检查点再继续，可以快速确定错误属于 VMware、Linux 网络、SSH、代理、Docker、容器还是 Python 项目层。

## 16. 参考资料

- 课程主文档：`02【掌柜智库】环境准备.md`
- [Xshell 8 官方手册](https://www.netsarang.com/docs/Xshell8_manual.pdf)
- [Docker 守护进程代理配置](https://docs.docker.com/engine/daemon/proxy/)
- [Docker Engine 安装文档](https://docs.docker.com/engine/install/centos/)
- [Clash Party 覆写文档](https://clashparty.org/docs/guide/override)
- [Mihomo Allow LAN 配置说明](https://github.com/MetaCubeX/Meta-Docs/blob/main/docs/config/general.en.md)

