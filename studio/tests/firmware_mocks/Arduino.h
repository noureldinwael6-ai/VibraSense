#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <math.h>
struct SerialShim {
 void begin(unsigned long);
 int available();int read();int availableForWrite();size_t write(const uint8_t*,size_t);
};
extern SerialShim Serial;
uint32_t micros();uint32_t millis();void delay(unsigned long);

// Deterministic, single-threaded FreeRTOS shim for the desktop sketch harness.
#include <assert.h>
struct portMUX_TYPE {bool held;};
#define portMUX_INITIALIZER_UNLOCKED {false}
inline void portENTER_CRITICAL(portMUX_TYPE *m){assert(!m->held);m->held=true;}
inline void portEXIT_CRITICAL(portMUX_TYPE *m){assert(m->held);m->held=false;}
constexpr int portNUM_PROCESSORS=2,ARDUINO_RUNNING_CORE=1,tskIDLE_PRIORITY=0,pdPASS=1;
using TaskHandle_t=void*;
constexpr int pdTRUE=1;
constexpr uint32_t portMAX_DELAY=UINT32_MAX;
int xTaskCreatePinnedToCore(void(*)(void*),const char*,uint32_t,void*,int,TaskHandle_t*,int);
void xTaskNotifyGive(TaskHandle_t);
uint32_t ulTaskNotifyTake(int,uint32_t);
