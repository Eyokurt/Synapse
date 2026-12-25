import importlib.util
import inspect
import os
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple


VALID_TOOL_CATEGORIES = {"read", "write", "exec", "network", "custom"}


@dataclass
class ToolContext:
    """
    Optional runtime context automatically injected into any tool function
    that declares a parameter annotated as `ToolContext`.
    Hidden from the LLM JSON schema.
    """

    session_id: str
    cwd: str
    terminal: Any = None
    event_bus: Any = None


def synapse_tool(
    category: str = "custom",
    description: Optional[str] = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """
    Decorator marking a Python function as a dynamically discoverable Synapse tool.

    Args:
        category: Security category ("read", "write", "exec", "network", "custom").
        description: Optional override for the function's docstring.
    """
    if category not in VALID_TOOL_CATEGORIES:
        raise ValueError(f"Invalid tool category '{category}'. Valid: {sorted(VALID_TOOL_CATEGORIES)}")

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        setattr(func, "_synapse_tool", True)
        setattr(func, "_synapse_category", category)
        if description is not None:
            setattr(func, "_synapse_description", description)
        return func

    return decorator


def load_tools_from_directory(
    directory: str,
) -> Tuple[Dict[str, Callable[..., Any]], List[Tuple[str, str]]]:
    """
    Discover and load all `@synapse_tool`-decorated functions from `*.py` files in `directory`.

    Returns:
        (loaded_tools_by_name, errors_as_(filepath, error_message))
    """
    loaded: Dict[str, Callable[..., Any]] = {}
    errors: List[Tuple[str, str]] = []

    if not os.path.isdir(directory):
        return loaded, errors

    for filename in sorted(os.listdir(directory)):
        if not filename.endswith(".py") or filename.startswith("_"):
            continue
        filepath = os.path.join(directory, filename)
        mod_name = f"synapse_dynamic_{os.path.splitext(filename)[0]}_{abs(hash(filepath))}"
        try:
            spec = importlib.util.spec_from_file_location(mod_name, filepath)
            if spec is None or spec.loader is None:
                errors.append((filepath, "Could not create module spec"))
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            for _, obj in inspect.getmembers(module, inspect.isfunction):
                if getattr(obj, "_synapse_tool", False):
                    loaded[obj.__name__] = obj
        except Exception as exc:
            errors.append((filepath, f"{type(exc).__name__}: {exc}"))

    return loaded, errors
