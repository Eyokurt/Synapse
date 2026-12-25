import asyncio
import fnmatch
import inspect
import os
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple, Union


class PermissionLevel(str, Enum):
    READ_ONLY = "read_only"
    WORKSPACE_SAFE = "workspace_safe"
    SUPERVISED = "supervised"
    FULL_ACCESS = "full_access"


READ_TOOLS = {"read_file", "list_directory", "grep_search", "find_files", "get_current_time"}
WRITE_TOOLS = {"write_file", "edit_file"}
EXEC_TOOLS = {"run_command", "execute_python"}
NETWORK_TOOLS = {"search_web"}

DEFAULT_DENIED_PATH_PATTERNS = [".env", ".env.*", "*.pem", "*.key", ".git", ".git/*"]
DEFAULT_DENIED_COMMAND_PATTERNS = [
    r"\brm\s+-rf\s+/",
    r"\bformat\s+[a-zA-Z]:",
    r"\bshutdown\b",
    r"\breboot\b",
    r"curl\s+.*\|\s*(sh|bash)",
]

class ApprovalAction(str, Enum):
    ALLOW_ONCE = "allow_once"
    ALLOW_SESSION = "allow_session"
    ALLOW_ALWAYS = "allow_always"
    DENY = "deny"


@dataclass
class ApprovalRequest:
    """Structured approval payload emitted to host applications (IDE, Web, Mobile, CLI)."""

    request_id: str
    session_id: str
    tool_name: str
    category: str
    args: Dict[str, Any]
    cwd: str
    profile_name: str
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "request_id": self.request_id,
            "session_id": self.session_id,
            "tool_name": self.tool_name,
            "category": self.category,
            "args": dict(self.args),
            "cwd": self.cwd,
            "profile_name": self.profile_name,
            "reason": self.reason,
        }


@dataclass
class ApprovalDecision:
    """Structured decision returned by an application's approval handler."""

    action: ApprovalAction
    reason: Optional[str] = None
    modified_args: Optional[Dict[str, Any]] = None


ApprovalResult = Union[bool, ApprovalAction, ApprovalDecision]
ApprovalCallback = Callable[[str, Dict[str, Any]], Union[ApprovalResult, Awaitable[ApprovalResult]]]
ApprovalHandler = Callable[[ApprovalRequest], Union[ApprovalResult, Awaitable[ApprovalResult]]]


@dataclass
class PermissionProfile:
    """Configurable rule-set for a named permission profile (editable in config.json)."""

    allow_read: bool = True
    allow_write: bool = True
    allow_exec: bool = True
    allow_network: bool = True
    enforce_workspace_jail: bool = True
    require_approval_for: List[str] = field(default_factory=list)  # "write", "exec", "network", or tool name

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allow_read": self.allow_read,
            "allow_write": self.allow_write,
            "allow_exec": self.allow_exec,
            "allow_network": self.allow_network,
            "enforce_workspace_jail": self.enforce_workspace_jail,
            "require_approval_for": list(self.require_approval_for),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PermissionProfile":
        return cls(
            allow_read=bool(data.get("allow_read", True)),
            allow_write=bool(data.get("allow_write", True)),
            allow_exec=bool(data.get("allow_exec", True)),
            allow_network=bool(data.get("allow_network", True)),
            enforce_workspace_jail=bool(data.get("enforce_workspace_jail", True)),
            require_approval_for=list(data.get("require_approval_for", [])),
        )


def default_permission_profiles() -> Dict[str, PermissionProfile]:
    return {
        PermissionLevel.READ_ONLY.value: PermissionProfile(
            allow_read=True,
            allow_write=False,
            allow_exec=False,
            allow_network=True,
            enforce_workspace_jail=True,
            require_approval_for=[],
        ),
        PermissionLevel.WORKSPACE_SAFE.value: PermissionProfile(
            allow_read=True,
            allow_write=True,
            allow_exec=True,
            allow_network=True,
            enforce_workspace_jail=True,
            require_approval_for=[],
        ),
        PermissionLevel.SUPERVISED.value: PermissionProfile(
            allow_read=True,
            allow_write=True,
            allow_exec=True,
            allow_network=True,
            enforce_workspace_jail=True,
            require_approval_for=["write", "exec"],
        ),
        PermissionLevel.FULL_ACCESS.value: PermissionProfile(
            allow_read=True,
            allow_write=True,
            allow_exec=True,
            allow_network=True,
            enforce_workspace_jail=False,
            require_approval_for=[],
        ),
    }


