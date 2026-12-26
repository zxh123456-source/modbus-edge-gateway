#include <modbus/modbus.h>
#include <mosquitto.h>
#include <sqlite3.h>
#include <chrono>
#include <thread>
#include <atomic>
#include <string>
#include <iostream>
#include <csignal>
#include <cstdlib>
#include <mutex>
using namespace std::chrono_literals;

static std::mutex guard;
static sqlite3 *db;
static std::atomic<bool> online{false};
static long long inflight=0;
static std::chrono::steady_clock::time_point sent;

static void sql(const std::string &query) {
    if (sqlite3_exec(db,query.c_str(),nullptr,nullptr,nullptr)!=SQLITE_OK) {
        std::cerr<<sqlite3_errmsg(db)<<std::endl;
        std::exit(2);
    }
}

static void poll_device(const char *port,bool serial) {
    for (;;) {
        modbus_t *bus=serial?modbus_new_rtu(port,19200,'N',8,1):modbus_new_tcp("127.0.0.1",25142);
        if (!bus) std::exit(3);
        modbus_set_slave(bus,1);
        modbus_set_response_timeout(bus,0,300000);
        if (modbus_connect(bus)==0) {
            for (;;) {
                uint16_t values[4]={};
                int count=serial?4:1;
                if (modbus_read_input_registers(bus,0,count,values)!=count) break;
                std::string fields=std::to_string(serial?1:2)+","+std::to_string(int16_t(values[0]))+
                    ","+std::to_string(values[1])+","+std::to_string(values[2])+","+std::to_string(values[3]);
                {
                    std::lock_guard<std::mutex> lock(guard);
                    sql("INSERT INTO samples(device,t,h,state,fan,ts) VALUES("+fields+",unixepoch('subsec'))");
                }
                std::this_thread::sleep_for(400ms);
            }
            modbus_close(bus);
        }
        modbus_free(bus);
        std::this_thread::sleep_for(500ms);
    }
}

static void connected(mosquitto *client,void*,int rc) {
    if (rc==0) mosquitto_subscribe(client,nullptr,"lab/v2/ack",1);
}
static void ack(mosquitto*,void*,const mosquitto_message *msg) {
    std::string id(static_cast<const char*>(msg->payload),msg->payloadlen);
    std::lock_guard<std::mutex> lock(guard);
    if (inflight && id==std::to_string(inflight)) {
        sql("UPDATE samples SET delivered=1 WHERE id="+id);
        inflight=0;
    }
}
static void send_next(mosquitto *client) {
    std::lock_guard<std::mutex> lock(guard);
    auto now=std::chrono::steady_clock::now();
    if (inflight && now-sent<800ms) return;
    sqlite3_stmt *st=nullptr;
    const char *query="SELECT id,json_array(id,device,t,h,state,fan) FROM samples WHERE delivered=0 ORDER BY id LIMIT 1";
    if(sqlite3_prepare_v2(db,query,-1,&st,nullptr)!=SQLITE_OK) std::exit(4);
    if(sqlite3_step(st)==SQLITE_ROW) {
        const char *payload=reinterpret_cast<const char*>(sqlite3_column_text(st,1));
        if (mosquitto_publish(client,nullptr,"lab/v2/data",sqlite3_column_bytes(st,1),payload,1,false)==0) {
            inflight=sqlite3_column_int64(st,0);
            sent=now;
        }
    }
    sqlite3_finalize(st);
}

int main(int argc,char **argv) {
    if (argc!=3) return 1;
    std::signal(SIGPIPE,SIG_IGN);
    if (sqlite3_open(argv[2],&db)!=SQLITE_OK) return 2;
    sqlite3_busy_timeout(db,3000);
    sql("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;"
        "CREATE TABLE IF NOT EXISTS samples(id INTEGER PRIMARY KEY AUTOINCREMENT, device INTEGER,t INTEGER,h INTEGER,state INTEGER,fan INTEGER,ts REAL,delivered INTEGER DEFAULT 0);"
        "CREATE INDEX IF NOT EXISTS pending ON samples(id) WHERE delivered=0;");
    mosquitto_lib_init();
    auto *client=mosquitto_new(nullptr,true,nullptr);
    if(!client) return 3;
    mosquitto_connect_callback_set(client,connected);
    mosquitto_subscribe_callback_set(client,[](mosquitto*,void*,int,int n,const int *qos){online=n>0 && qos[0]<128;});
    mosquitto_disconnect_callback_set(client,[](mosquitto*,void*,int){online=false;});
    mosquitto_message_callback_set(client,ack);
    mosquitto_reconnect_delay_set(client,1,4,true);
    if(mosquitto_connect_async(client,"127.0.0.1",21884,10)!=0 || mosquitto_loop_start(client)!=0) return 4;
    std::thread rtu(poll_device,argv[1],true);
    std::thread tcp(poll_device,argv[1],false);
    for (;;) {
        if(online) send_next(client);
        std::this_thread::sleep_for(10ms);
    }
}
