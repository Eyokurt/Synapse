import argparse
import inspect
import json
import os
import sys
from typing import List, Optional

from synapse.config import SynapseConfig
from synapse.core.security import SecurityConfig
from synapse.core.store import SynapseStore
from synapse.tools.dynamic import ToolContext, load_tools_from_directory


EXAMPLE_TOOL_TEMPLATE = '''"""Example custom Synapse tool. Edit or remove freely."""

from synapse.tools.dynamic import ToolContext, synapse_tool


@synapse_tool(category="read")
def workspace_info(ctx: ToolContext) -> str:
    """Returns the current session ID and workspace directory."""
    return f"session={ctx.session_id} cwd={ctx.cwd}"
'''


def cmd_init(target_dir: str, with_example_tool: bool = True) -> int:
    store = SynapseStore(target_dir)
    if with_example_tool:
        example_path = os.path.join(store.global_tools_dir, "example_tool.py")
        if not os.path.exists(example_path):
            with open(example_path, "w", encoding="utf-8") as f:
                f.write(EXAMPLE_TOOL_TEMPLATE)

    print(f"Initialized Synapse directory at: {store.data_dir}")
    print(f"  - config : {store.config_path}")
    print(f"  - agents : {store.agents_dir} (default.md, compactor.md, summarizer.md)")
    print(f"  - skills : {store.global_skills_dir}")
    print(f"  - tools  : {store.global_tools_dir}")
    print(f"  - sessions: {store.sessions_dir}")
    return 0


