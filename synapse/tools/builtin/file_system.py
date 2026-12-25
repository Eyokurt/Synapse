import os
from typing import List, Optional

from synapse.config import default_config
from synapse.tools.dynamic import ToolContext


def _resolve_path(raw_path: str, ctx: Optional[ToolContext]) -> str:
    if ctx is not None and ctx.cwd and not os.path.isabs(raw_path):
        return os.path.abspath(os.path.join(ctx.cwd, raw_path))
    return raw_path


def read_file(filepath: str, ctx: ToolContext = None) -> str:
    """Reads and returns the content of a file.

    Args:
        filepath: The absolute or relative path to the file to read.

    Returns:
        The content of the file as a string.
    """
    resolved = _resolve_path(filepath, ctx)
    with open(resolved, "r", encoding="utf-8") as f:
        return f.read()


def write_file(filepath: str, content: str, ctx: ToolContext = None) -> str:
    """Writes content to a file. Overwrites the file if it exists.

    Args:
        filepath: The absolute or relative path to the file to write to.
        content: The text content to write into the file.

    Returns:
        A success message indicating the file was written.
    """
    resolved = _resolve_path(filepath, ctx)
    parent = os.path.dirname(resolved)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(resolved, "w", encoding="utf-8") as f:
        f.write(content)
    return f"Successfully wrote to {filepath}"


def list_directory(path: str = ".", ctx: ToolContext = None) -> List[str]:
    """Returns a list of files and directories in the specified path.

    Args:
        path: The path of the directory to list. Defaults to '.'.

    Returns:
        A list of names of files and directories.
    """
    resolved = _resolve_path(path, ctx)
    return os.listdir(resolved)


def edit_file(filepath: str, target: str, replacement: str, ctx: ToolContext = None) -> str:
    """Replaces an exact target substring in a file with replacement text.

    Args:
        filepath: Path to the file to edit.
        target: Exact existing text to replace.
        replacement: New text to insert in place of target.

    Returns:
        A summary message indicating how many occurrences were replaced.
    """
    resolved = _resolve_path(filepath, ctx)
    with open(resolved, "r", encoding="utf-8") as f:
        content = f.read()
    count = content.count(target)
    if count == 0:
        return f"Error: target text not found in {filepath}"
    updated = content.replace(target, replacement)
    with open(resolved, "w", encoding="utf-8") as f:
        f.write(updated)
    return f"Successfully replaced {count} occurrence(s) in {filepath}"


def grep_search(
    pattern: str,
    path: str = ".",
    max_results: Optional[int] = None,
    ctx: ToolContext = None,
) -> str:
    """Searches for a case-insensitive text pattern across files in a directory.

    Args:
        pattern: Substring to search for.
        path: Root directory or file to search. Defaults to '.'.
        max_results: Maximum number of matching lines to return.

    Returns:
        Formatted matching lines as 'filepath:line_no: line'.
    """
    resolved = _resolve_path(path, ctx)
    limit = max_results or default_config.fs_default_max_results
    needle = pattern.lower()
    matches: List[str] = []
    skip_dirs = set(default_config.fs_skip_dirs)

    if os.path.isfile(resolved):
        files_to_scan = [resolved]
    else:
        files_to_scan = []
        for root, dirs, files in os.walk(resolved):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for name in files:
                files_to_scan.append(os.path.join(root, name))

    for fpath in files_to_scan:
        try:
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                for lineno, line in enumerate(f, start=1):
                    if needle in line.lower():
                        matches.append(f"{fpath}:{lineno}: {line.strip()}")
                        if len(matches) >= limit:
                            return "\n".join(matches)
        except OSError:
            continue

    return "\n".join(matches) if matches else f"No matches found for '{pattern}' in {path}"


def find_files(
    name_pattern: str,
    path: str = ".",
    max_results: Optional[int] = None,
    ctx: ToolContext = None,
) -> List[str]:
    """Finds files whose names contain name_pattern (case-insensitive).

    Args:
        name_pattern: Substring to match against filenames.
        path: Root directory to search. Defaults to '.'.
        max_results: Maximum number of file paths to return.

    Returns:
        List of matching file paths.
    """
    resolved = _resolve_path(path, ctx)
    limit = max_results or default_config.fs_default_max_results
    needle = name_pattern.lower()
    results: List[str] = []
    skip_dirs = set(default_config.fs_skip_dirs)

    for root, dirs, files in os.walk(resolved):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for name in files:
            if needle in name.lower():
                results.append(os.path.join(root, name))
                if len(results) >= limit:
                    return results
    return results
