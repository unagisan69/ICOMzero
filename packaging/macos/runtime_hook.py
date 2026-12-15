"""Use bundled CA roots rather than a build-machine Homebrew certificate path."""
import os
import certifi
os.environ.setdefault('SSL_CERT_FILE',certifi.where())
