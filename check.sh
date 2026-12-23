#!/bin/bash
# 2026/12/23 17:11:00  Maintainers  使用选定的 Python 验证模拟消息、权限、登录告警。
set -euo pipefail
cd "$(dirname "$0")"
bash -n install.sh
bash -n screen.sh
"${PYTHON:-python3}" -B -m unittest -q test_nori_access test_nori_chat test_nori_login
