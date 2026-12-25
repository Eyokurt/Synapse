# Synapse Roadmap & TODO

Minimum dependency, maksimum hız ve modülerlik hedefiyle Synapse kütüphanesi yol haritası:

## 1. Bağımlılıkları Hafifletme (`pyproject.toml`)
- [ ] Çekirdek `dependencies` listesini sadece `httpx`, `pydantic`, `python-dotenv` olacak şekilde küçült.
- [ ] Ağır/opsiyonel paketleri `[project.optional-dependencies]` altına ayır (`audio`, `wakeword`, `stt`, `tts`, `openai`, `anthropic`, `web`, `cuda`).
- [ ] `nvidia-cublas-cu12` gibi ~500 MB'lık CUDA paketlerini zorunlu bağımlılıktan çıkar.

## 2. IDE / Coding Araçları & İzole Session Terminali
- [x] `SessionTerminal` (`synapse/tools/terminal.py`): Her session'a özel izole `cwd`/`env`, `EventBus` üzerinden canlı `on_terminal_output` akışı ve `stream()` async generator.
- [x] `AgentSession` (`synapse/core/session.py`): Çoklu session izolasyonu (`Memory`/`SQLiteMemory`, `EventBus`, `ToolRegistry`, `SessionTerminal`, `AgentEngine`).
- [x] `edit_file`, `grep_search`, `find_files` (`synapse/tools/builtin/file_system.py`).
- [x] `get_current_time` Windows `zoneinfo` fallback düzeltmesi (`synapse/tools/builtin/system.py`).

## 3. Token Streaming (`synapse/llm/` & `synapse/core/engine.py`)
- [ ] `BaseLLMAdapter` arayüzüne `generate_stream()` ekle.
- [ ] OpenAI, Anthropic ve Ollama adaptörlerinde streaming desteği.
- [ ] `AgentEngine` ve `EventBus` üzerinde `on_token` olayı ile anlık yanıt akışı.

## 4. Tool Onay & Güvenlik Hook'u (`synapse/tools/registry.py` & `engine.py`)
- [ ] Yan etkili araçlar (`write_file`, `edit_file`, `execute_python`, `run_command`) çalışmadan önce kullanıcıdan onay alabilen `before_tool_call` (human-in-the-loop) mekanizması.
- [ ] `SQLiteMemory` için WAL modu ve connection lifecycle iyileştirmesi.
