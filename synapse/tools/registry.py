import asyncio
import inspect
from typing import Any, Callable, Dict, List, Optional

from synapse.tools.dynamic import ToolContext

class ToolRegistry:
    def __init__(self) -> None:
        self.tools: Dict[str, Callable[..., Any]] = {}
        self.tool_descriptions: Dict[str, str] = {}
        self.tool_categories: Dict[str, str] = {}
        self.custom_schemas: Dict[str, Dict[str, Any]] = {}
        self.context: Optional[ToolContext] = None
        self.before_execute: Optional[Callable[[str, Dict[str, Any]], Any]] = None

    def register(
        self,
        func: Callable[..., Any],
        description: Optional[str] = None,
        category: Optional[str] = None,
    ) -> Callable[..., Any]:
        self.tools[func.__name__] = func
        self.tool_descriptions[func.__name__] = (
            description or getattr(func, "_synapse_description", None) or func.__doc__ or ""
        )
        self.tool_categories[func.__name__] = (
            category or getattr(func, "_synapse_category", "custom")
        )
        return func

    def register_external(
        self,
        name: str,
        handler: Callable[..., Any],
        description: str = "",
        parameters_schema: Optional[Dict[str, Any]] = None,
        category: str = "network",
    ) -> Callable[..., Any]:
        """Register an external tool (e.g. from an MCP server) with an explicit JSON Schema."""
        self.tools[name] = handler
        self.tool_descriptions[name] = description
        self.tool_categories[name] = category
        self.custom_schemas[name] = parameters_schema or {"type": "object", "properties": {}}
        return handler

    def unregister(self, name: str) -> None:
        self.tools.pop(name, None)
        self.tool_descriptions.pop(name, None)
        self.tool_categories.pop(name, None)
        self.custom_schemas.pop(name, None)

    def register_builtins(self, toolkits: List[str]) -> None:
        import importlib
        allowed_toolkits = {"file_system", "system", "web_search"}
        for tk in toolkits:
            if tk not in allowed_toolkits:
                raise ValueError(f"Unknown builtin toolkit: {tk}")
            module = importlib.import_module(f"synapse.tools.builtin.{tk}")
            for name, func in inspect.getmembers(module, inspect.isfunction):
                if not name.startswith("_"):
                    self.register(func)

    async def execute(self, name: str, **kwargs: Any) -> Any:
        if name not in self.tools:
            raise ValueError(f"Tool {name} not found")
        if self.before_execute is not None:
            guard = self.before_execute(name, kwargs)
            if inspect.isawaitable(guard):
                guard = await guard
            if isinstance(guard, tuple):
                allowed, reason = guard
                if not allowed:
                    raise PermissionError(reason)
            elif guard is False:
                raise PermissionError(f"Execution of tool '{name}' was denied.")
        func = self.tools[name]
        # Auto-inject ToolContext if the tool declares a ToolContext-annotated parameter
        sig = inspect.signature(func)
        call_kwargs = dict(kwargs)
        for param_name, param in sig.parameters.items():
            if param.annotation is ToolContext and param_name not in call_kwargs:
                call_kwargs[param_name] = self.context

        if inspect.iscoroutinefunction(func):
            return await func(**call_kwargs)
        else:
            return await asyncio.to_thread(func, **call_kwargs)

    async def execute_tool(self, name: str, arguments: dict) -> Any:
        try:
            return await self.execute(name, **arguments)
        except Exception as e:
            return f"Error executing {name}: {str(e)}"

    def get_schemas(self) -> List[Dict[str, Any]]:
        schemas: List[Dict[str, Any]] = []
        for name, func in self.tools.items():
            desc = self.tool_descriptions.get(name, "")
            if name in self.custom_schemas:
                schemas.append({
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": desc,
                        "parameters": self.custom_schemas[name],
                    },
                })
                continue
            sig = inspect.signature(func)
            properties = {}
            required = []
            for param_name, param in sig.parameters.items():
                if param.annotation is ToolContext:
                    continue
                param_type = "string"  # default
                if param.annotation is int: param_type = "integer"
                elif param.annotation is float: param_type = "number"
                elif param.annotation is bool: param_type = "boolean"
                
                properties[param_name] = {"type": param_type}
                if param.default == inspect.Parameter.empty:
                    required.append(param_name)
                    
            schemas.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": desc,
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": required
                    }
                }
            })
        return schemas

def agent_tool(registry: ToolRegistry, description: Optional[str] = None) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        return registry.register(func, description)
    return decorator
