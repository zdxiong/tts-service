# 声笺 HTTP / WebSocket 接口文档

服务默认地址：`http://localhost:8010`

## 页面与 OpenAPI 入口

- 生成语音：`http://localhost:8010/#view-create`
- 服务管理页：`http://localhost:8010/#view-service`
- 独立管理页：`http://localhost:8011/`
- 中文文档阅读页：`http://localhost:8010/#view-api-docs`
- 本文档 JSON 查询：`GET /api/docs`
- 下载 Markdown：`GET /api/docs/raw`
- FastAPI Swagger：`http://localhost:8010/docs`
- OpenAPI 描述：`GET /openapi.json`

中文阅读页直接读取本文件，目录、代码块和表格由前端渲染，不维护第二份接口说明。

## 一、通用音频记录

REST 与 WebSocket 最终返回的 `Record` 结构如下：

```json
{
  "id": "音频 ID",
  "name": "音频标题",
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
```

- `name` 留空时从台词首句自动提取
- `speaker` 只在 `custom` 模式有值
- `language` 只是元数据，VoxCPM2 会根据输入文本自动识别语言
- 音频文件为 48 kHz 单声道 WAV

## 二、REST 接口

### 1. 健康检查

`GET /api/health`

```json
{
  "status": "ok",
  "service": "voxcpm2-tts",
  "model": "VoxCPM2",
  "resident_models": []
}
```

### 2. 获取元数据

- `GET /api/speakers` → `{"speakers": ["natural_female", "..."]}`
- `GET /api/languages` → 支持语言清单，仅用于元数据和历史记录展示

### 3. AI 文案生成（Dify）

“生成语音”页面先调用 Dify 对话应用生成朗读正文，再把正文交给本地 VoxCPM2 或豆包语音合成。Dify API Key 只保存在服务端环境变量中，前端不会收到密钥。

`GET /api/creation/config`

```json
{
  "provider": "Dify",
  "configured": true,
  "default_script_chars": 1200,
  "max_script_chars": 5000,
  "workflow": "dify_script_then_tts",
  "providers": ["local", "doubao"]
}
```

`configured=false` 表示服务端没有设置 `DIFY_API_KEY`。修改 `.env` 后需要重启 `voxcpm2.service`。

`POST /api/creation/script`，`application/json`。

| 字段 | 必填 | 说明 |
|---|---|---|
| prompt | 是 | 输入内容，原样作为 Dify `query` 发送，不附加前置提示词；最多 `DIFY_MAX_QUERY_CHARS` 字 |
| max_chars | 否 | 目标正文长度，100 到模型文本上限，默认 1200 |
| conversation_id | 否 | 继续已有 Dify 会话时传入 |

示例：

```bash
curl -X POST http://localhost:8010/api/creation/script \
  -H "Content-Type: application/json" \
  -d '{"prompt":"写一段自然的产品介绍","max_chars":600}'
```

成功返回：

```json
{
  "text": "清理后的可朗读正文",
  "conversation_id": "Dify 会话 ID",
  "message_id": "Dify 消息 ID",
  "elapsed_ms": 1280,
  "truncated": false,
  "char_count": 328
}
```

后端不会在输入前附加额外提示词，只把 `prompt` 原文作为 Dify `query` 发送。返回后仍会清理常见 Markdown 外观；超过 `max_chars` 时优先在句末截断。错误状态：

| 状态码 | 含义 |
|---|---|
| 400 | 创作要求为空或长度参数非法 |
| 429 | Dify 请求频率过高 |
| 503 | Dify 未配置、鉴权失败或无法连接 |
| 504 | Dify 响应超时 |

接口不会返回 Dify 原始错误体、Authorization 请求头或 API Key。页面拿到正文后可直接编辑；“生成语音”主流程随后打开流式连接：本地模式使用 `/ws/tts/stream`，豆包模式使用 `/ws/doubao/stream`。PCM 分片到达浏览器后立即进入 Web Audio 播放队列，因此无需等待完整 WAV；服务端在会话结束后仍会拼接完整音频、自动提取标题并写入音频库。

### 4. 非流式生成

`POST /api/tts/generate`，`multipart/form-data`。

