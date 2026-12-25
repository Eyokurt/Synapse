import json
import os
from typing import Any, Dict, List, Optional

from synapse.config import SynapseConfig
from synapse.core.global_memory import DEFAULT_COMPACTOR_PROMPT, DEFAULT_SUMMARIZER_PROMPT
from synapse.core.security import SecurityConfig

DEFAULT_AGENT_PROMPT = """# Default Synapse Agent

You are a helpful, concise, and reliable AI coding assistant powered by Synapse.
Use the registered tools when inspecting files, editing code, or running commands in your session terminal.
Respect workspace boundaries and security policies at all times.
"""


class SynapseStore:
    """
    Unified on-disk storage layout for Synapse:

        <data_dir>/
        ├── config.json                 # Global defaults & security policy
        ├── memory.db                   # SQLite chat history (session_id isolated)
        ├── agents/
        │   └── default.md              # Agent system prompts
        ├── skills/                     # Global skills (active for all sessions)
        └── sessions/
            └── <session_id>/
                ├── session.json        # Session-specific metadata & permission policy
                └── skills/             # Session-specific skills (override global)
    """

    def __init__(self, data_dir: str = ".synapse") -> None:
        self.data_dir = os.path.abspath(data_dir)
        self.config_path = os.path.join(self.data_dir, "config.json")
        self.memory_db_path = os.path.join(self.data_dir, "memory.db")
        self.global_memory_db_path = os.path.join(self.data_dir, "global_memory.db")
        self.agents_dir = os.path.join(self.data_dir, "agents")
        self.global_skills_dir = os.path.join(self.data_dir, "skills")
        self.global_tools_dir = os.path.join(self.data_dir, "tools")
        self.sessions_dir = os.path.join(self.data_dir, "sessions")

        self._ensure_layout()

    def _ensure_layout(self) -> None:
        os.makedirs(self.agents_dir, exist_ok=True)
        os.makedirs(self.global_skills_dir, exist_ok=True)
        os.makedirs(self.global_tools_dir, exist_ok=True)
        os.makedirs(self.sessions_dir, exist_ok=True)

        default_agent_path = os.path.join(self.agents_dir, "default.md")
        if not os.path.exists(default_agent_path):
            with open(default_agent_path, "w", encoding="utf-8") as f:
                f.write(DEFAULT_AGENT_PROMPT)

        summarizer_agent_path = os.path.join(self.agents_dir, "summarizer.md")
        if not os.path.exists(summarizer_agent_path):
            with open(summarizer_agent_path, "w", encoding="utf-8") as f:
                f.write(DEFAULT_SUMMARIZER_PROMPT)

        compactor_agent_path = os.path.join(self.agents_dir, "compactor.md")
        if not os.path.exists(compactor_agent_path):
            with open(compactor_agent_path, "w", encoding="utf-8") as f:
                f.write(DEFAULT_COMPACTOR_PROMPT)

        if not os.path.exists(self.config_path):
            default_cfg = {
                "synapse": SynapseConfig().to_dict(),
                "security": SecurityConfig().to_dict(),
                "tools": {
                    "builtins": ["file_system", "system"],
                    "enable_terminal": True,
                    "mcp_servers": [],
                },
            }
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(default_cfg, f, indent=2)

    def load_synapse_config(self) -> SynapseConfig:
        cfg = self.load_global_config()
        return SynapseConfig.from_dict(cfg.get("synapse", {}))

    def load_global_config(self) -> Dict[str, Any]:
        with open(self.config_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_global_config(self, config: Dict[str, Any]) -> None:
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)

    def load_agent_prompt(self, agent_name: str = "default") -> str:
        path = os.path.join(self.agents_dir, f"{agent_name}.md")
        if not os.path.exists(path):
            raise FileNotFoundError(f"Agent prompt not found: {path}")
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()

    def session_dir(self, session_id: str) -> str:
        path = os.path.join(self.sessions_dir, session_id)
        os.makedirs(os.path.join(path, "skills"), exist_ok=True)
        os.makedirs(os.path.join(path, "tools"), exist_ok=True)
        return path

    def load_tools(self, session_id: Optional[str] = None):
        from synapse.tools.dynamic import load_tools_from_directory

        loaded, errors = load_tools_from_directory(self.global_tools_dir)
        if session_id:
            s_tools_dir = os.path.join(self.sessions_dir, session_id, "tools")
            s_loaded, s_errors = load_tools_from_directory(s_tools_dir)
            loaded.update(s_loaded)
            errors.extend(s_errors)
        return loaded, errors

    def load_session_meta(self, session_id: str) -> Optional[Dict[str, Any]]:
        meta_path = os.path.join(self.sessions_dir, session_id, "session.json")
        if not os.path.exists(meta_path):
            return None
        with open(meta_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_session_meta(self, session_id: str, meta: Dict[str, Any]) -> None:
        sdir = self.session_dir(session_id)
        meta_path = os.path.join(sdir, "session.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)

    def load_skills(self, session_id: Optional[str] = None) -> Dict[str, str]:
        """
        Load global skills and overlay session-specific skills.
        Session skills with the same filename override global skills.
        """
        skills: Dict[str, str] = {}

        def _read_dir(directory: str) -> None:
            if not os.path.isdir(directory):
                return
            for name in sorted(os.listdir(directory)):
                if name.endswith(".md"):
                    skill_key = os.path.splitext(name)[0]
                    with open(os.path.join(directory, name), "r", encoding="utf-8") as f:
                        skills[skill_key] = f.read().strip()

        _read_dir(self.global_skills_dir)
        if session_id:
            _read_dir(os.path.join(self.sessions_dir, session_id, "skills"))
        return skills

    def list_sessions(self) -> List[str]:
        if not os.path.isdir(self.sessions_dir):
            return []
        return sorted(
            d for d in os.listdir(self.sessions_dir)
            if os.path.isdir(os.path.join(self.sessions_dir, d))
        )
