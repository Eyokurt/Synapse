import io
import contextlib
from datetime import datetime, timezone as dt_timezone
import zoneinfo

def get_current_time(timezone: str = "local") -> str:
    """
    Get the current time and date in the specified timezone.
    
    Args:
        timezone: The IANA timezone name (e.g., "UTC", "Europe/Istanbul") or "local". Defaults to "local".
            
    Returns:
        The current date and time formatted as a string.
    """
    tz_clean = (timezone or "local").strip()
    if tz_clean.lower() in {"local", "system"}:
        now = datetime.now().astimezone()
        return now.strftime("%Y-%m-%d %H:%M:%S %Z%z")
    if tz_clean.upper() in {"UTC", "GMT", "Z"}:
        now = datetime.now(dt_timezone.utc)
        return now.strftime("%Y-%m-%d %H:%M:%S UTC+0000")
    try:
        tz = zoneinfo.ZoneInfo(tz_clean)
        now = datetime.now(tz)
        return now.strftime("%Y-%m-%d %H:%M:%S %Z%z")
    except Exception as e:
        return f"Error: Invalid timezone '{tz_clean}'. {e}"

def execute_python(code: str) -> str:
    """
    Executes the provided Python code and captures standard output.
    
    Args:
        code: The Python code string to execute.
        
    Returns:
        The captured standard output (printed output) or the string representation of any Exception raised.
    """
    f = io.StringIO()
    with contextlib.redirect_stdout(f):
        try:
            exec(code, {})
        except Exception as e:
            return str(e)
    return f.getvalue()