| 字段 | 必填 | 说明 |
|---|---|---|
| mode | 是 | `custom`、`clone`、`design` |
| text | 是 | 要合成的文本，最多 5000 字符 |
| language | 否 | 兼容字段，默认 `Auto` |
| name | 否 | 自定义标题；留空自动提取 |
| speaker | custom | 预设音色 ID，默认 `natural_female` |
| instruct | 否 | custom 表达方式；design 声音描述 |
| context | 否 | 不朗读的背景上下文，最多 2000 字符 |
| style | 否 | 通用表达风格，最多 500 字符 |
| ref_audio | clone（二选一） | 本地上传参考音频，最大 50 MB |
| ref_audio_id | clone（二选一） | 直接使用音频库中的已有记录作为参考 |
| ref_text | 否 | 参考音频原话，提供后克隆还原度更高 |

预设音色：

```text
natural_female, warm_female, bright_female, calm_male,
young_male, gentle_male, storyteller, news_female
```

示例：

```bash
curl -X POST http://localhost:8010/api/tts/generate \
  -F mode=custom \
  -F speaker=natural_female \
  -F instruct="语速适中，像日常交流，不要夸张起伏" \
  -F text="你好，这是 VoxCPM2 接口测试"
```

克隆：

```bash
curl -X POST http://localhost:8010/api/tts/generate \
  -F mode=clone \
  -F text="让克隆声音说的新内容" \
  -F ref_audio=@/path/to/reference.wav \
  -F ref_text="参考音频里的原话"
```

也可以直接选择音频库中的记录，不必上传文件：

```bash
curl -X POST http://localhost:8010/api/tts/generate \
  -F mode=clone \
  -F text="让音频库中的声音朗读新内容" \
  -F ref_audio_id=已有音频记录ID
```

设计音色：

```bash
curl -X POST http://localhost:8010/api/tts/generate \
  -F mode=design \
  -F text="今天想和你聊两句" \
  -F instruct="自然克制的中年男声，语速平缓，交流感强"
```

#### 返回

成功返回一个 `Record`。失败返回 FastAPI 标准错误：

```json
{"detail": "错误描述"}
```

状态码：

| 状态码 | 含义 |
|---|---|
| 200 | 成功 |
| 400 | 参数错误，如模式非法、文本为空、克隆缺少参考音频 |
| 413 | 上传文件超过 50 MB |
| 422 | 请求体校验失败 |
| 500 | 模型推理失败 |

### 5. 音频库

- `GET /api/audio?q=&mode=&page=1&page_size=12`
- `GET /api/audio/{id}`
- `GET /api/audio/{id}/file`：在线播放
- `GET /api/audio/{id}/file?download=true`：下载
- `POST /api/audio/{id}/rename`，JSON：`{"name":"新名称"}`
- `DELETE /api/audio/{id}`
- `POST /api/audio/delete-batch`，JSON：`{"ids":["id"]}`

## 三、本机服务管理接口

管理端独立运行在 `http://localhost:8011`，音频主服务停止后仍可访问。它只监听回环地址，并要求请求带有 `X-Service-Manager: 1` 请求头；浏览器跨端口访问时只接受 `localhost`、`127.0.0.1` 或 `::1` 页面来源。

独立管理页：<http://localhost:8011/>

主页面中的请求通过同源代理转发到管理端：

- `8010`：VoxCPM2、音频库、豆包语音和创作接口
- `8011`：统一服务目录、启停操作和指标历史
- `8012`：Windows Agent，仅监听 `127.0.0.1`

### 1. 服务来源与 ID

服务目录会扫描：

- WSL 自定义 systemd 单元与 Docker/containerd 运行时
- `/home/xiongzhendong/work/dify/docker/docker-compose.yaml` 中的 Dify 项目
- WSL 中由 Docker 管理的独立容器
- Windows Agent 返回的本机 Windows 服务

服务 ID 示例：

```text
systemd:voxcpm2.service
compose:docker
compose:docker/api
docker:qwen3-4b-vllm
windows:LxssManager
```

Dify 项目本身是一个服务组，内部组件使用 `compose:docker/<service>`。页面会同时展示项目组和单独组件。

受保护服务只读，包括：

- `qwen3-tts-control.service`：管理端自身
- `docker.service`、`containerd.service`：容器运行时
- Windows 系统目录中的系统服务和安全组件

受保护服务不会出现在可执行操作中。后端只接受已发现服务 ID 和固定动作 `start`、`stop`、`restart`；`install`、`uninstall` 仅用于声笺音频服务。HTTP 请求不能提交任意 shell 命令。

