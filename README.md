# AI Packaging Studio

通过持续流式对话完成产品包装设计、修改、检查与交付的在线工作台。

当前网页版源码 **0.10.0**，独立 Windows AI 印刷转换器 **1.1.0**。

## 功能

- 服务器模型运行组件更新至 **0.177.4**。包装和生图页面优先使用账号可用的 GPT-6.3 Astra（`gpt-6.3-astra`）。已有可用选择优先，未开放时使用账号推荐型号或首个可用型号。仅展示当前账号实际返回的可见型号。

- 管理员在 `/admin/#storage` 使用“存储与数据清理”。每位使用者的包装和生图项目合并按最近活动排序，保留最近 N 个完整项目（默认 10，范围 1–10000），先预览后确认执行。清除旧项目的对话、工具记录、图片、附件、交付版本、转换缓存和对应原生会话；仅保留累计使用数量，不保留被删除的标题或内容。运行、等待或转换中的使用者会跳过，预览后发生变化的项目也跳过。清理期间暂不能开始新任务或写入项目，进度在后台保存，重新打开页面仍可查看。
- 清理同步回收 24 小时前无所属项目的应用缓存、对应原生线程索引与数据库空闲页，以及 `STUDIO_DATA/storage-backups/` 中含历史内容的数据库备份。账号、授权、密码、配置和代码备份保留；无法安全识别的文件延期处理。不会自动定时清理，未确认执行时不会删除实际历史。

- 管理员在 `/admin/` 创建使用者、指定 GPT 授权账号、停用账号及重置密码。普通使用者只能查看和使用自己的分配。升级沿用现有使用者、项目历史和 GPT 授权。
- 管理员通过独立只读入口查看所有包装与图片项目的完整对话、工具记录和已有文件，支持使用者、类型、标题筛选及分页。有任务运行的使用者不能修改授权分配或停用。
- 每个使用者有独立的运行进程和 Codex home。共享 GPT 授权时，仅共享订阅额度；长效刷新凭据留在授权资源目录，由应用串行刷新并向使用者运行进程提供短期令牌。旧项目只复制所属使用者的会话文件并保持同一 thread 续接。

- 包装页面左下角“图片生成”入口打开独立的 `/images/` 页面。支持文字生图、最多五张 PNG/JPEG/WebP 参考图、比例与背景要求、原图预览与下载、基于已有图片继续修改。
- 点击结果图片打开编辑器：支持画笔选区、位置评论、移除背景、擦除、调整比例、撤销与重做、放大与缩小。选区与评论作为定位引导提交给原生生图工具，编辑结果另存为新图片，原图保留。
- 图片项目使用现有 ChatGPT 订阅运行环境，单次生成一张原图；不调用额外付费 API。图片项目与包装项目分别显示，图片任务不加载包装技能或印刷交付工具。实际像素与图片模型只取可信生图结果，不把创作模型 ID 当成图片后端型号。
- 一个对话框完成产品资料分析、设计方向调整、画稿修改和导出；每轮使用包装设计 Skill。
- 上传任意扩展名附件，单文件最多 50 MB。DOC、Office、PDF、RTF 和文本通过正文读取工具分析；无法解析的格式会说明实际读取限制。
- 每个项目保存独立对话、文件和版本；不同项目可以并行，切换后恢复当前流式状态、工具与输入草稿。
- 新项目从空白对话和草稿开始，只加载通用运行规则、包装设计 Skill 及本项目资料。基础服务关闭共享记忆读取与生成；旧项目仅恢复自己的历史，不会因创建更多项目而合并上下文。
- 每条用户提问显示数据库保存的日期和时间，精确到秒，统一使用北京时间；历史消息缺少时间时明确显示“时间未记录”。
- 左下角登录账号下方显示当前模型对应账号的剩余额度、周期和重置时间，每分钟更新，也可手动刷新；无数据不显示成 0% 或 100%。
- 模型容量错误显示中文说明和原始发生时间；同轮错误合并，区分重试和恢复。最新失败可填入继续要求，确认后发送，保留已有输入草稿。
- 根据实际产品和设计内容自动命名，侧栏和顶部均支持手动改名；手动名称不被后续生成覆盖。
- 模型显示当前账号 `model/list` 返回的真实 ID，完整读取分页并定期刷新；设置中可手动刷新。取消段位与自定义模型别名，未返回的型号不能选择；思考强度可自定义名称，仍禁用 Ultra。
- 图像生成保留订阅内置工具，由基础服务选择具体型号；API 的 GPT Image 2.5 发布不等于订阅接口可手动切换，不自动引入付费 API。
- 管理员通过官方设备授权添加 ChatGPT 账号，可查看额度并切换；设计进行中禁止切换运行账号。
- 输出三份 PDF：CMYK 印刷画稿、尺寸参考和审阅稿。原生 `.ai` 由独立 Windows 转换器调用 Adobe Illustrator 生成、重开验证并回传。
- 右侧交付入口提供最新完整包、单套 PDF + AI 和单独 AI；较晚回传的 AI 会自动加入对应版本的下载包。

