#!/bin/bash

# Tape Library Service Installation Script
# This script installs and configures the Tape Library Service

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Function to print colored output
print_status() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check if running as root
if [[ $EUID -ne 0 ]]; then
   print_error "This script must be run as root"
   exit 1
fi

print_status "Starting Tape Library Service installation..."

# Check if this is Debian 13
if ! grep -q "Debian GNU/Linux 13" /etc/os-release 2>/dev/null; then
    print_warning "This script is designed for Debian 13. Proceeding anyway..."
fi

# Update package lists
print_status "Updating package lists..."
apt update

# Install required system packages
print_status "Installing required system packages..."
apt install -y \
    python3 \
    python3-pip \
    python3-dev \
    python3-venv \
    fuse \
    fuse3 \
    mtx \
    mt-st \
    sg3-utils \
    ltfs \
    mkltfs \
    ltfsinfo \
    sqlite3 \
    libsqlite3-dev \
    build-essential \
    git \
    curl \
    wget

# Create service user
print_status "Creating service user..."
if ! id "tape-service" &>/dev/null; then
    useradd -r -s /bin/false -d /var/lib/tape_service tape-service
    print_status "Created user 'tape-service'"
else
    print_warning "User 'tape-service' already exists"
fi

# Create required directories
print_status "Creating required directories..."
mkdir -p /var/lib/tape_service
mkdir -p /var/cache/tape_service
mkdir -p /var/log
mkdir -p /etc/tape_library_service
mkdir -p /usr/local/bin
mkdir -p /mnt/tape_library

# Set proper permissions
chown tape-service:tape-service /var/lib/tape_service
chown tape-service:tape-service /var/cache/tape_service
chmod 755 /mnt/tape_library

# Create Python virtual environment
print_status "Setting up Python virtual environment..."
python3 -m venv /opt/tape-library-service
source /opt/tape-library-service/bin/activate

# Install Python dependencies
print_status "Installing Python dependencies..."
pip install --upgrade pip
pip install -r /root/Desktop/requirements.txt

# Copy main script
print_status "Installing main service script..."
cp /root/Desktop/tape_library_service.py /usr/local/bin/
chmod +x /usr/local/bin/tape_library_service.py

# Copy service modules
print_status "Installing service modules..."
cp -r /root/Desktop/tape_library /opt/tape-library-service/lib/python*/site-packages/

# Copy configuration file
print_status "Installing configuration file..."
if [ ! -f /etc/tape_library_service.yaml ]; then
    cp /root/Desktop/config/tape_library_service.yaml /etc/tape_library_service.yaml
    print_status "Configuration file installed to /etc/tape_library_service.yaml"
else
    print_warning "Configuration file already exists, skipping..."
fi

# Install systemd service
print_status "Installing systemd service..."
if [ ! -f /etc/systemd/system/tape-library-service.service ]; then
    cp /root/Desktop/config/tape-library-service.service /etc/systemd/system/
    systemctl daemon-reload
    print_status "Systemd service installed"
else
    print_warning "Systemd service already exists, skipping..."
fi

# Enable FUSE modules
print_status "Enabling FUSE modules..."
echo "fuse" >> /etc/modules-load.d/tape-library-service.conf
echo "options fuse user_allow_other" >> /etc/modprobe.d/fuse.conf

# Set up udev rules for tape devices (optional, depends on hardware)
print_status "Setting up udev rules for tape devices..."
cat > /etc/udev/rules.d/99-tape-library.rules << 'EOF'
# Tape library device rules
SUBSYSTEM=="scsi_generic", ATTRS{type}=="1", MODE="0660", GROUP="tape-service"
SUBSYSTEM=="block", ATTRS{model}=="TAPE", MODE="0660", GROUP="tape-service"
EOF

# Create log rotation configuration
print_status "Setting up log rotation..."
cat > /etc/logrotate.d/tape-library-service << 'EOF'
/var/log/tape_service.log {
    daily
    missingok
    rotate 7
    compress
    delaycompress
    notifempty
    create 0640 tape-service tape-service
    postrotate
        systemctl reload tape-library-service
    endscript
}
EOF

# Generate self-signed certificate for development (optional)
read -p "Do you want to generate SSL certificates for secure communication? (y/N): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    print_status "Generating SSL certificates..."
    mkdir -p /etc/ssl/tape-library-service
    openssl req -x509 -newkey rsa:4096 -keyout /etc/ssl/tape-library-service/tape_service.key -out /etc/ssl/tape-library-service/tape_service.crt -days 365 -nodes -subj "/C=US/ST=State/L=City/O=Organization/CN=localhost"
    chown tape-service:tape-service /etc/ssl/tape-library-service/*
    chmod 600 /etc/ssl/tape-library-service/tape_service.key
fi

# Test hardware connectivity
print_status "Testing hardware connectivity..."
if [ -e "/dev/sg4" ]; then
    print_status "Tape library device /dev/sg4 found"
else
    print_warning "Tape library device /dev/sg4 not found - check configuration"
fi

if [ -e "/dev/st0" ]; then
    print_status "Tape drive device /dev/st0 found"
else
    print_warning "Tape drive device /dev/st0 not found - check configuration"
fi

# Test mtx command
if command -v mtx &> /dev/null; then
    print_status "mtx command available"
    mtx -f /dev/sg4 status 2>/dev/null && print_status "Tape library status: OK" || print_warning "Cannot access tape library"
else
    print_error "mtx command not found - install mtx package"
fi

# Test ltfs commands
if command -v mkltfs &> /dev/null; then
    print_status "LTFS tools available"
else
    print_warning "LTFS tools not found - install ltfs package"
fi

# Enable and start service (optional)
read -p "Do you want to enable and start the service now? (y/N): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    print_status "Enabling and starting tape library service..."
    systemctl enable tape-library-service
    systemctl start tape-library-service
    
    # Check service status
    if systemctl is-active --quiet tape-library-service; then
        print_status "Service started successfully"
        systemctl status tape-library-service --no-pager
    else
        print_error "Service failed to start"
        systemctl status tape-library-service --no-pager
    fi
else
    print_status "Service installed but not started. To start manually:"
    print_status "  sudo systemctl enable tape-library-service"
    print_status "  sudo systemctl start tape-library-service"
fi

# Final instructions
print_status "Installation completed!"
echo
echo "Next steps:"
echo "1. Review configuration: /etc/tape_library_service.yaml"
echo "2. Test hardware: mtx -f /dev/sg4 status"
echo "3. Start service: systemctl start tape-library-service"
echo "4. Check logs: journalctl -u tape-library-service -f"
echo "5. Mount point: /mnt/tape_library"
echo
echo "Configuration will be validated when the service starts."
echo "See the documentation for troubleshooting guide."

print_status "Installation finished!"
