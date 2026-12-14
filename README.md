# AI Packaging Studio

通过持续流式对话完成产品包装设计、修改、检查与交付的在线工作台。

当前网页版 **0.7.0**，独立 Windows AI 印刷转换器 **1.1.0**。

## 功能

- 优先使用当前账号可用的 GPT-6.3 Astra（`gpt-6.3-astra`）。已保存且仍可用的个人选择优先。没有该型号时使用账号返回的推荐型号或首个可用型号。
- 一个对话框完成产品资料分析、设计方向调整、画稿修改和导出；每轮使用包装设计 Skill。
- 上传任意扩展名附件，单文件最多 50 MB。DOC、Office、PDF、RTF 和文本通过正文读取工具分析；无法解析的格式会说明实际读取限制。
- 每个项目保存独立对话、文件和版本；不同项目可以并行，切换后恢复当前流式状态、工具与输入草稿。
- 根据实际产品和设计内容自动命名，侧栏和顶部均支持手动改名；手动名称不被后续生成覆盖。
- 模型与思考强度使用可自定义的显示名称，按当前账号实际能力提供选项。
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
node --test src/workspace.test.js src/display.test.js
npm run build
```

0.7.0 在 Ubuntu 通过 **68 项后端测试、7 项前端测试**与生产构建，并通过公网真实模型自动命名和手动名称保护验收。完整后端测试需要上述文档与印刷依赖；测试使用临时隔离数据，普通单元测试不调用真实模型。线上 `deploy/smoke.py` 等验收脚本会调用实际服务，行为见部署说明。

## 文件与印刷契约

每项目 `project.json` 记录名称、展开尺寸、出血与 DPI；主稿为 `design/artwork.svg`，以毫米定义含出血的完整画布。图片嵌入，输出文字转曲；刀模、折线和尺寸标注使用独立技术图层。`source/` 保留参考资料，`history/` 保存快照，`output/<版本>/` 保存独立导出批次。

原生 AI 来自 Illustrator 实际保存与重开校验，不是修改 PDF 的扩展名。PDF 导入后的矢量对象可编辑，但不保证恢复原作者图层或活字；SVG 编辑源稿随包保留。当前交付状态为印刷候选，不包含完整 PDF/X 认证、总墨量、叠印、条码可读性和工厂签样检查。

用户上传文件、设计交付物、数据库、密码、设备凭证与 Codex 登录目录均保存在运行环境，不纳入 Git。DOC 测试样本的来源及授权文件位于 `tests/fixtures/`。
