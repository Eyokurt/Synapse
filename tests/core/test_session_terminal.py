import pytest

from synapse.core.session import AgentSession
from synapse.llm.mock_adapter import MockAdapter
from synapse.tools.terminal import SessionTerminal, TerminalChunk


@pytest.mark.asyncio
async def test_session_terminal_streaming_and_isolation(tmp_path):
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    dir_a.mkdir()
    dir_b.mkdir()

    term_a = SessionTerminal(session_id="sess-a", cwd=str(dir_a), env={"SYNAPSE_TAG": "ALPHA"})
    term_b = SessionTerminal(session_id="sess-b", cwd=str(dir_b), env={"SYNAPSE_TAG": "BETA"})

    chunks_a = [c async for c in term_a.stream('python -c "import os; print(os.environ[\'SYNAPSE_TAG\'])"')]
    chunks_b = [c async for c in term_b.stream('python -c "import os; print(os.environ[\'SYNAPSE_TAG\'])"')]

    assert any(c.line == "ALPHA" and c.session_id == "sess-a" for c in chunks_a)
    assert any(c.line == "BETA" and c.session_id == "sess-b" for c in chunks_b)

    await term_a.close()
    await term_b.close()


@pytest.mark.asyncio
async def test_agent_session_event_bus_terminal_stream(tmp_path):
    streamed: list[TerminalChunk] = []

    async with AgentSession(
        llm=MockAdapter(mock_response="ok"),
        session_id="ide-1",
        cwd=str(tmp_path),
        builtins=["file_system", "system"],
    ) as session:
        async def on_out(chunk: TerminalChunk):
            streamed.append(chunk)

        session.event_bus.subscribe("on_terminal_output", on_out)
        res = await session.terminal.run('python -c "print(\'line1\'); print(\'line2\')"')

        assert res.exit_code == 0
        assert [c.line for c in streamed] == ["line1", "line2"]
        assert all(c.session_id == "ide-1" for c in streamed)


@pytest.mark.asyncio
async def test_agent_session_token_streaming(tmp_path):
    tokens: list[str] = []

    async with AgentSession(
        llm=MockAdapter(mock_response="streamed hello"),
        session_id="stream-1",
        cwd=str(tmp_path),
    ) as session:
        async def on_tok(tok: str):
            tokens.append(tok)

        session.event_bus.subscribe("on_token", on_tok)
        collected = [t async for t in session.chat_stream("hi")]

        assert "".join(collected) == "streamed hello"
        assert tokens == collected
