#!/usr/bin/env python3
"""
Setup script for Tape Library Service.
"""

from setuptools import setup, find_packages
from pathlib import Path

# Read README for long description
this_directory = Path(__file__).parent
long_description = (this_directory / "README.md").read_text(encoding='utf-8')

# Read requirements
requirements = []
with open('requirements.txt', 'r', encoding='utf-8') as f:
    requirements = [line.strip() for line in f if line.strip() and not line.startswith('#')]

setup(
    name="tape-library-service",
    version="1.0.0",
    author="Tape Library Service Team",
    author_email="support@tapelibrary.com",
    description="FUSE filesystem for tape library management with caching",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/your-repo/tape-library-service",
    packages=find_packages(),
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: System Administrators",
        "Topic :: System :: Filesystems",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.11",
        "Operating System :: POSIX :: Linux",
        "Operating System :: Unix",
    ],
    python_requires=">=3.11",
    install_requires=requirements,
    entry_points={
        'console_scripts': [
            'tape-library-service=tape_library_service:main',
        ],
    },
    include_package_data=True,
    package_data={
        'tape_library': ['*.yaml', '*.yml'],
    },
    zip_safe=False,
    keywords="fuse filesystem tape library lto5 msl4048",
    project_urls={
        "Bug Reports": "https://github.com/your-repo/tape-library-service/issues",
        "Source": "https://github.com/your-repo/tape-library-service",
        "Documentation": "https://github.com/your-repo/tape-library-service/wiki",
    },
)
