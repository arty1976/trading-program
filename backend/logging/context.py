import contextvars

# Context variable to inject trade_id into log records automatically
trade_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar('trade_id', default=None)

def set_trade_id(trade_id: str | None) -> contextvars.Token:
    """Sets the current trade_id in the context."""
    return trade_id_var.set(trade_id)

def get_trade_id() -> str | None:
    """Retrieves the current trade_id from the context."""
    return trade_id_var.get()
