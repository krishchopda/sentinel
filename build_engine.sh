#!/usr/bin/env bash
# Builds the C++ engine as a Python module (sentinel_engine) into gateway/.
set -euo pipefail
cd "$(dirname "$0")"
c++ -O3 -std=c++20 -shared -fPIC -Wall \
  $(python3 -m pybind11 --includes) -Iengine/include \
  engine/src/order_book.cpp engine/src/bindings.cpp \
  -o gateway/sentinel_engine$(python3-config --extension-suffix)
echo "built gateway/sentinel_engine$(python3-config --extension-suffix)"