## 目录

| 路径 | 内容 |
| --- | --- |
| `app/` | FastAPI、SQLite 状态、模型协议、附件读取、印刷导出、转换队列 |
| `web/` | Vue 3 / Vite 流式对话界面 |
| `skills/packaging-design/` | 包装设计与交付规则 |
| `windows-converter/` | 独立 WinForms / Illustrator 转换器源码与构建脚本 |
| `downloads/` | 当前发布的转换器 EXE 和 SHA-256，用于网页下载 |
| `tests/` | 后端测试及有来源说明的文档测试样本 |
| `deploy/` | 当前 Ubuntu 部署的 systemd、nginx 和历次发布/验收脚本 |
| `docs/` | 部署说明、更新记录与 0.7 验收记录 |

## 本地开发

后端使用 Python 3.12，前端使用 Node.js / npm。印刷与文档读取依赖 Ubuntu 的 Inkscape、Ghostscript、qpdf、Poppler、Noto CJK 字体、antiword、catdoc 和 unrtf；依赖安装见 [部署说明](docs/DEPLOYMENT.md)。

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cd web
npm ci
npm run build
cd ..
```

通过环境变量配置后端；程序不会自动读取 `.env`：

```bash
export STUDIO_DATA="$PWD/data"
export STUDIO_ORIGIN="http://127.0.0.1:8876"
export STUDIO_SECURE_COOKIE=0
export CODEX_BIN="/absolute/path/to/codex"
export CODEX_HOME="/absolute/path/to/service-codex-home"
export STUDIO_ADMIN_USERNAME="admin"
uvicorn app.main:app --host 127.0.0.1 --port 8876
```

`CODEX_HOME` 由服务使用者在官方登录流程中授权。网站账号和模型账号分别管理；新部署的网站账号初始化见部署说明。生产 HTTPS 使用 `STUDIO_SECURE_COOKIE=1`。

前端热更新运行 `npm run dev`；Vite 代理 `/api` 到 `127.0.0.1:8876`，此时后端 `STUDIO_ORIGIN` 应与浏览器访问的开发地址一致。生产模式由 FastAPI 提供 `web/dist`。

## 转换器构建

Windows 安装 .NET Framework 4.8 和 Adobe Illustrator 后：

```powershell
powershell -ExecutionPolicy Bypass -File windows-converter/build.ps1
```

产物为 `windows-converter/build/AI-Print-Converter.exe`。发布时更新 `downloads/AI-Print-Converter.exe` 及其哈希。当前仓库附带的 1.1.0 EXE 不包含设备配对信息。

使用步骤和协议见 [转换器说明](windows-converter/README.md)。这是线上服务专用的转换客户端，原来的独立 Windows 包装设计桌面应用不属于此仓库。

## 测试与已验证版本

```bash
python -m unittest discover -s tests -v
cd web
npm test
npm run build
```

运行后端测试前，请先安装下文部署说明列出的依赖。完整后端测试需要上述文档与印刷依赖；测试使用临时隔离数据，普通单元测试不调用真实模型。线上 `deploy/smoke.py` 等验收脚本会调用实际服务，行为见部署说明。

## 文件与印刷契约

每项目 `project.json` 记录名称、展开尺寸、出血与 DPI；主稿为 `design/artwork.svg`，以毫米定义含出血的完整画布。图片嵌入，输出文字转曲；刀模、折线和尺寸标注使用独立技术图层。`source/` 保留参考资料，`history/` 保存快照，`output/<版本>/` 保存独立导出批次。

原生 AI 来自 Illustrator 实际保存与重开校验，不是修改 PDF 的扩展名。PDF 导入后的矢量对象可编辑，但不保证恢复原作者图层或活字；SVG 编辑源稿随包保留。当前交付状态为印刷候选，不包含完整 PDF/X 认证、总墨量、叠印、条码可读性和工厂签样检查。

用户上传文件、设计交付物、数据库、密码、设备凭证与 Codex 登录目录均保存在运行环境，不纳入 Git。DOC 测试样本的来源及授权文件位于 `tests/fixtures/`。