@dataclass
class SecurityConfig:
    level: Union[PermissionLevel, str] = PermissionLevel.WORKSPACE_SAFE
    profiles: Dict[str, PermissionProfile] = field(default_factory=default_permission_profiles)
    allowed_paths: List[str] = field(default_factory=list)
    denied_path_patterns: List[str] = field(default_factory=lambda: list(DEFAULT_DENIED_PATH_PATTERNS))
    denied_command_patterns: List[str] = field(default_factory=lambda: list(DEFAULT_DENIED_COMMAND_PATTERNS))
    disabled_tools: List[str] = field(default_factory=list)
    always_allowed_tools: List[str] = field(default_factory=list)
    allow_network: bool = True
    command_timeout_sec: float = 30.0
    approval_timeout_sec: float = 60.0

    @property
    def profile_name(self) -> str:
        return self.level.value if isinstance(self.level, PermissionLevel) else str(self.level)

    def get_active_profile(self) -> PermissionProfile:
        name = self.profile_name
        if name not in self.profiles:
            raise ValueError(f"Unknown permission profile '{name}'. Available: {list(self.profiles.keys())}")
        return self.profiles[name]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "level": self.profile_name,
            "profiles": {k: v.to_dict() for k, v in self.profiles.items()},
            "allowed_paths": self.allowed_paths,
            "denied_path_patterns": self.denied_path_patterns,
            "denied_command_patterns": self.denied_command_patterns,
            "disabled_tools": self.disabled_tools,
            "always_allowed_tools": self.always_allowed_tools,
            "allow_network": self.allow_network,
            "command_timeout_sec": self.command_timeout_sec,
            "approval_timeout_sec": self.approval_timeout_sec,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SecurityConfig":
        profiles = default_permission_profiles()
        for name, pdata in data.get("profiles", {}).items():
            profiles[name] = PermissionProfile.from_dict(pdata)

        raw_level = data.get("level", PermissionLevel.WORKSPACE_SAFE.value)
        try:
            level: Union[PermissionLevel, str] = PermissionLevel(raw_level)
        except ValueError:
            level = str(raw_level)

        return cls(
            level=level,
            profiles=profiles,
            allowed_paths=list(data.get("allowed_paths", [])),
            denied_path_patterns=list(data.get("denied_path_patterns", DEFAULT_DENIED_PATH_PATTERNS)),
            denied_command_patterns=list(data.get("denied_command_patterns", DEFAULT_DENIED_COMMAND_PATTERNS)),
            disabled_tools=list(data.get("disabled_tools", [])),
            always_allowed_tools=list(data.get("always_allowed_tools", [])),
            allow_network=bool(data.get("allow_network", True)),
            command_timeout_sec=float(data.get("command_timeout_sec", 30.0)),
            approval_timeout_sec=float(data.get("approval_timeout_sec", 60.0)),
        )


