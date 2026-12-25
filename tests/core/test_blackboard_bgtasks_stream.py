import asyncio
import json
import sys
from typing import Any, Dict, List
import pytest

from synapse.core.event_bus import SynapseEvent
from synapse.core.security import PermissionLevel
from synapse.core.session import AgentSession
from synapse.llm.mock_adapter import MockAdapter


@pytest.mark.asyncio
async def test_session_blackboard_watch_snapshot_and_subagent_sharing(tmp_path):
    watched: List[tuple] = []

    async with AgentSession(
        llm=MockAdapter("ok"),
        cwd=str(tmp_path),
        enable_terminal_tool=False,
    ) as parent:
        parent.blackboard.watch("plan", lambda k, v, a: watched.append((k, v, a)))
        await parent.blackboard.set_state("plan", {"step": 1}, author=parent.session_id)
        assert parent.blackboard.get_state("plan") == {"step": 1}
        assert len(watched) == 1

        snap = parent.blackboard.snapshot()
        await parent.blackboard.set_state("plan", {"step": 2}, author="worker")
        assert parent.blackboard.get_state("plan") == {"step": 2}

        parent.blackboard.restore(snap)
        assert parent.blackboard.get_state("plan") == {"step": 1}

        # Verify spawned background subagent shares the same blackboard instance
        sid = await parent.spawn_background_subagent("check", llm=MockAdapter("done"))
        sub_rec = parent.subagents.records[sid]
        assert sub_rec.session.blackboard is parent.blackboard
        await parent.subagents.wait(sid)


@pytest.mark.asyncio
async def test_background_task_manager_non_blocking_logs_inbox_and_security(tmp_path):
    async with AgentSession(
        llm=MockAdapter("ok"),
        cwd=str(tmp_path),
        permission_level=PermissionLevel.WORKSPACE_SAFE,
        enable_terminal_tool=False,
    ) as session:
        cmd = f'"{sys.executable}" -c "import time; print(\'hello-bg\'); time.sleep(0.05); print(\'done-bg\')"'
        task_id = await session.start_background_command(cmd, name="demo-job")

        assert any(t["task_id"] == task_id for t in session.list_background_tasks())
        status = await session.background_tasks.wait(task_id, timeout=5.0)
        assert status["status"] == "completed"
        assert status["exit_code"] == 0
        logs = session.background_tasks.read_logs(task_id)
        assert any("hello-bg" in line for line in logs)
        assert any("done-bg" in line for line in logs)

        # Completion notification must be delivered into parent's broker inbox
        inbox = session.drain_inbox()
        assert any(m["kind"] == "task_completed" and m["sender_id"] == task_id for m in inbox)

        # Security policy must block background commands in read_only profile
        session.set_permission(PermissionLevel.READ_ONLY)
        with pytest.raises(PermissionError):
            await session.start_background_command("echo blocked")


@pytest.mark.asyncio
async def test_unified_event_stream_raw_jsonl_and_sse(tmp_path):
    async with AgentSession(
        llm=MockAdapter("streamed reply"),
        cwd=str(tmp_path),
        enable_terminal_tool=False,
    ) as session:
        stop_ev = asyncio.Event()
        sse_chunks: List[str] = []
        raw_events: List[SynapseEvent] = []

        async def _collect_sse():
            async for chunk in session.stream_events(
                event_types=["on_response", "on_telemetry"],
                output_format="sse",
                stop_event=stop_ev,
            ):
                sse_chunks.append(chunk)

        async def _collect_raw():
            async for ev in session.stream_events(
                event_types=["on_blackboard_updated"],
                output_format="raw",
                stop_event=stop_ev,
            ):
                raw_events.append(ev)

        t1 = asyncio.create_task(_collect_sse())
        t2 = asyncio.create_task(_collect_raw())
        await asyncio.sleep(0.02)

        await session.chat("hi", agentic_mode=False)
        await session.blackboard.set_state("k", "v", author="tester")
        await asyncio.sleep(0.05)
        stop_ev.set()
        await asyncio.gather(t1, t2)

        assert len(sse_chunks) >= 2
        assert any(c.startswith("id: ev-") and "event: on_telemetry\n" in c for c in sse_chunks)
        assert len(raw_events) == 1
        assert isinstance(raw_events[0], SynapseEvent)
        parsed_jsonl = json.loads(raw_events[0].to_jsonl())
        assert parsed_jsonl["type"] == "on_blackboard_updated"
        assert parsed_jsonl["payload"]["key"] == "k"