def _check_llm_compatibility(syn_cfg: SynapseConfig, tools_cfg: dict, check_online: bool) -> List[str]:
    llm_errors: List[str] = []
    model = syn_cfg.default_openai_model
    has_tools = bool(tools_cfg.get("builtins")) or bool(tools_cfg.get("enable_terminal"))

    print("\n--- LLM Compatibility ---")
    if (model.startswith("gpt-5") or model.startswith(("o1", "o3", "o4"))) and has_tools and syn_cfg.openai_reasoning_effort is None:
        print(
            f"  [WARN] Model '{model}' with function tools in Chat Completions may require "
            f"`openai_reasoning_effort: \"none\"` in config.json."
        )
    else:
        print(f"  [OK] Configured OpenAI model='{model}', reasoning_effort={syn_cfg.openai_reasoning_effort!r}")

    if check_online:
        from dotenv import load_dotenv
        import httpx

        load_dotenv()
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            llm_errors.append("OPENAI_API_KEY is not set for --check-llm")
            print("  [ERROR] OPENAI_API_KEY is not set.")
            return llm_errors

        try:
            resp = httpx.get(
                f"https://api.openai.com/v1/models/{model}",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=10.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                print(f"  [OK] OpenAI API confirmed model '{data.get('id', model)}' is accessible.")
            else:
                msg = f"OpenAI API returned HTTP {resp.status_code} for model '{model}'"
                llm_errors.append(msg)
                print(f"  [ERROR] {msg}")
        except Exception as exc:
            msg = f"Failed to reach OpenAI API: {exc}"
            llm_errors.append(msg)
            print(f"  [ERROR] {msg}")

    return llm_errors


def cmd_check(target_dir: str, show_content: bool = False, check_llm: bool = False) -> int:
    abs_dir = os.path.abspath(target_dir)
    errors: List[str] = []

    print(f"=== Synapse Check: {abs_dir} ===")
    if not os.path.isdir(abs_dir):
        print(f"[ERROR] Directory does not exist: {abs_dir}")
        return 1

    # 1. Validate config.json
    config_path = os.path.join(abs_dir, "config.json")
    syn_cfg = None
    tools_cfg = {}
    if not os.path.exists(config_path):
        errors.append("Missing config.json")
        print("[ERROR] config.json: MISSING")
    else:
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                raw_cfg = json.load(f)
            syn_cfg = SynapseConfig.from_dict(raw_cfg.get("synapse", {}))
            sec_cfg = SecurityConfig.from_dict(raw_cfg.get("security", {}))
            tools_cfg = raw_cfg.get("tools", {})
            print(
                f"[OK] config.json | default_agent={syn_cfg.default_agent} "
                f"| active_profile={sec_cfg.profile_name} "
                f"| profiles={list(sec_cfg.profiles.keys())} "
                f"| builtins={tools_cfg.get('builtins', [])}"
            )
            if show_content:
                print(json.dumps(raw_cfg, indent=2, ensure_ascii=False))
        except Exception as exc:
            errors.append(f"Invalid config.json: {exc}")
            print(f"[ERROR] config.json: {exc}")

    if syn_cfg is not None:
        errors.extend(_check_llm_compatibility(syn_cfg, tools_cfg, check_online=check_llm))

    # 2. Check agents/*.md
    agents_dir = os.path.join(abs_dir, "agents")
    print("\n--- Agents ---")
    if not os.path.isdir(agents_dir):
        errors.append("Missing agents/ directory")
        print("[ERROR] agents/ directory missing")
    else:
        agent_files = sorted(f for f in os.listdir(agents_dir) if f.endswith(".md"))
        if not agent_files:
            errors.append("No agent prompt files (*.md) found in agents/")
            print("[WARN] No *.md agent prompts found")
        for fname in agent_files:
            fpath = os.path.join(agents_dir, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                body = f.read().strip()
            name = os.path.splitext(fname)[0]
            status = "OK" if body else "EMPTY"
            if not body:
                errors.append(f"Agent prompt '{fname}' is empty")
            print(f"  [{status}] {name} ({len(body)} chars)")
            if show_content and body:
                for line in body.splitlines():
                    print(f"      | {line}")

    # 3. Check global skills/*.md
    skills_dir = os.path.join(abs_dir, "skills")
    print("\n--- Global Skills ---")
    if os.path.isdir(skills_dir):
        skill_files = sorted(f for f in os.listdir(skills_dir) if f.endswith(".md"))
        if not skill_files:
            print("  (none)")
        for fname in skill_files:
            fpath = os.path.join(skills_dir, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                body = f.read().strip()
            print(f"  [OK] {os.path.splitext(fname)[0]} ({len(body)} chars)")
            if show_content and body:
                for line in body.splitlines():
                    print(f"      | {line}")
    else:
        print("  (skills/ directory not found)")

    # 4. Check dynamic tools/*.py
    tools_dir = os.path.join(abs_dir, "tools")
    print("\n--- Dynamic Tools ---")
    loaded_tools, tool_errors = load_tools_from_directory(tools_dir)
    if not loaded_tools and not tool_errors:
        print("  (none)")
    for name, func in loaded_tools.items():
        cat = getattr(func, "_synapse_category", "custom")
        sig = inspect.signature(func)
        params = [
            p_name for p_name, p in sig.parameters.items() if p.annotation is not ToolContext
        ]
        has_ctx = any(p.annotation is ToolContext for p in sig.parameters.values())
        doc = (getattr(func, "_synapse_description", None) or func.__doc__ or "").strip().splitlines()
        summary = doc[0] if doc else "(no description)"
        ctx_tag = " +ctx" if has_ctx else ""
        print(f"  [OK] {name}({', '.join(params)}){ctx_tag} [category={cat}] - {summary}")
    for fpath, err in tool_errors:
        errors.append(f"Tool load error in {os.path.basename(fpath)}: {err}")
        print(f"  [ERROR] {os.path.basename(fpath)}: {err}")

    # 5. Summary
    print("\n--- Result ---")
    if errors:
        print(f"FAILED with {len(errors)} error(s):")
        for e in errors:
            print(f"  - {e}")
        return 1

    print("ALL CHECKS PASSED.")
    return 0


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(prog="synapse", description="Synapse Framework CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a Synapse data directory")
    p_init.add_argument("dir", nargs="?", default=".synapse", help="Target directory (default: .synapse)")
    p_init.add_argument("--no-example", action="store_true", help="Skip creating example_tool.py")

    p_check = sub.add_parser("check", help="Validate config, agents, skills, and dynamic tools")
    p_check.add_argument("dir", nargs="?", default=".synapse", help="Synapse directory to inspect")
    p_check.add_argument("--content", action="store_true", help="Print full contents of config, agents, and skills")
    p_check.add_argument("--check-llm", action="store_true", help="Verify configured OpenAI model against live API")

    args = parser.parse_args(argv)
    if args.command == "init":
        code = cmd_init(args.dir, with_example_tool=not args.no_example)
    elif args.command == "check":
        code = cmd_check(args.dir, show_content=args.content, check_llm=args.check_llm)
    else:
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