### 2. 获取统一服务目录

主页面代理：

```http
GET /api/services
```

管理端直连：

```http
GET http://localhost:8011/api/services
```

返回示例（字段有删减）：

```json
{
  "services": [
    {
      "id": "systemd:voxcpm2.service",
      "name": "声笺 VoxCPM2 语音服务",
      "platform": "wsl",
      "kind": "systemd",
      "category": "audio",
      "status": "running",
      "status_label": "运行中",
      "protected": false,
      "available_actions": ["stop", "restart", "install", "uninstall"],
      "ports": [8010],
      "metrics": {
        "memory_bytes": 1200000000,
        "tasks": 24,
        "uptime_seconds": 3600
      }
    }
  ],
  "summary": {
    "total": 31,
    "running": 26,
    "stopped": 4,
    "attention": 1,
    "protected": 3
  },
  "metrics": {},
  "agent": {},
  "sources": [],
  "manager": {
    "name": "声笺服务管理端",
    "version": "2.0.0",
    "port": 8011
  },
  "checked_at": "2026-11-19T12:00:00+08:00"
}
```

`summary.by_platform` 提供 WSL/Windows 分组统计，`summary.by_kind` 提供 systemd、Compose、容器和 Windows 服务统计。`sources` 用于说明某个数据源是否可用，数据源失败不会阻断其他服务展示。

### 3. 获取单个服务

```http
GET /api/services/detail?service_id=systemd%3Avoxcpm2.service
```

也可以直连管理端使用路径形式：

```http
GET http://localhost:8011/api/services/systemd:voxcpm2.service
```

包含斜杠的 Compose 子服务建议使用查询参数形式，避免反向代理错误解码。

### 4. 执行固定服务操作

推荐通过主页面代理调用：

```http
POST /api/services/action
Content-Type: application/json
X-Service-Manager: 1

{
  "service_id": "docker:redis",
  "action": "restart"
}
```

也可以使用路径形式：

```http
POST /api/services/docker%3Aredis/actions/restart
```

成功返回：

```json
{
  "message": "redis已重启。",
  "service": {"id": "docker:redis", "status": "running"},
  "checked_at": "2026-11-19T12:00:01+08:00"
}
```

冲突或不允许的状态返回 `409`，受保护服务返回 `403`，服务不存在返回 `404`。前端不显示全屏遮罩，操作状态和结果在当前页面内显示。

### 5. 系统与容器指标

```http
GET /api/metrics
GET /api/metrics/history?minutes=60&max_points=720
```

管理端每 5 秒采样一次，内存中保留最近 1 小时，最多 720 个点。不依赖 Prometheus、Grafana 或额外数据库。

`GET /api/metrics` 返回当前快照：

```json
{
  "timestamp": 1790000000.0,
  "time": "2026-11-19T12:00:00+08:00",
  "wsl": {
    "cpu_percent": 18.2,
    "memory": {"used_percent": 43.1},
    "disk": {"used_percent": 61.0},
    "network": {"receive_bytes_per_second": 1200}
  },
  "windows": {
    "cpu_percent": 9.4,
    "memory": {"used_percent": 57.6}
  },
  "gpu": {
    "utilization_percent": 5.0,
    "memory_used_bytes": 9070000000
  },
  "docker": {
    "containers": {
      "redis": {"cpu_percent": 0.3, "memory_used_bytes": 12000000}
    }
  }
}
```

历史接口返回：

```json
{
  "points": [],
  "count": 0,
  "minutes": 60
}
```

### 6. Windows Agent

Windows Agent 使用 Windows Python 3.12 运行，通过 SYSTEM 启动计划任务注册为开机启动项，不依赖 NSSM、WinSW 或 .NET SDK。

- 监听：`127.0.0.1:8012`
- 请求头：`X-Service-Agent-Token`
- 令牌文件：`C:\ProgramData\Shengjian\agent.token`
- 计划任务：`Shengjian Windows Service Agent`
- 安装、启动、重启或卸载需要一次 Windows UAC 确认

主页面代理接口：

```http
GET  /api/agent/status
POST /api/agent/install
POST /api/agent/uninstall
POST /api/agent/start
POST /api/agent/stop
POST /api/agent/restart
```

