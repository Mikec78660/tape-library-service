#!/usr/bin/env python3
"""
Tape Library Service - FUSE Filesystem for Tape Library Management
Main entry point for the service.
"""

import argparse
import logging
import signal
import sys
import os
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from tape_library.config import Config
from tape_library.logger import setup_logging
from tape_library.filesystem import TapeLibraryFS
from tape_library.database import DatabaseManager
from tape_library.tape_manager import TapeLibraryManager


def parse_arguments():
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Tape Library Service - Mount tape library as FUSE filesystem"
    )
    parser.add_argument(
        "mountpoint",
        help="Directory to mount the filesystem"
    )
    parser.add_argument(
        "--config",
        default="/etc/tape_library_service.yaml",
        help="Configuration file path"
    )
    parser.add_argument(
        "--foreground",
        action="store_true",
        help="Run in foreground (don't daemonize)"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging"
    )
    return parser.parse_args()


def setup_signal_handlers(service):
    """Setup signal handlers for graceful shutdown."""
    def signal_handler(signum, frame):
        logging.info(f"Received signal {signum}, shutting down gracefully...")
        service.stop()
        sys.exit(0)
    
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)


def main():
    """Main entry point."""
    args = parse_arguments()
    
    # Setup logging
    log_level = logging.DEBUG if args.debug else logging.INFO
    setup_logging(args.config, log_level)
    
    try:
        # Load configuration
        config = Config.from_file(args.config)
        logging.info("Configuration loaded successfully")
        
        # Validate configuration
        if not config.validate():
            logging.error("Invalid configuration")
            sys.exit(1)
        
        # Initialize database
        db_manager = DatabaseManager(config.database)
        db_manager.initialize()
        logging.info("Database initialized")
        
        # Initialize tape library manager
        tape_manager = TapeLibraryManager(config.tape_library)
        logging.info("Tape library manager initialized")
        
        # Create and configure FUSE filesystem
        filesystem = TapeLibraryFS(config, db_manager, tape_manager)
        
        # Run the service
        if args.foreground:
            logging.info("Starting Tape Library Service in foreground mode")
            # Setup signal handlers for foreground mode
            setup_signal_handlers(filesystem)
            filesystem.mount(args.mountpoint, foreground=True)
        else:
            # Daemon mode - this would typically be handled by systemd
            logging.info("Starting Tape Library Service in daemon mode")
            filesystem.mount(args.mountpoint, foreground=False)
    
    except Exception as e:
        logging.error(f"Failed to start service: {e}")
        if args.debug:
            raise
        sys.exit(1)


if __name__ == "__main__":
    main()
