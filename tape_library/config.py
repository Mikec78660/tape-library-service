"""
Configuration management for Tape Library Service.
"""

import os
import yaml
from pathlib import Path
from typing import Dict, Any, Optional
from dataclasses import dataclass, field
import logging


@dataclass
class TapeLibraryConfig:
    """Configuration for tape library hardware."""
    library_device: str = "/dev/sg4"
    tape_drive: str = "/dev/st0"
    library_type: str = "MSL4048"
    drive_type: str = "LTO5"
    max_concurrent_operations: int = 2
    timeout_seconds: int = 300


@dataclass
class CacheConfig:
    """Configuration for caching system."""
    directory: str = "/var/cache/tape_service"
    max_size_gb: int = 100
    cleanup_interval_hours: int = 24
    temp_directory: str = "/tmp/tape_service"
    write_delay_minutes: int = 10
    max_concurrent_transfers: int = 3


@dataclass
class DatabaseConfig:
    """Configuration for database."""
    type: str = "sqlite"  # sqlite, postgresql
    path: str = "/var/lib/tape_service/metadata.db"
    host: Optional[str] = None
    port: Optional[int] = None
    username: Optional[str] = None
    password: Optional[str] = None
    database: Optional[str] = None
    pool_size: int = 10
    max_overflow: int = 20


@dataclass
class OperationsConfig:
    """Configuration for operations."""
    write_delay_minutes: int = 10
    defragment_threshold_percent: int = 20
    max_concurrent_transfers: int = 3
    tape_format_timeout_minutes: int = 120
    background_scan_interval_hours: int = 6


@dataclass
class LoggingConfig:
    """Configuration for logging."""
    level: str = "INFO"
    file: str = "/var/log/tape_service.log"
    max_size_mb: int = 100
    backup_count: int = 5
    format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    console: bool = True


@dataclass
class Config:
    """Main configuration class."""
    tape_library: TapeLibraryConfig = field(default_factory=TapeLibraryConfig)
    cache: CacheConfig = field(default_factory=CacheConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    operations: OperationsConfig = field(default_factory=OperationsConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    
    @classmethod
    def from_file(cls, config_path: str) -> "Config":
        """Load configuration from YAML file."""
        config_path = Path(config_path)
        
        if not config_path.exists():
            logging.warning(f"Configuration file {config_path} not found, using defaults")
            return cls()
        
        try:
            with open(config_path, 'r') as f:
                data = yaml.safe_load(f)
            
            return cls.from_dict(data)
        except Exception as e:
            logging.error(f"Failed to load configuration from {config_path}: {e}")
            raise
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Config":
        """Create configuration from dictionary."""
        config = cls()
        
        # Update tape library config
        if 'tape_library' in data:
            tape_data = data['tape_library']
            config.tape_library = TapeLibraryConfig(**{
                k: v for k, v in tape_data.items() 
                if k in TapeLibraryConfig.__annotations__
            })
        
        # Update cache config
        if 'cache' in data:
            cache_data = data['cache']
            config.cache = CacheConfig(**{
                k: v for k, v in cache_data.items() 
                if k in CacheConfig.__annotations__
            })
        
        # Update database config
        if 'database' in data:
            db_data = data['database']
            config.database = DatabaseConfig(**{
                k: v for k, v in db_data.items() 
                if k in DatabaseConfig.__annotations__
            })
        
        # Update operations config
        if 'operations' in data:
            ops_data = data['operations']
            config.operations = OperationsConfig(**{
                k: v for k, v in ops_data.items() 
                if k in OperationsConfig.__annotations__
            })
        
        # Update logging config
        if 'logging' in data:
            log_data = data['logging']
            config.logging = LoggingConfig(**{
                k: v for k, v in log_data.items() 
                if k in LoggingConfig.__annotations__
            })
        
        return config
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert configuration to dictionary."""
        return {
            'tape_library': self.tape_library.__dict__,
            'cache': self.cache.__dict__,
            'database': self.database.__dict__,
            'operations': self.operations.__dict__,
            'logging': self.logging.__dict__
        }
    
    def save_to_file(self, config_path: str) -> None:
        """Save configuration to YAML file."""
        config_path = Path(config_path)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(config_path, 'w') as f:
            yaml.dump(self.to_dict(), f, default_flow_style=False, indent=2)
    
    def validate(self) -> bool:
        """Validate configuration settings."""
        try:
            # Validate required directories exist or can be created
            for directory_config in [self.cache.directory, self.cache.temp_directory]:
                dir_path = Path(directory_config)
                if not dir_path.exists():
                    try:
                        dir_path.mkdir(parents=True, exist_ok=True)
                    except Exception as e:
                        logging.error(f"Cannot create directory {directory_config}: {e}")
                        return False
            
            # Validate log directory
            log_path = Path(self.logging.file)
            if not log_path.parent.exists():
                try:
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                except Exception as e:
                    logging.error(f"Cannot create log directory {log_path.parent}: {e}")
                    return False
            
            # Validate device paths exist
            for device_path in [self.tape_library.library_device, self.tape_library.tape_drive]:
                if not Path(device_path).exists():
                    logging.warning(f"Device {device_path} does not exist")
            
            # Validate numeric ranges
            if not 0 < self.operations.defragment_threshold_percent <= 100:
                logging.error("Defragment threshold must be between 1 and 100")
                return False
            
            if not 0 < self.operations.write_delay_minutes <= 1440:  # Max 24 hours
                logging.error("Write delay must be between 1 and 1440 minutes")
                return False
            
            return True
            
        except Exception as e:
            logging.error(f"Configuration validation failed: {e}")
            return False
    
    def create_default_config_file(self, config_path: str) -> None:
        """Create a default configuration file."""
        default_config = {
            'tape_library': {
                'library_device': '/dev/sg4',
                'tape_drive': '/dev/st0',
                'library_type': 'MSL4048',
                'drive_type': 'LTO5',
                'max_concurrent_operations': 2,
                'timeout_seconds': 300
            },
            'cache': {
                'directory': '/var/cache/tape_service',
                'max_size_gb': 100,
                'cleanup_interval_hours': 24,
                'temp_directory': '/tmp/tape_service',
                'write_delay_minutes': 10,
                'max_concurrent_transfers': 3
            },
            'database': {
                'type': 'sqlite',
                'path': '/var/lib/tape_service/metadata.db',
                'pool_size': 10,
                'max_overflow': 20
            },
            'operations': {
                'write_delay_minutes': 10,
                'defragment_threshold_percent': 20,
                'max_concurrent_transfers': 3,
                'tape_format_timeout_minutes': 120,
                'background_scan_interval_hours': 6
            },
            'logging': {
                'level': 'INFO',
                'file': '/var/log/tape_service.log',
                'max_size_mb': 100,
                'backup_count': 5,
                'format': '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                'console': True
            }
        }
        
        with open(config_path, 'w') as f:
            yaml.dump(default_config, f, default_flow_style=False, indent=2)