Agent 只允许扫描 Windows 服务，拒绝不在已发现服务列表中的 ID。非 Windows 系统目录中的本机服务可执行启停；Windows 系统服务和安全组件保持只读。

### 7. 兼容接口

原有声笺音频服务接口继续保留：

```http
GET  /api/service/status
POST /api/service/install
POST /api/service/start
POST /api/service/stop
POST /api/service/uninstall
```

管理端直连对应路径为 `http://localhost:8011/api/service/*`。这些接口只管理 `voxcpm2.service`；新的统一目录接口是其上层扩展。

### 8. 部署脚本

```bash
bash deploy/install_service.sh       # 安装音频服务与管理端
bash deploy/start_service.sh         # 启动并等待健康检查
bash deploy/stop_service.sh          # 停止本次运行，保留开机自启
bash deploy/uninstall_service.sh     # 卸载音频服务，保留管理端
bash deploy/status_service.sh        # 输出音频服务状态 JSON
```

Windows Agent 固定脚本：

```text
deploy/windows_agent.py
deploy/windows_agent_install.ps1
deploy/windows_agent_control.ps1
deploy/windows_agent_uninstall.ps1
```

## 四、豆包语音双向流式合成接口

该接口用于“豆包语音”菜单。浏览器通过本服务的 WebSocket 发起生成，本服务再使用豆包 V3 双向流式协议连接火山引擎。同一连接可以串行执行多次生成；合成完成后音频自动写入音频库。

### 1. 获取配置

GET /api/doubao/config

~~~json
{
  "provider": "豆包语音",
  "configured": false,
  "auth_mode": "none",
  "resource_id": "seed-tts-2.0",
  "resources": {"seed-tts-2.0": "豆包语音 2.0"},
  "voice_type": "zh_female_xiaohe_uranus_bigtts",
  "voices": {
    "zh_female_xiaohe_uranus_bigtts": "小何 2.0 · 自然女声"
  },
  "sample_rate": 24000,
  "sample_rates": [8000, 16000, 22050, 24000, 32000, 44100, 48000],
  "speech_rate": 0,
  "max_text_chars": 5000,
  "context_max_chars": 500
}
~~~

configured=false 表示服务端没有设置 DOUBAO_API_KEY 或 DOUBAO_APP_ID + DOUBAO_ACCESS_TOKEN，此时页面需要临时填写凭证。该接口不会返回任何密钥。

服务端环境变量：

~~~text
DOUBAO_API_KEY
DOUBAO_APP_ID
DOUBAO_ACCESS_TOKEN
DOUBAO_RESOURCE_ID=seed-tts-2.0
DOUBAO_VOICE_TYPE=zh_female_xiaohe_uranus_bigtts
DOUBAO_SAMPLE_RATE=24000
DOUBAO_MAX_TEXT_CHARS=5000
~~~

### 2. 连接语音 WebSocket

ws://localhost:8010/ws/doubao/stream

开始一次生成：

~~~json
{
  "type": "start",
  "api_key": "",
  "app_id": "",
  "access_token": "",
  "voice_type": "zh_female_xiaohe_uranus_bigtts",
  "resource_id": "seed-tts-2.0",
  "sample_rate": 24000,
  "speech_rate": 0,
  "context": "自然、克制的日常交流语气"
}
~~~

凭证字段留空时使用服务端环境变量；填写任一凭证字段时，当前会话必须完整提供该鉴权方式，不会混用服务端 API Key 和页面旧版凭证。

服务端完成连接和 StartSession 后返回：

~~~json
{
  "type": "ready",
  "provider": "豆包语音",
  "resource_id": "seed-tts-2.0",
  "voice_type": "zh_female_xiaohe_uranus_bigtts",
  "auth_mode": "api_key",
  "credential_source": "session",
  "format": "pcm_s16le",
  "channels": 1,
  "sample_rate": 24000,
  "connect_ms": 312,
  "connection_reused": false,
  "connect_id": "连接 ID",
  "log_id": "x-tt-logid"
}
~~~

`connection_reused=true` 表示复用了同一浏览器 WebSocket 下已有的豆包连接，此时 `connect_ms` 是本次新会话的准备耗时。然后发送本轮文本：

~~~json
{"type": "text", "text": "今天先到这里吧，后面的内容整理好再继续。"}
~~~

服务端会发送处理状态、句事件、音频元数据和二进制 PCM：

