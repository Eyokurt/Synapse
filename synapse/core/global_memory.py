import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from synapse.llm.base import BaseLLMAdapter


DEFAULT_COMPACTOR_PROMPT = """# Synapse Conversation Compactor

Summarize the provided conversation history concisely while preserving all key facts,
user preferences, file paths, tool outcomes, and architectural decisions.
"""

DEFAULT_SUMMARIZER_PROMPT = """# Synapse Memory Summarizer

You are a concise memory extraction agent.
Read the provided session transcript and extract ONLY durable, high-value facts,
user preferences, architectural decisions, or recurring constraints worth remembering
in future sessions.

Return a JSON array of short strings (e.g. ["User prefers Turkish responses", "Project uses uv"]).
If nothing is worth saving long-term, return [].
Do not include any text outside the JSON array.
"""


class GlobalMemoryStore:
    """
    Optional cross-session long-term memory stored in <data_dir>/global_memory.db (SQLite WAL).
    """

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA busy_timeout=5000;")
        self._init_db()

    def _init_db(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS global_facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fact TEXT UNIQUE NOT NULL,
                source_session_id TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def add_fact(self, fact: str, source_session_id: Optional[str] = None) -> Optional[int]:
        cleaned = fact.strip()
        if not cleaned:
            return None
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT OR IGNORE INTO global_facts (fact, source_session_id, created_at)
            VALUES (?, ?, ?)
            """,
            (cleaned, source_session_id, datetime.now(timezone.utc).isoformat()),
        )
        self.conn.commit()
        return cursor.lastrowid if cursor.rowcount > 0 else None

    def list_facts(self, limit: int = 20) -> List[Dict[str, Any]]:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT id, fact, source_session_id, created_at
            FROM global_facts
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cursor.fetchall()
        return [
            {
                "id": r[0],
                "fact": r[1],
                "source_session_id": r[2],
                "created_at": r[3],
            }
            for r in reversed(rows)
        ]

    def delete_fact(self, fact_id: int) -> None:
        self.conn.execute("DELETE FROM global_facts WHERE id = ?", (fact_id,))
        self.conn.commit()

    def clear(self) -> None:
        self.conn.execute("DELETE FROM global_facts")
        self.conn.commit()

    def close(self) -> None:
        if self.conn:
            self.conn.close()


class MemoryCompactor:
    """
    Compacts long session histories by summarizing older turns while preserving
    system prompts and the most recent turns (never splitting a tool_calls -> tool pair).
    """

    def __init__(
        self,
        llm: BaseLLMAdapter,
        threshold_messages: int = 30,
        keep_recent: int = 10,
        system_prompt: Optional[str] = None,
    ) -> None:
        self.llm = llm
        self.threshold_messages = threshold_messages
        self.keep_recent = keep_recent
        self.system_prompt = system_prompt or DEFAULT_COMPACTOR_PROMPT

    @staticmethod
    def _safe_split_index(non_system: List[Dict[str, Any]], keep_recent: int) -> int:
        split_idx = max(0, len(non_system) - keep_recent)
        # Never start the kept slice with a 'tool' message (must stay paired with its preceding assistant tool_calls)
        while split_idx > 0 and non_system[split_idx].get("role") == "tool":
            split_idx -= 1
        return split_idx

    async def compact_if_needed(self, memory: Any) -> bool:
        messages = memory.get_messages()
        if len(messages) <= self.threshold_messages:
            return False

        system_msgs = [m for m in messages if m.get("role") == "system"]
        non_system = [m for m in messages if m.get("role") != "system"]
        split_idx = self._safe_split_index(non_system, self.keep_recent)
        if split_idx <= 0:
            return False

        to_summarize = non_system[:split_idx]
        to_keep = non_system[split_idx:]

        transcript = "\n".join(
            f"{m.get('role', 'unknown')}: {m.get('content', '')}"
            for m in to_summarize
            if m.get("content")
        )
        summary_resp = await self.llm.generate(
            messages=[
                {
                    "role": "system",
                    "content": self.system_prompt,
                },
                {"role": "user", "content": transcript},
            ]
        )
        summary_text = (summary_resp.content or "").strip()

        memory.clear()
        for sm in system_msgs:
            memory.add_message("system", sm.get("content", ""))
        if summary_text:
            memory.add_message("system", f"[Compacted Conversation Summary]\n{summary_text}")
        for km in to_keep:
            memory.add_message(
                km["role"],
                km.get("content", ""),
                tool_calls=km.get("tool_calls"),
                tool_call_id=km.get("tool_call_id"),
            )
        return True


class SessionSummarizer:
    """
    Runs at session end (when global_memory_enabled=True) using a configurable cheap LLM
    and <data_dir>/agents/summarizer.md prompt to extract durable facts into GlobalMemoryStore.
    """

    def __init__(
        self,
        llm: BaseLLMAdapter,
        global_memory: GlobalMemoryStore,
        system_prompt: Optional[str] = None,
    ) -> None:
        self.llm = llm
        self.global_memory = global_memory
        self.system_prompt = system_prompt or DEFAULT_SUMMARIZER_PROMPT

    async def summarize_and_store(
        self,
        session_id: str,
        messages: List[Dict[str, Any]],
    ) -> List[str]:
        relevant = [
            m for m in messages
            if m.get("content")
            and (
                m.get("role") != "system"
                or "[Compacted Conversation Summary]" in m.get("content", "")
            )
        ]
        if not relevant:
            return []

        transcript = "\n".join(f"{m['role']}: {m['content']}" for m in relevant)
        response = await self.llm.generate(
            messages=[
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": transcript},
            ]
        )
        raw = (response.content or "").strip()

        facts: List[str] = []
        try:
            # Strip optional markdown code fences if model wrapped JSON
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                facts = [str(item).strip() for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            # Fallback: accept non-empty bullet lines
            for line in raw.splitlines():
                cleaned = line.strip().lstrip("-* ").strip()
                if cleaned:
                    facts.append(cleaned)

        saved: List[str] = []
        for fact in facts:
            if self.global_memory.add_fact(fact, source_session_id=session_id) is not None:
                saved.append(fact)
        return saved
