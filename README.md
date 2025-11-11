# Tape Library Service

A production-grade FUSE filesystem that provides seamless access to tape libraries by presenting them as a single mount point with intelligent caching and background operations.

## Overview

The Tape Library Service transforms your MSL4048 tape library with HP LTO5 drives into a modern, easy-to-use filesystem. It handles the complexity of sequential tape storage while providing familiar filesystem operations to users and applications.

## Key Features

### 🚀 **Virtual Filesystem**
- Mount entire tape library as single mount point (`/mnt/tape_library`)
- Standard POSIX filesystem interface (read, write, create, delete, etc.)
- Transparent handling of sequential tape operations
- No application changes required - works with any software

### ⚡ **Intelligent Caching**
- Fast file operations using local cache
- Configurable cache size (default: 100GB)
- Background tape transfers don't block user operations
- Write delay: 10 minutes by default (configurable)

### 🔄 **Automatic Tape Management**
- Auto-format new tapes as LTFS on startup
- Detect and format tapes added while running
- Smart defragmentation when >20% deleted (configurable)
- HP LTO5 capacity optimization (1.4TB usable per tape)

### 📊 **Database Integration**
- SQLite metadata database for fast directory listings
- No tape access needed for directory operations
- Complete file tracking and location mapping
- Efficient queries and indexing

### 🛡️ **Production Ready**
- Systemd service with proper process management
- Comprehensive logging and monitoring
- Error recovery and retry mechanisms
- Security hardening and resource limits

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Application Layer                        │
│  (Any software that needs to access tape files)            │
└─────────────────────┬───────────────────────────────────────┘
                      │ Standard Filesystem Operations
┌─────────────────────▼───────────────────────────────────────┐
│                 FUSE Filesystem Layer                       │
│  - File/directory operations                                │
│  - Permission handling                                      │
│  - Virtual file management                                  │
└─────────────────────┬───────────────────────────────────────┘
                      │ Cache + Database
┌─────────────────────▼───────────────────────────────────────┐
│                 Cache Manager                               │
│  - Fast local file caching                                  │
│  - Background transfer queue                                │
│  - Write delay management                                   │
└─────────────────────┬───────────────────────────────────────┘
                      │ Tape Operations
┌─────────────────────▼───────────────────────────────────────┐
│               Database Layer                                │
│  - File metadata and location tracking                      │
│  - Directory structure caching                              │
│  - Efficient querying                                       │
└─────────────────────┬───────────────────────────────────────┘
                      │ Hardware Interface
┌─────────────────────▼───────────────────────────────────────┐
│              Tape Library Manager                           │
│  - MSL4048 library control (mtx)                           │
│  - LTO5 drive operations (mt, ltfs)                        │
│  - Tape formatting (mkltfs)                                │
│  - Health monitoring                                       │
└─────────────────────┬───────────────────────────────────────┘
                      │ Physical Hardware
┌─────────────────────▼───────────────────────────────────────┐
│              Hardware Layer                                 │
│  - MSL4048 Tape Library (/dev/sg4)                         │
│  - HP LTO5 Tape Drive (/dev/st0)                           │
└─────────────────────────────────────────────────────────────┘
```

## Quick Start

### 1. Installation

```bash
# Run the installation script
sudo ./scripts/install.sh
```

The script will:
- Install all required dependencies
- Create service user and directories
- Set up Python environment
- Install systemd service
- Configure log rotation
- Test hardware connectivity

### 2. Configuration

Edit `/etc/tape_library_service.yaml` to match your setup:

```yaml
tape_library:
  library_device: "/dev/sg4"     # Your MSL4048 device
  tape_drive: "/dev/st0"         # Your LTO5 drive
  write_delay_minutes: 10        # Delay before writing to tape
  defragment_threshold_percent: 20  # Trigger defragmentation threshold

cache:
  max_size_gb: 100              # Cache size limit
  directory: "/var/cache/tape_service"
```

### 3. Start Service

```bash
# Enable and start
sudo systemctl enable tape-library-service
sudo systemctl start tape-library-service

# Check status
sudo systemctl status tape-library-service
```

### 4. Access Files

```bash
# Mount point is now available
ls -la /mnt/tape_library

# Create files (stored in cache, written to tape after delay)
echo "Test data" > /mnt/tape_library/test.txt
cp largefile.bin /mnt/tape_library/

# Monitor transfers
tail -f /var/log/tape_service.log
```

## Hardware Requirements

### Supported Hardware
- **Tape Library**: HP MSL4048 (48 slots)
- **Tape Drive**: HP LTO5 (1.4TB native capacity)
- **Operating System**: Debian 13
- **Device Paths**: `/dev/sg4` (library), `/dev/st0` (drive)

### Required System Packages
- `fuse3` - FUSE filesystem support
- `mtx` - Tape library control
- `mt-st` - Tape drive utilities  
- `ltfs` - LTFS filesystem tools
- `sg3-utils` - SCSI device utilities
- `python3` - Python runtime

## Configuration Reference

### Tape Library Settings
```yaml
tape_library:
  library_device: "/dev/sg4"              # MSL4048 device
  tape_drive: "/dev/st0"                  # LTO5 drive device
  library_type: "MSL4048"                 # Library model
  drive_type: "LTO5"                      # Drive model
  max_concurrent_operations: 2            # Parallel operations
  timeout_seconds: 300                    # Operation timeout
