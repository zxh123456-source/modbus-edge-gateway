#include <modbus/modbus.h>
#include <cstdint>
#include <cstdio>
#include <unistd.h>
#include <csignal>

int main() {
    std::signal(SIGPIPE, SIG_IGN);
    auto *bus = modbus_new_tcp("127.0.0.1", 25142);
    auto *data = modbus_mapping_new(0,0,0,4);
    if (!bus || !data) return 1;
    int listener = modbus_tcp_listen(bus, 4);
    if (listener < 0) { perror("listen"); return 2; }
    uint8_t frame[MODBUS_TCP_MAX_ADU_LENGTH];
    unsigned seq = 0;
    while (modbus_tcp_accept(bus, &listener) >= 0) {
        int n;
        while ((n = modbus_receive(bus,frame)) > 0) {
            data->tab_input_registers[0] = 240 + seq++ % 70;
            if (modbus_reply(bus,frame,n,data)<0) break;
        }
        modbus_close(bus);
    }
    modbus_mapping_free(data);
    modbus_free(bus);
    close(listener);
    return 3;
}
