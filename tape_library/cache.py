"""
Cache Manager for Tape Library Service.
Handles temporary file storage and background tape transfers.
"""

import os
import time
import threading
import queue
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
import hashlib

from .logger import TapeServiceLogger


@dataclass
class CacheFile:
    """Represents a file in the cache."""
    virtual_path: str
    cache_path: str
    file_size: int
    created_at: datetime
    last_accessed: datetime
    last_modified: datetime
    needs_write: bool = True
    write_scheduled: bool = False
    tape_id: Optional[str] = None
    tape_offset: int = 0
    write_delay: Optional[datetime] = None


@dataclass
class TransferJob:
    """Represents a background transfer job."""
    job_id: str
    virtual_path: str
    cache_path: str
    target_tape_id: str
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    status: str = "pending"  # pending, running, completed, failed
    error_message: Optional[str] = None
    progress: float = 0.0


class CacheError(Exception):
    """Base exception for cache operations."""
    pass


class CacheFullError(CacheError):
    """Raised when cache is full."""
    pass


class TransferError(CacheError):
    """Raised when transfer operation fails."""
    pass


class CacheManager:
    """Manages file caching and background transfers."""
    
    def __init__(self, config, db_manager, tape_manager):
        self.config = config
        self.db_manager = db_manager
        self.tape_manager = tape_manager
        self.logger = TapeServiceLogger("cache")
        
        # Cache directories
        self.cache_dir = Path(config.directory)
        self.temp_dir = Path(config.temp_directory)
        
        # Create directories if they don't exist
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        
        # Cache state
        self.cache_files: Dict[str, CacheFile] = {}
        self.transfer_jobs: Dict[str, TransferJob] = {}
        self.cache_lock = threading.RLock()
        self.transfer_lock = threading.Lock()
        
        # Transfer queue and threads
        self.transfer_queue = queue.Queue()
        self.transfer_threads: List[threading.Thread] = []
        self.shutdown_event = threading.Event()
        
        # Start background transfer threads
        for i in range(config.max_concurrent_transfers):
            thread = threading.Thread(target=self._transfer_worker, daemon=True)
            thread.start()
            self.transfer_threads.append(thread)
        
        # Start cleanup thread
        cleanup_thread = threading.Thread(target=self._cleanup_worker, daemon=True)
        cleanup_thread.start()
        
        self.logger.info("Cache manager initialized", 
                        cache_dir=str(self.cache_dir),
                        temp_dir=str(self.temp_dir),
                        max_transfers=config.max_concurrent_transfers)
    
    def _get_cache_path(self, virtual_path: str) -> Path:
        """Generate cache file path from virtual path."""
        # Use hash of path to avoid filesystem issues
        path_hash = hashlib.md5(virtual_path.encode()).hexdigest()
        return self.cache_dir / f"{path_hash}_{os.path.basename(virtual_path)}"
    
    def _get_temp_path(self, virtual_path: str) -> Path:
        """Generate temporary file path from virtual path."""
        path_hash = hashlib.md5(virtual_path.encode()).hexdigest()
        return self.temp_dir / f"{path_hash}_{os.path.basename(virtual_path)}"
    
    def _get_cache_size(self) -> int:
        """Get current cache size in bytes."""
        total_size = 0
        for cache_file in self.cache_files.values():
            if cache_file.cache_path:
                try:
                    total_size += os.path.getsize(cache_file.cache_path)
                except OSError:
                    pass
        return total_size
    
    def _check_cache_size_limit(self) -> None:
        """Check if cache size exceeds limit and cleanup if needed."""
        current_size = self._get_cache_size()
        max_size_bytes = self.config.max_size_gb * 1024 * 1024 * 1024
        
        if current_size > max_size_bytes:
            # Sort by last accessed time and remove oldest files
            sorted_files = sorted(
                self.cache_files.items(),
                key=lambda x: x[1].last_accessed
            )
            
            freed_space = 0
            for virtual_path, cache_file in sorted_files:
                if current_size - freed_space <= max_size_bytes:
                    break
                
                try:
                    self._remove_from_cache(virtual_path)
                    if cache_file.cache_path:
                        freed_space += cache_file.file_size
                except Exception as e:
                    self.logger.error("Error removing cache file", 
                                    path=virtual_path, error=str(e))
            
            self.logger.info("Cache cleanup completed", 
                           freed_space=freed_space,
                           current_size=current_size - freed_space)
    
    def _schedule_write(self, virtual_path: str) -> None:
        """Schedule a file for writing to tape after delay."""
        cache_file = self.cache_files.get(virtual_path)
        if cache_file and not cache_file.write_scheduled:
            delay_minutes = self.config.write_delay_minutes
            cache_file.write_delay = datetime.now() + timedelta(minutes=delay_minutes)
            cache_file.write_scheduled = True
            self.logger.debug("Write scheduled", path=virtual_path, delay_minutes=delay_minutes)
    
    def write_file(self, virtual_path: str, data: bytes, offset: int) -> int:
        """Write data to cache."""
        try:
            with self.cache_lock:
                cache_path = self._get_cache_path(virtual_path)
                temp_path = self._get_temp_path(virtual_path)
                
                # Create or update cache file entry
                now = datetime.now()
                if virtual_path not in self.cache_files:
                    cache_file = CacheFile(
                        virtual_path=virtual_path,
                        cache_path=str(cache_path),
                        file_size=0,
                        created_at=now,
                        last_accessed=now,
                        last_modified=now,
                        needs_write=True
                    )
                    self.cache_files[virtual_path] = cache_file
                else:
                    cache_file = self.cache_files[virtual_path]
                    cache_file.last_accessed = now
                    cache_file.last_modified = now
                
                # Write data to temporary file first
                with open(temp_path, 'ab') as f:
                    if offset > f.seek(0, 2):  # If offset is beyond current file size
                        # Pad with zeros
                        padding = b'\0' * (offset - f.tell())
                        f.write(padding)
                    f.seek(offset)
                    f.write(data)
                
                # Update file size
                new_size = max(cache_file.file_size, offset + len(data))
                cache_file.file_size = new_size
                
                # Move temp file to cache
                if cache_path.exists():
                    cache_path.unlink()
                temp_path.rename(cache_path)
                cache_file.cache_path = str(cache_path)
                
                # Check cache size and cleanup if needed
                self._check_cache_size_limit()
                
                # Schedule for write to tape
                self._schedule_write(virtual_path)
                
                self.logger.debug("File written to cache", 
                                path=virtual_path, 
                                size=len(data), 
                                offset=offset)
                
                return len(data)
                
        except Exception as e:
            self.logger.error("Error writing to cache", 
                            path=virtual_path, 
                            size=len(data), 
                            error=str(e))
            raise CacheError(f"Failed to write to cache: {e}")
    
    def read_file(self, virtual_path: str, size: int, offset: int) -> Optional[bytes]:
        """Read data from cache."""
        try:
            with self.cache_lock:
                cache_file = self.cache_files.get(virtual_path)
                if not cache_file or not cache_file.cache_path:
                    return None
                
                # Update last accessed time
                cache_file.last_accessed = datetime.now()
                
                # Read from cache file
                with open(cache_file.cache_path, 'rb') as f:
                    f.seek(offset)
                    data = f.read(size)
                
                self.logger.debug("File read from cache", 
                                path=virtual_path, 
                                size=len(data), 
                                offset=offset)
                
                return data
                
        except Exception as e:
            self.logger.error("Error reading from cache", 
                            path=virtual_path, 
                            error=str(e))
            return None
    
    def flush_file(self, virtual_path: str) -> bool:
        """Force flush a file to tape immediately."""
        try:
            with self.cache_lock:
                cache_file = self.cache_files.get(virtual_path)
                if not cache_file or not cache_file.needs_write:
                    return True
                
                # Add to transfer queue immediately
                self._add_to_transfer_queue(virtual_path, priority=True)
                
                return True
                
        except Exception as e:
            self.logger.error("Error flushing file", path=virtual_path, error=str(e))
            return False
    
    def flush_all(self) -> bool:
        """Flush all files to tape."""
        try:
            self.logger.info("Flushing all files to tape")
            
            # Add all files needing write to transfer queue
            with self.cache_lock:
                files_to_flush = [
                    path for path, cache_file in self.cache_files.items()
                    if cache_file.needs_write
                ]
            
            for virtual_path in files_to_flush:
                self._add_to_transfer_queue(virtual_path, priority=True)
            
            # Wait for transfers to complete (with timeout)
            start_time = time.time()
            timeout = 300  # 5 minutes
            
            while time.time() - start_time < timeout:
                with self.transfer_lock:
                    pending_jobs = [
                        job for job in self.transfer_jobs.values()
                        if job.status in ["pending", "running"]
                    ]
                
                if not pending_jobs:
                    break
                
                time.sleep(1)
            
            self.logger.info("All files flushed to tape")
            return True
            
        except Exception as e:
            self.logger.error("Error flushing all files", error=str(e))
            return False
    
    def _add_to_transfer_queue(self, virtual_path: str, priority: bool = False) -> str:
        """Add file to transfer queue."""
        with self.cache_lock:
            cache_file = self.cache_files.get(virtual_path)
            if not cache_file:
                raise CacheError(f"File not in cache: {virtual_path}")
            
            # Find suitable tape (simple strategy: use any available)
            available_tapes = self.db_manager.list_tapes(status="active")
            if not available_tapes:
                # Need to format a new tape
                raise CacheError("No available tapes for transfer")
            
            target_tape = available_tapes[0]
            
            job_id = f"transfer_{int(time.time())}_{hashlib.md5(virtual_path.encode()).hexdigest()[:8]}"
            job = TransferJob(
                job_id=job_id,
                virtual_path=virtual_path,
                cache_path=cache_file.cache_path,
                target_tape_id=target_tape.id,
                created_at=datetime.now()
            )
            
            with self.transfer_lock:
                self.transfer_jobs[job_id] = job
            
            # Add to queue
            if priority:
                self.transfer_queue.put((0, job_id))  # Priority 0
            else:
                self.transfer_queue.put((1, job_id))  # Regular priority
            
            self.logger.debug("Transfer job queued", 
                            job_id=job_id, 
                            path=virtual_path, 
                            priority=priority)
            
            return job_id
    
    def _transfer_worker(self) -> None:
        """Worker thread for background transfers."""
        while not self.shutdown_event.is_set():
            try:
                # Get job from queue with timeout
                try:
                    priority, job_id = self.transfer_queue.get(timeout=1)
                except queue.Empty:
                    continue
                
                with self.transfer_lock:
                    job = self.transfer_jobs.get(job_id)
                    if not job:
                        continue
                
                # Mark job as running
                job.status = "running"
                job.started_at = datetime.now()
                
                self.logger.info("Starting transfer", job_id=job_id, path=job.virtual_path)
                
                # Perform the transfer
                success = self._perform_transfer(job)
                
                if success:
                    job.status = "completed"
                    job.completed_at = datetime.now()
                    job.progress = 100.0
                    
                    self.logger.info("Transfer completed", job_id=job_id)
                else:
                    job.status = "failed"
                    job.completed_at = datetime.now()
                    self.logger.error("Transfer failed", job_id=job_id)
                
            except Exception as e:
                self.logger.error("Transfer worker error", error=str(e))
    
    def _perform_transfer(self, job: TransferJob) -> bool:
        """Perform the actual file transfer to tape."""
        try:
            # Load the target tape
            self.tape_manager.load_tape(job.target_tape_id)
            
            # Simulate transfer progress
            # In a real implementation, this would copy the file to tape
            # using ltfs or direct tape operations
            
            cache_file = self.cache_files.get(job.virtual_path)
            if not cache_file:
                return False
            
            file_size = cache_file.file_size
            transferred = 0
            
            # Read from cache and write to tape
            with open(job.cache_path, 'rb') as cache_f:
                while True:
                    chunk = cache_f.read(1024 * 1024)  # 1MB chunks
                    if not chunk:
                        break
                    
                    # Simulate tape write
                    time.sleep(0.1)  # Simulate slow tape write
                    transferred += len(chunk)
                    job.progress = (transferred / file_size) * 100
                
                # Update file metadata in database
                if self.db_manager.get_file(job.virtual_path):
                    # Update existing file
                    file_meta = self.db_manager.get_file(job.virtual_path)
                    file_meta.tape_id = job.target_tape_id
                    file_meta.tape_offset = 0  # Would be actual offset
                    file_meta.modified_at = datetime.now()
                    self.db_manager.add_file(file_meta)
                
                # Update cache file
                cache_file.tape_id = job.target_tape_id
                cache_file.tape_offset = 0
                cache_file.needs_write = False
                cache_file.write_scheduled = False
            
            return True
            
        except Exception as e:
            job.error_message = str(e)
            self.logger.error("Transfer failed", job_id=job.job_id, error=str(e))
            return False
        finally:
            # Unload tape
            try:
                self.tape_manager.unload_tape()
            except Exception as e:
                self.logger.error("Error unloading tape after transfer", error=str(e))
    
    def _cleanup_worker(self) -> None:
        """Worker thread for periodic cleanup."""
        while not self.shutdown_event.is_set():
            try:
                time.sleep(self.config.cleanup_interval_hours * 3600)  # Convert to seconds
                
                # Remove old files from cache
                self._cleanup_old_files()
                
                # Check for write delays
                self._process_write_delays()
                
                # Clean up completed transfer jobs
                self._cleanup_completed_jobs()
                
            except Exception as e:
                self.logger.error("Cleanup worker error", error=str(e))
    
    def _cleanup_old_files(self) -> None:
        """Remove old files from cache."""
        cutoff_time = datetime.now() - timedelta(hours=24)  # Remove files older than 24 hours
        
        with self.cache_lock:
            files_to_remove = [
                path for path, cache_file in self.cache_files.items()
                if cache_file.last_accessed < cutoff_time and not cache_file.needs_write
            ]
            
            for virtual_path in files_to_remove:
                try:
                    self._remove_from_cache(virtual_path)
                    self.logger.debug("Removed old cache file", path=virtual_path)
                except Exception as e:
                    self.logger.error("Error removing old cache file", 
                                    path=virtual_path, error=str(e))
    
    def _process_write_delays(self) -> None:
        """Process files whose write delay has expired."""
        now = datetime.now()
        
        with self.cache_lock:
            for virtual_path, cache_file in self.cache_files.items():
                if (cache_file.write_scheduled and 
                    cache_file.write_delay and 
                    now >= cache_file.write_delay):
                    
                    # Add to transfer queue
                    try:
                        self._add_to_transfer_queue(virtual_path)
                        self.logger.debug("Write delay expired, queued for transfer", 
                                        path=virtual_path)
                    except Exception as e:
                        self.logger.error("Error queuing file for transfer", 
                                        path=virtual_path, error=str(e))
    
    def _cleanup_completed_jobs(self) -> None:
        """Remove completed transfer jobs."""
        with self.transfer_lock:
            completed_jobs = [
                job_id for job_id, job in self.transfer_jobs.items()
                if job.status in ["completed", "failed"]
            ]
            
            for job_id in completed_jobs:
                del self.transfer_jobs[job_id]
    
    def _remove_from_cache(self, virtual_path: str) -> None:
        """Remove file from cache."""
        cache_file = self.cache_files.get(virtual_path)
        if cache_file and cache_file.cache_path:
            try:
                Path(cache_file.cache_path).unlink()
            except OSError:
                pass
        
        if virtual_path in self.cache_files:
            del self.cache_files[virtual_path]
    
    def read_from_tape(self, virtual_path: str, tape_id: str, tape_offset: int, 
                      size: int, offset: int) -> bool:
        """Read file from tape and cache it."""
        try:
            # Load tape
            self.tape_manager.load_tape(tape_id)
            
            # For now, just create a placeholder cache file
            # In a real implementation, this would read from tape using ltfs
            cache_path = self._get_cache_path(virtual_path)
            
            # Create placeholder file with zeros
            with open(cache_path, 'wb') as f:
                f.seek(size + offset - 1)
                f.write(b'\0')
            
            # Update cache file entry
            now = datetime.now()
            cache_file = CacheFile(
                virtual_path=virtual_path,
                cache_path=str(cache_path),
                file_size=size + offset,
                created_at=now,
                last_accessed=now,
                last_modified=now,
                needs_write=False,
                tape_id=tape_id,
                tape_offset=tape_offset
            )
            
            with self.cache_lock:
                self.cache_files[virtual_path] = cache_file
            
            self.logger.debug("File read from tape and cached", 
                            path=virtual_path, 
                            tape_id=tape_id)
            
            return True
            
        except Exception as e:
            self.logger.error("Error reading from tape", 
                            path=virtual_path, 
                            tape_id=tape_id, 
                            error=str(e))
            return False
        finally:
            try:
                self.tape_manager.unload_tape()
            except Exception as e:
                self.logger.error("Error unloading tape after read", error=str(e))
    
    def remove_file(self, virtual_path: str) -> bool:
        """Remove file from cache."""
        try:
            with self.cache_lock:
                if virtual_path in self.cache_files:
                    del self.cache_files[virtual_path]
                    self.logger.debug("File removed from cache", path=virtual_path)
                    return True
                return False
        except Exception as e:
            self.logger.error("Error removing file from cache", 
                            path=virtual_path, error=str(e))
            return False
    
    def truncate_file(self, virtual_path: str, length: int) -> bool:
        """Truncate cached file."""
        try:
            with self.cache_lock:
                cache_file = self.cache_files.get(virtual_path)
                if cache_file and cache_file.cache_path:
                    with open(cache_file.cache_path, 'r+b') as f:
                        f.truncate(length)
                    
                    cache_file.file_size = length
                    cache_file.last_modified = datetime.now()
                    return True
                return False
        except Exception as e:
            self.logger.error("Error truncating cached file", 
                            path=virtual_path, error=str(e))
            return False
    
    def get_cache_stats(self) -> Dict[str, any]:
        """Get cache statistics."""
        with self.cache_lock:
            current_size = self._get_cache_size()
            max_size_bytes = self.config.max_size_gb * 1024 * 1024 * 1024
            
            return {
                "cache_size_bytes": current_size,
                "cache_size_gb": current_size / (1024**3),
                "max_size_gb": self.config.max_size_gb,
                "usage_percent": (current_size / max_size_bytes) * 100,
                "file_count": len(self.cache_files),
                "files_needing_write": sum(1 for f in self.cache_files.values() if f.needs_write),
                "transfer_jobs": len(self.transfer_jobs)
            }
    
    def close(self) -> None:
        """Close cache manager and cleanup."""
        try:
            self.logger.info("Closing cache manager")
            
            # Signal shutdown
            self.shutdown_event.set()
            
            # Wait for transfer threads to finish
            for thread in self.transfer_threads:
                if thread.is_alive():
                    thread.join(timeout=5)
            
            # Flush all files
            self.flush_all()
            
            # Clear cache files
            with self.cache_lock:
                for virtual_path in list(self.cache_files.keys()):
                    self._remove_from_cache(virtual_path)
            
            # Remove directories
            try:
                shutil.rmtree(self.cache_dir)
                shutil.rmtree(self.temp_dir)
            except OSError:
                pass
            
            self.logger.info("Cache manager closed")
            
        except Exception as e:
            self.logger.error("Error closing cache manager", error=str(e))
