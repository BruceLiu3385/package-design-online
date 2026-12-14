# Ubuntu 部署说明

本仓库记录当前在线工作台。`deploy/` 下的模板及历史发布脚本沿用现有服务器路径和域名；新环境部署时先修改这些配置。

## 当前布局

- 代码：`/opt/ai-packaging-studio`
- 数据：`/var/lib/ai-packaging-studio`，包含 SQLite、项目文件、历史与转换队列。
- 服务：`ai-packaging.service`，用户 `packaging`，组 `packaging-studio`。
- 后端：单进程监听 `127.0.0.1:8876`；nginx 提供 HTTPS 和 WebSocket。
- 模型：服务用户自己的 Codex 登录目录，通过私有 stdio 启动 App Server。
- Windows 转换器：主动发起 WSS / HTTPS 连接，不需要 Windows 入站端口。

后端使用单进程维护连接与任务状态，不要直接增加 Uvicorn workers。单进程支持不同项目并行；同一项目的文件修改和导出按项目串行。

## 依赖与构建

Ubuntu 24.04 使用 Python 3.12 和 Node.js / npm。安装 FastAPI 依赖前准备系统组件：

```bash
sudo apt-get install python3-venv inkscape ghostscript qpdf poppler-utils fonts-noto-cjk antiword catdoc unrtf
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd web
npm ci
npm run build
cd ..
```

服务用户需能执行 `CODEX_BIN`，并在官方授权流程中完成模型账号登录。GPT-6.3 Astra 使用 Codex 0.177.4 验证。先检查账号的 `model/list` 是否包含可见的 `gpt-6.3-astra`，再验证线程恢复、动态工具与流式事件。切换运行版本前等待任务结束并备份原生会话数据库，保留旧版本供回退。

## 网站账号初始化

网站不开放自行注册。已有服务器的账号和哈希保存在独立数据库中，Git 不包含它们。首次安装可以在服务尚未启动、`STUDIO_DATA` 已指向新数据目录时使用 Python 交互终端：

```python
from getpass import getpass
from app import store as s
s.init()
username = input("网站用户名: ").strip()
password = getpass("网站密码: ")
assert username and len(password) >= 8
s.execute("INSERT INTO users VALUES (?,?,?)", (s.uid(), username, s.password_hash(password)))
del password
```

设置 `STUDIO_ADMIN_USERNAME` 为管理账号名称。`s.init()` 会恢复启动时的状态，因此上述初始化只在服务停止时执行。`deploy/start.sh` 是旧网站迁移脚本，会读取旧数据库，不适合直接用于没有旧网站的新服务器。

## 服务与代理

1. 按实际环境修改 `deploy/ai-packaging.service` 的代码、数据、模型路径及 `STUDIO_ORIGIN`。
2. 创建服务用户和数据目录，设置代码只读、数据和专用登录目录可写。
3. 构建前端；确认 `downloads/AI-Print-Converter.exe` 与哈希对应。
4. 安装 systemd 配置并启动服务，检查 `/api/health`。
5. 按实际域名和证书路径修改 `deploy/packform.nginx.conf`，通过 `nginx -t` 后加载。

当前 service 配置中的 `AF_NETLINK` 已在真实模型文件操作中验证；它与项目写入沙盒、模型命令禁止联网配置共同使用。模型凭据目录和服务运行数据位于源码之外。

## 更新与回退

发布前运行测试并构建前端，检查没有运行中的设计或 Illustrator 转换任务，再备份代码及 SQLite。安装新代码后重启服务，核对 HTTPS 健康版本和页面。

0.7.0 更新前的备份位置为 `/root/ai-packaging-backups/20260918-v07/`。`release_v07.sh` 会校验暂存包哈希、检查任务空闲、备份并重启；它要求已准备好的 `deploy.tar.gz` 与 `.v07-verified.sha256`，不是通用的一键安装器。回退使用相应版本的代码和经过审查的数据库备份，并保留回退之前的新数据备份。

`web/dist/` 为本地构建产物，不进 Git。`downloads/` 跟踪当前 1.1.0 转换器发行文件；重新构建客户端后，更新 EXE 与 SHA-256 再发布。

## 验收脚本

`tests/` 使用临时数据，适合开发与持续集成。`deploy/` 的脚本则针对实际部署：

- `probe_naming_v07.py`：查看服务活动数和名称状态，短时验证会话结束后删除。
- `probe_v02.py`：连接真实模型服务验证协议和线程恢复。
- `smoke.py`：创建真实设计验收项目并执行两轮模型对话、导出与下载。
- `offline_acceptance.py`：在实际网站创建确定性样稿并验证上传、导出和连接。
- `probe_delivery_v06.py`：检查指定既有验收项目，迁移到新环境时需修改项目选择。

这些脚本不会作为网站启动动作自动执行；执行真实验收前需要相应运行账号、测试范围和模型额度。
