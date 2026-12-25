window.SYNAPSE_DOCS = {
  version: "0.1.0",
  sections: [
    {
      id: "getting-started",
      group: "Getting Started",
      title: "Introduction & Quickstart",
      summary: "Local-first, modular Voice Assistant, Wakeword/KWS, and Multi-Agent framework for Python 3.12+.",
      blocks: [
        {
          type: "p",
          text: "Synapse Framework (distributed as the Python package centrumlib) is a local-first, modular Voice Assistant, Wakeword/Keyword Spotting (KWS), and Multi-Agent framework designed for IDE copilots, autonomous coding agents, and real-time voice pipelines."
        },
        {
          type: "list",
          items: [
            "Zero-Hardcoded-Config: Every behavioral parameter lives in SynapseConfig and can be overridden via config.json, session.json, or Python.",
            "Isolated Multi-Session Agents: Each AgentSession owns its own workspace cwd, SQLite WAL memory, EventBus, ToolRegistry, PermissionPolicy, and SessionTerminal.",
            "Drop-in Dynamic Tools: Decorate Python functions with @synapse_tool and drop them into <data_dir>/tools/ with automatic ToolContext injection.",
            "Local-First Audio & Wakeword: Built-in AudioStreamer, Silero VAD v5 ONNX, Edge Impulse MFE v4 TFLite KWS, openWakeWord, Porcupine, Faster-Whisper STT, and Kokoro/pyttsx3 TTS."
          ]
        },
        {
          type: "h2",
          text: "Installation"
        },
        {
          type: "p",
          text: "Synapse requires Python >= 3.12. Core dependencies (httpx, pydantic, python-dotenv, tzdata on Windows) stay lightweight, while heavy ML and provider SDKs are installed as optional extras via uv or pip."
        },
        {
          type: "code",
          lang: "bash",
          title: "Install with uv (recommended)",
          code: "# Core framework + CLI\nuv add centrumlib\n\n# Add optional extras as needed\nuv add \"centrumlib[openai,anthropic]\"        # Cloud LLM adapters\nuv add \"centrumlib[audio,wakeword,stt,tts]\"  # Full local voice & KWS pipeline\nuv add \"centrumlib[web]\"                     # DuckDuckGo web_search builtin\nuv add \"centrumlib[cuda]\"                    # NVIDIA cuBLAS for GPU inference\nuv add \"centrumlib[dev]\"                     # pytest & pytest-asyncio"
        },
        {
          type: "table",
          headers: ["Extra", "Packages", "Purpose"],
          rows: [
            ["audio", "numpy, onnxruntime, scipy, sounddevice", "Live mic streaming, resampling, Silero VAD v5 ONNX"],
            ["wakeword", "ai-edge-litert, numpy", "Edge Impulse MFE v4 TFLite KWS detector"],
            ["stt", "faster-whisper", "Local speech-to-text transcription"],
            ["tts", "kokoro-onnx, pyttsx3", "Local neural and OS speech synthesis"],
            ["openai", "openai", "OpenAI & OpenAI-compatible (Ollama) LLM adapter"],
            ["anthropic", "anthropic", "Anthropic Claude LLM adapter"],
            ["web", "ddgs", "Built-in search_web DuckDuckGo tool"],
            ["cuda", "nvidia-cublas-cu12", "CUDA acceleration for local inference"],
            ["dev", "pytest, pytest-asyncio", "Test runner and async test fixtures"]
          ]
        },
        {
          type: "h2",
          text: "Quickstart"
        },
        {
          type: "code",
          lang: "python",
          title: "Minimal AgentSession with SynapseStore",
          code: "import asyncio\nfrom synapse.core.session import AgentSession\nfrom synapse.llm.openai import OpenAIAdapter\n\nasync def main():\n    llm = OpenAIAdapter(model=\"gpt-4o-mini\")\n    async with AgentSession(\n        llm=llm,\n        session_id=\"demo-1\",\n        data_dir=\".synapse\",\n        cwd=\".\",\n    ) as session:\n        reply = await session.chat(\"List the files in this workspace and summarize README.md.\")\n        print(reply)\n\nasyncio.run(main())"
        },
        {
          type: "callout",
          variant: "info",
          title: "Initialize your workspace first",
          text: "Run `synapse init .synapse` in your project root to generate config.json, default agent prompts (default.md, compactor.md, summarizer.md), and an example dynamic tool."
        }
      ]
    },
    {
      id: "cli-and-store",
      group: "Getting Started",
      title: "CLI & SynapseStore Layout",
      summary: "Scaffold, inspect, and validate your on-disk Synapse directory using the synapse CLI and SynapseStore.",
      blocks: [
        {
          type: "p",
          text: "Synapse ships with a built-in CLI entrypoint (`synapse = \"synapse.cli:main\"`) and a unified on-disk storage abstraction (`SynapseStore`) that keeps configuration, agent prompts, skills, dynamic tools, and SQLite databases organized in a single `<data_dir>/` directory (default: `.synapse`)."
        },
        {
          type: "h2",
          text: "CLI Commands"
        },
        {
          type: "code",
          lang: "bash",
          title: "Initialize and validate a Synapse directory",
          code: "# Scaffold .synapse/ (or a custom directory) with config.json, prompts, and example_tool.py\nsynapse init .synapse\n\n# Skip creating tools/example_tool.py\nsynapse init .synapse --no-example\n\n# Validate config.json, agents/*.md, skills/*.md, and dynamic tools/*.py\nsynapse check .synapse\n\n# Also print the full contents of config.json, agents, and skills\nsynapse check .synapse --content"
        },
        {
          type: "p",
          text: "`synapse check` validates JSON syntax and schema for `config.json` (both `SynapseConfig` and `SecurityConfig`), ensures `agents/*.md` prompts exist and are non-empty, lists global `skills/*.md`, and imports every `tools/*.py` module to verify `@synapse_tool` signatures, categories, and `ToolContext` injection. It exits with code 0 on success or 1 if any error is found."
        },
        {
          type: "h2",
          text: "Directory Layout"
        },
        {
          type: "code",
          lang: "bash",
          title: "<data_dir>/ on-disk layout managed by SynapseStore",
          code: ".synapse/\n├── config.json                 # Global SynapseConfig, SecurityConfig, and builtin tools\n├── memory.db                   # SQLite WAL chat history (isolated per session_id)\n├── global_memory.db            # Optional cross-session long-term facts (SQLite WAL)\n├── agents/\n│   ├── default.md              # Default agent system prompt\n│   ├── compactor.md            # Prompt used by MemoryCompactor\n│   └── summarizer.md           # Prompt used by SessionSummarizer\n├── skills/                     # Global *.md skills injected into all sessions\n├── tools/                      # Global *.py @synapse_tool modules\n└── sessions/\n    └── <session_id>/\n        ├── session.json        # Persisted session config, cwd, agent_name, security\n        ├── skills/             # Session-specific *.md skills (override global by name)\n        └── tools/              # Session-specific *.py tools (override global by name)"
        },
        {
          type: "h2",
          text: "Default config.json Structure"
        },
        {
          type: "code",
          lang: "json",
          title: "Auto-generated .synapse/config.json",
          code: "{\n  \"synapse\": {\n    \"default_agent\": \"default\",\n    \"max_agentic_iterations\": 10,\n    \"memory_compaction_enabled\": true,\n    \"global_memory_enabled\": false\n  },\n  \"security\": {\n    \"level\": \"workspace_safe\",\n    \"profiles\": { \"read_only\": {}, \"workspace_safe\": {}, \"supervised\": {}, \"full_access\": {} },\n    \"allowed_paths\": [],\n    \"denied_path_patterns\": [\".env\", \".env.*\", \"*.pem\", \"*.key\", \".git\", \".git/*\"],\n    \"disabled_tools\": [],\n    \"allow_network\": true,\n    \"command_timeout_sec\": 30.0\n  },\n  \"tools\": {\n    \"builtins\": [\"file_system\", \"system\"],\n    \"enable_terminal\": true\n  }\n}"
        }
      ]
    },
    {
      id: "agent-session",
      group: "Core Architecture",
      title: "AgentSession & Multi-Session Isolation",
      summary: "Isolated session containers with streaming, dynamic system prompts, and independent workspaces.",
      blocks: [
        {
          type: "p",
          text: "`AgentSession` is the primary high-level orchestrator for IDE and multi-agent environments. Each session is completely isolated: it owns its own `session_id`, workspace `cwd`, `Memory` or `SQLiteMemory`, `EventBus`, `ToolRegistry`, `PermissionPolicy`, `SessionTerminal`, and `AgentEngine`."
        },
        {
          type: "h2",
          text: "Configuration Precedence"
        },
        {
          type: "p",
          text: "When an `AgentSession` initializes, both `SynapseConfig` and `SecurityConfig` resolve in strict priority order: explicit constructor argument > persisted `sessions/<session_id>/session.json` > global `<data_dir>/config.json` > built-in dataclass defaults."
        },
        {
          type: "h2",
          text: "Chatting & Streaming"
        },
        {
          type: "code",
          lang: "python",
          title: "Agentic chat() and live token chat_stream()",
          code: "async with AgentSession(llm=llm, data_dir=\".synapse\", cwd=\"/repo\") as session:\n    # Agentic tool-calling loop (agentic_mode=True by default)\n    answer = await session.chat(\"Find all TODO comments in src/\", agentic_mode=True)\n\n    # Live token streaming (emits 'on_token' per chunk and 'on_response' on finish)\n    async for token in session.chat_stream(\"Explain the architecture in 3 bullets.\"):\n        print(token, end=\"\", flush=True)"
        },
        {
          type: "h2",
          text: "Dynamic System Prompts"
        },
        {
          type: "p",
          text: "Synapse composes the live system prompt from four ordered layers: (1) agent prompt (`agents/<agent_name>.md` or explicit `system_prompt`), (2) `# Active Skills` from global + session `skills/*.md`, (3) `# Global Long-Term Memory` facts (when enabled), and (4) `# Dynamic Runtime Context` sections added at runtime."
        },
        {
          type: "code",
          lang: "python",
          title: "Mutating the live system prompt without clearing history",
          code: "# Inject or update a named runtime context block\nkey = session.add_system_prompt(\n    \"Active editor file: src/main.py (lines 10-45 selected)\",\n    key=\"editor_context\",\n)\n\n# Later, remove the section and re-sync the system message in-place\nsession.remove_system_prompt(\"editor_context\")"
        },
        {
          type: "h2",
          text: "Key AgentSession Methods"
        },
        {
          type: "table",
          headers: ["Method", "Description"],
          rows: [
            ["await chat(user_input, agentic_mode=True)", "Runs compaction if needed, then executes AgentEngine.process()."],
            ["async for t in chat_stream(user_input)", "Runs compaction if needed, then streams tokens via AgentEngine.process_stream()."],
            ["add_system_prompt(content, key=None)", "Adds or updates a named dynamic prompt section and syncs memory in-place."],
            ["remove_system_prompt(key)", "Removes a named dynamic prompt section and re-syncs memory."],
            ["set_permission(level)", "Changes active PermissionProfile at runtime and persists to session.json."],
            ["add_tool(func, category=None, description=None)", "Registers a custom sync or async Python function at runtime."],
            ["reload_tools()", "Re-scans global and session tools/*.py directories and registers discovered tools."],
            ["reload_skills()", "Re-reads global and session skills/*.md files from SynapseStore."],
            ["enable_tool(name) / disable_tool(name)", "Toggles a tool in SecurityConfig.disabled_tools and persists to session.json."],
            ["await compact()", "Manually triggers MemoryCompactor.compact_if_needed()."],
            ["await close()", "Runs SessionSummarizer (if global memory enabled), kills terminal subprocesses, closes DBs."]
          ]
        }
      ]
    },
    {
      id: "security-and-permissions",
      group: "Security",
      title: "Security & Permission Profiles",
      summary: "Runtime-mutable PermissionPolicy with editable profiles, workspace path jailing, secret protection, and human-in-the-loop approvals.",
      blocks: [
        {
          type: "p",
          text: "Every tool invocation in `AgentSession` passes through `ToolRegistry.before_execute` -> `PermissionPolicy.authorize()`. Security rules are driven by editable `PermissionProfile` definitions in `config.json` and `session.json`, allowing you to customize built-in levels or define your own named profiles."
        },
        {
          type: "h2",
          text: "Built-in PermissionLevel Profiles"
        },
        {
          type: "table",
          headers: ["Profile", "Read", "Write", "Exec", "Network", "Workspace Jail", "Require Approval"],
          rows: [
            ["read_only", "Yes", "No", "No", "Yes", "Yes", "[]"],
            ["workspace_safe (default)", "Yes", "Yes", "Yes", "Yes", "Yes", "[]"],
            ["supervised", "Yes", "Yes", "Yes", "Yes", "Yes", "[\"write\", \"exec\"]"],
            ["full_access", "Yes", "Yes", "Yes", "Yes", "No", "[]"]
          ]
        },
        {
          type: "h2",
          text: "Workspace Path Jail & Protected Files"
        },
        {
          type: "p",
          text: "When `enforce_workspace_jail` is `true`, `PermissionPolicy.validate_path()` resolves any `filepath` or `path` argument against `session.cwd` and enforces two checks:"
        },
        {
          type: "list",
          items: [
            "Protected path deny-list: Blocks matching basenames or relative paths against `denied_path_patterns` (defaults: `.env`, `.env.*`, `*.pem`, `*.key`, `.git`, `.git/*`).",
            "Allowed roots check: Ensures the resolved path stays inside `session.cwd` or an explicitly listed directory in `SecurityConfig.allowed_paths`.",
            "Dangerous command filter: For `run_command`, blocks regex matches in `denied_command_patterns` (e.g. `rm -rf /`, `format C:`, `shutdown`, `reboot`, `curl ... | sh/bash`)."
          ]
        },
        {
          type: "h2",
          text: "Human-in-the-Loop Approval & Audit Events"
        },
        {
          type: "code",
          lang: "python",
          title: "Supervised mode with approval_callback and on_security_event",
          code: "from synapse.core.security import PermissionLevel\nfrom synapse.core.session import AgentSession\n\nasync def approve_tool(tool_name: str, args: dict) -> bool:\n    ans = input(f\"Allow {tool_name}({args})? [y/N]: \")\n    return ans.strip().lower() == \"y\"\n\nsession = AgentSession(\n    llm=llm,\n    data_dir=\".synapse\",\n    permission_level=PermissionLevel.SUPERVISED,\n    approval_callback=approve_tool,\n)\n\n@session.event_bus.on(\"on_security_event\")\nasync def audit_log(event: dict):\n    # event keys: session_id, tool, allowed, reason, level\n    print(f\"[AUDIT] {event['tool']} -> {event['allowed']} ({event['reason']})\")"
        },
        {
          type: "callout",
          variant: "warning",
          title: "Missing approval_callback fails closed",
          text: "If a profile's `require_approval_for` matches a tool's category or name and no `approval_callback` is configured, `PermissionPolicy.authorize()` denies execution by default."
        }
      ]
    },
    {
      id: "session-terminal",
      group: "Core Architecture",
      title: "SessionTerminal & Live Streaming",
      summary: "Per-session isolated shell execution with live stdout/stderr streaming, EventBus broadcasting, and clean process teardown.",
      blocks: [
        {
          type: "p",
          text: "Each `AgentSession` creates a dedicated `SessionTerminal` bound to the session's `cwd` and merged environment variables (`{**os.environ, **(env or {})}`). When `enable_terminal_tool=True`, the session automatically registers the `run_command(command, timeout=None)` tool for the LLM."
        },
        {
          type: "h2",
          text: "Live EventBus Streaming (on_terminal_output)"
        },
        {
          type: "p",
          text: "Both `terminal.run()` and `terminal.stream()` emit a `TerminalChunk(session_id, stream, line)` dataclass to `EventBus` under the `on_terminal_output` event as each line arrives from `stdout` or `stderr`. This allows IDEs, CLIs, and WebSocket servers to render live command output in real time."
        },
        {
          type: "code",
          lang: "python",
          title: "Subscribing to live terminal output or streaming directly",
          code: "from synapse.tools.terminal import TerminalChunk\n\n# 1. Subscribe via EventBus (receives chunks from LLM run_command calls too)\n@session.event_bus.on(\"on_terminal_output\")\nasync def on_chunk(chunk: TerminalChunk):\n    print(f\"[{chunk.session_id}:{chunk.stream}] {chunk.line}\")\n\n# 2. Or stream directly from SessionTerminal\nasync for chunk in session.terminal.stream(\"pytest -q\", timeout=60.0):\n    print(chunk.stream, chunk.line)"
        },
        {
          type: "h2",
          text: "CommandResult & Timeouts"
        },
        {
          type: "p",
          text: "`terminal.run(command, timeout=None)` returns a `CommandResult(command, exit_code, stdout, stderr, timed_out)` object. Its `format_for_llm(max_chars)` method formats exit code, timeout status, stdout, and stderr while truncating output to `config.terminal_max_output_chars` (default: 8000). On `session.close()`, `terminal.close()` kills all active subprocesses owned by that session."
        }
      ]
    },
    {
      id: "dynamic-tools",
      group: "Tools & Extensions",
      title: "Dynamic Tools & Built-in IDE Toolkit",
      summary: "Create drop-in @synapse_tool functions with automatic ToolContext injection and use Synapse's built-in IDE toolkits.",
      blocks: [
        {
          type: "p",
          text: "Synapse supports three ways to register tools: (1) built-in toolkits (`file_system`, `system`, `web_search`), (2) drop-in Python files in `<data_dir>/tools/*.py` or `sessions/<id>/tools/*.py` decorated with `@synapse_tool`, and (3) runtime registration via `session.add_tool()`."
        },
        {
          type: "h2",
          text: "Drop-in @synapse_tool & ToolContext Auto-Injection"
        },
        {
          type: "p",
          text: "Decorate any sync or async function with `@synapse_tool(category=..., description=...)`. Valid security categories are `\"read\"`, `\"write\"`, `\"exec\"`, `\"network\"`, and `\"custom\"`. If a parameter is annotated as `ToolContext`, `ToolRegistry` automatically hides it from the LLM JSON schema and injects the live `ToolContext(session_id, cwd, terminal, event_bus)` at call time."
        },
        {
          type: "code",
          lang: "python",
          title: ".synapse/tools/git_helpers.py",
          code: "from synapse.tools.dynamic import ToolContext, synapse_tool\n\n@synapse_tool(category=\"read\")\nasync def git_branch(ctx: ToolContext) -> str:\n    \"\"\"Return the current git branch for this session's workspace.\"\"\"\n    result = await ctx.terminal.run(\"git rev-parse --abbrev-ref HEAD\")\n    return result.stdout.strip() or result.stderr.strip()"
        },
        {
          type: "code",
          lang: "python",
          title: "Runtime registration and hot-reloading",
          code: "# Register a function directly on a live session\nsession.add_tool(my_helper_fn, category=\"read\", description=\"Inspect cache\")\n\n# Hot-reload all *.py files from <data_dir>/tools/ and sessions/<id>/tools/\nloaded_names = session.reload_tools()\nif session.tool_load_errors:\n    print(\"Load errors:\", session.tool_load_errors)"
        },
        {
          type: "h2",
          text: "Built-in IDE Tools"
        },
        {
          type: "table",
          headers: ["Toolkit", "Tool Name", "Signature", "Category", "Description"],
          rows: [
            ["file_system", "read_file", "(filepath: str) -> str", "read", "Reads and returns UTF-8 file contents."],
            ["file_system", "write_file", "(filepath: str, content: str) -> str", "write", "Writes or overwrites a UTF-8 file."],
            ["file_system", "edit_file", "(filepath: str, target: str, replacement: str) -> str", "write", "Replaces exact target substring occurrences in a file."],
            ["file_system", "list_directory", "(path: str) -> List[str]", "read", "Lists file and directory names in path."],
            ["file_system", "grep_search", "(pattern: str, path: str = '.', max_results: Optional[int] = None) -> str", "read", "Case-insensitive substring search skipping fs_skip_dirs."],
            ["file_system", "find_files", "(name_pattern: str, path: str = '.', max_results: Optional[int] = None) -> List[str]", "read", "Case-insensitive filename search skipping fs_skip_dirs."],
            ["system", "get_current_time", "(timezone: str = 'local') -> str", "read", "Returns current date/time in local, UTC, or any IANA timezone."],
            ["system", "execute_python", "(code: str) -> str", "exec", "Executes Python code in an empty dict namespace and captures stdout."],
            ["web_search", "search_web", "(query: str, max_results: int = 5) -> str", "network", "Searches DuckDuckGo via ddgs and formats titles, URLs, and snippets."],
            ["terminal", "run_command", "(command: str, timeout: Optional[int] = None) -> str", "exec", "Auto-registered when enable_terminal_tool=True; runs in SessionTerminal."]
          ]
        }
      ]
    },
    {
      id: "memory-and-compaction",
      group: "Memory",
      title: "Memory, Compaction & Global Memory",
      summary: "In-memory and SQLite WAL persistence, safe tool-pair compaction, and optional cross-session long-term fact extraction.",
      blocks: [
        {
          type: "p",
          text: "Synapse provides two conversation memory backends (`Memory` in-RAM and `SQLiteMemory` on-disk with WAL mode), automatic conversation compaction via `MemoryCompactor`, and an optional cross-session `GlobalMemoryStore` populated by `SessionSummarizer`."
        },
        {
          type: "h2",
          text: "SQLiteMemory (WAL Mode)"
        },
        {
          type: "p",
          text: "When `data_dir` or `db_path` is provided to `AgentSession`, conversation turns are persisted in `<data_dir>/memory.db` with `PRAGMA journal_mode=WAL` and `PRAGMA busy_timeout=5000`. All queries are scoped by `session_id`, consecutive duplicate messages are deduplicated, and `set_system_message()` updates the first system message in-place."
        },
        {
          type: "h2",
          text: "MemoryCompactor & agents/compactor.md"
        },
        {
          type: "p",
          text: "When `memory_compaction_enabled=True` (default) and message count exceeds `memory_compaction_threshold_messages` (default: 30), `AgentSession.compact()` summarizes older turns using `<data_dir>/agents/compactor.md` and replaces them with a `[Compacted Conversation Summary]` system message while keeping the most recent `memory_compaction_keep_recent` (default: 10) messages."
        },
        {
          type: "callout",
          variant: "info",
          title: "Safe Tool-Call Pair Splitting",
          text: "`MemoryCompactor._safe_split_index()` ensures the kept recent slice never begins with an orphaned `tool` role message, preserving valid `assistant(tool_calls) -> tool` sequences for all LLM APIs."
        },
        {
          type: "h2",
          text: "GlobalMemoryStore & SessionSummarizer"
        },
        {
          type: "p",
          text: "Set `global_memory_enabled=True` in `SynapseConfig` to enable cross-session long-term memory in `<data_dir>/global_memory.db` (SQLite WAL). On `session.close()`, `SessionSummarizer` runs with `summarizer_llm` (defaults to the session LLM, or pass a cheaper model) and `<data_dir>/agents/summarizer.md` to extract a JSON array of durable facts. Future sessions automatically inject up to `global_memory_max_entries_in_prompt` (default: 20) facts into their system prompt."
        },
        {
          type: "code",
          lang: "python",
          title: "Enabling global memory with a dedicated cheap summarizer LLM",
          code: "from synapse.config import SynapseConfig\nfrom synapse.core.session import AgentSession\n\ncfg = SynapseConfig(\n    memory_compaction_enabled=True,\n    memory_compaction_threshold_messages=30,\n    memory_compaction_keep_recent=10,\n    global_memory_enabled=True,\n    global_memory_max_entries_in_prompt=20,\n)\n\nasync with AgentSession(\n    llm=main_llm,\n    summarizer_llm=cheap_llm,\n    data_dir=\".synapse\",\n    config=cfg,\n) as session:\n    await session.chat(\"Remember that our API uses snake_case everywhere.\")\n# On exit, SessionSummarizer extracts durable facts into .synapse/global_memory.db"
        }
      ]
    },
    {
      id: "audio-and-wakeword",
      group: "Audio & Voice",
      title: "Audio, VAD, Wakeword & VoiceLoop",
      summary: "End-to-end local voice pipeline with automatic resampling, Silero VAD v5 ONNX, Edge Impulse MFE v4 TFLite KWS, openWakeWord, Porcupine, STT, and TTS.",
      blocks: [
        {
          type: "p",
          text: "Synapse's audio stack captures 16 kHz mono float32 microphone audio, detects wakewords locally, segments speech with Silero VAD v5 ONNX, and feeds utterances into `AgentEngine.process_audio()` for STT -> LLM -> TTS."
        },
        {
          type: "h2",
          text: "AudioStreamer & SileroVAD v5 ONNX"
        },
        {
          type: "list",
          items: [
            "AudioStreamer: Opens the default input device at its native sample rate via sounddevice and resamples every block to exact target_chunk_size (512 samples = 32 ms @ 16 kHz).",
            "SileroVAD: Auto-downloads silero_vad.onnx (~1.8 MB) on first use, maintains the v5 64-sample context buffer (32 @ 8 kHz) and RNN state tensor (2, 1, 128), and returns True when speech probability >= vad_speech_threshold (default: 0.5)."
          ]
        },
        {
          type: "h2",
          text: "Wakeword Detectors (BaseWakeWordDetector)"
        },
        {
          type: "p",
          text: "All wakeword detectors inherit from `BaseWakeWordDetector`, accept 1D float32 audio chunks in `[-1.0, 1.0]`, and return `WakeWordResult(detected, score, threshold, engine, keyword)`."
        },
        {
          type: "table",
          headers: ["Detector", "Backend", "Key Features"],
          rows: [
            ["TFLiteMFEDetector", "ai-edge-litert / tflite-runtime / tf.lite", "Pure-NumPy Edge Impulse MFE v4 DSP parity (pre-emphasis 0.98, 40 Mel filters, 256 FFT, -52 dB floor), bounded AGC, buffer-level RMS gate, int8 & float32 TFLite models, near-miss diagnostic hook."],
            ["OpenWakeWordDetector", "openwakeword (ONNX)", "Automatic 1280-sample int16 frame buffering, RMS energy gate, configurable cooldown."],
            ["PorcupineDetector", "pvporcupine", "Picovoice Porcupine .ppn keyword models, automatic frame buffering, native handle cleanup in close()."]
          ]
        },
        {
          type: "h2",
          text: "VoiceLoop Orchestration"
        },
        {
          type: "code",
          lang: "python",
          title: "Wakeword-gated VoiceLoop with TFLiteMFEDetector",
          code: "from synapse.audio.voice_loop import VoiceLoop\nfrom synapse.audio.wakeword.tflite_mfe import TFLiteMFEDetector\n\ndetector = TFLiteMFEDetector(\n    model_path=\"models/hey_synapse_int8.tflite\",\n    threshold=0.75,\n    keyword=\"hey_synapse\",\n)\n\nloop = VoiceLoop(wakeword=detector)\nloop.on_wakeword_detected = lambda res: print(f\"Wakeword: {res.keyword} ({res.score:.2f})\")\nloop.on_speech_start = lambda: print(\"Listening...\")\nloop.on_speech_end = lambda audio: print(f\"Captured {len(audio)} samples for STT\")\n\nloop.start()  # Press Ctrl+C to stop"
        },
        {
          type: "h2",
          text: "STT & TTS Adapters & Native VoiceSession"
        },
        {
          type: "p",
          text: "Pass any `BaseSTTAdapter` and `BaseTTSAdapter` directly into `AgentSession(llm=..., stt_adapter=..., tts_adapter=...)` or wrap the entire pipeline with `VoiceSession`. `VoiceSession` unifies `WakeWord`, async `VoiceLoop.start_async()`, `AudioStreamer.flush()`, `STT`, `AgentSession`, **Sentence-Level Streaming TTS** (`SentenceStreamSplitter`), `AudioPlayer`, and **Barge-In** interruption (`interrupt()` / `on_barge_in`). Use `list_audio_devices()` and `calibrate_noise_floor()` from `synapse.audio.utils` for programmatic audio setup."
        }
      ]
    },
    {
      id: "mcp-resilience-approval-telemetry",
      group: "Platform",
      title: "MCP, Resilience, Subagents, Approval & Telemetry",
      summary: "Zero-dependency MCP client, LLM fallback/retry, isolated subagent delegation, structured library-level Approval API, and EventBus telemetry.",
      blocks: [
        {
          type: "h2",
          text: "MCP Client Adapter (Zero Extra Dependencies)"
        },
        {
          type: "p",
          text: "Configure external MCP servers under `config.json -> tools.mcp_servers` (`transport: \"stdio\"` or `\"http\"`). When `async with AgentSession(...)` starts (or `await session.connect_mcp_servers()` is called), `MCPManager` discovers remote tools, registers their JSON Schemas via `ToolRegistry.register_external()`, and automatically enforces `PermissionPolicy` on every call."
        },
        {
          type: "h2",
          text: "LLM Fallback, Retry & Anthropic Streaming"
        },
        {
          type: "p",
          text: "Wrap ordered adapters with `FallbackLLMAdapter([primary, backup], config=cfg)` for exponential backoff retries and automatic failover across both `generate()` and `generate_stream()`. `AnthropicAdapter` also supports native `generate_stream()` alongside `OpenAIAdapter` and `OllamaAdapter`."
        },
        {
          type: "h2",
          text: "Subagent Delegation"
        },
        {
          type: "p",
          text: "Call `await session.spawn_subagent(task, permission_level=\"read_only\")` to run a subtask in an isolated child `AgentSession` with restricted permissions and `on_subagent_start` / `on_subagent_end` events. Optionally expose it to the LLM with `session.enable_delegation_tool()`."
        },
        {
          type: "h2",
          text: "Async Multi-Agent Runtime, Mailbox & Config-Driven Model Selection"
        },
        {
          type: "p",
          text: "Launch parallel non-blocking subagents with `await session.spawn_background_subagent(task, role=..., model=\"fast\", permission_level=\"read_only\")`. The parent continues immediately while subagents run; inspect live status and conversation logs via `list_subagents()`, `get_subagent_status(id)`, `get_subagent_messages(id)`, or send follow-up/peer messages via `AgentBroker` (`send_agent_message()`). Configure allowed model aliases in `config.json -> synapse.models` and `allowed_subagent_models`."
        },
        {
          type: "h2",
          text: "Shared Blackboard, Background Tasks & Unified Event Stream"
        },
        {
          type: "p",
          text: "Share structured state across parent and subagents via `session.blackboard` (`set_state`, `get_state`, `watch`, `snapshot`/`restore`). Run non-blocking shell jobs via `await session.start_background_command(...)` with automatic inbox completion notifications. For IDE, WebSocket, or SSE integrations, consume every event from a single generator: `async for ev in session.stream_events(output_format=\"raw\" | \"dict\" | \"jsonl\" | \"sse\"): ...`."
        },
        {
          type: "h2",
          text: "Structured Output, Checkpoints, Middleware & BudgetGuard"
        },
        {
          type: "p",
          text: "Enforce Pydantic schemas with automatic repair retries via `await session.chat_structured(prompt, MyModel)`. Save and rewind conversation + blackboard state with `cid = session.checkpoint()` and `await session.rewind(cid)`. Attach cross-cutting hooks (`before_llm_call`, `after_llm_call`, `before_tool_result`, `on_error`) on `session.middleware`, and enforce token/tool/cost ceilings via `SynapseConfig.budget_max_tokens`, `budget_max_tool_calls`, and `budget_max_cost_usd`."
        }
      ]
    },
    {
      id: "configuration-reference",
      group: "Reference",
      title: "SynapseConfig Reference",
      summary: "Complete reference of every SynapseConfig field, type, default value, and the Zero-Hardcoded-Config philosophy.",
      blocks: [
        {
          type: "p",
          text: "Synapse follows a strict Zero-Hardcoded-Config philosophy: no behavioral constant is hardcoded inside sessions, tools, or engines. Every parameter is defined on `SynapseConfig` (`synapse/config.py`), JSON-serializable via `to_dict()` / `from_dict()`, and overridable in `<data_dir>/config.json`, `session.json`, or Python."
        },
        {
          type: "table",
          headers: ["Field", "Type", "Default", "Purpose"],
          rows: [
            ["default_agent", "str", "\"default\"", "Default agent prompt name loaded from agents/<name>.md."],
            ["max_agentic_iterations", "int", "10", "Maximum tool-calling iterations per AgentEngine.process() turn."],
            ["default_openai_model", "str", "\"gpt-4o-mini\"", "Default model name for OpenAIAdapter."],
            ["default_anthropic_model", "str", "\"claude-3-haiku-20240307\"", "Default model name for AnthropicAdapter."],
            ["default_ollama_model", "str", "\"llama3\"", "Default model name for local Ollama adapter."],
            ["default_ollama_base_url", "str", "\"http://localhost:11434/v1\"", "Base URL for OpenAI-compatible Ollama endpoint."],
            ["llm_max_retries", "int", "2", "Retry count per LLM adapter in FallbackLLMAdapter."],
            ["llm_retry_base_delay_sec", "float", "0.5", "Initial exponential backoff delay (seconds) between LLM retries."],
            ["llm_retry_backoff_multiplier", "float", "2.0", "Exponential multiplier for retry backoff."],
            ["llm_fallback_enabled", "bool", "True", "Enable failover to backup adapters in FallbackLLMAdapter."],
            ["models", "Dict[str, Dict]", "{}", "Named model/provider catalog configurable in config.json."],
            ["allowed_subagent_models", "List[str]", "[]", "Allowlist of model aliases parent agents may select for subagents."],
            ["subagent_auto_wake", "bool", "False", "Automatically trigger a parent turn when a background subagent completes."],
            ["structured_output_max_retries", "int", "1", "Automatic JSON/schema repair retries for chat_structured()."],
            ["budget_max_tokens", "Optional[int]", "None", "Maximum cumulative tokens per session before BudgetExceededError."],
            ["budget_max_tool_calls", "Optional[int]", "None", "Maximum tool calls per session before BudgetExceededError."],
            ["budget_max_cost_usd", "Optional[float]", "None", "Maximum estimated USD spend per session before BudgetExceededError."],
            ["audio_sample_rate", "int", "16000", "Target audio sample rate (Hz) for streamer, VAD, and KWS."],
            ["audio_chunk_duration_ms", "int", "32", "Audio chunk duration in ms (512 samples @ 16 kHz)."],
            ["audio_input_device", "Optional[int]", "None", "Optional sounddevice input device index."],
            ["audio_output_device", "Optional[int]", "None", "Optional sounddevice output device index."],
            ["vad_speech_threshold", "float", "0.5", "Silero VAD probability threshold to classify a chunk as speech."],
            ["vad_silence_duration_ms", "int", "1500", "Trailing silence duration (ms) before ending speech capture."],
            ["voice_barge_in_enabled", "bool", "True", "Allow user speech/wakeword to interrupt active TTS playback."],
            ["voice_streaming_tts_enabled", "bool", "True", "Split streamed tokens into sentences for low-latency TTS."],
            ["voice_sentence_delimiters", "List[str]", "[\".\", \"!\", \"?\", \"\\n\"]", "Sentence boundary characters for SentenceStreamSplitter."],
            ["voice_min_sentence_chars", "int", "12", "Minimum sentence length before flushing to streaming TTS."],
            ["voice_calibration_duration_sec", "float", "2.0", "Default duration for ambient noise calibration."],
            ["voice_calibration_rms_multiplier", "float", "2.5", "Multiplier over ambient RMS to recommend wakeword_min_rms."],
            ["wakeword_threshold", "float", "0.75", "Default detection score threshold for TFLiteMFEDetector."],
            ["wakeword_cooldown_sec", "float", "1.5", "Refractory cooldown (seconds) between wakeword triggers."],
            ["wakeword_listen_timeout_ms", "int", "5000", "Max time (ms) VoiceLoop stays awake without speech after trigger."],
            ["wakeword_min_rms", "float", "80.0", "Buffer-level RMS energy gate (int16 scale) to skip silent frames."],
            ["wakeword_window_seconds", "float", "1.0", "Rolling audio window length (seconds) for TFLiteMFEDetector."],
            ["wakeword_inference_stride_samples", "int", "1280", "Samples between consecutive TFLite KWS inferences."],
            ["wakeword_mfe_num_filters", "int", "40", "Number of Mel filterbank channels for Edge Impulse MFE v4."],
            ["wakeword_mfe_fft_length", "int", "256", "FFT length for Edge Impulse MFE v4 power spectrum."],
            ["wakeword_mfe_noise_floor_db", "float", "-52.0", "Noise floor (dB) for MFE normalization."],
            ["wakeword_mfe_pre_emphasis", "float", "0.98", "Pre-emphasis filter coefficient matching SpeechPy."],
            ["wakeword_agc_target_peak", "float", "0.8", "Target peak amplitude for bounded AGC on quiet microphones."],
            ["wakeword_agc_max_gain", "float", "10.0", "Maximum gain multiplier applied by bounded AGC."],
            ["terminal_default_timeout_sec", "float", "30.0", "Default timeout (seconds) for SessionTerminal commands."],
            ["terminal_max_output_chars", "int", "8000", "Maximum characters returned by CommandResult.format_for_llm()."],
            ["fs_skip_dirs", "List[str]", "[\".git\", \".venv\", \"__pycache__\", \".pytest_cache\", \"node_modules\"]", "Directory names skipped by grep_search and find_files."],
            ["fs_default_max_results", "int", "30", "Default result limit for grep_search and find_files."],
            ["memory_compaction_enabled", "bool", "True", "Enable automatic MemoryCompactor before chat turns."],
            ["memory_compaction_threshold_messages", "int", "30", "Message count threshold that triggers compaction."],
            ["memory_compaction_keep_recent", "int", "10", "Number of recent non-system messages preserved verbatim."],
            ["global_memory_enabled", "bool", "False", "Enable cross-session GlobalMemoryStore and SessionSummarizer."],
            ["global_memory_max_entries_in_prompt", "int", "20", "Maximum global facts injected into a session's system prompt."],
            ["summarizer_agent_name", "str", "\"summarizer\"", "Agent prompt filename (agents/<name>.md) for SessionSummarizer."],
            ["compactor_agent_name", "str", "\"compactor\"", "Agent prompt filename (agents/<name>.md) for MemoryCompactor."]
          ]
        }
      ]
    },
    {
      id: "license-and-attribution",
      group: "Reference",
      title: "License & Attribution",
      summary: "Apache License 2.0 terms and mandatory NOTICE attribution requirements.",
      blocks: [
        {
          type: "p",
          text: "Synapse Framework is licensed under the Apache License, Version 2.0 (Copyright 2026 Eyüp Çınar Kurt, https://github.com/Eyokurt/Synapse)."
        },
        {
          type: "callout",
          variant: "warning",
          title: "Mandatory NOTICE & Attribution",
          text: "Redistributions and derivative works MUST retain the repository's NOTICE file and provide visible attribution: \"Powered by Synapse Framework\"."
        },
        {
          type: "code",
          lang: "bash",
          title: "NOTICE file",
          code: "Synapse Framework\nCopyright 2026 Eyüp Çınar Kurt\n\nThis product includes software developed by Eyüp Çınar Kurt\n(https://github.com/Eyokurt/Synapse).\n\nLicensed under the Apache License, Version 2.0 (the \"License\").\nRedistributions and derivative works MUST retain this NOTICE file\nand provide visible attribution (\"Powered by Synapse Framework\")."
        }
      ]
    }
  ]
};