class PermissionPolicy:
    """
    Runtime-mutable security and authorization policy for an AgentSession.
    Driven by editable PermissionProfile definitions in config.json / session.json.
    """

    def __init__(
        self,
        config: Optional[SecurityConfig] = None,
        approval_callback: Optional[ApprovalCallback] = None,
        approval_handler: Optional[ApprovalHandler] = None,
    ) -> None:
        self.config = config or SecurityConfig()
        self.approval_callback = approval_callback
        self.approval_handler = approval_handler
        self._session_approved_tools: Set[str] = set()

    def set_level(self, level: Union[PermissionLevel, str]) -> None:
        name = level.value if isinstance(level, PermissionLevel) else str(level)
        if name not in self.config.profiles:
            raise ValueError(f"Unknown permission profile '{name}'. Available: {list(self.config.profiles.keys())}")
        self.config.level = level

    def _is_denied_path(self, resolved_path: str, cwd: str) -> bool:
        rel = os.path.relpath(resolved_path, cwd).replace("\\", "/")
        base = os.path.basename(resolved_path)
        for pat in self.config.denied_path_patterns:
            if fnmatch.fnmatch(base, pat) or fnmatch.fnmatch(rel, pat):
                return True
        return False

    def _is_within_allowed_roots(self, resolved_path: str, cwd: str) -> bool:
        roots = [os.path.abspath(cwd)] + [os.path.abspath(p) for p in self.config.allowed_paths]
        target = os.path.abspath(resolved_path)
        for root in roots:
            try:
                if os.path.commonpath([root, target]) == root:
                    return True
            except ValueError:
                continue
        return False

    def validate_path(self, raw_path: str, cwd: str, profile: PermissionProfile) -> Tuple[bool, str]:
        resolved = os.path.abspath(raw_path if os.path.isabs(raw_path) else os.path.join(cwd, raw_path))
        if profile.enforce_workspace_jail:
            if self._is_denied_path(resolved, cwd):
                return False, f"Access denied to protected path: {raw_path}"
            if not self._is_within_allowed_roots(resolved, cwd):
                return False, f"Path '{raw_path}' is outside allowed workspace '{cwd}'"
        return True, resolved

    def validate_command(self, command: str, profile: PermissionProfile) -> Tuple[bool, str]:
        if not profile.enforce_workspace_jail:
            return True, ""
        for pat in self.config.denied_command_patterns:
            if re.search(pat, command, flags=re.IGNORECASE):
                return False, f"Command blocked by security pattern: {pat}"
        return True, ""

    @staticmethod
    def _tool_category(tool_name: str) -> str:
        if tool_name in READ_TOOLS:
            return "read"
        if tool_name in WRITE_TOOLS:
            return "write"
        if tool_name in EXEC_TOOLS:
            return "exec"
        if tool_name in NETWORK_TOOLS:
            return "network"
        return "custom"

    @staticmethod
    def _normalize_decision(raw: ApprovalResult) -> ApprovalDecision:
        if isinstance(raw, ApprovalDecision):
            return raw
        if isinstance(raw, ApprovalAction):
            return ApprovalDecision(action=raw)
        return ApprovalDecision(action=ApprovalAction.ALLOW_ONCE if raw else ApprovalAction.DENY)

    async def authorize(
        self,
        tool_name: str,
        args: Dict[str, Any],
        cwd: str,
        category_override: Optional[str] = None,
        session_id: str = "",
        on_approval_requested: Optional[Callable[[ApprovalRequest], Any]] = None,
        on_approval_resolved: Optional[Callable[[ApprovalRequest, ApprovalDecision], Any]] = None,
    ) -> Tuple[bool, str]:
        profile = self.config.get_active_profile()
        profile_name = self.config.profile_name

        if tool_name in self.config.disabled_tools:
            return False, f"Tool '{tool_name}' is disabled by security policy."

        category = (
            category_override
            if category_override and category_override != "custom"
            else self._tool_category(tool_name)
        )
        if category == "read" and not profile.allow_read:
            return False, f"Tool '{tool_name}' is not allowed in profile '{profile_name}'."
        if category == "write" and not profile.allow_write:
            return False, f"Tool '{tool_name}' is not allowed in profile '{profile_name}'."
        if category == "exec" and not profile.allow_exec:
            return False, f"Tool '{tool_name}' is not allowed in profile '{profile_name}'."
        if category == "network" and (not self.config.allow_network or not profile.allow_network):
            return False, f"Network tool '{tool_name}' is disabled in profile '{profile_name}'."

        for key in ("filepath", "path"):
            if key in args and isinstance(args[key], str):
                ok, msg = self.validate_path(args[key], cwd, profile)
                if not ok:
                    return False, msg

        if tool_name == "run_command" and "command" in args:
            ok, msg = self.validate_command(str(args["command"]), profile)
            if not ok:
                return False, msg

        needs_approval = (
            category in profile.require_approval_for or tool_name in profile.require_approval_for
        )
        if needs_approval:
            if (
                tool_name in self._session_approved_tools
                or tool_name in self.config.always_allowed_tools
            ):
                return True, "pre-approved"

            if self.approval_handler is None and self.approval_callback is None:
                return False, f"Tool '{tool_name}' requires approval in profile '{profile_name}' (no callback set)."

            req = ApprovalRequest(
                request_id=f"apr-{uuid.uuid4().hex[:8]}",
                session_id=session_id,
                tool_name=tool_name,
                category=category,
                args=dict(args),
                cwd=cwd,
                profile_name=profile_name,
                reason=f"Tool '{tool_name}' ({category}) requires approval in profile '{profile_name}'.",
            )
            if on_approval_requested is not None:
                ev = on_approval_requested(req)
                if inspect.isawaitable(ev):
                    await ev

            try:
                if self.approval_handler is not None:
                    raw_res = self.approval_handler(req)
                else:
                    assert self.approval_callback is not None
                    raw_res = self.approval_callback(tool_name, args)

                if inspect.isawaitable(raw_res):
                    raw_res = await asyncio.wait_for(
                        raw_res, timeout=self.config.approval_timeout_sec
                    )
                decision = self._normalize_decision(raw_res)
            except asyncio.TimeoutError:
                decision = ApprovalDecision(
                    action=ApprovalAction.DENY,
                    reason=f"Approval timed out after {self.config.approval_timeout_sec}s.",
                )

            if on_approval_resolved is not None:
                ev2 = on_approval_resolved(req, decision)
                if inspect.isawaitable(ev2):
                    await ev2

            if decision.action == ApprovalAction.DENY:
                return False, decision.reason or f"User denied execution of '{tool_name}'."
            if decision.action == ApprovalAction.ALLOW_SESSION:
                self._session_approved_tools.add(tool_name)
                return True, "allowed_session"
            if decision.action == ApprovalAction.ALLOW_ALWAYS:
                if tool_name not in self.config.always_allowed_tools:
                    self.config.always_allowed_tools.append(tool_name)
                return True, "allowed_always"
            return True, "allowed_once"

        return True, "allowed"
