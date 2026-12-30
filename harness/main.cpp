#include <Arduino.h>
#include <esp_rom_sys.h>

#if !defined(CONFIG_IDF_TARGET_ESP32S3) || !defined(__XTENSA_WINDOWED_ABI__)
#error Expected ESP32-S3 with the windowed Xtensa ABI
#endif

extern "C" uint8_t rattle_max(uint8_t, uint8_t);
extern "C" uint8_t rattle_mask(uint8_t, uint8_t);

void setup() {
    static const char hex[] = "0123456789abcdef";
    char row[1025];
    for (unsigned x = 0; x < 256; ++x) {
        for (unsigned y = 0; y < 256; ++y) {
            uint8_t maximum = rattle_max(x, y);
            uint8_t mask = rattle_mask(x, y);
            row[4 * y] = hex[maximum >> 4];
            row[4 * y + 1] = hex[maximum & 15];
            row[4 * y + 2] = hex[mask >> 4];
            row[4 * y + 3] = hex[mask & 15];
        }
        row[1024] = 0;
        esp_rom_printf("RATTLE %u %s\n", x, row);
        delay(1);
    }
    esp_rom_printf("RATTLE DONE\n");
}

void loop() {
    delay(1000);
}
