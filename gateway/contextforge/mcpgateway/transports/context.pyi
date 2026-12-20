from contextvars import ContextVar
from typing import Any

user_context_var: ContextVar[dict[str, Any]]
