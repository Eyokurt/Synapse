from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SynapseConfig:
    """
    Centralized, JSON-serializable Configuration Object for Synapse Framework.
    No behavioral constant should be hardcoded in sessions, tools, or engines;
    override via <data_dir>/config.json, session.json, or SynapseConfig(...).
    """

    # Core Engine & Agent Defaults
    default_agent: str = "default"
    max_agentic_iterations: int = 10

    # LLM Defaults
    default_openai_model: str = "gpt-4o-mini"
    openai_reasoning_effort: Optional[str] = None
    default_anthropic_model: str = "claude-3-haiku-20240307"
    default_ollama_model: str = "llama3"
    default_ollama_base_url: str = "http://localhost:11434/v1"
    llm_max_retries: int = 2
    llm_retry_base_delay_sec: float = 0.5
    llm_retry_backoff_multiplier: float = 2.0
    llm_fallback_enabled: bool = True

    # Config-Driven Model Catalog & Multi-Agent Defaults
    models: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    allowed_subagent_models: List[str] = field(default_factory=list)
    subagent_auto_wake: bool = False

    # Audio & VAD Defaults
    audio_sample_rate: int = 16000
    audio_chunk_duration_ms: int = 32  # 512 samples @ 16kHz
    audio_input_device: Optional[int] = None
    audio_output_device: Optional[int] = None
    vad_speech_threshold: float = 0.5
    vad_silence_duration_ms: int = 1500

    # VoiceSession, Streaming TTS, Barge-In & Calibration Defaults
    voice_barge_in_enabled: bool = True
    voice_streaming_tts_enabled: bool = True
    voice_sentence_delimiters: List[str] = field(default_factory=lambda: [".", "!", "?", "\n"])
    voice_min_sentence_chars: int = 12
    voice_calibration_duration_sec: float = 2.0
    voice_calibration_rms_multiplier: float = 2.5

    # Wakeword / KWS Defaults
    wakeword_threshold: float = 0.75
    wakeword_cooldown_sec: float = 1.5
    wakeword_listen_timeout_ms: int = 5000
    wakeword_min_rms: float = 80.0
    wakeword_window_seconds: float = 1.0
    wakeword_inference_stride_samples: int = 1280
    wakeword_mfe_num_filters: int = 40
    wakeword_mfe_fft_length: int = 256
    wakeword_mfe_noise_floor_db: float = -52.0
    wakeword_mfe_pre_emphasis: float = 0.98
    wakeword_agc_target_peak: float = 0.8
    wakeword_agc_max_gain: float = 10.0

    # Session Terminal Defaults
    terminal_default_timeout_sec: float = 30.0
    terminal_max_output_chars: int = 8000

    # File System Tool Defaults
    fs_skip_dirs: List[str] = field(
        default_factory=lambda: [".git", ".venv", "__pycache__", ".pytest_cache", "node_modules"]
    )
    fs_default_max_results: int = 30

    # Memory Compaction Defaults
    memory_compaction_enabled: bool = True
    memory_compaction_threshold_messages: int = 30
    memory_compaction_keep_recent: int = 10

    # Global Long-Term Memory Defaults (optional)
    global_memory_enabled: bool = False
    global_memory_max_entries_in_prompt: int = 20
    summarizer_agent_name: str = "summarizer"
    compactor_agent_name: str = "compactor"

    # Structured Output & Budget Guard Defaults
    structured_output_max_retries: int = 1
    budget_max_tokens: Optional[int] = None
    budget_max_tool_calls: Optional[int] = None
    budget_max_cost_usd: Optional[float] = None
    budget_cost_per_1k_prompt_tokens: float = 0.0
    budget_cost_per_1k_completion_tokens: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SynapseConfig":
        valid_fields = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return cls(**filtered)


# Global default config instance
default_config = SynapseConfig()
