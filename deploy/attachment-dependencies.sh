#!/bin/sh
set -eu
# Ubuntu official packages for legacy Office and RTF text extraction.
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends antiword catdoc unrtf
