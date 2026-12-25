import os
import pytest

from synapse.config import SynapseConfig
from synapse.core.session import AgentSession
from synapse.llm.mock_adapter import MockAdapter


@pytest.mark.asyncio
async def test_session_compaction_preserves_system_and_tool_pairs(tmp_path):
    cfg = SynapseConfig(
        memory_compaction_enabled=True,
        memory_compaction_threshold_messages=5,
        memory_compaction_keep_recent=2,
    )
    summarizer = MockAdapter(mock_response="Earlier user asked about Synapse setup.")

    async with AgentSession(
        llm=MockAdapter(mock_response="ok"),
        summarizer_llm=summarizer,
        session_id="compact-1",
        system_prompt="You are Synapse.",
        cwd=str(tmp_path),
        config=cfg,
    ) as session:
        # Populate 6 non-system messages including a tool_calls -> tool pair at the end
        session.memory.add_message("user", "m1")
        session.memory.add_message("assistant", "a1")
        session.memory.add_message("user", "m2")
        session.memory.add_message("assistant", "a2")
        session.memory.add_message("assistant", "", tool_calls=[{"id": "t1", "name": "read_file", "arguments": "{}"}])
        session.memory.add_message("tool", "file contents", tool_call_id="t1")

        compacted = await session.compact()
        assert compacted is True

        msgs = session.memory.get_messages()
        assert msgs[0]["role"] == "system"
        assert msgs[0]["content"] == "You are Synapse."
        assert "[Compacted Conversation Summary]" in msgs[1]["content"]
        # Ensure the tool message was NOT orphaned without its preceding assistant tool_calls
        roles = [m["role"] for m in msgs[2:]]
        assert roles == ["assistant", "tool"]


@pytest.mark.asyncio
async def test_global_memory_summarize_on_close_and_inject_next_session(tmp_path):
    data_dir = tmp_path / ".synapse"
    cfg = SynapseConfig(
        global_memory_enabled=True,
        global_memory_max_entries_in_prompt=10,
    )
    cheap_summarizer = MockAdapter(
        mock_response='["User prefers Turkish responses", "Project uses uv package manager"]'
    )

    updated_events = []

    # Session 1: chats and closes -> summarizer writes facts to global_memory.db
    async with AgentSession(
        llm=MockAdapter(mock_response="Anladim."),
        summarizer_llm=cheap_summarizer,
        session_id="sess-1",
        cwd=str(tmp_path),
        data_dir=str(data_dir),
        config=cfg,
    ) as s1:
        async def on_gm(ev):
            updated_events.append(ev)

        s1.event_bus.subscribe("on_global_memory_updated", on_gm)
        await s1.chat("Turkce konus, projede uv kullaniyoruz.")

    assert os.path.exists(data_dir / "global_memory.db")
    assert os.path.exists(data_dir / "agents" / "summarizer.md")
    assert len(updated_events) == 1
    assert "User prefers Turkish responses" in updated_events[0]["facts"]

    # Session 2: brand new session automatically receives global memory in system prompt
    async with AgentSession(
        llm=MockAdapter(mock_response="Merhaba!"),
        summarizer_llm=MockAdapter(mock_response="[]"),
        session_id="sess-2",
        cwd=str(tmp_path),
        data_dir=str(data_dir),
        config=cfg,
    ) as s2:
        sys_msg = s2.memory.get_messages()[0]["content"]
        assert "# Global Long-Term Memory" in sys_msg
        assert "User prefers Turkish responses" in sys_msg
        assert "Project uses uv package manager" in sys_msg
