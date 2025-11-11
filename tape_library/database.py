"""
Database management for Tape Library Service.
Handles metadata storage and file tracking.
"""

import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Optional, Tuple, Any
from dataclasses import dataclass
from contextlib import contextmanager

from .logger import TapeServiceLogger


@dataclass
class Tape:
    """Represents a tape in the library."""
    id: str
    label: str
    serial_number: str
    format_type: str = "ltfs"
    capacity_bytes: int = 0
    used_bytes: int = 0
    status: str = "empty"  # empty, active, error
    last_accessed: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class FileMetadata:
    """Represents a file in the tape system."""
    id: Optional[int] = None
    virtual_path: str = ""
    file_name: str = ""
    file_size: int = 0
    tape_id: str = ""
    tape_offset: int = 0
    is_directory: bool = False
    created_at: Optional[datetime] = None
    modified_at: Optional[datetime] = None
    accessed_at: Optional[datetime] = None
    parent_path: str = ""


class DatabaseManager:
    """Manages database operations for the tape library service."""
    
    def __init__(self, config):
        self.config = config
        self.logger = TapeServiceLogger("database")
        self._lock = threading.RLock()
        self._connection_pool = {}
        
        # Initialize database
        self._init_database()
    
    def _init_database(self) -> None:
        """Initialize the database schema."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            # Create tapes table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS tapes (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    serial_number TEXT UNIQUE,
                    format_type TEXT DEFAULT 'ltfs',
                    capacity_bytes INTEGER DEFAULT 0,
                    used_bytes INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'empty',
                    last_accessed TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Create files table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    virtual_path TEXT UNIQUE NOT NULL,
                    file_name TEXT NOT NULL,
                    file_size INTEGER DEFAULT 0,
                    tape_id TEXT,
                    tape_offset INTEGER DEFAULT 0,
                    is_directory INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    modified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    accessed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    parent_path TEXT,
                    FOREIGN KEY (tape_id) REFERENCES tapes (id)
                )
            """)
            
            # Create indexes for performance
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_files_parent_path 
                ON files (parent_path)
            """)
            
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_files_tape_id 
                ON files (tape_id)
            """)
            
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_tapes_status 
                ON tapes (status)
            """)
            
            # Create directory_cache table for faster directory listings
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS directory_cache (
                    path TEXT PRIMARY KEY,
                    listing TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            conn.commit()
            self.logger.info("Database schema initialized")
    
    @contextmanager
    def get_connection(self):
        """Get a database connection with proper locking."""
        if self.config.type == "sqlite":
            conn = sqlite3.connect(
                self.config.path,
                check_same_thread=False
            )
            conn.row_factory = sqlite3.Row
            try:
                yield conn
            finally:
                conn.close()
        else:
            # PostgreSQL implementation would go here
            raise NotImplementedError("PostgreSQL support not yet implemented")
    
    def add_tape(self, tape: Tape) -> None:
        """Add a new tape to the database."""
        with self._lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT OR REPLACE INTO tapes 
                    (id, label, serial_number, format_type, capacity_bytes, 
                     used_bytes, status, last_accessed, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    tape.id, tape.label, tape.serial_number, tape.format_type,
                    tape.capacity_bytes, tape.used_bytes, tape.status,
                    tape.last_accessed, tape.created_at, tape.updated_at
                ))
                conn.commit()
                self.logger.info("Tape added to database", tape_id=tape.id)
    
    def get_tape(self, tape_id: str) -> Optional[Tape]:
        """Get tape information by ID."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM tapes WHERE id = ?", (tape_id,))
            row = cursor.fetchone()
            
            if row:
                return Tape(
                    id=row['id'],
                    label=row['label'],
                    serial_number=row['serial_number'],
                    format_type=row['format_type'],
                    capacity_bytes=row['capacity_bytes'],
                    used_bytes=row['used_bytes'],
                    status=row['status'],
                    last_accessed=datetime.fromisoformat(row['last_accessed']) if row['last_accessed'] else None,
                    created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else None,
                    updated_at=datetime.fromisoformat(row['updated_at']) if row['updated_at'] else None
                )
            return None
    
    def list_tapes(self, status: Optional[str] = None) -> List[Tape]:
        """List all tapes, optionally filtered by status."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            if status:
                cursor.execute("SELECT * FROM tapes WHERE status = ?", (status,))
            else:
                cursor.execute("SELECT * FROM tapes")
            
            tapes = []
            for row in cursor.fetchall():
                tapes.append(Tape(
                    id=row['id'],
                    label=row['label'],
                    serial_number=row['serial_number'],
                    format_type=row['format_type'],
                    capacity_bytes=row['capacity_bytes'],
                    used_bytes=row['used_bytes'],
                    status=row['status'],
                    last_accessed=datetime.fromisoformat(row['last_accessed']) if row['last_accessed'] else None,
                    created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else None,
                    updated_at=datetime.fromisoformat(row['updated_at']) if row['updated_at'] else None
                ))
            
            return tapes
    
    def update_tape_status(self, tape_id: str, status: str) -> None:
        """Update tape status."""
        with self._lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    UPDATE tapes 
                    SET status = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (status, tape_id))
                conn.commit()
                self.logger.info("Tape status updated", tape_id=tape_id, status=status)
    
    def add_file(self, file_metadata: FileMetadata) -> None:
        """Add file metadata to the database."""
        with self._lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT OR REPLACE INTO files 
                    (virtual_path, file_name, file_size, tape_id, tape_offset,
                     is_directory, created_at, modified_at, accessed_at, parent_path)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    file_metadata.virtual_path,
                    file_metadata.file_name,
                    file_metadata.file_size,
                    file_metadata.tape_id,
                    file_metadata.tape_offset,
                    1 if file_metadata.is_directory else 0,
                    file_metadata.created_at,
                    file_metadata.modified_at,
                    file_metadata.accessed_at,
                    file_metadata.parent_path
                ))
                conn.commit()
                self.logger.debug("File metadata added", file_path=file_metadata.virtual_path)
    
    def get_file(self, virtual_path: str) -> Optional[FileMetadata]:
        """Get file metadata by virtual path."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM files WHERE virtual_path = ?", (virtual_path,))
            row = cursor.fetchone()
            
            if row:
                return FileMetadata(
                    id=row['id'],
                    virtual_path=row['virtual_path'],
                    file_name=row['file_name'],
                    file_size=row['file_size'],
                    tape_id=row['tape_id'],
                    tape_offset=row['tape_offset'],
                    is_directory=bool(row['is_directory']),
                    created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else None,
                    modified_at=datetime.fromisoformat(row['modified_at']) if row['modified_at'] else None,
                    accessed_at=datetime.fromisoformat(row['accessed_at']) if row['accessed_at'] else None,
                    parent_path=row['parent_path']
                )
            return None
    
    def list_directory(self, directory_path: str) -> List[FileMetadata]:
        """List contents of a directory."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM files 
                WHERE parent_path = ? 
                ORDER BY is_directory DESC, file_name ASC
            """, (directory_path,))
            
            files = []
            for row in cursor.fetchall():
                files.append(FileMetadata(
                    id=row['id'],
                    virtual_path=row['virtual_path'],
                    file_name=row['file_name'],
                    file_size=row['file_size'],
                    tape_id=row['tape_id'],
                    tape_offset=row['tape_offset'],
                    is_directory=bool(row['is_directory']),
                    created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else None,
                    modified_at=datetime.fromisoformat(row['modified_at']) if row['modified_at'] else None,
                    accessed_at=datetime.fromisoformat(row['accessed_at']) if row['accessed_at'] else None,
                    parent_path=row['parent_path']
                ))
            
            return files
    
    def delete_file(self, virtual_path: str) -> bool:
        """Delete file metadata from the database."""
        with self._lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM files WHERE virtual_path = ?", (virtual_path,))
                deleted = cursor.rowcount > 0
                conn.commit()
                
                if deleted:
                    self.logger.info("File deleted from database", file_path=virtual_path)
                else:
                    self.logger.warning("File not found for deletion", file_path=virtual_path)
                
                return deleted
    
    def get_tape_usage(self, tape_id: str) -> Tuple[int, int]:
        """Get tape usage statistics (used_bytes, file_count)."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT SUM(file_size) as total_size, COUNT(*) as file_count
                FROM files 
                WHERE tape_id = ? AND is_directory = 0
            """, (tape_id,))
            
            row = cursor.fetchone()
            return (row['total_size'] or 0, row['file_count'] or 0)
    
    def cleanup_orphaned_files(self) -> int:
        """Clean up files that reference non-existent tapes."""
        with self._lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    DELETE FROM files 
                    WHERE tape_id NOT IN (SELECT id FROM tapes)
                """)
                deleted_count = cursor.rowcount
                conn.commit()
                
                if deleted_count > 0:
                    self.logger.info("Cleaned up orphaned files", count=deleted_count)
                
                return deleted_count
    
    def vacuum_database(self) -> None:
        """Optimize database by running VACUUM."""
        with self.get_connection() as conn:
            conn.execute("VACUUM")
            self.logger.info("Database vacuumed")
    
    def close(self) -> None:
        """Close database connections."""
        # SQLite doesn't need connection pooling cleanup
        self.logger.info("Database connections closed")


class DatabaseError(Exception):
    """Base exception for database operations."""
    pass


class TapeNotFoundError(DatabaseError):
    """Raised when a tape is not found in the database."""
    pass


class FileNotFoundError(DatabaseError):
    """Raised when a file is not found in the database."""
    pass
