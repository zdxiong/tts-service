"""VoxCPM2 应用配置。

所有路径都可以通过环境变量覆盖，默认值相对于项目根目录，
避免把 WSL 用户目录硬编码在业务代码中。
"""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(
    os.environ.get("VOXCPM_ROOT", Path(__file__).resolve().parent.parent)
).expanduser().resolve()


APP_NAME = os.environ.get("VOXCPM_APP_NAME", "声笺").strip() or "声笺"


def _path_from_env(name: str, default: Path) -> Path:
    return Path(os.environ.get(name, default)).expanduser().resolve()


WEB_DIR = _path_from_env("VOXCPM_WEB_DIR", PROJECT_ROOT / "web")
AUDIO_DIR = _path_from_env("VOXCPM_AUDIO_DIR", PROJECT_ROOT / "audio_library")
MODEL_PATH = _path_from_env("VOXCPM_MODEL_PATH", PROJECT_ROOT / "models" / "VoxCPM2")
VOICE_ANCHOR_DIR = _path_from_env(
    "VOXCPM_VOICE_ANCHOR_DIR", PROJECT_ROOT / "voice_anchors"
)

MAX_RESIDENT_MODELS = 1
STREAM_SAMPLE_RATE = int(os.environ.get("VOXCPM_SAMPLE_RATE", "48000"))
MAX_UPLOAD_BYTES = int(os.environ.get("VOXCPM_MAX_UPLOAD_BYTES", 50 * 1024 * 1024))
MAX_TEXT_CHARS = int(os.environ.get("VOXCPM_MAX_TEXT_CHARS", "5000"))
MAX_INSTRUCT_CHARS = int(os.environ.get("VOXCPM_MAX_INSTRUCT_CHARS", "500"))
MAX_CONTEXT_CHARS = int(os.environ.get("VOXCPM_MAX_CONTEXT_CHARS", "2000"))

# Dify 文案创作：只读取服务端环境变量，API Key 不进入前端或接口响应。
DIFY_MAX_QUERY_CHARS = min(
    int(os.environ.get("DIFY_MAX_QUERY_CHARS", str(MAX_TEXT_CHARS))),
    MAX_TEXT_CHARS,
)
DIFY_DEFAULT_SCRIPT_CHARS = min(1200, MAX_TEXT_CHARS)

# VoxCPM2 没有固定 speaker id。这里用自然语言描述预设音色，
# 既保留“音色选择”体验，又直接使用 VoxCPM2 的 voice design 能力。
VOICE_PRESETS: dict[str, str] = {
    "natural_female": "自然、亲切的年轻女声，像日常聊天一样平稳自然，语速适中，不要夸张起伏",
    "warm_female": "温暖柔和的女声，吐字清晰，语气自然，语速稍慢",
    "bright_female": "明亮轻快的年轻女声，带一点笑意，表达自然不过度",
    "calm_male": "沉稳自然的中年男声，低音适中，语速平缓，情绪克制",
    "young_male": "清爽自然的年轻男声，像面对面交谈，语速适中",
    "gentle_male": "温柔克制的男声，声音干净，交流感强，停顿自然",
    "storyteller": "温和的叙事男声，像在讲一个真实的故事，停顿自然，少夸张表演",
    "news_female": "专业清晰的女声播报，发音标准，节奏稳定，语气克制",
}

SPEAKERS = list(VOICE_PRESETS)

# VoxCPM2 会根据文本自动识别语言。这里保留语言元数据，便于音频库记录和兼容旧接口。
LANGUAGES = [
    "Auto",
    "Chinese",
    "English",
    "Japanese",
    "Korean",
    "German",
    "French",
    "Russian",
    "Portuguese",
    "Spanish",
    "Italian",
    "Arabic",
    "Burmese",
    "Danish",
    "Dutch",
    "Finnish",
    "Greek",
    "Hebrew",
    "Hindi",
    "Indonesian",
    "Khmer",
    "Lao",
    "Malay",
    "Norwegian",
    "Polish",
    "Swahili",
    "Swedish",
    "Tagalog",
    "Thai",
    "Turkish",
    "Vietnamese",
]

VALID_MODES = ("custom", "clone", "design")

# 豆包语音 WebSocket 双向流式合成。
# 凭证只从服务端环境变量或当前浏览器会话传入，不写入配置文件。
DOUBAO_WS_URL = os.environ.get(
    "DOUBAO_WS_URL",
    "wss://openspeech.bytedance.com/api/v3/tts/bidirection",
).strip()
DOUBAO_API_KEY = os.environ.get("DOUBAO_API_KEY", "").strip()
DOUBAO_APP_ID = os.environ.get("DOUBAO_APP_ID", "").strip()
DOUBAO_ACCESS_TOKEN = os.environ.get("DOUBAO_ACCESS_TOKEN", "").strip()
DOUBAO_RESOURCE_ID = os.environ.get(
    "DOUBAO_RESOURCE_ID", "seed-tts-2.0"
).strip()
DOUBAO_VOICE_TYPE = os.environ.get(
    "DOUBAO_VOICE_TYPE", "zh_female_xiaohe_uranus_bigtts"
).strip()
DOUBAO_SAMPLE_RATE = int(os.environ.get("DOUBAO_SAMPLE_RATE", "24000"))
DOUBAO_MAX_TEXT_CHARS = int(os.environ.get("DOUBAO_MAX_TEXT_CHARS", "5000"))

DOUBAO_VOICES: dict[str, str] = {
    "zh_female_xiaohe_uranus_bigtts": "小何 2.0 · 自然女声",
    "zh_female_linjianvhai_uranus_bigtts": "邻家女孩 2.0",
    "zh_female_cancan_uranus_bigtts": "知性灿灿 2.0",
    "zh_female_shuangkuaisisi_uranus_bigtts": "爽快思思 2.0",
    "zh_male_m191_uranus_bigtts": "云舟 2.0 · 自然男声",
    "zh_male_taocheng_uranus_bigtts": "小天 2.0",
}