~~~json
{"type": "processing", "chars": 22, "message": "豆包正在生成首段音频…"}
~~~

~~~json
{"type": "sentence_start", "text": "句子内容", "session_id": "会话 ID"}
~~~

~~~json
{
  "type": "audio_chunk",
  "seq": 1,
  "bytes": 11520,
  "duration": 0.24,
  "sample_rate": 24000,
  "format": "pcm_s16le",
  "channels": 1
}
~~~

元数据之后紧邻一个二进制帧，内容是 16-bit little-endian 单声道 PCM。前端使用 Web Audio AudioBufferSourceNode 和 nextStartTime 连续调度这些片段。

完成时：

~~~json
{
  "type": "done",
  "title": "今天先到这里吧",
  "text": "今天先到这里吧，后面的内容整理好再继续。",
  "format": "pcm_s16le",
  "channels": 1,
  "sample_rate": 24000,
  "chunks": 18,
  "bytes": 207360,
  "duration": 4.32,
  "usage": {"text_words": 22},
  "log_id": "x-tt-logid",
  "latency_ms": {"first_audio": 480, "total": 5210},
  "record": {
    "id": "音频库记录 ID",
    "name": "今天先到这里吧",
    "mode": "doubao",
    "duration": 4.32,
    "audio_url": "/api/audio/音频库记录 ID/file"
  }
}
~~~

服务端会同时把完整 PCM 转换为 WAV 并写入音频库，`record` 是新建的音频库记录。页面在生成结束后直接展示该音频，并广播音频库刷新事件。

停止：

~~~json
{"type": "stop"}
~~~

服务端向豆包发送 CancelSession，已收到的部分会以 cancelled 消息返回，字段与 done 类似；已经生成的片段同样会写入音频库。

错误：

~~~json
{"type": "error", "message": "请填写 API Key，或填写完整的旧版凭证"}
~~~

注意：

- 每次生成先发送一次 `start`，再发送一次 `text`；浏览器 WebSocket 可以保持打开并重复这一流程
- 同一连接、同一凭证和资源 ID 会复用到豆包的 WebSocket；每次生成仍创建独立 session，避免上下文串线
- 凭证、Resource ID 变化或连接失效时，下一次生成会自动重新握手
- context 只支持豆包 2.0 系列，最多 500 字，不会作为正文朗读
- 浏览器临时凭证不得写入 localStorage 或提交到版本库
- 真实调用会产生豆包语音计费，请以火山引擎控制台为准

## 五、VoxCPM2 WebSocket 原生流式接口

连接：

```text
ws://localhost:8010/ws/tts/stream
```

协议是 **JSON 控制消息 + 二进制 PCM s16le 帧**。不是每句发送一个 WAV，而是模型每生成一个音频片段就立即发送。

### 1. 建立会话

客户端：

```json
{
  "type": "start",
  "mode": "custom",
  "language": "Auto",
  "speaker": "natural_female",
  "instruct": "语速适中，像日常交流",
  "context": "用户刚提出一个追问，希望回答简洁、自然。",
  "style": "像日常交流一样自然，重点处稍作停顿，不要夸张",
  "seed": 424242,
  "stabilize_short_sentences": true
}
```

`context` 和 `style` 只用于生成括号内的表演控制，不会朗读，也不会进入最终保存的 `text`。不传时行为与旧版本完全一致。

`seed` 可选；不传时服务端会为本次会话生成固定种子，并在整个会话内复用。`stabilize_short_sentences` 默认开启，只对中性短句启用上一段音频续写；感叹句和疑问句会作为语气边界，不继承上一句的声学状态。

克隆模式需要在以下两种参考素材中二选一。

直接使用音频库中的文件：

```json
{
  "ref_audio_id": "音频库记录 ID",
  "ref_text": "参考音频原话（可选）"
}
```

上传本地文件：

```json
{
  "ref_audio_b64": "data:audio/wav;base64,...",
  "ref_text": "参考音频原话（可选）"
}
```

两种方式不能同时作为音色来源；同时传入时优先使用 `ref_audio_id`。音频库文件会在会话结束后保留。

服务端回复：

```json
{
  "type": "ready",
  "mode": "custom",
  "model": "VoxCPM2",
  "streaming": true,
  "format": "pcm_s16le",
  "channels": 1,
  "sample_rate": 48000,
  "voice_lock": "anchor",
  "reference_source": null,
  "context_chars": 18,
  "style_applied": true,
  "seed": 424242,
  "short_sentence_stability": true
}
```

