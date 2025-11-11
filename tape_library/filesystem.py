"""
FUSE Filesystem implementation for Tape Library Service.
Provides virtual file system interface over tape library.
"""

import os
import errno
import time
import threading
from pathlib import Path
from typing import Dict, List, Optional, Any
from datetime import datetime
import fuse
from fuse import FUSE, Operations, LoggingMixIn
import stat

from .logger import TapeServiceLogger
from .database import FileMetadata, DatabaseError, FileNotFoundError
from .cache import CacheManager


class TapeLibraryFS(Operations):
    """FUSE filesystem for tape library."""
    
    def __init__(self, config, db_manager, tape_manager):
        self.config = config
        self.db_manager = db_manager
        self.tape_manager = tape_manager
        self.logger = TapeServiceLogger("filesystem")
        
        # Initialize cache manager
        self.cache_manager = CacheManager(config.cache, db_manager, tape_manager)
        
        # FUSE filesystem state
        self.mounted = False
        self.fuse_lock = threading.RLock()
        
        # Track open files for performance
        self.open_files: Dict[str, Dict[str, Any]] = {}
        
        self.logger.info("Tape Library FUSE filesystem initialized")
    
    def _get_file_metadata(self, path: str) -> Optional[FileMetadata]:
        """Get file metadata from database."""
        try:
            # Remove leading slash and normalize path
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            return self.db_manager.get_file(clean_path)
        except Exception as e:
            self.logger.error("Error getting file metadata", path=path, error=str(e))
            return None
    
    def _create_directory_structure(self, path: str) -> bool:
        """Create directory structure in database."""
        try:
            parts = path.strip('/').split('/')
            current_path = ''
            
            for part in parts:
                if part:  # Skip empty parts
                    current_path = os.path.join(current_path, part).replace('\\', '/')
                    
                    # Check if directory already exists
                    existing = self.db_manager.get_file(current_path)
                    if not existing:
                        # Create directory entry
                        dir_metadata = FileMetadata(
                            virtual_path=current_path,
                            file_name=part,
                            is_directory=True,
                            parent_path=os.path.dirname(current_path),
                            created_at=datetime.now(),
                            modified_at=datetime.now(),
                            accessed_at=datetime.now()
                        )
                        self.db_manager.add_file(dir_metadata)
            
            return True
        except Exception as e:
            self.logger.error("Error creating directory structure", path=path, error=str(e))
            return False
    
    # FUSE Operations Implementation
    
    def getattr(self, path: str, fh=None) -> Dict[str, Any]:
        """Get file attributes."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            file_meta = self.db_manager.get_file(clean_path)
            
            # Root directory
            if path == '/':
                return {
                    'st_mode': stat.S_IFDIR | 0o755,
                    'st_nlink': 2,
                    'st_size': 4096,
                    'st_mtime': time.time(),
                    'st_atime': time.time(),
                    'st_ctime': time.time()
                }
            
            if not file_meta:
                raise fuse.FuseOSError(errno.ENOENT)
            
            if file_meta.is_directory:
                return {
                    'st_mode': stat.S_IFDIR | 0o755,
                    'st_nlink': 2,
                    'st_size': 4096,
                    'st_mtime': time.mktime(file_meta.modified_at.timetuple()) if file_meta.modified_at else time.time(),
                    'st_atime': time.mktime(file_meta.accessed_at.timetuple()) if file_meta.accessed_at else time.time(),
                    'st_ctime': time.mktime(file_meta.created_at.timetuple()) if file_meta.created_at else time.time()
                }
            else:
                return {
                    'st_mode': stat.S_IFREG | 0o644,
                    'st_nlink': 1,
                    'st_size': file_meta.file_size,
                    'st_mtime': time.mktime(file_meta.modified_at.timetuple()) if file_meta.modified_at else time.time(),
                    'st_atime': time.mktime(file_meta.accessed_at.timetuple()) if file_meta.accessed_at else time.time(),
                    'st_ctime': time.mktime(file_meta.created_at.timetuple()) if file_meta.created_at else time.time()
                }
                
        except FileNotFoundError:
            raise fuse.FuseOSError(errno.ENOENT)
        except Exception as e:
            self.logger.error("Error in getattr", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def readdir(self, path: str, fh) -> List[str]:
        """Read directory contents."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Get directory contents from database
            files = self.db_manager.list_directory(clean_path)
            
            # Add . and .. entries
            dirents = ['.', '..']
            
            # Add files and directories
            for file_meta in files:
                dirents.append(file_meta.file_name)
            
            return dirents
            
        except Exception as e:
            self.logger.error("Error in readdir", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def readlink(self, path: str) -> str:
        """Read symbolic link target."""
        # Not implementing symlinks for now
        raise fuse.FuseOSError(errno.EINVAL)
    
    def mknod(self, path: str, mode: int, dev: int) -> int:
        """Create a file node."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Create parent directories if needed
            parent_path = os.path.dirname(clean_path)
            if parent_path and parent_path != '.':
                self._create_directory_structure(parent_path)
            
            # Extract filename
            filename = os.path.basename(clean_path)
            
            # Create file metadata entry
            file_meta = FileMetadata(
                virtual_path=clean_path,
                file_name=filename,
                is_directory=False,
                parent_path=parent_path,
                created_at=datetime.now(),
                modified_at=datetime.now(),
                accessed_at=datetime.now(),
                file_size=0
            )
            
            self.db_manager.add_file(file_meta)
            
            self.logger.info("File created", path=path, mode=oct(mode))
            return 0
            
        except Exception as e:
            self.logger.error("Error in mknod", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def mkdir(self, path: str, mode: int) -> int:
        """Create a directory."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Create parent directories if needed
            parent_path = os.path.dirname(clean_path)
            if parent_path and parent_path != '.':
                self._create_directory_structure(parent_path)
            
            # Extract directory name
            dirname = os.path.basename(clean_path)
            
            # Create directory metadata entry
            dir_meta = FileMetadata(
                virtual_path=clean_path,
                file_name=dirname,
                is_directory=True,
                parent_path=parent_path,
                created_at=datetime.now(),
                modified_at=datetime.now(),
                accessed_at=datetime.now()
            )
            
            self.db_manager.add_file(dir_meta)
            
            self.logger.info("Directory created", path=path, mode=oct(mode))
            return 0
            
        except Exception as e:
            self.logger.error("Error in mkdir", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def unlink(self, path: str) -> int:
        """Remove a file."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Get file metadata to check if it exists
            file_meta = self.db_manager.get_file(clean_path)
            if not file_meta:
                raise fuse.FuseOSError(errno.ENOENT)
            
            if file_meta.is_directory:
                raise fuse.FuseOSError(errno.EISDIR)
            
            # Remove file from cache if it exists there
            self.cache_manager.remove_file(clean_path)
            
            # Remove from database
            if not self.db_manager.delete_file(clean_path):
                raise fuse.FuseOSError(errno.ENOENT)
            
            self.logger.info("File removed", path=path)
            return 0
            
        except fuse.FuseOSError:
            raise
        except Exception as e:
            self.logger.error("Error in unlink", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def rmdir(self, path: str) -> int:
        """Remove a directory."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Get directory metadata
            dir_meta = self.db_manager.get_file(clean_path)
            if not dir_meta:
                raise fuse.FuseOSError(errno.ENOENT)
            
            if not dir_meta.is_directory:
                raise fuse.FuseOSError(errno.ENOTDIR)
            
            # Check if directory is empty
            contents = self.db_manager.list_directory(clean_path)
            if contents:
                raise fuse.FuseOSError(errno.ENOTEMPTY)
            
            # Remove from database
            if not self.db_manager.delete_file(clean_path):
                raise fuse.FuseOSError(errno.ENOENT)
            
            self.logger.info("Directory removed", path=path)
            return 0
            
        except fuse.FuseOSError:
            raise
        except Exception as e:
            self.logger.error("Error in rmdir", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def symlink(self, target: str, source: str) -> int:
        """Create a symbolic link."""
        # Not implementing symlinks for now
        raise fuse.FuseOSError(errno.EINVAL)
    
    def rename(self, old: str, new: str) -> int:
        """Rename a file."""
        try:
            clean_old = old.lstrip('/')
            clean_new = new.lstrip('/')
            
            if not clean_old:
                clean_old = '/'
            if not clean_new:
                clean_new = '/'
            
            # Get source file metadata
            source_meta = self.db_manager.get_file(clean_old)
            if not source_meta:
                raise fuse.FuseOSError(errno.ENOENT)
            
            # Create new file metadata
            new_filename = os.path.basename(clean_new)
            new_parent = os.path.dirname(clean_new)
            
            if new_parent and new_parent != '.':
                self._create_directory_structure(new_parent)
            
            # Update metadata
            new_meta = FileMetadata(
                virtual_path=clean_new,
                file_name=new_filename,
                file_size=source_meta.file_size,
                tape_id=source_meta.tape_id,
                tape_offset=source_meta.tape_offset,
                is_directory=source_meta.is_directory,
                parent_path=new_parent,
                created_at=source_meta.created_at,
                modified_at=datetime.now(),
                accessed_at=source_meta.accessed_at
            )
            
            # Add new file and remove old one
            self.db_manager.add_file(new_meta)
            self.db_manager.delete_file(clean_old)
            
            self.logger.info("File renamed", old_path=old, new_path=new)
            return 0
            
        except fuse.FuseOSError:
            raise
        except Exception as e:
            self.logger.error("Error in rename", old_path=old, new_path=new, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def link(self, target: str, source: str) -> int:
        """Create a hard link."""
        # Not implementing hard links for now
        raise fuse.FuseOSError(errno.EINVAL)
    
    def chmod(self, path: str, mode: int) -> int:
        """Change file permissions."""
        # Permissions are managed by the underlying filesystem
        # For now, just return success
        return 0
    
    def chown(self, path: str, uid: int, gid: int) -> int:
        """Change file ownership."""
        # Ownership is managed by the underlying filesystem
        # For now, just return success
        return 0
    
    def truncate(self, path: str, length: int, fh=None) -> int:
        """Truncate a file to a specified length."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Get file metadata
            file_meta = self.db_manager.get_file(clean_path)
            if not file_meta:
                raise fuse.FuseOSError(errno.ENOENT)
            
            if file_meta.is_directory:
                raise fuse.FuseOSError(errno.EISDIR)
            
            # Update file size in metadata
            file_meta.file_size = length
            file_meta.modified_at = datetime.now()
            self.db_manager.add_file(file_meta)
            
            # If file is in cache, truncate it there too
            self.cache_manager.truncate_file(clean_path, length)
            
            self.logger.info("File truncated", path=path, length=length)
            return 0
            
        except fuse.FuseOSError:
            raise
        except Exception as e:
            self.logger.error("Error in truncate", path=path, length=length, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def open(self, path: str, flags: int) -> int:
        """Open a file."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Get file metadata
            file_meta = self.db_manager.get_file(clean_path)
            if not file_meta:
                raise fuse.FuseOSError(errno.ENOENT)
            
            if file_meta.is_directory:
                raise fuse.FuseOSError(errno.EISDIR)
            
            # Check if file is cached or needs to be loaded
            with self.fuse_lock:
                if clean_path not in self.open_files:
                    self.open_files[clean_path] = {
                        'tape_id': file_meta.tape_id,
                        'tape_offset': file_meta.tape_offset,
                        'size': file_meta.file_size,
                        'last_access': time.time()
                    }
            
            self.logger.debug("File opened", path=path, flags=flags)
            return 0  # Return file handle (fh)
            
        except fuse.FuseOSError:
            raise
        except Exception as e:
            self.logger.error("Error in open", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def read(self, path: str, size: int, offset: int, fh) -> bytes:
        """Read data from a file."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Get file metadata
            file_meta = self.db_manager.get_file(clean_path)
            if not file_meta:
                raise fuse.FuseOSError(errno.ENOENT)
            
            if file_meta.is_directory:
                raise fuse.FuseOSError(errno.EISDIR)
            
            # Check cache first
            cache_result = self.cache_manager.read_file(clean_path, size, offset)
            if cache_result is not None:
                return cache_result
            
            # Need to read from tape
            if not file_meta.tape_id:
                raise fuse.FuseOSError(errno.EIO)
            
            # Load tape and read data
            self.cache_manager.read_from_tape(
                clean_path, 
                file_meta.tape_id, 
                file_meta.tape_offset, 
                size, 
                offset
            )
            
            # Try reading from cache again
            cache_result = self.cache_manager.read_file(clean_path, size, offset)
            if cache_result is not None:
                return cache_result
            
            # If still no data, return zeros
            return b'\0' * size
            
        except fuse.FuseOSError:
            raise
        except Exception as e:
            self.logger.error("Error in read", path=path, size=size, offset=offset, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def write(self, path: str, data: bytes, offset: int, fh) -> int:
        """Write data to a file."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Get file metadata
            file_meta = self.db_manager.get_file(clean_path)
            if not file_meta:
                raise fuse.FuseOSError(errno.ENOENT)
            
            if file_meta.is_directory:
                raise fuse.FuseOSError(errno.EISDIR)
            
            # Write to cache
            bytes_written = self.cache_manager.write_file(clean_path, data, offset)
            
            if bytes_written > 0:
                # Update file size if needed
                new_size = max(file_meta.file_size, offset + len(data))
                if new_size != file_meta.file_size:
                    file_meta.file_size = new_size
                    file_meta.modified_at = datetime.now()
                    self.db_manager.add_file(file_meta)
                
                self.logger.debug("Data written to cache", path=path, size=len(data), offset=offset)
            
            return bytes_written
            
        except fuse.FuseOSError:
            raise
        except Exception as e:
            self.logger.error("Error in write", path=path, size=len(data), offset=offset, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def release(self, path: str, fh) -> int:
        """Release an open file."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            with self.fuse_lock:
                if clean_path in self.open_files:
                    del self.open_files[clean_path]
            
            self.logger.debug("File released", path=path)
            return 0
            
        except Exception as e:
            self.logger.error("Error in release", path=path, error=str(e))
            return 0
    
    def flush(self, path: str, fh) -> int:
        """Flush cached data to tape."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Flush file to tape
            self.cache_manager.flush_file(clean_path)
            
            return 0
            
        except Exception as e:
            self.logger.error("Error in flush", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def fsync(self, path: str, datasync: int, fh) -> int:
        """Synchronize file state."""
        try:
            clean_path = path.lstrip('/')
            if not clean_path:
                clean_path = '/'
            
            # Flush data to tape
            self.cache_manager.flush_file(clean_path)
            
            return 0
            
        except Exception as e:
            self.logger.error("Error in fsync", path=path, error=str(e))
            raise fuse.FuseOSError(errno.EIO)
    
    def statfs(self, path: str) -> Dict[str, Any]:
        """Get filesystem statistics."""
        try:
            # Get tape library capacity
            tapes = self.db_manager.list_tapes(status="active")
            total_capacity = sum(tape.capacity_bytes for tape in tapes)
            total_used = sum(tape.used_bytes for tape in tapes)
            free_space = total_capacity - total_used
            
            return {
                'f_bsize': 4096,  # Block size
                'f_blocks': total_capacity // 4096,
                'f_bfree': free_space // 4096,
                'f_bavail': free_space // 4096,
                'f_files': 1000000,  # Estimated max files
                'f_ffree': 500000,   # Estimated free files
                'f_namelen': 255     # Max filename length
            }
            
        except Exception as e:
            self.logger.error("Error in statfs", path=path, error=str(e))
            # Return default values
            return {
                'f_bsize': 4096,
                'f_blocks': 1000000,
                'f_bfree': 500000,
                'f_bavail': 500000,
                'f_files': 1000000,
                'f_ffree': 500000,
                'f_namelen': 255
            }
    
    def access(self, path: int, mode: int) -> int:
        """Check file access permissions."""
        # For now, allow all access
        return 0
    
    def create(self, path: str, mode: int, fi=None) -> int:
        """Create a new file."""
        return self.mknod(path, mode, 0)
    
    def mount(self, mountpoint: str, foreground: bool = False) -> None:
        """Mount the FUSE filesystem."""
        try:
            # Create mountpoint if it doesn't exist
            Path(mountpoint).mkdir(parents=True, exist_ok=True)
            
            # Set up FUSE options
            fuse_options = {
                'allow_other': True,
                'auto_cache': True,
                'foreground': foreground,
                'nothreads': False
            }
            
            # Mount the filesystem
            self.fuse = FUSE(
                self,
                mountpoint,
                **fuse_options
            )
            
            self.mounted = True
            self.logger.info("Filesystem mounted", mountpoint=mountpoint)
            
        except Exception as e:
            self.logger.error("Failed to mount filesystem", mountpoint=mountpoint, error=str(e))
            raise
    
    def unmount(self) -> None:
        """Unmount the FUSE filesystem."""
        try:
            if self.mounted and hasattr(self, 'fuse'):
                # FUSE doesn't have an explicit unmount method
                # The filesystem will be unmounted when the process exits
                self.mounted = False
                
                # Close cache manager
                self.cache_manager.close()
                
                # Close database
                self.db_manager.close()
                
                # Close tape manager
                self.tape_manager.close()
                
                self.logger.info("Filesystem unmounted")
            
        except Exception as e:
            self.logger.error("Error during unmount", error=str(e))
    
    def stop(self) -> None:
        """Stop the service and cleanup."""
        try:
            self.logger.info("Stopping tape library service")
            
            # Flush all cached data
            self.cache_manager.flush_all()
            
            # Cleanup
            self.unmount()
            
        except Exception as e:
            self.logger.error("Error during stop", error=str(e))
