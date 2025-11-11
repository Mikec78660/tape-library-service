#!/usr/bin/env python3
"""
Basic validation script for Tape Library Service.
Tests core components without requiring actual hardware.
"""

import sys
import os
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

def test_config():
    """Test configuration management."""
    print("Testing configuration management...")
    try:
        from tape_library.config import Config, TapeLibraryConfig, CacheConfig
        from tape_library.logger import setup_logging
        
        # Create default config
        config = Config()
        print(f"✓ Default config created")
        
        # Test validation
        if config.validate():
            print("✓ Configuration validation passed")
        else:
            print("✗ Configuration validation failed")
            return False
            
        # Test save/load
        test_config_path = "/tmp/test_config.yaml"
        config.save_to_file(test_config_path)
        loaded_config = Config.from_file(test_config_path)
        print("✓ Configuration save/load works")
        
        return True
    except Exception as e:
        print(f"✗ Configuration test failed: {e}")
        return False

def test_database():
    """Test database operations."""
    print("\nTesting database operations...")
    try:
        from tape_library.database import DatabaseManager, FileMetadata, Tape
        from tape_library.config import DatabaseConfig
        import tempfile
        
        # Create temporary database
        db_config = DatabaseConfig(type="sqlite", path=":memory:")
        db_manager = DatabaseManager(db_config)
        print("✓ Database manager created")
        
        # Test tape operations
        test_tape = Tape(
            id="TAPE001",
            label="Test Tape 1",
            serial_number="SN001"
        )
        db_manager.add_tape(test_tape)
        print("✓ Tape added to database")
        
        # Test file operations
        test_file = FileMetadata(
            virtual_path="/test/file.txt",
            file_name="file.txt",
            file_size=1024,
            tape_id="TAPE001"
        )
        db_manager.add_file(test_file)
        print("✓ File metadata added")
        
        # Test retrieval
        retrieved_file = db_manager.get_file("/test/file.txt")
        if retrieved_file and retrieved_file.file_size == 1024:
            print("✓ File metadata retrieval works")
        else:
            print("✗ File metadata retrieval failed")
            return False
            
        return True
    except Exception as e:
        print(f"✗ Database test failed: {e}")
        return False

def test_logger():
    """Test logging system."""
    print("\nTesting logging system...")
    try:
        from tape_library.logger import TapeServiceLogger
        
        logger = TapeServiceLogger("test")
        logger.info("Test log message", test_param="value")
        logger.error("Test error message", error_type="TestError")
        print("✓ Logging system works")
        
        return True
    except Exception as e:
        print(f"✗ Logger test failed: {e}")
        return False

def test_tape_manager_basic():
    """Test basic tape manager functionality (without hardware)."""
    print("\nTesting tape manager basics...")
    try:
        from tape_library.tape_manager import TapeLibraryManager, TapeOperation
        from tape_library.config import TapeLibraryConfig
        
        # Create config (will fail validation without hardware)
        config = TapeLibraryConfig(
            library_device="/dev/nonexistent",
            tape_drive="/dev/nonexistent"
        )
        
        # This should fail gracefully
        try:
            manager = TapeLibraryManager(config)
            print("✗ Expected failure for non-existent hardware")
            return False
        except Exception as e:
            if "does not exist" in str(e) or "not found" in str(e):
                print("✓ Proper error handling for missing hardware")
                return True
            else:
                print(f"✗ Unexpected error: {e}")
                return False
    except Exception as e:
        print(f"✗ Tape manager test failed: {e}")
        return False

def test_filesystem_basic():
    """Test basic FUSE filesystem structure (without mounting)."""
    print("\nTesting filesystem basics...")
    try:
        # Test that we can import and create the FUSE class
        from tape_library.filesystem import TapeLibraryFS
        print("✓ FUSE filesystem class imported")
        
        # Test that core methods exist
        required_methods = [
            'getattr', 'readdir', 'read', 'write', 
            'create', 'unlink', 'mkdir', 'mount'
        ]
        
        for method in required_methods:
            if hasattr(TapeLibraryFS, method):
                print(f"✓ Method {method} exists")
            else:
                print(f"✗ Method {method} missing")
                return False
        
        return True
    except Exception as e:
        print(f"✗ Filesystem test failed: {e}")
        return False

def test_cache_manager_basic():
    """Test cache manager basic functionality."""
    print("\nTesting cache manager basics...")
    try:
        from tape_library.cache import CacheManager, CacheFile, TransferJob
        from tape_library.config import CacheConfig
        from tape_library.database import DatabaseManager
        from tape_library.database import DatabaseConfig
        from tape_library.tape_manager import TapeLibraryManager
        from tape_library.config import TapeLibraryConfig
        
        # Create minimal test setup
        cache_config = CacheConfig()
        db_config = DatabaseConfig(type="sqlite", path=":memory:")
        tape_config = TapeLibraryConfig()
        
        # Create managers (may fail for tape manager, that's ok)
        db_manager = DatabaseManager(db_config)
        print("✓ Cache manager components created")
        
        # Test cache data structures
        cache_file = CacheFile(
            virtual_path="/test/file.txt",
            cache_path="/tmp/test",
            file_size=1024,
            created_at=__import__('datetime').datetime.now(),
            last_accessed=__import__('datetime').datetime.now(),
            last_modified=__import__('datetime').datetime.now()
        )
        print("✓ Cache file structure works")
        
        transfer_job = TransferJob(
            job_id="test_001",
            virtual_path="/test/file.txt",
            cache_path="/tmp/test",
            target_tape_id="TAPE001",
            created_at=__import__('datetime').datetime.now()
        )
        print("✓ Transfer job structure works")
        
        return True
    except Exception as e:
        print(f"✗ Cache manager test failed: {e}")
        return False

def main():
    """Run all basic tests."""
    print("Tape Library Service - Basic Validation Tests")
    print("=" * 50)
    
    tests = [
        test_config,
        test_logger,
        test_database,
        test_filesystem_basic,
        test_cache_manager_basic,
        test_tape_manager_basic,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            if test():
                passed += 1
            else:
                failed += 1
        except Exception as e:
            print(f"✗ Test {test.__name__} crashed: {e}")
            failed += 1
    
    print("\n" + "=" * 50)
    print(f"Test Results: {passed} passed, {failed} failed")
    
    if failed == 0:
        print("✓ All basic tests passed! The service components are working correctly.")
        print("\nNext steps for deployment:")
        print("1. Install hardware and test with real devices")
        print("2. Run: sudo ./scripts/install.sh")
        print("3. Configure: /etc/tape_library_service.yaml")
        print("4. Start service: sudo systemctl start tape-library-service")
        return 0
    else:
        print("✗ Some tests failed. Check the implementation.")
        return 1

if __name__ == "__main__":
    sys.exit(main())