`voice_lock` 为 `anchor` 时表示预设/设计音色已经绑定固定声音锚点；为 `reference` 时表示直接使用克隆参考音频。克隆会话的 `reference_source` 为 `library` 或 `upload`，其他模式为 `null`。

### 2. 发送文本

```json
{"type": "text", "text": "今天的天气不错！"}
```

也可以在本段更新上下文和风格，更新后立即作用于这一段：

```json
{
  "type": "text",
  "text": "确实很适合出去走走。",
  "context": "用户希望回答简洁、自然。",
  "style": "语气轻快，但不要夸张"
}
```

服务端会自动把上一到两段已播报内容压缩成“最近已播报”摘要，一起放进不朗读的控制段，帮助连续表达保持语气衔接；完整历史不会反复送入模型。

服务端先发送：

```json
{"type": "processing", "text_id": "abc123", "text": "...", "continued": false}
```

`continued=true` 表示当前中性短句通过上一段已生成音频做声学续写。

然后每块音频都会先发送元数据，再发送紧随其后的二进制 PCM：

```json
{
  "type": "audio_chunk",
  "seq": 1,
  "text_id": "abc123",
  "sample_rate": 48000,
  "format": "pcm_s16le",
  "channels": 1,
  "duration": 0.16,
  "bytes": 15360
}
```

二进制帧是 16-bit little-endian 单声道 PCM，可直接转换为 Web Audio `AudioBuffer`。

生成过程中会周期性收到：

```json
{
  "type": "progress",
  "text_id": "abc123",
  "chunks": 8,
  "audio_seconds": 1.28
}
```

本段完成后：

```json
{
  "type": "batch_done",
  "text_id": "abc123",
  "count": 34,
  "sample_rate": 48000,
  "continued": false
}
```

### 3. 结束并保存

```json
{
  "type": "stop",
  "save": true,
  "name": "可选标题",
  "full_text": "完整原文"
}
```

服务端会等待当前推理 worker 退出、拼接已收到的 PCM、保存 WAV，然后返回：

```json
{"type": "done", "record": {"id": "...", "name": "..."}}
```

`save=false` 或没有音频时，`record` 为 `null`。

### 4. 中断

客户端发送 `stop` 后，服务端立即推送：

```json
{"type": "cancelling"}
```

当前生成器完成后推送 `cancelled`，随后执行保存和 `done`。GPU 推理本身不能从外部线程强制终止。

### 5. 错误

```json
{
  "type": "error",
  "code": "BUSY",
  "retryable": true,
  "message": "上一段仍在生成，请稍后再发送"
}
```

### 6. 上下文、风格与短句稳定

VoxCPM2 本身不会理解业务上下文。后端只会把调用方提供的背景和表达风格组合成不朗读的控制信息：

```text
(上下文仅用于理解，不要朗读；表达自然、克制；只朗读括号后的当前文本)当前文本
```

这里不存在针对任何行业、游戏或专业术语的硬编码规则。需要特殊读音、停顿或重音时，应由调用方在正文或 `style` 中明确描述。

短句稳定策略：

- 每个 WebSocket 会话固定一个扩散随机种子，减少相同音色每次重新起句时的随机音高跳变。
- 相邻中性短句会使用上一段真实生成音频作为 continuation prompt，并用严格对应的纯正文作为 `prompt_text`。
- 感叹句和疑问句不会继承上一句音频，避免高音、重音或疑问语气拖到下一句；情绪边界后的第一条中性短句也会重新起句。
- 当前句超过 24 字、上一句超过 48 字，或关闭 `stabilize_short_sentences` 时，继续使用普通独立生成路径。

## 六、流式实现原理

1. `VoxCPM2.generate_streaming()` 增量产出 float32 NumPy 波形。
2. 预设音色和文字设计音色第一次使用时，先生成并缓存固定参考音频；后续分段生成通过 `reference_wav_path` 复用同一音色。
3. 会话固定扩散随机种子；中性短句使用上一段音频做 continuation，感叹句和疑问句主动断开继承。
4. 后端串行调度 GPU 推理，并将每个片段转成 `pcm_s16le`。
5. WebSocket 发送 `audio_chunk` JSON，再发送对应二进制 PCM。
6. 浏览器把 PCM 写入 `AudioBuffer`。
7. 多个 `AudioBufferSourceNode` 使用 `nextStartTime` 连续调度，避免片段之间出现明显空隙。