```

### Cache Configuration
```yaml
cache:
  directory: "/var/cache/tape_service"    # Cache location
  max_size_gb: 100                        # Cache size limit
  write_delay_minutes: 10                 # Delay before tape write
  max_concurrent_transfers: 3             # Background transfers
  cleanup_interval_hours: 24              # Cache cleanup frequency
```

### Database Settings
```yaml
database:
  type: "sqlite"                          # Database type
  path: "/var/lib/tape_service/metadata.db"
```

### Operations Settings
```yaml
operations:
  defragment_threshold_percent: 20        # Trigger defragmentation
  tape_format_timeout_minutes: 120        # Tape formatting timeout
  background_scan_interval_hours: 6       # System health checks
```

## How It Works

### 1. File Write Operations
```
User writes file → Cache storage → Background transfer → Tape storage
     (immediate)      (configurable delay)    (async)     (permanent)
```

### 2. File Read Operations
```
User requests file → Check cache → Load from tape if needed → Return data
                     (fast)        (transparent)        (fast after load)
```

### 3. Directory Operations
```
User lists directory → Database query → Return metadata
                      (no tape access needed)
```

### 4. Defragmentation Process
```
Delete threshold reached → Copy remaining files to new tape → Reformat old tape
    (configurable %)           (background operation)         (capacity restored)
```

## Monitoring and Maintenance

### Service Management
```bash
# Check service status
sudo systemctl status tape-library-service

# View logs
sudo journalctl -u tape-library-service -f
sudo tail -f /var/log/tape_service.log

# Restart service
sudo systemctl restart tape-library-service

# Reload configuration
sudo systemctl reload tape-library-service
```

### Health Monitoring
```bash
# Check tape library status
mtx -f /dev/sg4 status

# Check tape drive status  
mt -f /dev/st0 status

# View service metrics
sqlite3 /var/lib/tape_service/metadata.db "SELECT COUNT(*) FROM files;"
```

### Log Analysis
```bash
# View recent errors
grep ERROR /var/log/tape_service.log | tail -20

# Monitor transfer operations
grep "Transfer" /var/log/tape_service.log | tail -10

# Check cache performance
grep "Cache" /var/log/tape_service.log | tail -10
```

## Troubleshooting

### Common Issues

#### 1. Service Won't Start
```bash
# Check hardware connectivity
ls -la /dev/sg4 /dev/st0

# Test mtx command
mtx -f /dev/sg4 status

# Check permissions
ls -la /mnt/tape_library
```

#### 2. FUSE Mount Issues
```bash
# Check FUSE module
lsmod | grep fuse

# Test FUSE manually
fusermount -u /mnt/tape_library
```

#### 3. Tape Operations Failing
```bash
# Check drive status
mt -f /dev/st0 status

# Test LTFS formatting
mkltfs -d /dev/st0 --force

# View detailed logs
journalctl -u tape-library-service --no-pager
```

#### 4. Performance Issues
```bash
# Check cache usage
du -sh /var/cache/tape_service

# Monitor transfer queue
ps aux | grep transfer

# Database maintenance
sqlite3 /var/lib/tape_service/metadata.db "VACUUM;"
```

### Debug Mode
```bash
# Run in foreground with debug logging
sudo /usr/local/bin/tape_library_service.py /mnt/tape_library \
  --config /etc/tape_library_service.yaml \
  --foreground --debug
```

## Performance Tuning

### Cache Optimization
- Increase `max_size_gb` for better read performance
- Adjust `max_concurrent_transfers` based on system load
- Monitor cache hit rates in logs

### Tape Operations
- Use multiple tapes for parallel access
- Enable defragmentation for long-running systems
- Monitor tape wear and health

### System Resources
- Allocate sufficient RAM for caching
- Use SSD for cache directory if possible
- Monitor system load during transfers

## Security Considerations

### File Permissions
- Service runs as dedicated `tape-service` user
- FUSE mount allows access based on mount options
- No special privileges required after installation

### Network Security
- All operations are local (no network exposure)
- Optional SSL certificates for development
- Configurable logging levels for audit

### Data Protection
- Files written to cache before tape (temp exposure)
- Configurable write delay for security requirements
- Automatic cleanup of temp files

## Development

### Project Structure
```
tape_library_service.py          # Main service entry point
tape_library/
├── __init__.py                  # Package initialization
├── config.py                    # Configuration management
├── logger.py                    # Logging system
├── database.py                  # Database layer
├── tape_manager.py              # Hardware interface
├── filesystem.py                # FUSE filesystem
└── cache.py                     # Cache management
```

### Testing
```bash
# Install test dependencies
pip install pytest pytest-cov

# Run tests
python -m pytest tests/

# Generate coverage report
python -m pytest --cov=tape_library tests/
```

## License

This project is licensed under the MIT License. See LICENSE file for details.

## Support

For issues and feature requests, please open an issue in the project repository.

---

**Note**: This service is designed for production environments with proper hardware. Always test in a development environment before production deployment.
