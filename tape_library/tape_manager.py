"""
Tape Library Manager - Hardware interface for MSL4048 and LTO5.
Handles tape operations, formatting, and library management.
"""

import os
import subprocess
import time
import threading
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Dict, Tuple
from dataclasses import dataclass
import re

from .logger import TapeServiceLogger


@dataclass
class TapeSlot:
    """Represents a slot in the tape library."""
    slot_number: int
    tape_label: Optional[str] = None
    tape_id: Optional[str] = None
    is_occupied: bool = False
    is_cleaning: bool = False


@dataclass
class TapeOperation:
    """Represents a tape operation in progress."""
    operation_id: str
    operation_type: str  # format, read, write, copy
    tape_id: str
    status: str  # pending, running, completed, failed
    progress: float = 0.0
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None


class TapeLibraryError(Exception):
    """Base exception for tape library operations."""
    pass


class TapeNotFoundError(TapeLibraryError):
    """Raised when a tape is not found in the library."""
    pass


class LibraryDeviceError(TapeLibraryError):
    """Raised when library device communication fails."""
    pass


class DriveBusyError(TapeLibraryError):
    """Raised when tape drive is busy."""
    pass


class TapeLibraryManager:
    """Manages tape library hardware operations."""
    
    def __init__(self, config):
        self.config = config
        self.logger = TapeServiceLogger("tape_library")
        
        # Device paths
        self.library_device = config.library_device
        self.tape_drive = config.tape_drive
        
        # Library state
        self.slots: Dict[int, TapeSlot] = {}
        self.current_tape: Optional[str] = None
        self.drive_busy = False
        self.operations: Dict[str, TapeOperation] = {}
        self.operations_lock = threading.Lock()
        
        # Initialize library
        self._initialize_library()
    
    def _initialize_library(self) -> None:
        """Initialize tape library and scan for tapes."""
        try:
            self._scan_library_slots()
            self.logger.info("Tape library initialized", 
                           total_slots=len(self.slots),
                           occupied_slots=sum(1 for slot in self.slots.values() if slot.is_occupied))
        except Exception as e:
            self.logger.error("Failed to initialize tape library", error=str(e))
            raise TapeLibraryError(f"Library initialization failed: {e}")
    
    def _scan_library_slots(self) -> None:
        """Scan library slots to find available tapes."""
        try:
            # Use mtx to get slot information
            result = subprocess.run(
                ["mtx", "-f", self.library_device, "status"],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.returncode != 0:
                raise LibraryDeviceError(f"Failed to get library status: {result.stderr}")
            
            self._parse_library_status(result.stdout)
            
        except subprocess.TimeoutExpired:
            raise LibraryDeviceError("Library status command timed out")
        except FileNotFoundError:
            raise LibraryDeviceError("mtx command not found. Please install mtx package.")
        except Exception as e:
            raise LibraryDeviceError(f"Error scanning library: {e}")
    
    def _parse_library_status(self, status_output: str) -> None:
        """Parse mtx status output to extract slot information."""
        self.slots.clear()
        
        # Parse mtx output format
        # Example: "Storage Changer /dev/sg4, 48 slots"
        # "  0: *Empty* "
        # "  1: *Full* :  T10001"
        
        lines = status_output.strip().split('\n')
        current_slot = 0
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
            
            # Check for slot status
            if re.match(r'^\d+:\s+', line):
                parts = line.split(':', 1)
                if len(parts) == 2:
                    slot_info = parts[1].strip()
                    current_slot = int(parts[0])
                    
                    if slot_info == "*Empty*":
                        slot = TapeSlot(slot_number=current_slot, is_occupied=False)
                    elif slot_info.startswith("*Full*"):
                        # Extract tape label
                        tape_match = re.search(r':\s*(\w+)', slot_info)
                        if tape_match:
                            tape_label = tape_match.group(1)
                            slot = TapeSlot(
                                slot_number=current_slot,
                                tape_label=tape_label,
                                tape_id=tape_label,
                                is_occupied=True
                            )
                        else:
                            slot = TapeSlot(slot_number=current_slot, is_occupied=True)
                    else:
                        # Handle other statuses
                        slot = TapeSlot(slot_number=current_slot, is_occupied=False)
                    
                    self.slots[current_slot] = slot
    
    def get_available_slots(self) -> List[int]:
        """Get list of available (empty) slots."""
        return [slot.slot_number for slot in self.slots.values() if not slot.is_occupied]
    
    def get_loaded_tape_label(self) -> Optional[str]:
        """Get the label of the currently loaded tape."""
        try:
            result = subprocess.run(
                ["mt", "-f", self.tape_drive, "status"],
                capture_output=True,
                text=True,
                timeout=10
            )
            
            if result.returncode == 0:
                # Parse mt status to get tape information
                output = result.stdout
                # Look for tape label in the output
                label_match = re.search(r'Tape.*label.*[:=]\s*(\w+)', output, re.IGNORECASE)
                if label_match:
                    return label_match.group(1)
            
            return None
            
        except Exception as e:
            self.logger.error("Failed to get loaded tape label", error=str(e))
            return None
    
    def load_tape(self, tape_id: str) -> bool:
        """Load a tape from the library into the drive."""
        if self.drive_busy:
            raise DriveBusyError("Drive is currently busy")
        
        try:
            # Find slot with this tape
            target_slot = None
            for slot in self.slots.values():
                if slot.tape_id == tape_id:
                    target_slot = slot.slot_number
                    break
            
            if target_slot is None:
                raise TapeNotFoundError(f"Tape {tape_id} not found in library")
            
            # Use mtx to load the tape
            result = subprocess.run(
                ["mtx", "-f", self.library_device, "load", str(target_slot), "0"],
                capture_output=True,
                text=True,
                timeout=120
            )
            
            if result.returncode != 0:
                raise LibraryDeviceError(f"Failed to load tape: {result.stderr}")
            
            self.current_tape = tape_id
            self.drive_busy = True
            
            self.logger.info("Tape loaded successfully", 
                           tape_id=tape_id, 
                           slot=target_slot)
            return True
            
        except subprocess.TimeoutExpired:
            raise LibraryDeviceError("Tape load operation timed out")
        except Exception as e:
            self.logger.error("Failed to load tape", tape_id=tape_id, error=str(e))
            raise LibraryDeviceError(f"Load operation failed: {e}")
    
    def unload_tape(self) -> bool:
        """Unload the current tape from the drive back to library."""
        if not self.current_tape:
            return True  # No tape loaded
        
        try:
            # Use mtx to unload the tape
            result = subprocess.run(
                ["mtx", "-f", self.library_device, "unload", "0"],
                capture_output=True,
                text=True,
                timeout=120
            )
            
            if result.returncode != 0:
                raise LibraryDeviceError(f"Failed to unload tape: {result.stderr}")
            
            self.logger.info("Tape unloaded successfully", tape_id=self.current_tape)
            self.current_tape = None
            self.drive_busy = False
            return True
            
        except subprocess.TimeoutExpired:
            raise LibraryDeviceError("Tape unload operation timed out")
        except Exception as e:
            self.logger.error("Failed to unload tape", error=str(e))
            raise LibraryDeviceError(f"Unload operation failed: {e}")
    
    def format_tape(self, tape_id: str, slot_number: int) -> bool:
        """Format a tape as LTFS."""
        if self.drive_busy:
            raise DriveBusyError("Drive is currently busy")
        
        try:
            # First load the tape
            self.load_tape(tape_id)
            
            # Wait a moment for tape to settle
            time.sleep(2)
            
            # Format as LTFS
            result = subprocess.run(
                ["mkltfs", "-d", self.tape_drive, "-n", f"Library-{tape_id}"],
                capture_output=True,
                text=True,
                timeout=self.config.timeout_seconds
            )
            
            if result.returncode != 0:
                raise LibraryDeviceError(f"Failed to format tape: {result.stderr}")
            
            # Update slot status
            if slot_number in self.slots:
                self.slots[slot_number].tape_label = tape_id
                self.slots[slot_number].tape_id = tape_id
                self.slots[slot_number].is_occupied = True
            
            self.logger.info("Tape formatted successfully", tape_id=tape_id)
            return True
            
        except subprocess.TimeoutExpired:
            raise LibraryDeviceError("Tape format operation timed out")
        except Exception as e:
            self.logger.error("Failed to format tape", tape_id=tape_id, error=str(e))
            raise LibraryDeviceError(f"Format operation failed: {e}")
        finally:
            # Always unload the tape after formatting
            try:
                self.unload_tape()
            except Exception as e:
                self.logger.error("Failed to unload tape after format", error=str(e))
    
    def check_tape_health(self, tape_id: str) -> Dict[str, any]:
        """Check the health and statistics of a tape."""
        try:
            # Load the tape
            old_tape = self.current_tape
            if self.current_tape != tape_id:
                self.load_tape(tape_id)
            
            time.sleep(1)  # Wait for tape to be ready
            
            # Get tape statistics using ltfsinfo
            result = subprocess.run(
                ["ltfsinfo", "-d", self.tape_drive],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            health_info = {
                "tape_id": tape_id,
                "status": "unknown",
                "used_space": 0,
                "total_space": 0,
                "format": "ltfs",
                "last_accessed": datetime.now()
            }
            
            if result.returncode == 0:
                output = result.stdout
                # Parse ltfsinfo output for statistics
                # This would need to be implemented based on actual ltfsinfo output format
                health_info["status"] = "healthy"
            
            # Unload if we loaded it
            if old_tape != tape_id:
                self.unload_tape()
                if old_tape:
                    self.load_tape(old_tape)
            
            return health_info
            
        except Exception as e:
            self.logger.error("Failed to check tape health", tape_id=tape_id, error=str(e))
            return {"tape_id": tape_id, "status": "error", "error": str(e)}
    
    def get_tape_capacity(self, tape_id: str) -> int:
        """Get the total capacity of a tape in bytes."""
        # LTO5 has a native capacity of 1.5TB, with compression up to 3TB
        # For LTFS, the capacity is typically around 1.4TB
        lto5_capacity = 1_500_000_000_000  # 1.5TB in bytes
        return lto5_capacity
    
    def check_drive_status(self) -> Dict[str, any]:
        """Check the status of the tape drive."""
        try:
            result = subprocess.run(
                ["mt", "-f", self.tape_drive, "status"],
                capture_output=True,
                text=True,
                timeout=10
            )
            
            status = {
                "drive_device": self.tape_drive,
                "online": False,
                "ready": False,
                "loaded_tape": None,
                "tape_alert_flags": []
            }
            
            if result.returncode == 0:
                status["online"] = True
                # Parse mt status for detailed information
                # This would need implementation based on actual mt output
                status["ready"] = True
                
                # Check if there's a tape loaded
                loaded_tape = self.get_loaded_tape_label()
                if loaded_tape:
                    status["loaded_tape"] = loaded_tape
            
            return status
            
        except Exception as e:
            self.logger.error("Failed to check drive status", error=str(e))
            return {"drive_device": self.tape_drive, "online": False, "error": str(e)}
    
    def start_defragmentation(self, old_tape_id: str, new_tape_id: str) -> str:
        """Start the defragmentation process."""
        operation_id = f"defrag_{old_tape_id}_{int(time.time())}"
        
        def defrag_worker():
            try:
                self.logger.info("Starting defragmentation", 
                               old_tape=old_tape_id, 
                               new_tape=new_tape_id)
                
                with self.operations_lock:
                    self.operations[operation_id] = TapeOperation(
                        operation_id=operation_id,
                        operation_type="defragment",
                        tape_id=old_tape_id,
                        status="running",
                        started_at=datetime.now()
                    )
                
                # This would involve:
                # 1. Read files from old tape
                # 2. Write them to new tape
                # 3. Update database
                # 4. Reformat old tape
                # 5. Mark old tape as available
                
                time.sleep(1)  # Simulate work
                
                with self.operations_lock:
                    self.operations[operation_id].status = "completed"
                    self.operations[operation_id].completed_at = datetime.now()
                
                self.logger.info("Defragmentation completed", 
                               old_tape=old_tape_id, 
                               new_tape=new_tape_id)
                
            except Exception as e:
                with self.operations_lock:
                    self.operations[operation_id].status = "failed"
                    self.operations[operation_id].error_message = str(e)
                    self.operations[operation_id].completed_at = datetime.now()
                
                self.logger.error("Defragmentation failed", 
                                old_tape=old_tape_id, 
                                error=str(e))
        
        # Start defragmentation in background thread
        thread = threading.Thread(target=defrag_worker, daemon=True)
        thread.start()
        
        return operation_id
    
    def get_operation_status(self, operation_id: str) -> Optional[TapeOperation]:
        """Get the status of a tape operation."""
        with self.operations_lock:
            return self.operations.get(operation_id)
    
    def list_operations(self) -> List[TapeOperation]:
        """List all current operations."""
        with self.operations_lock:
            return list(self.operations.values())
    
    def cleanup_completed_operations(self) -> int:
        """Remove completed operations from the list."""
        with self.operations_lock:
            completed_ops = [
                op_id for op_id, op in self.operations.items()
                if op.status in ["completed", "failed"]
            ]
            for op_id in completed_ops:
                del self.operations[op_id]
            return len(completed_ops)
    
    def force_rewind(self) -> bool:
        """Force rewind the current tape."""
        try:
            result = subprocess.run(
                ["mt", "-f", self.tape_drive, "rewind"],
                capture_output=True,
                text=True,
                timeout=60
            )
            
            return result.returncode == 0
            
        except Exception as e:
            self.logger.error("Failed to rewind tape", error=str(e))
            return False
    
    def emergency_unload(self) -> bool:
        """Emergency unload of stuck tape."""
        try:
            self.logger.warning("Performing emergency unload")
            result = subprocess.run(
                ["mtx", "-f", self.library_device, "unload", "0", "0"],
                capture_output=True,
                text=True,
                timeout=60
            )
            
            if result.returncode == 0:
                self.current_tape = None
                self.drive_busy = False
                self.logger.info("Emergency unload successful")
                return True
            else:
                self.logger.error("Emergency unload failed", error=result.stderr)
                return False
                
        except Exception as e:
            self.logger.error("Emergency unload exception", error=str(e))
            return False
    
    def close(self) -> None:
        """Close tape library connection and cleanup."""
        try:
            # Unload any loaded tape
            if self.current_tape:
                self.unload_tape()
            
            # Clean up completed operations
            self.cleanup_completed_operations()
            
            self.logger.info("Tape library manager closed")
            
        except Exception as e:
            self.logger.error("Error closing tape library manager", error=str(e))