固定参考音频的缓存键按模式区分：预设模式只使用“音色 ID”，因此修改语速、语气等表达描述不会重新生成声线；设计模式使用“声音描述”，修改描述会生成对应的新锚点。实际生成时只把锚点作为 `reference_wav_path` 使用，不复用锚点文本作为继续生成的前缀。

## 七、当前缺陷与改进方向

当前缺陷：

- 单 GPU 使用全局推理锁，多用户并发时会排队
- 取消只能在下一个小片段边界检查，不能停止当前模型计算
- PCM 未压缩，带宽和磁盘占用高于 Opus/AAC
- 内存中保存整场会话 chunk，超长会话会占用较多内存
- 没有鉴权、限流、重连恢复和丢包补偿

建议改进：

- 增加有界队列和背压，避免生产速度超过网络发送速度
- 使用 Opus 或 AAC 编码，并在浏览器端用 WebCodecs/AudioWorklet 解码
- 在推理循环中增加取消 token，减少停止延迟
- 将多用户请求放入 GPU 任务队列，限制最大会话时长
- 生产环境增加反向代理、鉴权、限流和访问日志
- 高并发场景评估 Nano-VLLM 版 VoxCPM2

VoxCPM2 自身支持原生流式输出，因此当前项目不需要再通过“按句切分 + 每句完整生成”来模拟流式。

## 八、文档查询接口

### 1. 获取 Markdown 与元数据

`GET /api/docs`

```json
{
  "title": "声笺 HTTP / WebSocket 接口文档",
  "markdown": "# 声笺 HTTP / WebSocket 接口文档",
  "updated_at": "2026-11-18T21:30:00+08:00",
  "size": 21800,
  "line_count": 560,
  "raw_url": "/api/docs/raw",
  "swagger_url": "/docs"
}
```

该接口只读，不接受任何参数。`updated_at` 取 `docs/API.md` 的文件修改时间。

### 2. 下载 Markdown 源文件

`GET /api/docs/raw`

返回 `text/markdown; charset=utf-8`，并带有附件下载响应头。修改接口时只更新 `docs/API.md`，阅读页会在下次打开时读取新内容。

## 九、项目文件预览接口

网页“项目文件”页面使用以下只读接口。接口只允许读取项目根目录内的 UTF-8 文本文件，并拒绝绝对路径、`..` 越界、敏感配置和运行时用户数据。

### 1. 获取原始目录树

`GET /api/project/tree`

```json
{
  "project": {
    "name": "声笺",
    "root": "声笺",
    "read_only": true
  },
  "tree": {
    "type": "directory",
    "name": "声笺",
    "path": "",
    "children": []
  },
  "file_count": 58,
  "directory_count": 22,
  "truncated": false,
  "excluded_directories": {
    "models": "本地模型文件",
    "audio_library": "用户音频数据"
  }
}
```

目录节点结构和排序规则：

- 目录节点包含 `type=directory`、`name`、`path` 和 `children`。
- 文件节点包含 `type=file`、`name`、`path`、`size` 和 `previewable`。
- 同一层级内目录在前、文件在后，分别按名称排序。
- `models`、`audio_library`、`voice_anchors`、`outputs`、`.git`、`.venv` 和缓存目录只返回目录节点，不展开内容。
- 单次目录树最多返回 2500 个节点，超过后 `truncated=true`。

### 2. 读取文件内容

`GET /api/project/file?path=web/js/app.js`

```json
{
  "path": "web/js/app.js",
  "name": "app.js",
  "language": "JavaScript",
  "size": 3750,
  "updated_at": "2026-11-18T22:30:00+08:00",
  "line_count": 116,
  "truncated": false,
  "content": "import { api } from \"./api.js\";\n..."
}
```

约束：

- 只接受项目根目录内的相对路径。
- 只预览 UTF-8 文本文件；二进制文件返回 `415`。
- 单个文件最多读取前 512 KB，超出时 `truncated=true`。
- `.env`、私钥等敏感文件返回 `403`。
- 路径越界返回 `400`，文件不存在返回 `404`。
- 接口不写入文件，也不提供在线编辑能力。