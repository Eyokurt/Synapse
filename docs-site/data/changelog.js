window.SYNAPSE_CHANGELOG = {
  "id": "changelog",
  "group": "Project",
  "title": "Changelog",
  "summary": "Chronological record of commits, features, and fixes automatically generated from Git.",
  "blocks": [
    {
      "type": "p",
      "text": "Automatically generated from git commit history on every build (last updated: 2026-12-25 01:38 UTC)."
    },
    {
      "type": "h2",
      "text": "2026-12-25"
    },
    {
      "type": "table",
      "headers": [
        "Type",
        "Scope",
        "Change",
        "Commit"
      ],
      "rows": [
        [
          "docs",
          "site",
          "add Synapse Framework static documentation website",
          "95f6ee2"
        ],
        [
          "feat",
          "tools",
          "add token streaming, reasoning_effort, dynamic tools, and synapse CLI",
          "f2d8da7"
        ],
        [
          "feat",
          "memory",
          "add SQLite WAL, compaction, global memory summarizer, and dynamic system prompt",
          "68cfffe"
        ],
        [
          "chore",
          "deps",
          "slim core dependencies and add optional extras",
          "b47d6d8"
        ],
        [
          "chore",
          "repo",
          "untrack local TODO.md and ignore it",
          "a5fd095"
        ],
        [
          "chore",
          "repo",
          "remove unused broken silero-vad-repo gitlink",
          "db45df8"
        ],
        [
          "chore",
          "license",
          "switch to Apache-2.0 with mandatory attribution NOTICE",
          "4ad65fe"
        ],
        [
          "feat",
          "session",
          "add AgentSession, SessionTerminal, SynapseStore, and config-driven PermissionPolicy",
          "dc478e7"
        ],
        [
          "feat",
          "wakeword",
          "add modular KWS detectors and VoiceLoop integration",
          "eefc445"
        ],
        [
          "chore",
          "repo",
          "remove tracked pycache and scratch files",
          "4210029"
        ]
      ]
    },
    {
      "type": "h2",
      "text": "2026-07-19"
    },
    {
      "type": "table",
      "headers": [
        "Type",
        "Scope",
        "Change",
        "Commit"
      ],
      "rows": [
        [
          "chore",
          "-",
          "ignore PROJECT_MEMORY.md",
          "dbd6b9d"
        ],
        [
          "fix",
          "stt,tts",
          "translate internal warnings to english and fix auto-downloader for uv environments",
          "2d7d025"
        ],
        [
          "feat",
          "stt",
          "automatically download and inject missing nvidia cuda dlls on windows to prevent cpu fallback",
          "cc7e1d5"
        ],
        [
          "fix",
          "tts",
          "implement chunking for kokoro tts to prevent phoneme truncation on long texts",
          "3d8514c"
        ],
        [
          "fix",
          "stt",
          "preemptively detect cuda dlls on windows to prevent ctranslate2 thread deadlocks on fallback",
          "f5f20bd"
        ],
        [
          "fix",
          "stt",
          "store model_size to allow transparent cpu fallback on runtime cuda errors",
          "da92962"
        ],
        [
          "fix",
          "stt",
          "catch runtime gpu initialization errors in faster-whisper and transparently retry on cpu without losing audio",
          "441c89e"
        ],
        [
          "feat",
          "stt",
          "revert faster-whisper default device back to auto to prioritize GPU usage",
          "0133b1c"
        ],
        [
          "fix",
          "-",
          "correctly add new stt and tts files that were ignored by gitignore",
          "1a7ba43"
        ],
        [
          "fix",
          "tts",
          "change voices.json to voices.bin for kokoro-onnx",
          "9a05830"
        ],
        [
          "feat",
          "-",
          "implement native stt and tts adapters with fully offline support",
          "feb5521"
        ],
        [
          "fix",
          "tools",
          "update duckduckgo to ddgs package and suppress resource warnings",
          "631a165"
        ],
        [
          "fix",
          "examples",
          "enable agentic mode and suppress wav warning in voice chat demo",
          "102aaf4"
        ],
        [
          "fix",
          "examples",
          "add utf-8 stdout encoding for windows",
          "96ba268"
        ],
        [
          "feat",
          "-",
          "add voice chat demo",
          "b2f5496"
        ]
      ]
    },
    {
      "type": "h2",
      "text": "2026-07-18"
    },
    {
      "type": "table",
      "headers": [
        "Type",
        "Scope",
        "Change",
        "Commit"
      ],
      "rows": [
        [
          "docs",
          "-",
          "write comprehensive documentation and rewrite readme",
          "593d4da"
        ],
        [
          "fix",
          "audio",
          "implement exact context overlap buffer for silero vad v5 onnx",
          "84d91a0"
        ],
        [
          "fix",
          "audio",
          "pass scalar tensor for sample rate to fix ONNX graph If node silent failure",
          "911dbd1"
        ],
        [
          "fix",
          "audio",
          "guarantee exact target chunk sizes for STFT windowing",
          "7d88870"
        ],
        [
          "fix",
          "audio",
          "adjust default chunk size to 32ms to match Silero VAD exact shape requirements",
          "4f4ada1"
        ],
        [
          "fix",
          "examples",
          "inject project path dynamically to examples",
          "1ccdc5b"
        ],
        [
          "feat",
          "audio",
          "implement robust capture buffering and dynamic resampling playback",
          "c6de0a2"
        ],
        [
          "chore",
          "-",
          "ignore runtime downloaded ONNX models and test scripts",
          "df5cd8a"
        ],
        [
          "refactor",
          "core",
          "implement centralized configuration system",
          "75300c7"
        ],
        [
          "feat",
          "audio",
          "implement Silero VAD for voice activity detection",
          "bf0b42e"
        ],
        [
          "chore",
          "-",
          "remove docs/superpowers/specs",
          "8bbbd50"
        ],
        [
          "feat",
          "llm",
          "implement Anthropic and Ollama adapters",
          "1c59691"
        ],
        [
          "feat",
          "core",
          "implement Multi-Agent Orchestrator and Agent-as-a-Tool pattern",
          "7c572a3"
        ],
        [
          "feat",
          "tools",
          "implement Web Search Toolkit using DuckDuckGo",
          "f8cceab"
        ],
        [
          "feat",
          "tools",
          "implement System Toolkit",
          "2c880db"
        ],
        [
          "feat",
          "tools",
          "implement File System Toolkit",
          "51798e2"
        ],
        [
          "feat",
          "core",
          "add register_builtins to ToolRegistry and builtin demo",
          "b451150"
        ],
        [
          "feat",
          "core",
          "update add_message signature, add advanced demo and logging config",
          "cd0bef2"
        ],
        [
          "feat",
          "utils",
          "implement structured AgentLogger and emit tool call events",
          "da64fc3"
        ],
        [
          "feat",
          "core",
          "implement SQLite persistent memory with deduplication and deletion",
          "49e0887"
        ],
        [
          "feat",
          "core",
          "implement dynamic plugin manager",
          "7df424a"
        ],
        [
          "feat",
          "-",
          "add live demo, fix tool registry schemas and engine parser",
          "b8753fe"
        ],
        [
          "feat",
          "core",
          "implement autonomous agentic loop with max iterations",
          "ab3a0fb"
        ],
        [
          "feat",
          "llm",
          "implement OpenAI async adapter reading from env var",
          "4b77c5f"
        ],
        [
          "feat",
          "tools",
          "add robust error handling to ToolRegistry execution",
          "ba6d6be"
        ],
        [
          "feat",
          "core",
          "implement initial AgentEngine",
          "be9f861"
        ],
        [
          "feat",
          "llm",
          "create base LLM adapter interface and mock implementation",
          "605930b"
        ],
        [
          "feat",
          "core",
          "implement conversation memory",
          "fcfe5e9"
        ],
        [
          "feat",
          "tools",
          "add ToolRegistry and agent_tool decorator",
          "84fc867"
        ],
        [
          "feat",
          "core",
          "implement async EventBus",
          "5fddc4d"
        ],
        [
          "chore",
          "-",
          "migrate to uv for dependency management",
          "7f1d9f0"
        ],
        [
          "chore",
          "-",
          "migrate to uv for dependency management",
          "de73672"
        ],
        [
          "chore",
          "-",
          "setup project structure and test environment",
          "b696813"
        ],
        [
          "docs",
          "-",
          "integrate 100 features into design roadmap",
          "c077233"
        ],
        [
          "docs",
          "-",
          "add initial design spec for Synapse",
          "fc24221"
        ]
      ]
    }
  ]
};
