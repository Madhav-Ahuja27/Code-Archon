def check_backend_status(status_code: int) -> bool:
    """Return whether the backend health endpoint reports success."""
    return status_code == 200
