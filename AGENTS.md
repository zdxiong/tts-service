# AGENTS.md

## 项目

FastAPI + VoxCPM2 + 原生 ES Modules 前端。对外产品名为“声笺”，目录名 qwen3-tts 是固定历史路径，模型和服务名称仍是 VoxCPM2。

## 先读

- 功能、启动、配置和排障：`README.md`
- 接口唯一来源：`docs/API.md`
- Dify 文案生成与错误映射：`app/services/dify_llm.py`
- 豆包协议与连接复用：`app/services/doubao_tts.py`
- 音频库语义与自动标题：`app/services/storage.py`

## CodeGraph

仓库存在 `.codegraph/` 时，先用 `codegraph explore "<符号或问题>"` 定位代码和调用路径，再决定是否读取文件。当前仓库没有 CodeGraph 索引。

## 工作流

1. 先确认改动属于前端页面、后端接口、模型推理、豆包协议还是文档。
2. 涉及接口行为时先读 `docs/API.md`，实现后同步更新同一文件。
3. 修改前检查相邻模块和测试，沿用现有分层与命名。
4. 先跑定向测试，再跑完整验证。
5. 完成后说明改了哪些文件、验证了什么、还有什么运行前提。

## 架构

- `app/api/`：HTTP 和 WebSocket 路由。`project.py` 提供受项目根目录约束的只读目录树与文本预览。
- `app/api/creation.py`：Dify 文案配置与生成接口，不向前端返回 Dify 凭证。
- `app/services/dify_llm.py`：Dify blocking 对话、朗读正文清理、长度截断和用户可读错误映射。
- `app/services/tts.py`：VoxCPM2 推理、声音锚点、上下文组合和 PCM 编码。
- `app/services/doubao_tts.py`：豆包 V3 二进制协议、上游连接和会话复用。
- `app/services/storage.py`：WAV 保存、index.json、标题字段和 CRUD。
- `app/core/model_manager.py`：单个常驻模型的懒加载与互斥。
- `app/api/service.py`：主服务内到本机管理端的同源代理，仅接受回环客户端；同时代理旧音频接口和新的统一服务接口。
- `deploy/service_manager.py`：仅监听 `127.0.0.1:8011` 的独立管理端，音频主服务停止后仍可控制 systemd。
- `deploy/service_registry.py`：统一发现 systemd、Dify Compose、Docker 容器和 Windows 服务；只接受已发现 ID 与固定动作。
- `deploy/metrics.py`：标准库实现的 WSL/GPU/Docker 指标采样，5 秒一次，内存保留约 1 小时。
- `deploy/windows_agent.py`：仅监听 `127.0.0.1:8012` 的 Windows 服务代理，使用本地随机令牌鉴权。
- `deploy/windows_agent_*.ps1`：Windows Agent 的安装、控制与卸载脚本，使用 SYSTEM 计划任务运行。
- `deploy/*_service.sh`：安装、启动、停止、卸载和状态查询脚本，目录固定为 `/home/xiongzhendong/qwen3-tts`。
- `web/js/features/`：按菜单拆分的浏览器功能模块；`create-voice.js` 负责 Dify 创作与本地/豆包切换，`project-files.js` 负责目录树与文件预览，`service-control.js` 负责服务管理。
- `web/js/pcm-player.js`：统一把 WebSocket PCM s16le 分片排入 Web Audio，实现边生成边播放。
- `web/css/workspace.css`：工作台视觉和主题变量；新增页面优先复用变量。

## 前端约定

- 界面文案和下拉选项使用中文。
- 主题切换必须同步侧栏、页面、表单、文档、代码块和播放器；颜色使用 CSS 变量，不写死浅色值。
- 播放发生在当前页面，使用现有播放器或内联播放器。生成中只显示页面内状态，不使用全屏遮罩。
- 页面采用自然滚动；避免固定高度导致的嵌套滚动条。代码块可换行，窄屏表格优先换行而不是横向滚动。
- 新菜单和页面通过 `.menu-item[data-view]` 与 `.view` 接入，并更新 `initApiDocs`、`initProjectFiles` 同类初始化入口。
- 所有用户可读文本必须转义后再写入 innerHTML；不要引入未审查的 Markdown 或 HTML 内容。
- VoxCPM2 的 language 字段是历史元数据，界面应明确提示语言由正文自动识别。

## 后端约定

- 新接口必须同步更新 `docs/API.md`；中文阅读页读取该文件，不复制接口正文。
- 音频生成成功后必须进入音频库。豆包语音同样必须自动入库并返回 record。
- 生成语音页必须先调用 Dify 获取正文，再按用户选择调用本地 TTS 或豆包；正常主流程完成后在当前页自动播放。
- Dify Key 只从服务端环境变量读取，不得出现在前端响应、异常正文、文档示例或测试夹具中。
- 豆包每次生成创建独立 session_id；同一浏览器 WebSocket 可复用上游连接。凭证或 Resource ID 变化、连接失效时重连。
- 上传大小、文本长度、上下文长度和指令长度使用 `app/config.py` 的限制，不在路由中重复魔法数。
- 错误信息面向用户写中文，日志保留可诊断上下文，但不要记录密钥和完整凭证。
- 推理相关测试不能依赖真实 GPU 或真实豆包账号；真实联调用例默认跳过或由环境变量显式开启。

## 安全

- 不在代码、文档、测试、示例或日志中写入真实 API Key、Access Token 或 App ID。
- 页面临时凭证只用于当前会话，不写入 localStorage，不返回给其他客户端。
- 服务管理端必须保持回环监听，校验 Host、Origin 与 `X-Service-Manager` 请求头；禁止新增接收任意 shell 命令的管理接口。
- Windows Agent 必须保持 `127.0.0.1:8012` 监听，并校验 `X-Service-Agent-Token`。令牌不得返回浏览器、写入日志或提交到仓库。
- 服务操作只能使用后端发现的服务 ID 和固定动作；不得把服务名、端口或命令拼接成任意 shell 命令。
- 管理端自身、Docker/containerd、Windows 系统目录服务和 `PROTECTED_SERVICES` 中的安全组件必须保持只读。
- audio_library/、voice_anchors/ 和 outputs/ 可能包含用户音频，提交或分享前检查内容。

## 验证

定向检查：

~~~bash
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m unittest tests.test_docs_api tests.test_dify -v
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/features/api-docs.js
~~~

完整验证：

~~~bash
cd /home/xiongzhendong/qwen3-tts
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m compileall -q app deploy
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m unittest discover -s tests -v
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/app.js
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/api.js
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/features/service-control.js
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/features/api-docs.js
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/features/create-voice.js
~~~

需要 GPU 或模型时再运行：

~~~bash
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python scripts/test_tts.py
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python scripts/test_ws.py
~~~

## 完成标准

- 需求涉及的页面、接口、文档和测试保持同一行为描述。
- 端口 8010 的服务可以启动，健康检查正常。
- 新页面可通过 hash 地址直接打开，刷新后仍停留在该页面。
- 浅色、深色和窄屏布局均可用，没有意外的全屏遮罩或多余滚动区域。
- 文档页面能显示目录、表格、代码块，并能打开 Swagger 和下载 Markdown。
