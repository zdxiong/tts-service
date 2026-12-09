# 声笺 · VoxCPM2 本地语音服务

“声笺”是基于 **VoxCPM2 2.0.3** 的本地语音合成工作台。后端使用 FastAPI，前端使用原生 HTML、CSS 和 ES Modules，支持 Dify 文案创作、预设音色、声音克隆、文字设计音色、原生流式播放，以及火山引擎豆包双向流式语音合成。

> 对外显示名为“声笺”，模型名仍为 VoxCPM2。项目目录固定为 /home/xiongzhendong/qwen3-tts，这是历史路径，不再使用 Qwen3-TTS。

## 功能

- 生成语音：先由 Dify 生成可朗读正文，再切换本地 VoxCPM2 或豆包语音。PCM 分片边生成边播放，完整结果自动入库并可在当前页重播。
- 预设音色：用中文描述控制声线，不依赖固定 speaker id。
- 声音克隆：上传参考音频，或直接选择音频库中的已有音频；普通生成与流式生成都支持。
- 音色设计：通过年龄、性别、音色、语速和表达方式描述创建声音。
- 自动语言识别：VoxCPM2 根据输入文本识别语言，页面中的语言字段仅作为历史元数据。
- 原生流式输出：直接消费 VoxCPM2 的增量波形，不是按句切分的伪流式。
- 固定声音锚点：减少相同音色在多次生成之间的随机漂移。
- 当前页播放：浏览器使用 Web Audio API 调度 PCM，不需要跳转播放器页面。
- 音频库：自动提取标题、当前页试听、重命名、下载、单项删除和批量删除。
- 豆包语音：接入火山引擎双向流式协议，完成后自动入库，并支持当前页重播。
- 主题：浅色和深色主题同步覆盖侧栏、页面、控件、代码块与播放器。
- API 文档页：在应用内直接阅读 `docs/API.md`，并提供 Swagger 和 Markdown 下载入口。
- 项目文件页：按仓库原始目录层级浏览源码，点击文件直接预览，不暴露模型、用户音频和敏感配置。
- 服务管理页：统一扫描 WSL systemd、Dify Compose、独立 Docker 容器和 Windows 服务，支持状态筛选、启停、详情及资源趋势。

## 页面入口

| 页面 | 地址 | 说明 |
|---|---|---|
| 生成语音 | http://localhost:8010/#view-create | Dify 创作文案后切换本地或豆包流式语音 |
| 预设音色 | http://localhost:8010/#view-custom | 选择预设音色生成语音 |
| 声音克隆 | http://localhost:8010/#view-clone | 上传参考音频或选择音频库素材 |
| 音色设计 | http://localhost:8010/#view-design | 用文字描述声音 |
| 实时流式 | http://localhost:8010/#view-stream | VoxCPM2 原生 PCM 流 |
| 豆包语音 | http://localhost:8010/#view-doubao | 豆包双向流式合成 |
| 音频库 | http://localhost:8010/#view-library | 试听和管理生成结果 |
| 项目文件 | http://localhost:8010/#view-project-files | 按原始目录层级浏览并预览源码 |
| 服务管理 | http://localhost:8010/#view-service | 集中管理 WSL 与 Windows 服务、查看资源趋势 |
| 独立管理页 | http://localhost:8011/ | 音频服务停止后仍可管理服务 |
| API 文档 | http://localhost:8010/#view-api-docs | 中文接口阅读页 |
| Swagger | http://localhost:8010/docs | FastAPI 自动文档 |
| OpenAPI | http://localhost:8010/openapi.json | OpenAPI 描述 |

## 运行环境

| 项 | 参考值 |
|---|---|
| 平台 | WSL2 Ubuntu |
| GPU | NVIDIA RTX 4060 Ti 16 GB |
| Python | 3.12 |
| Conda 环境 | qwen3-tts |
| 环境路径 | /home/xiongzhendong/miniconda3/envs/qwen3-tts |
| VoxCPM | 2.0.3 |
| 模型 | OpenBMB/VoxCPM2 |
| VoxCPM2 输出 | 48 kHz 单声道 WAV / PCM |
| 豆包输出 | 默认 24 kHz 单声道 PCM |
| 音频服务端口 | 8010 |
| 本机管理端 | 127.0.0.1:8011 |
| Windows Agent | 127.0.0.1:8012 |

