#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"
#include "esp32/control.h"
#include <unistd.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>

static QueueHandle_t latest;
static int serial_fd;
static const char *input_file;

static void read_sensor(void *arg) {
    Climate state={-999,0,SENSOR_FAULT};
    for (;;) {
        int temp=0, humidity=0;
        FILE *in=fopen(input_file,"r");
        if (!in || fscanf(in,"%d %d",&temp,&humidity)!=2) temp=-999;
        if (in) fclose(in);
        state=update_climate(state.state,temp,humidity);
        configASSERT(xQueueOverwrite(latest,&state)==pdPASS);
        vTaskDelay(pdMS_TO_TICKS(40));
    }
}

static void respond(void *arg) {
    Parser parser={0};
    uint8_t input[64],reply[13];
    Climate state;
    for (;;) {
        int n=read(serial_fd,input,sizeof input);
        if (n>0 && xQueuePeek(latest,&state,0)==pdTRUE) {
            for (int i=0;i<n;i++) {
                int len=receive_byte(&parser,input[i],state,reply);
                if (len && write(serial_fd,reply,len)!=len) perror("virtual uart");
            }
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
}

int main(int argc,char **argv) {
    if(argc!=3) return 2;
    serial_fd=atoi(argv[1]);
    input_file=argv[2];
    if(fcntl(serial_fd,F_SETFL,O_NONBLOCK)<0) return 3;
    latest=xQueueCreate(1,sizeof(Climate));
    configASSERT(latest);
    configASSERT(xTaskCreate(read_sensor,"sampling",8192,NULL,3,NULL)==pdPASS);
    configASSERT(xTaskCreate(respond,"serial",8192,NULL,2,NULL)==pdPASS);
    vTaskStartScheduler();
    return 1;
}
