window.SYNAPSE_CHANGELOG = {
  "id": "changelog",
  "group": "Project",
  "title": "Changelog",
  "summary": "Chronological record of commits, features, and fixes automatically generated from Git.",
  "blocks": [
    {
      "type": "p",
      "text": "Automatically generated from git commit history on every build (last updated: 2026-12-25 01:42 UTC)."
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
          "style",
          "docs",
          "add color-scheme and subtle theme-matched scrollbars",
          {
            "label": "9939781",
            "href": "https://github.com/Eyokurt/Synapse/commit/9939781"
          }
        ],
        [
          "docs",
          "site",
          "add Synapse logo and favicon",
          {
            "label": "ef60984",
            "href": "https://github.com/Eyokurt/Synapse/commit/ef60984"
          }
        ],
        [
          "docs",
          "site",
          "remove version badge and add auto-generated changelog with Pages workflow",
          {
            "label": "7d721d9",
            "href": "https://github.com/Eyokurt/Synapse/commit/7d721d9"
          }
        ],
        [
          "docs",
          "site",
          "add Synapse Framework static documentation website",
          {
            "label": "95f6ee2",
            "href": "https://github.com/Eyokurt/Synapse/commit/95f6ee2"
          }
        ],
        [
          "feat",
          "tools",
          "add token streaming, reasoning_effort, dynamic tools, and synapse CLI",
          {
            "label": "f2d8da7",
            "href": "https://github.com/Eyokurt/Synapse/commit/f2d8da7"
          }
        ],
        [
          "feat",
          "memory",
          "add SQLite WAL, compaction, global memory summarizer, and dynamic system prompt",
          {
            "label": "68cfffe",
            "href": "https://github.com/Eyokurt/Synapse/commit/68cfffe"
          }
        ],
        [
          "chore",
          "deps",
          "slim core dependencies and add optional extras",
          {
            "label": "b47d6d8",
            "href": "https://github.com/Eyokurt/Synapse/commit/b47d6d8"
          }
        ],
        [
          "chore",
          "repo",
          "untrack local TODO.md and ignore it",
          {
            "label": "a5fd095",
            "href": "https://github.com/Eyokurt/Synapse/commit/a5fd095"
          }
        ],
        [
          "chore",
          "repo",
          "remove unused broken silero-vad-repo gitlink",
          {
            "label": "db45df8",
            "href": "https://github.com/Eyokurt/Synapse/commit/db45df8"
          }
        ],
        [
          "chore",
          "license",
          "switch to Apache-2.0 with mandatory attribution NOTICE",
          {
            "label": "4ad65fe",
            "href": "https://github.com/Eyokurt/Synapse/commit/4ad65fe"
          }
        ],
        [
          "feat",
          "session",
          "add AgentSession, SessionTerminal, SynapseStore, and config-driven PermissionPolicy",
          {
            "label": "dc478e7",
            "href": "https://github.com/Eyokurt/Synapse/commit/dc478e7"
          }
        ],
        [
          "feat",
          "wakeword",
          "add modular KWS detectors and VoiceLoop integration",
          {
            "label": "eefc445",
            "href": "https://github.com/Eyokurt/Synapse/commit/eefc445"
          }
        ],
        [
          "chore",
          "repo",
          "remove tracked pycache and scratch files",
          {
            "label": "4210029",
            "href": "https://github.com/Eyokurt/Synapse/commit/4210029"
          }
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
          {
            "label": "dbd6b9d",
            "href": "https://github.com/Eyokurt/Synapse/commit/dbd6b9d"
          }
        ],
        [
          "fix",
          "stt,tts",
          "translate internal warnings to english and fix auto-downloader for uv environments",
          {
            "label": "2d7d025",
            "href": "https://github.com/Eyokurt/Synapse/commit/2d7d025"
          }
        ],
        [
          "feat",
          "stt",
          "automatically download and inject missing nvidia cuda dlls on windows to prevent cpu fallback",
          {
            "label": "cc7e1d5",
            "href": "https://github.com/Eyokurt/Synapse/commit/cc7e1d5"
          }
        ],
        [
          "fix",
          "tts",
          "implement chunking for kokoro tts to prevent phoneme truncation on long texts",
          {
            "label": "3d8514c",
            "href": "https://github.com/Eyokurt/Synapse/commit/3d8514c"
          }
        ],
        [
          "fix",
          "stt",
          "preemptively detect cuda dlls on windows to prevent ctranslate2 thread deadlocks on fallback",
          {
            "label": "f5f20bd",
            "href": "https://github.com/Eyokurt/Synapse/commit/f5f20bd"
          }
        ],
        [
          "fix",
          "stt",
          "store model_size to allow transparent cpu fallback on runtime cuda errors",
          {
            "label": "da92962",
            "href": "https://github.com/Eyokurt/Synapse/commit/da92962"
          }
        ],
        [
          "fix",
          "stt",
          "catch runtime gpu initialization errors in faster-whisper and transparently retry on cpu without losing audio",
          {
            "label": "441c89e",
            "href": "https://github.com/Eyokurt/Synapse/commit/441c89e"
          }
        ],
        [
          "feat",
          "stt",
          "revert faster-whisper default device back to auto to prioritize GPU usage",
          {
            "label": "0133b1c",
            "href": "https://github.com/Eyokurt/Synapse/commit/0133b1c"
          }
        ],
        [
          "fix",
          "-",
          "correctly add new stt and tts files that were ignored by gitignore",
          {
            "label": "1a7ba43",
            "href": "https://github.com/Eyokurt/Synapse/commit/1a7ba43"
          }
        ],
        [
          "fix",
          "tts",
          "change voices.json to voices.bin for kokoro-onnx",
          {
            "label": "9a05830",
            "href": "https://github.com/Eyokurt/Synapse/commit/9a05830"
          }
        ],
        [
          "feat",
          "-",
          "implement native stt and tts adapters with fully offline support",
          {
            "label": "feb5521",
            "href": "https://github.com/Eyokurt/Synapse/commit/feb5521"
          }
        ],
        [
          "fix",
          "tools",
          "update duckduckgo to ddgs package and suppress resource warnings",
          {
            "label": "631a165",
            "href": "https://github.com/Eyokurt/Synapse/commit/631a165"
          }
        ],
        [
          "fix",
          "examples",
          "enable agentic mode and suppress wav warning in voice chat demo",
          {
            "label": "102aaf4",
            "href": "https://github.com/Eyokurt/Synapse/commit/102aaf4"
          }
        ],
        [
          "fix",
          "examples",
          "add utf-8 stdout encoding for windows",
          {
            "label": "96ba268",
            "href": "https://github.com/Eyokurt/Synapse/commit/96ba268"
          }
        ],
        [
          "feat",
          "-",
          "add voice chat demo",
          {
            "label": "b2f5496",
            "href": "https://github.com/Eyokurt/Synapse/commit/b2f5496"
          }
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
          {
            "label": "593d4da",
            "href": "https://github.com/Eyokurt/Synapse/commit/593d4da"
          }
        ],
        [
          "fix",
          "audio",
          "implement exact context overlap buffer for silero vad v5 onnx",
          {
            "label": "84d91a0",
            "href": "https://github.com/Eyokurt/Synapse/commit/84d91a0"
          }
        ],
        [
          "fix",
          "audio",
          "pass scalar tensor for sample rate to fix ONNX graph If node silent failure",
          {
            "label": "911dbd1",
            "href": "https://github.com/Eyokurt/Synapse/commit/911dbd1"
          }
        ],
        [
          "fix",
          "audio",
          "guarantee exact target chunk sizes for STFT windowing",
          {
            "label": "7d88870",
            "href": "https://github.com/Eyokurt/Synapse/commit/7d88870"
          }
        ],
        [
          "fix",
          "audio",
          "adjust default chunk size to 32ms to match Silero VAD exact shape requirements",
          {
            "label": "4f4ada1",
            "href": "https://github.com/Eyokurt/Synapse/commit/4f4ada1"
          }
        ],
        [
          "fix",
          "examples",
          "inject project path dynamically to examples",
          {
            "label": "1ccdc5b",
            "href": "https://github.com/Eyokurt/Synapse/commit/1ccdc5b"
          }
        ],
        [
          "feat",
          "audio",
          "implement robust capture buffering and dynamic resampling playback",
          {
            "label": "c6de0a2",
            "href": "https://github.com/Eyokurt/Synapse/commit/c6de0a2"
          }
        ],
        [
          "chore",
          "-",
          "ignore runtime downloaded ONNX models and test scripts",
          {
            "label": "df5cd8a",
            "href": "https://github.com/Eyokurt/Synapse/commit/df5cd8a"
          }
        ],
        [
          "refactor",
          "core",
          "implement centralized configuration system",
          {
            "label": "75300c7",
            "href": "https://github.com/Eyokurt/Synapse/commit/75300c7"
          }
        ],
        [
          "feat",
          "audio",
          "implement Silero VAD for voice activity detection",
          {
            "label": "bf0b42e",
            "href": "https://github.com/Eyokurt/Synapse/commit/bf0b42e"
          }
        ],
        [
          "chore",
          "-",
          "remove docs/superpowers/specs",
          {
            "label": "8bbbd50",
            "href": "https://github.com/Eyokurt/Synapse/commit/8bbbd50"
          }
        ],
        [
          "feat",
          "llm",
          "implement Anthropic and Ollama adapters",
          {
            "label": "1c59691",
            "href": "https://github.com/Eyokurt/Synapse/commit/1c59691"
          }
        ],
        [
          "feat",
          "core",
          "implement Multi-Agent Orchestrator and Agent-as-a-Tool pattern",
          {
            "label": "7c572a3",
            "href": "https://github.com/Eyokurt/Synapse/commit/7c572a3"
          }
        ],
        [
          "feat",
          "tools",
          "implement Web Search Toolkit using DuckDuckGo",
          {
            "label": "f8cceab",
            "href": "https://github.com/Eyokurt/Synapse/commit/f8cceab"
          }
        ],
        [
          "feat",
          "tools",
          "implement System Toolkit",
          {
            "label": "2c880db",
            "href": "https://github.com/Eyokurt/Synapse/commit/2c880db"
          }
        ],
        [
          "feat",
          "tools",
          "implement File System Toolkit",
          {
            "label": "51798e2",
            "href": "https://github.com/Eyokurt/Synapse/commit/51798e2"
          }
        ],
        [
          "feat",
          "core",
          "add register_builtins to ToolRegistry and builtin demo",
          {
            "label": "b451150",
            "href": "https://github.com/Eyokurt/Synapse/commit/b451150"
          }
        ],
        [
          "feat",
          "core",
          "update add_message signature, add advanced demo and logging config",
          {
            "label": "cd0bef2",
            "href": "https://github.com/Eyokurt/Synapse/commit/cd0bef2"
          }
        ],
        [
          "feat",
          "utils",
          "implement structured AgentLogger and emit tool call events",
          {
            "label": "da64fc3",
            "href": "https://github.com/Eyokurt/Synapse/commit/da64fc3"
          }
        ],
        [
          "feat",
          "core",
          "implement SQLite persistent memory with deduplication and deletion",
          {
            "label": "49e0887",
            "href": "https://github.com/Eyokurt/Synapse/commit/49e0887"
          }
        ],
        [
          "feat",
          "core",
          "implement dynamic plugin manager",
          {
            "label": "7df424a",
            "href": "https://github.com/Eyokurt/Synapse/commit/7df424a"
          }
        ],
        [
          "feat",
          "-",
          "add live demo, fix tool registry schemas and engine parser",
          {
            "label": "b8753fe",
            "href": "https://github.com/Eyokurt/Synapse/commit/b8753fe"
          }
        ],
        [
          "feat",
          "core",
          "implement autonomous agentic loop with max iterations",
          {
            "label": "ab3a0fb",
            "href": "https://github.com/Eyokurt/Synapse/commit/ab3a0fb"
          }
        ],
        [
          "feat",
          "llm",
          "implement OpenAI async adapter reading from env var",
          {
            "label": "4b77c5f",
            "href": "https://github.com/Eyokurt/Synapse/commit/4b77c5f"
          }
        ],
        [
          "feat",
          "tools",
          "add robust error handling to ToolRegistry execution",
          {
            "label": "ba6d6be",
            "href": "https://github.com/Eyokurt/Synapse/commit/ba6d6be"
          }
        ],
        [
          "feat",
          "core",
          "implement initial AgentEngine",
          {
            "label": "be9f861",
            "href": "https://github.com/Eyokurt/Synapse/commit/be9f861"
          }
        ],
        [
          "feat",
          "llm",
          "create base LLM adapter interface and mock implementation",
          {
            "label": "605930b",
            "href": "https://github.com/Eyokurt/Synapse/commit/605930b"
          }
        ],
        [
          "feat",
          "core",
          "implement conversation memory",
          {
            "label": "fcfe5e9",
            "href": "https://github.com/Eyokurt/Synapse/commit/fcfe5e9"
          }
        ],
        [
          "feat",
          "tools",
          "add ToolRegistry and agent_tool decorator",
          {
            "label": "84fc867",
            "href": "https://github.com/Eyokurt/Synapse/commit/84fc867"
          }
        ],
        [
          "feat",
          "core",
          "implement async EventBus",
          {
            "label": "5fddc4d",
            "href": "https://github.com/Eyokurt/Synapse/commit/5fddc4d"
          }
        ],
        [
          "chore",
          "-",
          "migrate to uv for dependency management",
          {
            "label": "7f1d9f0",
            "href": "https://github.com/Eyokurt/Synapse/commit/7f1d9f0"
          }
        ],
        [
          "chore",
          "-",
          "migrate to uv for dependency management",
          {
            "label": "de73672",
            "href": "https://github.com/Eyokurt/Synapse/commit/de73672"
          }
        ]
      ]
    }
  ]
};