RTX 4060 Ti 上的参考表现：模型加载约 13.6 秒，流式首块约 0.10 秒，流式音频生成 RTF 约 0.58。实际速度取决于文本长度、显存、驱动和其他 GPU 任务。

## 架构

~~~text
浏览器
  ├─ REST /api/creation/script     Dify 创作可朗读正文
  ├─ REST /api/tts/generate       非流式生成并入库
  ├─ WS /ws/stream                VoxCPM2 PCM 流式生成
  ├─ WS /ws/doubao/stream         豆包 PCM 流式生成
  └─ REST /api/audio              音频库读取与管理

FastAPI
  ├─ app/api/                     HTTP 与 WebSocket 路由
  ├─ app/services/tts.py          推理、克隆参数、声音锚点、PCM 编码
  ├─ app/services/dify_llm.py     Dify 对话应用、正文清理和错误映射
  ├─ app/services/doubao_tts.py   豆包二进制协议与上游连接复用
  ├─ app/services/storage.py      WAV、index.json 和自动标题
  └─ app/core/model_manager.py    VoxCPM2 单例懒加载

本机管理端 (127.0.0.1:8011)
  ├─ deploy/service_manager.py    独立 HTTP 管理端与兼容接口
  ├─ deploy/service_registry.py   统一服务目录、固定动作与指标汇总
  ├─ deploy/metrics.py            5 秒采样与 1 小时内存历史
  └─ deploy/*_service.sh         音频服务的安装、启动、停止和卸载脚本

Windows Agent (127.0.0.1:8012)
  ├─ deploy/windows_agent.py      Windows 服务发现与系统指标
  ├─ deploy/windows_agent_install.ps1
  ├─ deploy/windows_agent_control.ps1
  └─ deploy/windows_agent_uninstall.ps1

文件
  ├─ web/                         前端源码，无需打包
  ├─ models/VoxCPM2/              本地模型
  ├─ voice_anchors/               固定音色参考音频缓存
  ├─ audio_library/               生成音频与索引
  └─ outputs/                     命令行和测试产物
~~~

## 环境准备

### 1. 安装 Python 依赖

~~~bash
bash /home/xiongzhendong/qwen3-tts/scripts/install.sh
~~~

脚本默认使用：

~~~text
/home/xiongzhendong/miniconda3/envs/qwen3-tts
~~~

可以通过环境变量修改：

~~~bash
export VOXCPM_ENV=/path/to/conda-env
export PIP_MIRROR=https://pypi.tuna.tsinghua.edu.cn/simple
bash scripts/install.sh
~~~

### 2. 下载模型

~~~bash
bash /home/xiongzhendong/qwen3-tts/scripts/download_models.sh
~~~

默认下载到：

~~~text
/home/xiongzhendong/qwen3-tts/models/VoxCPM2
~~~

至少应包含：

~~~text
config.json
model.safetensors
audiovae.pth
tokenizer.json
tokenization_voxcpm2.py
~~~

### 3. 检查 GPU

~~~bash
nvidia-smi
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -c "import torch; print(torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
~~~

## 启动与停止

### 前台启动

~~~bash
cd /home/xiongzhendong/qwen3-tts
bash deploy/start.sh
~~~

或者直接运行：

~~~bash
cd /home/xiongzhendong/qwen3-tts
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8010
~~~

健康检查：

~~~bash
curl http://localhost:8010/api/health
~~~

预期返回：

~~~json
{
  "status": "ok",
  "service": "voxcpm2-tts",
  "model": "VoxCPM2",
  "resident_models": []
}
~~~

### 后台启动

~~~bash
cd /home/xiongzhendong/qwen3-tts
mkdir -p outputs
nohup /home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8010 > outputs/service.log 2>&1 &
echo $! > outputs/service.pid
~~~

停止：

~~~bash
kill "$(cat outputs/service.pid)"
~~~

前台运行时直接使用 Ctrl+C。使用 systemd 时优先使用 systemctl 管理。

### 开发模式

前端没有构建步骤或包管理器依赖。修改 web/ 后刷新浏览器即可。后端需要重启才能重新加载 Python 代码：

~~~bash
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8010 --reload
~~~

注意：模型是懒加载单例，重载进程会释放并重新加载模型，调试推理代码时启动会明显变慢。

## 配置

所有业务路径都支持环境变量覆盖。配置文件位于 `app/config.py`。

### VoxCPM2 与文件路径

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| VOXCPM_ROOT | 项目根目录 | 项目根路径 |
| VOXCPM_WEB_DIR | web/ | 前端静态文件目录 |
| VOXCPM_AUDIO_DIR | audio_library/ | 音频库目录 |
| VOXCPM_MODEL_PATH | models/VoxCPM2/ | 本地模型目录 |
| VOXCPM_VOICE_ANCHOR_DIR | voice_anchors/ | 固定音色缓存目录 |
| VOXCPM_SAMPLE_RATE | 48000 | VoxCPM2 输出采样率 |
| VOXCPM_MAX_UPLOAD_BYTES | 52428800 | 克隆参考音频上传上限，默认 50 MB |
| VOXCPM_MAX_TEXT_CHARS | 5000 | 单次合成文本上限 |
| VOXCPM_MAX_INSTRUCT_CHARS | 500 | 音色或表达描述上限 |
| VOXCPM_MAX_CONTEXT_CHARS | 2000 | 不朗读上下文上限 |

示例：

~~~bash
export VOXCPM_MODEL_PATH=/data/models/VoxCPM2
export VOXCPM_AUDIO_DIR=/data/voxcpm2-audio
export VOXCPM_MAX_UPLOAD_BYTES=104857600
~~~

### Dify 文案创作

“生成语音”页面通过 Dify 对话应用生成朗读正文。Key 只放在服务端 `.env` 或运行环境变量中，不会下发浏览器。

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| DIFY_BASE_URL | http://127.0.0.1/v1 | Dify API 基础地址，带 `/v1` |
| DIFY_API_KEY | 空 | Dify 应用 API Key，必填 |
| DIFY_USER | shengjian-tts | Dify 请求中的用户标识 |
| DIFY_TIMEOUT | 60 | 文案生成超时秒数 |
| DIFY_MAX_QUERY_CHARS | 5000 | 输入内容最大长度 |
| DIFY_VERIFY_SSL | true | HTTPS Dify 是否校验证书 |

推荐把配置写到权限为 `600` 的 `.env`，再重启音频服务：

~~~bash
cd /home/xiongzhendong/qwen3-tts
cp .env.example .env
chmod 600 .env
# 编辑 .env，填写真实的 DIFY_API_KEY
sudo systemctl restart voxcpm2.service
~~~

验证配置：

~~~bash
curl http://127.0.0.1:8010/api/creation/config
~~~

返回 `configured: true` 表示服务端已拿到 Dify Key。不要将真实 Key 写入 README、前端、测试或命令历史。
### 豆包语音

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| DOUBAO_WS_URL | wss://openspeech.bytedance.com/api/v3/tts/bidirection | 双向流式地址 |
| DOUBAO_API_KEY | 空 | 语音技术 API Key |
| DOUBAO_APP_ID | 空 | 旧版 App ID |
| DOUBAO_ACCESS_TOKEN | 空 | 旧版 Access Token |
| DOUBAO_RESOURCE_ID | seed-tts-2.0 | 豆包语音模型版本 |
| DOUBAO_VOICE_TYPE | zh_female_xiaohe_uranus_bigtts | 默认音色 |
| DOUBAO_SAMPLE_RATE | 24000 | 豆包 PCM 采样率 |
| DOUBAO_MAX_TEXT_CHARS | 5000 | 豆包单次文本上限 |

凭证二选一：

~~~bash
# 新版控制台，推荐
export DOUBAO_API_KEY="your-voice-api-key"

# 或者旧版凭证
export DOUBAO_APP_ID="your-app-id"
export DOUBAO_ACCESS_TOKEN="your-access-token"
~~~

豆包凭证应来自火山引擎控制台的“语音技术 → API Key 管理”。火山方舟的 `ark-...` 密钥与语音开放平台接口不兼容，不能直接填入这里。

页面也允许只在当前浏览器会话临时填写凭证。凭证只通过本机 WebSocket 发送到后端，不写入 localStorage 或磁盘；凭证留空时使用服务端环境变量。

调用豆包接口会产生费用，具体计费以火山引擎控制台为准。

## 命令行

~~~bash
PY=/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python
CLI=/home/xiongzhendong/qwen3-tts/scripts/tts.py
~~~

### 预设音色

~~~bash
$PY $CLI custom --text "你好，这是一段 VoxCPM2 测试" --speaker natural_female --instruct "语速适中，像日常交流，不要夸张起伏"
~~~

### 声音克隆

~~~bash
$PY $CLI clone --text "这是克隆声音要说的新内容" --ref-audio /path/to/reference.wav --ref-text "参考音频里的原话"
~~~

### 音色设计

~~~bash
$PY $CLI design --text "今天想和你聊两句" --voice-desc "自然克制的中年男声，语速平缓，交流感强"
~~~

### 流式输出

~~~bash
$PY $CLI custom --text "边生成边播放的测试" --stream
~~~

预设音色 ID：

~~~text
natural_female, warm_female, bright_female, calm_male,
young_male, gentle_male, storyteller, news_female
~~~

## API 返回

非流式接口：

~~~text
POST /api/tts/generate
Content-Type: multipart/form-data
~~~

成功返回音频库记录：

~~~json
{
  "id": "音频 ID",
  "name": "自动提取的标题",
  "mode": "custom",
  "text": "原始台词",
  "speaker": "natural_female",
  "language": "Auto",
  "instruct": "表达方式",
  "duration": 4.23,
  "size": 812944,
  "filename": "id.wav",
  "created_at": "2026-11-18 16:00:00",
  "model": "VoxCPM2"
}
~~~

流式接口通过 WebSocket 返回 JSON 控制消息和二进制 PCM 帧。最终 done 消息同样携带音频库记录。

完整字段、状态码和 WebSocket 消息类型见 `docs/API.md`，或在应用内打开 API 文档页面。

## 豆包连接复用

豆包页面的每次生成都会创建独立的 session_id，但同一个浏览器 WebSocket 会优先复用已经完成握手和 StartSession 的上游连接。

- 首次生成：建立浏览器到本服务、本服务到豆包的 WebSocket，并完成鉴权。
- 后续生成：复用上游连接，只创建新的语音会话。
- 重新连接：凭证变化、Resource ID 变化、上游主动关闭、连接失效或服务重启时发生。
- 自动入库：每轮完整 PCM 会转换为 WAV，保存到 audio_library/。
- 当前页重播：完成消息返回音频记录，页面直接播放并显示标题、时长和下载入口。

## 流式实现与限制

VoxCPM2 本身提供增量音频输出：

~~~python
for chunk in model.generate_streaming(text=...):
    pass
~~~

后端将每个 chunk 转为单声道 pcm_s16le，通过 WebSocket 连续发送。前端使用 AudioContext 和 AudioBufferSourceNode，按 nextStartTime 调度缓冲区，因此收到首块后即可播放。

为减少音色漂移，服务端会：

- 为预设音色和设计音色生成固定声音锚点并缓存。
- 预设模式只用 speaker id 作为缓存键，语气描述只作用于目标文本。
- 设计模式以声音描述作为缓存键。
- 流式会话固定扩散随机种子。
- 相邻中性短句使用上一段真实音频做 continuation。
- 感叹句、疑问句和情绪边界主动断开续写，避免语气污染后续文本。

当前限制：

- 单 GPU 使用全局推理锁，并发请求会排队。
- 取消只能在片段边界生效，不能强制终止当前 GPU 计算。
- PCM 未压缩，带宽和磁盘占用高于 Opus/AAC。
- WebSocket 没有断线重传和丢包恢复。
- 长会话会在内存中暂存音频 chunk。
- 面向公网部署前需要反向代理、鉴权、限流和访问日志。

改进方向：有界队列、背压、Opus/AAC、AudioWorklet、推理级取消、GPU 任务队列和更细的多用户调度。

## 数据目录与备份

音频库默认位于：

~~~text
/home/xiongzhendong/qwen3-tts/audio_library/
├── index.json
└── <record-id>.wav
~~~

index.json 保存标题、台词、模式、时长、创建时间等元数据；WAV 文件保存实际音频。

备份前建议停止服务，然后复制整个目录：

~~~bash
systemctl stop voxcpm2
cp -a audio_library "audio_library.backup.$(date +%Y%m%d-%H%M%S)"
systemctl start voxcpm2
~~~

恢复时确保 index.json 和 WAV 文件一起还原。只还原 WAV 或只还原 index.json 都可能造成记录缺失。

声音锚点位于 voice_anchors/。该目录可以重新生成，但备份它能减少重建成本和音色漂移。

## 测试

基础检查：

~~~bash
cd /home/xiongzhendong/qwen3-tts
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m compileall -q app
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m unittest discover -s tests -v
~~~

前端语法检查：

~~~bash
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/app.js
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/api.js
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/features/api-docs.js
'/mnt/c/Program Files/nodejs/node.exe' --check web/js/features/create-voice.js
~~~

需要模型和 GPU 的冒烟测试：

~~~bash
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python scripts/test_tts.py
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python scripts/test_ws.py
/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python scripts/benchmark.py
~~~

Dify 定向测试：`/home/xiongzhendong/miniconda3/envs/qwen3-tts/bin/python -m unittest tests.test_dify -v`。

真实 Dify 与豆包联调需要有效凭证；豆包接口会产生费用。

## systemd 部署

### 安装与自动启动

~~~bash
cd /home/xiongzhendong/qwen3-tts
bash deploy/install_service.sh
~~~

脚本会安装并启用两个服务：

| 单元 | 端口 | 用途 |
|---|---|---|
| `voxcpm2.service` | `8010` | 声笺音频主服务，随系统自动启动 |
| `qwen3-tts-control.service` | `127.0.0.1:8011` | 本机管理端，主服务停止后仍可访问 |

安装完成后打开：

- 服务管理页：<http://localhost:8010/#view-service>
- 独立管理页：<http://localhost:8011/>

服务页每 8 秒刷新一次，统一展示：

- WSL 自定义 systemd 单元
- Dify Compose 项目及其组件
- 独立 Docker 容器
- Windows 服务（安装 Agent 后）

管理端自身、Docker/containerd 和 Windows 系统服务默认为只读。页面不允许提交任意命令，也不会使用全屏遮罩；操作结果在当前页面内显示。独立管理页只允许 `localhost`、`127.0.0.1` 或 `::1` 页面访问，不接受局域网远程控制。

### Windows Agent

Windows Agent 使用已安装的 Windows Python 3.12 和 SYSTEM 计划任务运行，不需要 NSSM、WinSW 或 .NET SDK。第一次安装、启动、重启或卸载会请求一次 Windows UAC 确认。

在服务管理页点击“安装 Agent”即可完成安装。命令行等价入口为：

~~~powershell
powershell.exe -ExecutionPolicy Bypass -File \\wsl.localhost\Ubuntu\home\xiongzhendong\qwen3-tts\deploy\windows_agent_install.ps1 -SourceAgent "C:\path\to\windows_agent.py"
~~~

Agent 仅监听 `127.0.0.1:8012`，令牌保存在 `C:\ProgramData\Shengjian\agent.token`，计划任务名为 `Shengjian Windows Service Agent`。卸载脚本为 `deploy/windows_agent_uninstall.ps1`。

### 脚本

~~~bash
bash deploy/install_service.sh     # 安装、启用并启动
bash deploy/start_service.sh       # 启动并等待健康检查
bash deploy/stop_service.sh        # 停止本次运行，保留开机自启
bash deploy/uninstall_service.sh   # 卸载音频服务，保留管理端
bash deploy/uninstall_service.sh --all  # 同时卸载管理端
bash deploy/status_service.sh      # 输出状态 JSON
~~~

停止音频服务不会停止管理端，因此仍可从 <http://localhost:8011/> 再次开启。卸载音频服务不会删除 `audio_library/`、`voice_anchors/` 或项目源码。

### 常用命令

~~~bash
systemctl status voxcpm2.service
systemctl status qwen3-tts-control.service
sudo systemctl restart voxcpm2.service
sudo systemctl stop voxcpm2.service
journalctl -u voxcpm2.service -f
journalctl -u qwen3-tts-control.service -f
~~~

服务单元位于 `deploy/voxcpm2.service` 和 `deploy/qwen3-tts-control.service`。修改单元后执行：

~~~bash
sudo systemctl daemon-reload
sudo systemctl restart qwen3-tts-control.service voxcpm2.service
~~~

当前目录固定为 `/home/xiongzhendong/qwen3-tts`。如果确实要迁移目录，需要同步修改两个服务单元、脚本和项目配置。

## 常见问题

### 401 或 Invalid X-Api-Key

优先检查：

- 是否使用了“语音技术”的 API Key，而不是火山方舟的 `ark-...` 密钥。
- DOUBAO_RESOURCE_ID 是否与账号开通的模型版本一致。
- 旧版凭证是否同时提供 DOUBAO_APP_ID 和 DOUBAO_ACCESS_TOKEN。
- 临时填写凭证时是否选择了与凭证匹配的鉴权方式。
- 服务端环境变量是否在启动进程之前生效。

### 模型不存在或加载失败

检查 VOXCPM_MODEL_PATH、模型文件完整性和磁盘空间：

~~~bash
ls -lh models/VoxCPM2
curl http://localhost:8010/api/health
~~~

首次生成时才加载模型，健康检查为 ok 不代表模型已经常驻显存。

### GPU 显存不足

- 关闭其他占用 GPU 的进程。
- 减少并发请求；当前服务只保留一个常驻模型。
- 避免同时运行多个 uvicorn 实例。
- 确认模型路径没有指向重复副本。

### 页面有结果但没有声音

- 浏览器要求先有用户操作，点击播放按钮后才会输出声音。
- 检查系统音量和浏览器标签页是否静音。
- localhost 可直接使用麦克风和 AudioContext；远程访问需要 HTTPS 或浏览器允许的例外配置。
- 豆包采样率必须与返回 PCM 的实际采样率一致。

### 选择其他语言但仍像中文

VoxCPM2 根据输入文本自动识别语言，语言下拉框只是历史记录字段。若输入是中文，模型通常会输出中文；需要其他语言时，应输入对应语言的正文。克隆模式还会受到参考音频口音和参考原话的影响。

### 标题不合适

标题留空时取台词首句。可以在生成时填写作品名称，或生成后在音频库中重命名。服务端没有按行业或固定场景写死标题规则。

### 音频库索引损坏

先停止服务并备份目录，再检查 JSON：

~~~bash
python -m json.tool audio_library/index.json > /dev/null
~~~

不要直接删除 index.json；删除后服务会创建空索引，WAV 文件仍存在但元数据会丢失。修复后重启服务。

## 安全与合规

- 不要提交真实 API Key、Access Token 或包含凭证的日志。
- 页面临时凭证不写入 localStorage；服务端不会把已配置密钥返回前端。
- 生成音频会持久保存到 audio_library/，共享机器或备份时注意访问权限。
- 克隆声音前确认拥有素材使用权和当事人授权。
- 不要将克隆语音用于冒充、欺诈、诽谤或虚假信息传播。
- 对外部署前增加 HTTPS、鉴权、限流、请求大小限制和日志脱敏。

## 许可证

当前仓库没有独立的 LICENSE 文件。VoxCPM2 模型、VoxCPM 代码、豆包接口和本项目的使用范围分别受各自上游许可证与服务条款约束。对外分发或商用前请核对模型许可、依赖许可和火山引擎服务条款。

## 参考

- VoxCPM2 模型：https://modelscope.cn/models/OpenBMB/VoxCPM2
- VoxCPM：https://github.com/OpenBMB/VoxCPM
- VoxCPM 文档：https://voxcpm.readthedocs.io/
- FastAPI：https://fastapi.tiangolo.com/
- 豆包语音开放平台：https://www.volcengine.com/product/voice-tech
