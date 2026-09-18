# 崇伍 AI 印刷转换器 1.1.0

1.1.0 重新设计了窗口：浅色卡片布局、统一绿色按钮与图标、设备连接面板、任务阶段指示、带时间和异常颜色的运行记录。支持调整窗口大小，小屏幕可滚动查看。任务卡显示等待、连接恢复、转换、回传或安全暂停状态，并统计本次运行的完成数量。选中日志后可按 Ctrl+C 复制。

升级：等待当前任务完成，暂停并退出旧版，然后运行 `AI-Print-Converter-1.1.0.exe`。原有设备配对与任务目录继续使用，无需重复配对。网页「设置与连接 → 独立 AI 转换器」的下载也已更新；下载文件名仍为 `AI-Print-Converter.exe`。

这是为 AI Packaging Studio 线上服务单独开发的 Windows 转换客户端。原来的 Windows 包装设计桌面程序不接单、不回传，与本程序没有依赖关系；本项目没有修改它的代码、配置、登录或数据。

## 使用

1. 在 Windows 10/11 64 位电脑安装并登录 Adobe Illustrator，确保能正常打开。需要 .NET Framework 4.8（大部分 Windows 10/11 已具备）。
2. 打开 https://154.39.79.69 并登录网站，在「设置与连接 → 独立 AI 转换器」下载程序并生成一次性配对码。
3. 双击 `AI-Print-Converter.exe`，保留服务器地址，填写设备名称、配对码，点击「配对设备」，再点「开始接单」。
4. 在网页对话中提出设计与导出要求。三份 PDF 检查通过后自动进入 AI 转换队列；已有导出也可以在交付检查中点击「提交或重试 AI 转换」。网页会显示排队、处理中、失败或已完成，并自动更新下载包。

客户端主动连接服务器，不需要在 Windows 开放入站端口或设置公网 IP。WSS 用于通知，HTTPS 用于取件与回传。程序运行并开始接单后会保持连接；点击暂停时完成当前任务后停止。不安装 Windows 服务，不自动设置开机启动。Windows 必须保持登录，Illustrator 必须处于可用状态。首次启动 Illustrator 的登录/许可提示需要在本机完成。

「撤销授权」位于网页设备列表。撤销后该客户端凭证不能再领取或提交任务。更换服务器时需要重新配对。配对码 10 分钟有效且只能使用一次；设备凭证只保存在独立的 Windows 当前用户加密文件中。程序不需要网站密码、SSH 密码或 Codex 登录。

## 文件和检查

客户端将版本固定的 `print-CMYK.pdf` 导入 Illustrator，按含出血全幅保存为 `native-print.ai`，再关闭并重新打开检查。保存时开启 PDF 兼容、ICC 嵌入和链接嵌入。验证单画板、尺寸、CMYK、非空对象、无外链和无活字。服务器再校验 SHA-256、Illustrator 私有编辑数据、尺寸及预览一致性，然后加入同一版本的交付包。

**这是原生 AI 保存，不是重命名 PDF。** 输入印刷 PDF 的文字已转曲；导入后的矢量对象可编辑，但不能保证恢复原始作者图层、活字、复杂透明效果或软件专有效果。原始 `editable-source.svg` 同时保留。AI 画板包含出血全幅，裁切尺寸由同包项目数据、尺寸参考和印刷 PDF 的 TrimBox 指明。当前不自动生成工厂刀模或承诺 PDF/X、叠印、总墨量或工厂签样认证。

客户端只执行程序内置的转换脚本，不从服务器下载执行脚本或命令。每个任务绑定项目、导出版本、源文件哈希和领取凭证。领取后每 15 秒续约；180 秒失联后可重新领取，自动超时最多 3 次后转失败，可在网页手动重试。旧凭证不能提交新领取任务的结果；旧版本不能替换最新交付。短暂回传失败会保留本地 AI 并重试；长时间断网或程序退出后，由服务器重新排队，重新连接后重新处理。

## 本机数据

程序默认使用 `%LOCALAPPDATA%\Chongwu.AIPrintConverter`，与原 Windows 桌面设计软件独立：

- `connection.bin`：Windows DPAPI 当前用户加密的配对信息。
- `jobs/`：下载的输入、生成的 AI、检查报告和服务器回执。失败时保留 `error.txt`。
- `converter.log`：运行日志，超过约 4 MB 后轮换。任务缓存不会自动删除，可在退出转换器后自行管理。

「本机任务与日志」可以打开该目录。程序只关闭自己打开的转换文档，不退出 Illustrator，也不关闭用户已有文档。为了减少弹窗和编辑干扰，批量接单期间建议让 Illustrator 专门处理转换。Illustrator 10 分钟无响应时，程序暂停接单；处理好弹窗或应用状态后重新连接。

## 构建与协议

项目使用 .NET Framework 自带 C# 编译器、WinForms、HttpClient、ClientWebSocket、DPAPI 和 COM。运行 `powershell -ExecutionPolicy Bypass -File build.ps1` 生成 `build/AI-Print-Converter.exe`。JSX 已作为资源嵌入 EXE，无需另放脚本；代码不依赖 Electron、Node.js 或原桌面程序。

协议版本 1。浏览器管理接口为 `/api/converters`、`/api/converters/pairing`、`DELETE /api/converters/{id}` 和项目 `/native-ai`；专用设备接口为 `/api/worker/v1/pair`、`claim`、`events` 与 `jobs/{id}/source|progress|result|fail`。设备使用 Bearer 凭证和 `X-Job-Lease`；网页 Cookie 不授予设备接口权限，设备凭证也不能访问网页项目接口。HTTPS 证书必须通过系统验证，不接受忽略证书错误或自动跨域重定向。

命令行验收入口 `--pair <https-origin> <device-name>` 从标准输入读取配对码；`--once` 通过 HTTPS 处理一个任务；`--accept-one` 使用正常 WSS 循环处理一个任务后退出。`--data <directory>` 仅用于隔离测试数据。`--convert-local <input.pdf> <output.ai> <width-mm> <height-mm>` 用固定脚本完成单文件保存和回读测试。日常使用直接双击 EXE。

参考：[Adobe Illustrator 自动化脚本](https://helpx.adobe.com/illustrator/desktop/automate-visualize-data/automate-actions/install-and-run-scripts.html)、[Illustrator 保存选项](https://helpx.adobe.com/illustrator/using/saving-artwork.html)。
