"""
Logging setup for Tape Library Service.
"""

import logging
import logging.handlers
import os
import sys
from pathlib import Path
from typing import Optional


def setup_logging(config_path: Optional[str] = None, 
                 log_level: int = logging.INFO,
                 config_obj: Optional[object] = None) -> None:
    """
    Setup logging configuration.
    
    Args:
        config_path: Path to configuration file
        log_level: Logging level to use
        config_obj: Configuration object with logging settings
    """
    if config_obj and hasattr(config_obj, 'logging'):
        logging_config = config_obj.logging
        log_file = logging_config.file
        log_level_name = logging_config.level
        max_size_mb = logging_config.max_size_mb
        backup_count = logging_config.backup_count
        log_format = logging_config.format
        console = logging_config.console
    else:
        # Default values if no config
        log_file = "/var/log/tape_service.log"
        log_level_name = "INFO"
        max_size_mb = 100
        backup_count = 5
        log_format = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        console = True
    
    # Convert log level string to numeric value
    if isinstance(log_level_name, str):
        log_level = getattr(logging, log_level_name.upper(), logging.INFO)
    
    # Create log directory if it doesn't exist
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    
    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    
    # Create formatter
    formatter = logging.Formatter(log_format)
    
    # File handler with rotation
    file_handler = logging.handlers.RotatingFileHandler(
        log_file, 
        maxBytes=max_size_mb * 1024 * 1024,  # Convert MB to bytes
        backupCount=backup_count
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)
    
    # Console handler
    if console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)
    
    # Set specific logger levels
    logging.getLogger('fuse').setLevel(logging.WARNING)
    logging.getLogger('sqlalchemy').setLevel(logging.WARNING)
    
    logging.info("Logging system initialized")


class TapeServiceLogger:
    """Logger class for the tape service with structured logging."""
    
    def __init__(self, name: str):
        self.logger = logging.getLogger(name)
    
    def debug(self, message: str, **kwargs) -> None:
        """Log debug message with optional context."""
        extra = self._format_context(kwargs)
        self.logger.debug(f"{message} {extra}" if extra else message)
    
    def info(self, message: str, **kwargs) -> None:
        """Log info message with optional context."""
        extra = self._format_context(kwargs)
        self.logger.info(f"{message} {extra}" if extra else message)
    
    def warning(self, message: str, **kwargs) -> None:
        """Log warning message with optional context."""
        extra = self._format_context(kwargs)
        self.logger.warning(f"{message} {extra}" if extra else message)
    
    def error(self, message: str, **kwargs) -> None:
        """Log error message with optional context."""
        extra = self._format_context(kwargs)
        self.logger.error(f"{message} {extra}" if extra else message)
    
    def critical(self, message: str, **kwargs) -> None:
        """Log critical message with optional context."""
        extra = self._format_context(kwargs)
        self.logger.critical(f"{message} {extra}" if extra else message)
    
    def _format_context(self, context: dict) -> str:
        """Format context dictionary for logging."""
        if not context:
            return ""
        return "[" + ", ".join(f"{k}={v}" for k, v in context.items()) + "]"
    
    def log_operation(self, operation: str, tape_id: str, file_path: str, 
                     status: str, **kwargs) -> None:
        """Log tape operation with structured information."""
        context = {
            'operation': operation,
            'tape_id': tape_id,
            'file_path': file_path,
            'status': status
        }
        context.update(kwargs)
        self.info(f"Operation {operation} {status}", **context)
    
    def log_error(self, error: Exception, context: dict = None) -> None:
        """Log exception with context."""
        if context is None:
            context = {}
        
        self.error(
            f"Exception: {str(error)}",
            error_type=type(error).__name__,
            **context
        )
