#!/bin/bash
set -eu
cd "$(dirname "$0")"
mkdir -p bin results
kernel=upstream/FreeRTOS-Kernel-11.2.0
port=$kernel/portable/ThirdParty/GCC/Posix
gcc -std=gnu11 -O2 -Wall -Iterminal -I"$kernel/include" -I"$port" -I"$port/utils" \
 terminal/rtu.c "$kernel"/{tasks,queue,list}.c "$port/port.c" "$port/utils/wait_for_event.c" \
 "$kernel/portable/MemMang/heap_3.c" -pthread -o bin/terminal
g++ -std=c++17 -O2 -Wall -Wextra gateway/device.cpp -lmodbus -o bin/device
g++ -std=c++17 -O2 -Wall -Wextra gateway/live.cpp -pthread -lmodbus -lsqlite3 -lmosquitto -o bin/gateway
